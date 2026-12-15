#!/usr/bin/env python3
"""Create one project-aware handoff thread via the documented Codex App Server.

The caller must prepare and claim a dispatch receipt first. A detached worker
keeps the stdio connection alive after the first turn starts; no ambiguous
thread/start request is retried automatically.
"""
import argparse
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import time

import dispatch
import prepare_handoff
from resolve_target import git_root


def source_context(path, record):
    """Read only the identified source rollout, never guess a task by recency."""
    identity, context = None, None
    with Path(path).open(encoding='utf-8') as stream:
        for line in stream:
            try:
                event = json.loads(line)
            except ValueError:
                raise ValueError('Incomplete source rollout; retry reading this same source')
            if event.get('type') == 'session_meta':
                identity = event.get('payload', {})
            elif event.get('type') == 'turn_context':
                context = event.get('payload', {})
    if not identity or identity.get('id') != record['source_thread_id'] or not context:
        raise ValueError('Source rollout identity/context does not match receipt')
    if (not isinstance(context.get('cwd'), str) or not Path(context['cwd']).is_absolute() or
            Path(context['cwd']).resolve() != Path(record['source_workspace']).resolve()):
        raise ValueError('Source execution context cwd does not match receipt')
    profile = context.get('active_permission_profile') or {}
    if profile.get('id') and not profile['id'].startswith(':'):
        raise ValueError('Named permission profiles require native desktop dispatch')
    raw = context.get('sandbox_policy', {})
    mode = raw.get('type')
    modes = {'danger-full-access': 'dangerFullAccess', 'workspace-write': 'workspaceWrite',
             'read-only': 'readOnly'}
    if mode not in modes:
        raise ValueError('Unsupported source permissions; use native desktop dispatch')
    fields = {'network_access': 'networkAccess', 'writable_roots': 'writableRoots',
              'exclude_tmpdir_env_var': 'excludeTmpdirEnvVar', 'exclude_slash_tmp': 'excludeSlashTmp'}
    if set(raw) - {'type', *fields}:
        raise ValueError('Unknown source sandbox fields; refusing lossy permission transfer')
    sandbox = {'type': modes[mode]}
    sandbox.update({fields[k]: v for k, v in raw.items() if k != 'type'})
    approval = context.get('approval_policy')
    require_supported_policy(approval)
    model, effort = context.get('model'), context.get('effort')
    provider = identity.get('model_provider')
    reviewer = context.get('approvals_reviewer')
    if (any(not isinstance(value, str) or not value.strip() for value in (model, effort, provider)) or
            reviewer not in ('user', 'auto_review')):
        raise ValueError('Incomplete source model/provider/effort/reviewer; do not assume CLI defaults')
    if 'workspace_roots' not in context:
        raise ValueError('Source workspace roots are unknown; use native desktop dispatch')
    roots = context['workspace_roots']
    if not isinstance(roots, list) or any(not isinstance(p, str) or not Path(p).is_absolute() for p in roots):
        raise ValueError('Invalid source workspace roots; use native desktop dispatch')
    return {'model': model, 'modelProvider': provider, 'effort': effort, 'approvalPolicy': approval,
            'approvalsReviewer': reviewer, 'sandboxPolicy': sandbox, 'sandboxMode': mode,
            'runtimeWorkspaceRoots': roots}


def require_supported_policy(approval):
    # Validate the adapter's supported API shapes, not whether approval is enabled.
    if approval not in ('on-request', 'never'):
        raise ValueError('Unsupported source approval policy for this adapter; '
                         'preserve it through native desktop dispatch instead of changing permissions. '
                         'Only the documented scalar on-request and never policies are supported here.')


def start_settings(context):
    """Preserve observed settings for this new thread; never edit global config."""
    require_supported_policy(context.get('approvalPolicy'))
    config = {'model_reasoning_effort': context['effort']}
    if context['sandboxMode'] == 'workspace-write':
        fields = {'networkAccess': 'network_access', 'writableRoots': 'writable_roots',
                  'excludeTmpdirEnvVar': 'exclude_tmpdir_env_var', 'excludeSlashTmp': 'exclude_slash_tmp'}
        defaults = {'networkAccess': False, 'writableRoots': [],
                    'excludeTmpdirEnvVar': False, 'excludeSlashTmp': False}
        config.update({'sandbox_workspace_write.' + dest: context['sandboxPolicy'].get(src, defaults[src])
                       for src, dest in fields.items()})
    elif context['sandboxMode'] == 'read-only' and context['sandboxPolicy'].get('networkAccess'):
        raise ValueError('Read-only network override requires native desktop dispatch')
    result = {'model': context['model'], 'modelProvider': context['modelProvider'],
            'approvalPolicy': context['approvalPolicy'],
            'approvalsReviewer': context['approvalsReviewer'], 'sandbox': context['sandboxMode'],
            'config': config, 'runtimeWorkspaceRoots': context['runtimeWorkspaceRoots']}
    return result


def normalized_sandbox(policy):
    result = dict(policy)
    if result.get('type') in ('workspaceWrite', 'readOnly'):
        result.setdefault('networkAccess', False)
    if result.get('type') == 'workspaceWrite':
        for key, value in (('writableRoots', []), ('excludeTmpdirEnvVar', False), ('excludeSlashTmp', False)):
            result.setdefault(key, value)
    return result


def verify_settings(response, context):
    for key, expected in (('model', context['model']), ('modelProvider', context['modelProvider']),
                          ('reasoningEffort', context['effort']),
                          ('approvalPolicy', context['approvalPolicy']),
                          ('approvalsReviewer', context['approvalsReviewer'])):
        if response.get(key) != expected:
            raise RuntimeError('Effective ' + key + ' differs from source; no turn started')
    if normalized_sandbox(response.get('sandbox', {})) != normalized_sandbox(context['sandboxPolicy']):
        raise RuntimeError('Effective sandbox differs from source; no turn started')
    if response.get('runtimeWorkspaceRoots') != context['runtimeWorkspaceRoots']:
        raise RuntimeError('Effective workspace roots differ from source; no turn started')


def runtime_path(receipt, attempt):
    return receipt.with_name(receipt.name + '.' + attempt + '.runtime.json')


def fail_before_worker(receipt, attempt, message):
    """Record definite local non-creation without racing an active worker."""
    owner = runtime_path(receipt, attempt).with_suffix('.worker-claim')
    with dispatch.locked(receipt) as receipt:
        record = dispatch.read(receipt)
        if (record['dispatch_state'] != 'dispatching' or record['attempt_id'] != attempt
                or owner.exists()):
            return False
        record.update(dispatch_state='failed', destination=None,
                      resolution_note='Local validation failed before worker/thread/start: ' + message)
        dispatch.save(receipt, record)
        return True


def read_prepared_plan(record, prompt_file, prompt_bytes):
    """Use the receipt's canonical packet path even when the caller passed an alias."""
    packet = Path(record['packet_path'])
    sidecar = packet.with_suffix('.prompt-integrity.json')
    request = packet.with_suffix('.request.json')
    if not request.exists():
        if ('request_sha256' in record or 'project_id' in record or sidecar.exists()
                or request.is_symlink() or sidecar.is_symlink()):
            raise ValueError('Missing original handoff request; reconcile before dispatch')
        return None  # Manual legacy dispatch has no generated request or prompt binding.
    raw = request.read_bytes()
    dispatch.verify_request(record, raw)
    frozen = json.loads(raw)
    if not isinstance(frozen, dict):
        raise ValueError('Invalid frozen handoff request')
    if not sidecar.is_file():
        raise ValueError('Missing prepared receiver prompt integrity record')
    identity = json.loads(sidecar.read_text())
    digest = hashlib.sha256(prompt_bytes).hexdigest()
    if (not isinstance(identity, dict) or identity.get('schema') != 'handoff-prompt-v1'
            or not isinstance(identity.get('prompt_path'), str)
            or Path(identity['prompt_path']).resolve() != Path(prompt_file).resolve()
            or identity.get('sha256') != digest):
        raise ValueError('Receiver prompt integrity mismatch; refusing thread/start')
    if 'schema' in frozen:
        if (frozen['schema'] != 'handoff-request-v2'
                or set(frozen) != {'schema', 'plan', 'receiver_prompt_sha256'}):
            raise ValueError('Invalid frozen handoff request envelope')
        if frozen['receiver_prompt_sha256'] != digest:
            raise ValueError('Receiver prompt differs from frozen request; refusing thread/start')
        frozen = frozen['plan']
    plan, _, _, destination, _, _ = prepare_handoff.normalize_plan(frozen)
    if 'history_dir' in identity and identity['history_dir'] != plan['history_dir']:
        raise ValueError('Receiver prompt history differs from frozen request')
    if 'request_sha256' not in record:
        # Older automatic receipts only bound the packet. Comparing the plan to
        # CLI arguments alone would miss a coordinated change to both inputs.
        expected = prepare_handoff.expected_packet(plan, destination)
        if hashlib.sha256(expected.encode()).hexdigest() != record['packet_sha256']:
            raise ValueError('Frozen request differs from original packet')
    return plan


def verify_plan(plan, record, args, context):
    """An App Server dispatch cannot silently replace a frozen native choice."""
    if plan is None:
        return
    if plan.get('target_type', 'project') != 'project' or plan.get('project_id') != args.project_id:
        raise ValueError('Project target differs from frozen request')
    destination = record.get('destination_workspace', record['source_workspace'])
    if (plan['source_thread_id'] != record['source_thread_id'] or plan['invocation_id'] != record['invocation_id']
            or plan['workspace'] != record['source_workspace']
            or plan.get('destination_workspace', plan['workspace']) != destination
            or plan['output_dir'] != str(Path(record['packet_path']).parent)
            or plan['title'] != args.title):
        raise ValueError('Source, destination or title differs from frozen request')
    if 'speed' in plan:
        raise ValueError('Explicit speed requires native desktop dispatch')
    for choice, source in (('model', 'model'), ('thinking', 'effort')):
        if choice in plan and plan[choice] != context[source]:
            raise ValueError(f'Explicit {choice} differs from source; use native desktop dispatch')


def write_runtime(path, state, **fields):
    data = json.loads(path.read_text()) if path.exists() else {}
    data.update(state=state, updated_at=dispatch.now(), **fields)
    dispatch.atomic(path, json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    return data


class RpcClient:
    def __init__(self):
        self.process = subprocess.Popen(
            ['codex', 'app-server', '--stdio'], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        os.set_blocking(self.process.stdin.fileno(), False)
        self.buffer = b''
        self.lines = deque()
        self.notifications = deque()
        self.next_id = 0

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.process.stdin.close()
        self.process.stdout.close()

    def send(self, message, deadline=None):
        deadline = time.monotonic() + 30 if deadline is None else deadline
        pending = memoryview((json.dumps(message, ensure_ascii=False) + '\n').encode())
        descriptor = self.process.stdin.fileno()
        while pending:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('App Server request write timed out')
            _, writable, _ = select.select([], [descriptor], [], remaining)
            if not writable:
                raise TimeoutError('App Server request write timed out')
            try:
                written = os.write(descriptor, pending)
            except BlockingIOError:
                continue
            if not written:
                raise RuntimeError('App Server closed the input connection')
            pending = pending[written:]

    def read(self, timeout):
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('App Server response timed out')
            if self.lines:
                return json.loads(self.lines.popleft())
            readable, _, _ = select.select([self.process.stdout], [], [], remaining)
            if not readable:
                raise TimeoutError('App Server response timed out')
            chunk = os.read(self.process.stdout.fileno(), 65536)
            if not chunk:
                raise RuntimeError('App Server closed the connection')
            lines = (self.buffer + chunk).split(b'\n')
            self.buffer = lines.pop()
            self.lines.extend(line for line in lines if line)

    def request(self, method, params, timeout=30):
        self.next_id += 1
        request_id = self.next_id
        deadline = time.monotonic() + timeout
        self.send({'id': request_id, 'method': method, 'params': params}, deadline=deadline)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(method + ': App Server response timed out')
            message = self.read(remaining)
            if time.monotonic() >= deadline:
                raise TimeoutError(method + ': App Server response timed out')
            if 'method' in message or message.get('id') != request_id:
                self.notifications.append(message)
                continue
            if 'error' in message:
                raise RuntimeError(f'{method}: {message["error"]}')
            return message['result']


def list_projects(rpc):
    """Read the complete saved Project inventory before matching an ID."""
    projects, seen, cursor = [], set(), None
    for _ in range(100):
        params = {'limit': 100}
        if cursor:
            params['cursor'] = cursor
        page = rpc.request('project/list', params)
        if not isinstance(page, dict) or not isinstance(page.get('data'), list):
            raise RuntimeError('Invalid Project list response')
        projects.extend(page['data'])
        cursor = page.get('nextCursor')
        if cursor is None:
            return projects
        if not isinstance(cursor, str) or not cursor or cursor in seen:
            raise RuntimeError('Invalid or repeated Project list cursor')
        seen.add(cursor)
    raise RuntimeError('Project list exceeded 100 pages; refusing incomplete verification')


def contains(root, path):
    return path == root or root in path.parents


def verify_project(projects, project_id, source, destination):
    """Both observed directories must belong to the same saved Local checkout."""
    matches = [project for project in projects if project.get('id') == project_id]
    if len(matches) != 1:
        raise RuntimeError('Claimed Project ID is not unique in the fresh saved Project list')
    source, destination = Path(source).resolve(), Path(destination).resolve()
    for entry in matches[0].get('roots', []):
        if not isinstance(entry, dict) or not isinstance(entry.get('path'), str):
            continue
        root = Path(entry['path'])
        if not root.is_absolute() or not root.is_dir():
            continue
        root = root.resolve()
        if not all(contains(root, path) for path in (source, destination)):
            continue
        # Matching path ancestry alone must not accept a nested Git repository.
        try:
            checkouts = {git_root(path, timeout=5) for path in dict.fromkeys((root, source, destination))}
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError('Cannot verify Project checkout: ' + str(exc)) from exc
        if len(checkouts) == 1:
            return
    raise RuntimeError('Source/destination cwd no longer share the claimed saved Project checkout')


def verify_destination_permissions(context, source, destination):
    """Changing implicit writable cwd must not grant access above the source."""
    if context['sandboxMode'] != 'workspace-write':
        return
    roots = [Path(source).resolve()]
    roots.extend(Path(path).resolve() for path in context['sandboxPolicy'].get('writableRoots', []))
    if not any(contains(root, Path(destination).resolve()) for root in roots):
        raise ValueError('Destination cwd would expand source writable access; use native desktop dispatch')


def monitor_turn(rpc, thread_id, turn_id, runtime):
    """A headless client cannot present human requests. Interrupt, then release."""
    while True:
        try:
            message = rpc.notifications.popleft() if rpc.notifications else rpc.read(60)
        except TimeoutError:
            continue  # Healthy work has no arbitrary duration limit.
        method, params = message.get('method', ''), message.get('params', {})
        event_turn = params.get('turnId') or params.get('turn', {}).get('id')
        same_turn = params.get('threadId', thread_id) == thread_id and (not event_turn or event_turn == turn_id)
        # All server requests need a client response, including future request types.
        # turn/interrupt clears pending requests without granting permission or
        # inventing an answer. Closing our own server below releases its writer.
        if ('id' in message and method) or method == 'turn/approvalRequested':
            write_runtime(runtime, 'attention_required', requestMethod=method,
                          requestId=message.get('id'), requestThreadId=params.get('threadId'),
                          requestTurnId=event_turn, writerReleased=False)
            print(json.dumps({'event': 'attention_required', 'threadId': thread_id,
                              'method': method,
                              'action': 'interrupt_and_release' if same_turn else 'release_own_client'}), flush=True)
            if same_turn:
                try:
                    rpc.request('turn/interrupt', {'threadId': thread_id, 'turnId': turn_id}, timeout=5)
                except (RuntimeError, TimeoutError) as exc:
                    write_runtime(runtime, 'attention_required', interruptError=str(exc))
            return 'attention_required'
        if not same_turn:
            continue
        if method == 'turn/completed':
            turn = params.get('turn', {})
            status = turn.get('status', 'unknown')
            print(json.dumps({'event': 'turn_completed', 'threadId': thread_id,
                              'status': status, 'error': turn.get('error')}), flush=True)
            write_runtime(runtime, status, turnStatus=status, turnError=turn.get('error'))
            return status


def start_detached(args, receipt):
    """Return after turn/start while a separate client monitors the first turn."""
    log = receipt.with_name(receipt.name + '.' + args.attempt_id + '.appserver.log')
    fd = os.open(log, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    command = [sys.executable, str(Path(__file__).resolve())]
    for name in ('receipt', 'attempt_id', 'packet', 'project_id', 'cwd', 'title', 'prompt_file', 'source_rollout'):
        command.extend(['--' + name.replace('_', '-'), str(getattr(args, name))])
    with os.fdopen(fd, 'wb') as output:
        worker = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=output,
                                  stderr=output, start_new_session=True, close_fds=True)
    deadline = time.monotonic() + args.startup_timeout
    runtime = runtime_path(receipt, args.attempt_id)
    while time.monotonic() < deadline:
        state = dispatch.read(receipt)
        live = json.loads(runtime.read_text()) if runtime.exists() else {}
        if worker.poll() is not None and (worker.returncode != 0 or state['dispatch_state'] != 'created'):
            print(json.dumps({'event': 'startup_failed', 'monitorPid': worker.pid,
                              'exitCode': worker.returncode, 'log': str(log),
                              'receiptState': state['dispatch_state'], 'runtime': str(runtime),
                              'runtimeState': live.get('state'), 'threadId': live.get('threadId'),
                              'writerReleased': live.get('writerReleased', False)}, ensure_ascii=False), flush=True)
            return 1
        if state['dispatch_state'] == 'created':
            needs_attention = live.get('state') in ('attention_required', 'failed', 'interrupted')
            print(json.dumps({'event': 'turn_started', 'threadId': state['destination']['threadId'],
                              'monitorPid': worker.pid, 'log': str(log), 'runtime': str(runtime),
                              'runtimeState': live.get('state'),
                              'writerReleased': live.get('writerReleased', False),
                              'needsAttention': needs_attention,
                              'desktopReady': False}, ensure_ascii=False), flush=True)
            return 3 if needs_attention else 0
        time.sleep(0.1)
    print(json.dumps({'event': 'startup_pending', 'monitorPid': worker.pid,
                      'log': str(log), 'runtime': str(runtime),
                      'receiptState': dispatch.read(receipt)['dispatch_state']},
                     ensure_ascii=False), flush=True)
    return 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('receipt', 'attempt-id', 'packet', 'project-id', 'cwd', 'title', 'prompt-file', 'source-rollout'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--detach', action='store_true', help='Return after turn/start; keep the worker alive')
    parser.add_argument('--startup-timeout', type=int, default=30)
    args = parser.parse_args()
    receipt = Path(args.receipt).resolve()
    args.receipt = str(receipt)  # Detached children must use the same worker identity.
    record = dispatch.read(receipt)
    if record['dispatch_state'] != 'dispatching' or record['attempt_id'] != args.attempt_id:
        parser.error('receipt is not claimed by this attempt; refusing thread/start')
    # A projectless attempt can only belong to the native path. Do not mark it
    # retryable if a caller accidentally tries this adapter after a native send.
    if record.get('target_type', 'project') != 'project':
        parser.error('projectless handoff requires native desktop dispatch')
    def local_error(message):
        fail_before_worker(receipt, args.attempt_id, message)
        parser.error(message)
    if not args.project_id.strip() or record.get('project_id', args.project_id) != args.project_id:
        local_error('project ID differs from claimed receipt')
    if Path(args.packet).resolve() != Path(record['packet_path']):
        local_error('packet does not match claimed receipt')
    try:
        packet_checksum = hashlib.sha256(Path(args.packet).read_bytes()).hexdigest()
    except OSError as exc:
        local_error(str(exc))
    if packet_checksum != record['packet_sha256']:
        local_error('packet changed after claim; refusing thread/start')
    if Path(args.cwd).resolve() != Path(record.get('destination_workspace', record['source_workspace'])).resolve():
        local_error('destination cwd differs from the claimed destination workspace')
    if (not Path(args.cwd).is_absolute() or not Path(args.cwd).is_dir() or
            not Path(record['source_workspace']).is_dir() or not Path(args.prompt_file).is_file()):
        local_error('source/destination cwd must exist and destination must be absolute; prompt file must exist')
    try:
        prompt_bytes = Path(args.prompt_file).read_bytes()
        prompt = prompt_bytes.decode('utf-8')
        plan = read_prepared_plan(record, args.prompt_file, prompt_bytes)
    except (OSError, ValueError, TypeError) as exc:
        local_error(str(exc))
    if Path(args.packet).name not in prompt:
        local_error('receiver prompt must contain the unique packet filename')
    if args.startup_timeout < 1:
        local_error('startup-timeout must be positive')
    try:
        context = source_context(args.source_rollout, record)
        verify_plan(plan, record, args, context)
        settings = start_settings(context)
        verify_destination_permissions(context, record['source_workspace'], args.cwd)
    except (OSError, ValueError) as exc:
        local_error(str(exc))
    if args.detach:
        try:
            status = start_detached(args, receipt)
        except (OSError, ValueError) as exc:
            local_error(str(exc))
        raise SystemExit(status)

    runtime = runtime_path(receipt, args.attempt_id)
    # A claim authorizes one worker even when someone invokes the foreground
    # helper twice. Never remove this marker to retry an uncertain attempt.
    owner = runtime.with_suffix('.worker-claim')
    with dispatch.locked(receipt):
        current = dispatch.read(receipt)
        if current['dispatch_state'] != 'dispatching' or current['attempt_id'] != args.attempt_id:
            parser.error('receipt changed before worker claim; refusing thread/start')
        fd = os.open(owner, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    rpc = None
    created = False
    creation_attempted = False
    thread_id = None
    turn_id = None
    stage = 'runtime_startup'
    result_status = None
    try:
        write_runtime(runtime, 'starting', writerAcquired=False, writerReleased=None,
                      executionContext=context)
        stage = 'initialize'
        rpc = RpcClient()
        rpc.request('initialize', {
            'clientInfo': {'name': 'handoff_skill', 'title': 'Codex Handoff Skill',
                           'version': (Path(__file__).resolve().parents[1] / 'VERSION').read_text().strip()},
            'capabilities': {'experimentalApi': True}})
        rpc.send({'method': 'initialized', 'params': {}})
        stage = 'project_verification'
        projects = list_projects(rpc)
        verify_project(projects, args.project_id, record['source_workspace'], args.cwd)

        stage = 'thread_start'
        creation_attempted = True  # Even a partial send makes creation ambiguous.
        response = rpc.request('thread/start', {
            'projectId': args.project_id, 'cwd': str(Path(args.cwd).resolve()), 'ephemeral': False,
            **settings})
        thread = response['thread']
        thread_id = thread['id']
        write_runtime(runtime, 'starting', threadId=thread_id, writerAcquired=True, writerReleased=False)
        stage = 'settings_verification'
        verify_settings(response, context)
        print(json.dumps({'event': 'thread_started', 'threadId': thread_id,
                          'projectId': thread.get('projectId'), 'cwd': thread.get('cwd')},
                         ensure_ascii=False), flush=True)
        observed = thread
        stage = 'destination_verification'
        if not observed.get('projectId') or not observed.get('cwd'):
            observed = rpc.request('thread/read', {'threadId': thread_id, 'includeTurns': False})['thread']
        if (observed.get('projectId') != args.project_id or not observed.get('cwd') or
                Path(observed['cwd']).resolve() != Path(args.cwd).resolve()):
            raise RuntimeError('Thread Project/cwd verification failed before first turn')
        stage = 'thread_name'
        rpc.request('thread/name/set', {'threadId': thread_id, 'name': args.title})
        stage = 'turn_start'
        turn = rpc.request('turn/start', {'threadId': thread_id,
                            'model': context['model'], 'effort': context['effort'],
                            'approvalPolicy': context['approvalPolicy'],
                            'approvalsReviewer': context['approvalsReviewer'],
                            'sandboxPolicy': context['sandboxPolicy'],
                            'input': [{'type': 'text', 'text': prompt}]}, timeout=60)
        turn_id = turn['turn']['id']
        dispatch.finish(receipt, args.attempt_id, 'created', thread_id=thread_id, host_id='local')
        created = True
        write_runtime(runtime, 'running', turnId=turn_id)
        print(json.dumps({'event': 'turn_started', 'threadId': thread_id,
                          'projectId': args.project_id, 'cwd': args.cwd}, ensure_ascii=False), flush=True)
        stage = 'monitor'
        result_status = monitor_turn(rpc, thread_id, turn_id, runtime)
        if result_status == 'attention_required':
            return 3
        stage = 'persistence_verification'
        detail = rpc.request('thread/read', {'threadId': thread_id, 'includeTurns': False})['thread']
        print(json.dumps({'event': 'verified_thread', 'threadId': thread_id,
                          'projectId': detail.get('projectId'), 'cwd': detail.get('cwd'),
                          'name': detail.get('name')}, ensure_ascii=False), flush=True)
        if (detail.get('projectId') != args.project_id or not detail.get('cwd') or
                Path(detail['cwd']).resolve() != Path(args.cwd).resolve()):
            raise RuntimeError('Persisted thread Project/cwd verification failed')
        return 0 if result_status == 'completed' else 1
    except Exception as exc:
        if not created:
            # A timeout after thread/start was sent is ambiguous. The durable
            # receipt prevents a blind second creation attempt.
            outcome = 'uncertain' if creation_attempted else 'not-created'
            note = ('App Server failure at ' + stage + ': ' + str(exc)
                    + ('. Unverified returned threadId: ' + thread_id if isinstance(thread_id, str) else '')
                    + ('' if creation_attempted else '. No thread/start request was attempted.'))
            try:
                # Replacement can succeed before directory sync reports failure.
                # Preserve that saved destination rather than downgrading it.
                current = dispatch.read(receipt)
                if current['attempt_id'] == args.attempt_id and current['dispatch_state'] == 'created':
                    created = True
                else:
                    dispatch.finish(receipt, args.attempt_id, outcome, note=note)
            except Exception as recording_error:
                print(json.dumps({'event': 'receipt_record_error', 'stage': stage,
                                  'detail': str(recording_error)}, ensure_ascii=False), flush=True)
        print(json.dumps({'event': 'error', 'created': created, 'stage': stage,
                          'creationAttempted': creation_attempted, 'detail': str(exc)}, ensure_ascii=False), flush=True)
        try:
            write_runtime(runtime, 'failed', error=str(exc), failureStage=stage,
                          creationAttempted=creation_attempted, writerAcquired=rpc is not None,
                          **({'threadId': thread_id} if isinstance(thread_id, str) else {}),
                          **({'turnId': turn_id} if isinstance(turn_id, str) else {}))
        except Exception as recording_error:
            print(json.dumps({'event': 'runtime_record_error', 'stage': stage,
                              'detail': str(recording_error)}, ensure_ascii=False), flush=True)
        raise
    finally:
        primary_error = sys.exc_info()[0] is not None
        release_error = None
        released = False
        if rpc is not None:
            try:
                rpc.close()
                released = True
            except Exception as exc:
                release_error = exc
                print(json.dumps({'event': 'writer_release_error', 'detail': str(exc)},
                                 ensure_ascii=False), flush=True)
        try:
            current = json.loads(runtime.read_text())
            write_runtime(runtime, current['state'], writerAcquired=rpc is not None,
                          writerReleased=released if rpc is not None else None,
                          **({'released_at': dispatch.now()} if released else {}))
        except Exception as recording_error:
            print(json.dumps({'event': 'runtime_record_error', 'stage': 'cleanup',
                              'detail': str(recording_error)}, ensure_ascii=False), flush=True)
            if not primary_error and release_error is None:
                raise
        if released:
            print(json.dumps({'event': 'writer_released'}), flush=True)
        elif rpc is None:
            print(json.dumps({'event': 'writer_not_acquired'}), flush=True)
        if release_error is not None and not primary_error:
            raise release_error


if __name__ == '__main__':
    raise SystemExit(main())
