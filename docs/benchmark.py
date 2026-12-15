"""Compare two trusted handoff/ builds with fresh local fixtures. No desktop calls."""
import argparse
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter


def measure(skill, flags, workspace, mode):
    def invoke(script, payload, *args):
        command = [sys.executable, *flags, str(skill / 'scripts' / script), *args]
        raw = json.dumps(payload).encode()
        start = perf_counter()
        proc = subprocess.run(command, input=raw, capture_output=True, check=True, timeout=30,
                              env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
        elapsed = (perf_counter() - start) * 1000
        return json.loads(proc.stdout), elapsed

    workspace.mkdir()
    plan = dict(workspace=str(workspace), output_dir=str(workspace / 'work/handoffs'),
                title='交接测试', invocation_id='invocation-fixture', source_thread_id='source-fixture',
                source_host='local', target_type=mode, summary='已完成布局；用户要求只修改文案，发布尚未获授权。',
                next_action='修正标题并核对换行。')
    if mode == 'project':
        plan.update(project_id='verified-project', destination_workspace=str(workspace))
    data, prepare_ms = invoke('prepare_handoff.py', plan, '--compact')
    if not data['may_create'] or data['create_args']['target']['type'] != mode:
        raise RuntimeError('Unexpected claim or target')
    state, record_ms = invoke('native_result.py', {'threadId': 'synthetic'}, '--receipt',
                              data['receipt'], '--attempt-id', data['attempt_id'])
    if state['dispatch_state'] != 'created':
        raise RuntimeError('Synthetic response was not recorded')
    return prepare_ms, record_ms, prepare_ms + record_ms, len(data['create_args']['prompt'].encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path, help='alpha.20 handoff/ directory')
    parser.add_argument('candidate', type=Path, help='alpha.21 handoff/ directory')
    parser.add_argument('--runs', type=int, default=20)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error('runs must be positive')
    builds = [(args.baseline.resolve(), []), (args.candidate.resolve(), ['-S'])]
    with TemporaryDirectory(prefix='handoff-benchmark-') as scratch:
        for mode in ('projectless', 'project'):
            samples = [[], []]
            for i in range(args.runs + 1):
                for j in (i % 2, 1 - i % 2):
                    workspace = Path(scratch).resolve() / f'{mode}-{i:04d}-{j}'
                    row = measure(*builds[j], workspace, mode)
                    if i:  # Warm up both builds once.
                        samples[j].append(row)
            for (skill, flags), rows in zip(builds, samples):
                values = [round(median(col), 2) for col in zip(*rows)]
                print(mode, (skill / 'VERSION').read_text().strip(), *flags,
                      dict(zip(('prepare_ms', 'record_ms', 'combined_ms', 'prompt_bytes'), values)), flush=True)


if __name__ == '__main__':
    main()
