"""Projectless targets, immutable recovery and source-file continuation."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
import uuid
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import dispatch
import native_result
import prepare_handoff
import resolve_target


class Projectless(unittest.TestCase):
    def setUp(self):
        self.root = Path(os.environ.get('HANDOFF_TEST_ROOT', str(Path.cwd() / 'work' / 'handoff-projectless-tests'))) / uuid.uuid4().hex
        self.root.mkdir(parents=True)
        self.plan = {'output_dir': str(self.root / 'work' / 'handoffs'),
                     'workspace': str(self.root), 'source_thread_id': 'source-fixture',
                     'source_host': 'local', 'invocation_id': 'same-request',
                     'target_type': 'projectless', 'title': '无文件夹接续',
                     'summary': '用户已确认 JSON 输出；原始 CSV 保留；共享进程不能停止。',
                     'next_action': '读取 data/input.csv，生成已授权的 result.json 并核对字段。'}

    def test_nonempty_source_keeps_no_folder_and_inline_context(self):
        original = self.root / 'existing-model.txt'
        original.write_text('Existing source must remain in place.')
        result = prepare_handoff.prepare(self.plan)
        self.assertTrue(result['may_create'])
        self.assertEqual(set(result['create_args']), {'target', 'title', 'prompt'})
        self.assertEqual(result['create_args']['target'], {'type': 'projectless'})
        prompt = result['create_args']['prompt']
        self.assertIn(self.plan['summary'], prompt)
        self.assertIn(self.plan['next_action'], prompt)
        self.assertIn(str(self.root), prompt)
        self.assertNotIn('接收 cwd：', prompt)
        receipt = dispatch.read(Path(result['receipt']))
        self.assertEqual(receipt['target_type'], 'projectless')
        self.assertNotIn('destination_workspace', receipt)
        self.assertEqual(original.read_text(), 'Existing source must remain in place.')
        resolved = resolve_target.resolve({'projects': []}, str(self.root), 'local', '接续', '20261105-0900')
        self.assertEqual(resolved['target'], {'type': 'projectless'})
        self.assertIsNone(resolved['expected_cwd'])

    def test_selected_project_mismatch_and_failed_inventory_do_not_fall_back(self):
        result = resolve_target.resolve({'projects': []}, str(self.root), 'local', '接续',
                                        '20261105-0900', source_project_id='selected-project')
        self.assertEqual(result['status'], 'unresolved')
        self.assertNotIn('target', result)
        with self.assertRaises(ValueError):
            resolve_target.resolve({'error': 'unavailable'}, str(self.root), 'local', '接续', '20261105-0900')

    def test_projectless_rejects_folder_binding_and_outside_storage(self):
        for change in ({'project_id': 'selected'}, {'destination_workspace': str(self.root)},
                       {'directoryName': 'forced-folder'}, {'history_dir': str(self.root.parent)},
                       {'output_dir': str(self.root.parent)}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                prepare_handoff.prepare(dict(self.plan, **change))
        self.assertFalse(Path(self.plan['output_dir']).exists())

    def test_saved_v2_request_is_cli_stdin_and_retries_share_one_attempt(self):
        first = prepare_handoff.prepare(self.plan)
        request = Path(first['packet']).with_suffix('.request.json')
        saved = {p: p.read_bytes() for p in (Path(first['packet']), Path(first['prompt_file']), request)}
        result = subprocess.run([sys.executable, str(SCRIPTS / 'prepare_handoff.py'), '--compact'],
                                input=request.read_text(), capture_output=True, text=True, check=True)
        retry = json.loads(result.stdout)
        self.assertFalse(retry['may_create'])
        self.assertEqual(retry['attempt_id'], first['attempt_id'])
        dispatch.finish(Path(first['receipt']), first['attempt_id'], 'created', thread_id='fixture-successor')
        again = prepare_handoff.prepare(self.plan)
        self.assertFalse(again['may_create'])
        self.assertEqual(again['destination']['threadId'], 'fixture-successor')
        for path, content in saved.items():
            self.assertEqual(path.read_bytes(), content)

    def test_changed_prompt_after_confirmed_noncreation_cannot_claim(self):
        first = prepare_handoff.prepare(self.plan)
        dispatch.finish(Path(first['receipt']), first['attempt_id'], 'not-created', note='fixture rejection')
        prompt = Path(first['prompt_file'])
        prompt.with_suffix('.original').write_bytes(prompt.read_bytes())
        prompt.write_text('Different task; must not be trusted.')
        with self.assertRaisesRegex(ValueError, 'prompt changed'):
            prepare_handoff.prepare(self.plan)
        self.assertEqual(dispatch.read(Path(first['receipt']))['attempt_id'], first['attempt_id'])

    def legacy_fixture(self, frozen=True, continuation='continue_now', keep_intro=True, invocation_id=None):
        plan = dict(self.plan, continuation=continuation, history_dir=str(Path(self.plan['output_dir']) / 'history'))
        if invocation_id:
            plan['invocation_id'] = invocation_id
        identity = json.dumps([plan['source_thread_id'], plan['invocation_id']], separators=(',', ':'))
        stem = 'handoff-' + hashlib.sha256(identity.encode()).hexdigest()[:24]
        output = Path(plan['output_dir'])
        output.mkdir(parents=True, exist_ok=True)
        packet = output / (stem + '.md')
        body = ('# ' + plan['title'] + '\n\n- 来源任务：' + plan['source_thread_id']
                + '\n- Host：local；Local cwd：' + plan['workspace']
                + '\n- 接收位置：不选择项目/文件夹；运行目录由宿主分配，不绑定来源目录。'
                + '\n- 本次调用：' + plan['invocation_id']
                + '\n- 已核实创建目标：' + json.dumps({'type': 'projectless'}, ensure_ascii=False)
                + '\n- 接续状态：' + continuation + '\n\n## 必要上下文\n\n' + plan['summary']
                + '\n\n## 下一步\n\n' + plan['next_action'] + '\n')
        packet.write_text(body)
        prompt = output / (stem + '.receiver-prompt.txt')
        prompt_text = prepare_handoff.legacy_receiver_prompt(packet, None, None, continuation, 'projectless')
        if not keep_intro:
            prompt_text = prompt_text.replace('先用一条进度说明“上下文已接收；接下来……”；', '', 1)
        prompt.write_text(prompt_text)
        if frozen:
            dispatch.prepare(packet.with_suffix('.receipt.json'), packet, plan['invocation_id'],
                             plan['source_thread_id'], self.root, target_type='projectless')
            (output / (stem + '.request.json')).write_text(json.dumps(plan, ensure_ascii=False, sort_keys=True, indent=2) + '\n')
        return plan, {p: p.read_bytes() for p in output.iterdir() if p.is_file() and p.name.startswith(stem)
                      and not p.name.endswith(('.receipt.json', '.lock'))}

    def test_known_flat_projectless_request_and_prompt_stay_byte_identical(self):
        plan, saved = self.legacy_fixture()
        first = prepare_handoff.prepare(plan)
        self.assertTrue(first['may_create'])
        retry = prepare_handoff.prepare(plan)
        self.assertFalse(retry['may_create'])
        self.assertEqual(retry['attempt_id'], first['attempt_id'])
        for path, content in saved.items():
            self.assertEqual(path.read_bytes(), content)

    def test_pre_freeze_known_projectless_prompt_recovers_but_unknown_does_not(self):
        plan, saved = self.legacy_fixture(frozen=False)
        prompt = next(path for path in saved if path.name.endswith('.receiver-prompt.txt'))
        prompt.write_text('Unknown wording, not a verified historical renderer.')
        with self.assertRaisesRegex(ValueError, 'Unbound receiver prompt'):
            prepare_handoff.prepare(plan)
        self.assertFalse(list(prompt.parent.glob('*.receipt.json')))
        prompt.with_suffix('.rejected').write_bytes(prompt.read_bytes())
        prompt.write_bytes(saved[prompt])
        result = prepare_handoff.prepare(plan)
        self.assertTrue(result['may_create'])
        self.assertEqual(result['create_args']['prompt'].encode(), saved[prompt])

    def test_uncertain_conflicting_destinations_retain_evidence_and_block_retry(self):
        first = prepare_handoff.prepare(self.plan)
        raw = {'threadId': 'candidate-one', 'structuredContent': {'threadId': 'candidate-two'}}
        result = native_result.record(first['receipt'], first['attempt_id'], raw)
        self.assertEqual(result['dispatch_state'], 'uncertain')
        self.assertIsNone(result['destination'])
        receipt_text = Path(first['receipt']).read_text()
        self.assertIn('candidate-one', receipt_text)
        self.assertIn('candidate-two', receipt_text)
        self.assertFalse(prepare_handoff.prepare(self.plan)['may_create'])

    def test_frozen_packet_survives_renderer_upgrade_but_not_packet_tampering(self):
        for kind in ('project', 'projectless'):
            plan = dict(self.plan, invocation_id='renderer-' + kind)
            if kind == 'project':
                plan.pop('target_type')
                plan['project_id'] = 'verified-project'
            first = prepare_handoff.prepare(plan)
            packet, prompt = Path(first['packet']), Path(first['prompt_file'])
            saved_packet, saved_prompt = packet.read_bytes(), prompt.read_bytes()
            with patch.object(prepare_handoff, 'render_packet', return_value='Future packet renderer'), \
                    patch.object(prepare_handoff, 'receiver_prompt', return_value='Future prompt renderer'):
                retry = prepare_handoff.prepare(plan)
            self.assertFalse(retry['may_create'])
            self.assertEqual(retry['attempt_id'], first['attempt_id'])
            self.assertEqual(packet.read_bytes(), saved_packet)
            self.assertEqual(prompt.read_bytes(), saved_prompt)
            packet.with_suffix('.original').write_bytes(saved_packet)
            packet.write_bytes(saved_packet + b'Changed')
            with patch.object(prepare_handoff, 'render_packet', return_value=packet.read_text()), \
                    patch.object(prepare_handoff.history, 'publish') as publish:
                with self.assertRaisesRegex(ValueError, 'Packet changed'):
                    prepare_handoff.prepare(plan)
                publish.assert_not_called()

    def test_wrong_receipt_identity_is_rejected_before_history_publication(self):
        for key, value in (('source_thread_id', 'different-source'), ('invocation_id', 'different-request'),
                           ('target_type', 'project')):
            plan = dict(self.plan, invocation_id='identity-' + key)
            first = prepare_handoff.prepare(plan)
            receipt = Path(first['receipt'])
            saved = json.loads(receipt.read_text())
            saved[key] = value
            receipt.with_suffix('.original').write_bytes(receipt.read_bytes())
            receipt.write_text(json.dumps(saved))
            with patch.object(prepare_handoff.history, 'publish') as publish:
                with self.assertRaisesRegex(ValueError, 'identity conflicts'):
                    prepare_handoff.prepare(plan)
                publish.assert_not_called()

    def test_both_known_complete_legacy_prompts_recover_without_new_work(self):
        for index, keep_intro in enumerate((True, False)):
            plan, saved = self.legacy_fixture(continuation='complete', keep_intro=keep_intro,
                                               invocation_id='complete-' + str(index))
            first = prepare_handoff.prepare(plan)
            self.assertTrue(first['may_create'])
            retry = prepare_handoff.prepare(plan)
            self.assertFalse(retry['may_create'])
            self.assertEqual(retry['attempt_id'], first['attempt_id'])
            for path, content in saved.items():
                self.assertEqual(path.read_bytes(), content)


if __name__ == '__main__':
    unittest.main()
