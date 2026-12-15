"""Exercise restart and replay with real local files and no external calls."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
import uuid

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import dispatch
import history
import native_result
import prepare_handoff as handoff


class Recovery(unittest.TestCase):
    def setUp(self):
        base = Path(os.environ.get('HANDOFF_TEST_ROOT', str(Path.cwd() / 'work' / 'recovery-tests')))
        self.root = (base / uuid.uuid4().hex).resolve()
        self.root.mkdir(parents=True)
        self.output = self.root / 'work' / 'handoffs'
        self.plan = dict(output_dir=str(self.output), workspace=str(self.root), source_host='local',
                         source_thread_id='source', invocation_id='request', target_type='project',
                         project_id='project-A', destination_workspace=str(self.root), title='Continue',
                         summary='Use the original file, editing only.', next_action='Check ordering.')

    def paths(self, result):
        return Path(result['receipt']), Path(result['packet']).with_suffix('.request.json')

    def test_frozen_request_without_receipt_never_reissues_permission(self):
        for target in ('project', 'projectless'):
            for state in ('dispatching', 'created', 'queued', 'uncertain'):
                with self.subTest(target=target, state=state):
                    plan = dict(self.plan, target_type=target, invocation_id=target + state)
                    if target == 'projectless':
                        del plan['project_id'], plan['destination_workspace']
                    first = handoff.prepare(plan)
                    receipt, request = self.paths(first)
                    if state != 'dispatching':
                        native_result.record(receipt, first['attempt_id'], {
                            'created': {'threadId': 'ready'}, 'queued': {'clientThreadId': 'pending'},
                            'uncertain': {'isError': True}}[state])
                    frozen = request.read_bytes()
                    control = handoff.prepare(json.loads(frozen))
                    self.assertFalse(control['may_create'])
                    self.assertEqual(control['dispatch_state'], state)
                    receipt.rename(receipt.with_suffix('.saved'))
                    for data in (plan, json.loads(frozen)):
                        with self.assertRaisesRegex(ValueError, 'no receipt'):
                            handoff.prepare(data)
                    with self.assertRaisesRegex(ValueError, 'no receipt'):
                        dispatch.prepare(receipt, first['packet'], plan['invocation_id'], 'source', self.root)
                    self.assertFalse(receipt.exists())
                    self.assertEqual(frozen, request.read_bytes())

    def test_envelope_cannot_relocate_itself_or_start_an_unrelated_invocation(self):
        first = handoff.prepare(self.plan)
        receipt, request = self.paths(first)
        for key, value in [('output_dir', str(self.root / 'other')), ('invocation_id', 'new-id')]:
            saved = json.loads(request.read_bytes())
            saved['plan'][key] = value
            with self.assertRaisesRegex(ValueError, 'Original request not found'):
                handoff.prepare(saved)
        self.assertEqual(list(self.root.rglob('*.receipt.json')), [receipt])
        self.assertFalse((self.root / 'other').exists())

    def test_plan_edits_fail_before_new_claim_including_old_receipts(self):
        for old in (True, False):
            for key, replacement in [('project_id', 'project-B'), ('thinking', 'low'),
                                     ('model', 'other'), ('speed', 'ultrafast'), ('title', 'Other'),
                                     ('summary', 'Changed'), ('next_action', 'Other action')]:
                with self.subTest(old=old, change=key):
                    plan = dict(self.plan, invocation_id=key + str(old), model='original', thinking='high')
                    if not old:
                        plan['speed'] = 'standard'
                    result = handoff.prepare(plan)
                    receipt, request = self.paths(result)
                    dispatch.finish(receipt, result['attempt_id'], 'not-created', note='local fixture')
                    if old:
                        data = dispatch.read(receipt)
                        del data['project_id'], data['request_sha256']
                        dispatch.save(receipt, data)
                    prior = receipt.read_bytes()
                    saved = json.loads(request.read_bytes())
                    saved['plan'][key] = replacement
                    request.write_text(json.dumps(saved))
                    with self.assertRaises(ValueError):
                        handoff.prepare(saved)
                    if not old:
                        with self.assertRaisesRegex(ValueError, 'changed'):
                            dispatch.claim(receipt)
                    self.assertEqual(receipt.read_bytes(), prior)

    def test_interrupted_request_publication_is_recoverable_but_not_directly_claimable(self):
        publish = history.publish_snapshot
        def stop_at_request(path, data):
            if path.name.endswith('.request.json'):
                raise OSError('simulated interruption')
            return publish(path, data)
        with patch.object(history, 'publish_snapshot', side_effect=stop_at_request):
            with self.assertRaisesRegex(OSError, 'simulated'):
                handoff.prepare(self.plan)
        receipt = next(self.output.glob('*.receipt.json'))
        self.assertEqual(dispatch.read(receipt)['dispatch_state'], 'prepared')
        with self.assertRaises(FileNotFoundError):
            dispatch.claim(receipt)
        resumed = handoff.prepare(self.plan)
        self.assertTrue(resumed['may_create'])
        self.assertFalse(handoff.prepare(self.plan)['may_create'])

    def test_explicit_speed_passes_through_and_recovers(self):
        self.assertNotIn('speed', handoff.prepare(self.plan)['create_args'])
        for speed in ('standard', 'fast', 'ultrafast'):
            result = handoff.prepare(dict(self.plan, invocation_id=speed, speed=speed))
            receipt, request = self.paths(result)
            self.assertEqual(result['create_args']['speed'], speed)
            self.assertIn(speed, result['create_args']['prompt'])
            record = dispatch.read(receipt)
            self.assertEqual(record['request_sha256'], hashlib.sha256(request.read_bytes()).hexdigest())
            self.assertEqual(record['project_id'], self.plan['project_id'])
            replay = handoff.prepare(json.loads(request.read_bytes()))
            self.assertFalse(replay['may_create'])
            self.assertEqual(replay['create_args'], result['create_args'])
        with self.assertRaisesRegex(ValueError, 'speed'):
            handoff.prepare(dict(self.plan, invocation_id='invalid', speed='unknown'))

    def test_alpha20_unbound_receipt_and_missing_prompt_restore_exact_bytes(self):
        plan = dict(self.plan, model='chosen', thinking='high')
        with patch.object(handoff, 'receiver_prompt', handoff.inline_receiver_prompt_v20):
            old = handoff.prepare(plan)
        receipt, request = self.paths(old)
        record = dispatch.read(receipt)
        del record['project_id'], record['request_sha256']
        dispatch.save(receipt, record)
        prompt = Path(old['prompt_file'])
        original = prompt.read_bytes()
        prompt.rename(prompt.with_suffix('.saved'))
        resumed = handoff.prepare(json.loads(request.read_bytes()))
        self.assertFalse(resumed['may_create'])
        self.assertEqual(prompt.read_bytes(), original)
        self.assertEqual(resumed['create_args'], old['create_args'])

    def test_generated_symlinks_never_redirect_receipt_or_lock_writes(self):
        first = handoff.prepare(self.plan)
        receipt, request = self.paths(first)
        packet = Path(first['packet'])
        outside = self.root.parent / ('outside-' + uuid.uuid4().hex) / 'unrelated'
        for path in (receipt, request, packet.with_suffix('.prepare'), packet.with_suffix('.prepare.lock'),
                     packet.with_suffix('.receipt.json.lock'), Path(first['prompt_file'])):
            with self.subTest(name=path.name):
                saved = path.with_name(path.name + '.saved')
                if path.exists():
                    path.rename(saved)
                path.symlink_to(outside)
                with self.assertRaises((ValueError, OSError)):
                    handoff.prepare(self.plan)
                self.assertFalse(outside.parent.exists())
                path.rename(path.with_name(path.name + '.unused'))
                if saved.exists():
                    saved.rename(path)
        self.assertFalse(handoff.prepare(self.plan)['may_create'])

    def test_compact_command_and_queued_transition_keep_one_identity(self):
        output = subprocess.run([sys.executable, '-S', str(SCRIPTS / 'prepare_handoff.py'), '--compact'],
                                input=json.dumps(self.plan), text=True, capture_output=True, check=True)
        result = json.loads(output.stdout)
        receipt, request = self.paths(result)
        attempt = result['attempt_id']
        subprocess.run([sys.executable, '-S', str(SCRIPTS / 'native_result.py'), '--receipt', str(receipt),
                        '--attempt-id', attempt], input=json.dumps({'clientThreadId': 'pending'}),
                       text=True, capture_output=True, check=True)
        with self.assertRaisesRegex(ValueError, 'conflicts'):
            dispatch.finish(receipt, attempt, 'created', client_id='other', thread_id='wrong')
        self.assertEqual(dispatch.read(receipt)['dispatch_state'], 'queued')
        dispatch.finish(receipt, attempt, 'created', client_id='pending', thread_id='ready')
        replay = handoff.prepare(json.loads(request.read_bytes()))
        self.assertFalse(replay['may_create'])
        self.assertEqual(replay['attempt_id'], attempt)
        self.assertEqual(replay['destination'], {'clientThreadId': 'pending', 'threadId': 'ready'})


if __name__ == '__main__':
    unittest.main()
