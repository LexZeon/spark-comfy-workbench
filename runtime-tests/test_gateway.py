"""CPU-only disposable gateway fixtures. Never loads model weights or services."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
from urllib.error import URLError
import torch

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT.parent / 'custom_nodes/unaligned_gateway/__init__.py'

class FakeCLIP:
    def __init__(self, family='generic', output=None):
        self.cond_stage_model = types.SimpleNamespace(clip_name=family)
        self.output = output if output is not None else torch.ones(1, 2, 8)
        self.tokens = object()
        self.fail = False
    def tokenize(self, text, *args, **kwargs):
        self.received = (text, args, kwargs)
        return self.tokens
    def encode_from_tokens(self, *args, **kwargs):
        if self.fail:
            raise RuntimeError('CPU native fixture error')
        return self.output
    def encode_from_tokens_scheduled(self, *args, **kwargs):
        self.encode_from_tokens(*args, **kwargs)
        return self.scheduled

routes = []
def register(path):
    def decorate(function):
        routes.append((path, function))
        return function
    return decorate

fake_comfy = types.ModuleType('comfy')
fake_sd = types.ModuleType('comfy.sd')
fake_sd.CLIP = FakeCLIP
fake_comfy.sd = fake_sd
fake_server = types.ModuleType('server')
fake_server.PromptServer = types.SimpleNamespace(instance=types.SimpleNamespace(routes=types.SimpleNamespace(get=register)))
module_spec = importlib.util.spec_from_file_location('gateway_CPU_fixture', SOURCE)
G = importlib.util.module_from_spec(module_spec)
with patch.dict(sys.modules, {'comfy': fake_comfy, 'comfy.sd': fake_sd, 'server': fake_server}), contextlib.redirect_stdout(io.StringIO()):
    module_spec.loader.exec_module(G)

class GatewayCPU(unittest.TestCase):
    def setUp(self):
        self.log = io.StringIO()
        self.redirect = contextlib.redirect_stdout(self.log)
        self.redirect.__enter__()
    def tearDown(self):
        self.redirect.__exit__(None, None, None)
    def test_raw_string_and_token_object_identity(self):
        clip = FakeCLIP()
        text = 'Unicode人物 A; raw syntax (x:0) <Picture 1>'
        marker = object()
        self.assertIs(clip.tokenize(text, False, custom=marker), clip.tokens)
        self.assertIs(clip.received[0], text)
        self.assertIs(clip.received[2]['custom'], marker)
    def test_native_UMT5_width_and_FP16_PAD_rows_preserved(self):
        tensor = torch.ones(1, 2, 4096, dtype=torch.float16)
        tensor[:, 1] = 0
        before = tensor.clone()
        clip = FakeCLIP('umt5xxl', tensor)
        self.assertIs(clip.encode_from_tokens(object()), tensor)
        self.assertEqual(tensor.dtype, torch.float16)
        self.assertTrue(torch.equal(tensor, before))
    def test_H3_BF16_and_integer_modality_tags_preserved(self):
        tensor = torch.ones(1, 2, 5120, dtype=torch.bfloat16)
        tags = torch.tensor([0, 1], dtype=torch.int64)
        pooled = torch.zeros(1, 8)
        result = {'cond': tensor, 'pooled_output': pooled, 'minimax_token_tags': tags}
        clip = FakeCLIP('qwen3vl_32b', result)
        self.assertIs(clip.encode_from_tokens(object(), return_dict=True), result)
        self.assertIs(result['minimax_token_tags'], tags)
        self.assertIs(result['pooled_output'], pooled)
        self.assertEqual(tags.dtype, torch.int64)
    def test_H3_mismatch_raises_without_fake_projection(self):
        result = torch.ones(1, 2, 4096)
        clip = FakeCLIP('qwen3vl_32b', result)
        with self.assertRaisesRegex(ValueError, '5120'):
            clip.encode_from_tokens(object())
        self.assertEqual(result.shape[-1], 4096)
    def test_FLUX2_15360_preserved(self):
        tensor = torch.ones(1, 2, 15360, dtype=torch.float16)
        self.assertIs(FakeCLIP('mistral3_24b', tensor).encode_from_tokens(object()), tensor)
    def test_LTX_native_FP32_projection_preserved(self):
        tensor = torch.ones(1, 2, 37, dtype=torch.float32)
        self.assertIs(FakeCLIP('LTXAVTEModel', tensor).encode_from_tokens(object()), tensor)
        self.assertEqual(tensor.dtype, torch.float32)
    def test_tuple_and_pooled_identity_preserved(self):
        value = (torch.ones(1, 2, 8), torch.zeros(1, 8))
        self.assertIs(FakeCLIP(output=value).encode_from_tokens(object(), return_pooled=True), value)
        self.assertEqual(G._STATE['last_encoding']['conditioning'][0]['pooled_dtype'], 'torch.float32')
    def test_nonfinite_pooled_reports_error_without_changing_dtype(self):
        pooled = torch.tensor([[float('nan')]], dtype=torch.bfloat16)
        with self.assertRaisesRegex(FloatingPointError, 'pooled'):
            FakeCLIP(output=(torch.ones(1, 2, 8), pooled)).encode_from_tokens(object(), return_pooled=True)
        self.assertEqual(pooled.dtype, torch.bfloat16)
    def test_scheduled_nested_encoding_checked_once(self):
        tensor = torch.ones(1, 2, 8)
        metadata = {'attention_mask': torch.tensor([[1, 0]])}
        clip = FakeCLIP(output=tensor)
        clip.scheduled = [[tensor, metadata]]
        count = G._STATE['encoding_calls']
        self.assertIs(clip.encode_from_tokens_scheduled(object()), clip.scheduled)
        self.assertEqual(G._STATE['encoding_calls'], count + 1)
        self.assertIs(clip.scheduled[0][1], metadata)
    def test_nonfinite_reports_error_without_zero_repair(self):
        for invalid in (float('nan'), float('inf'), float('-inf')):
            tensor = torch.tensor([[[invalid, 1.]]])
            with self.subTest(invalid=invalid), self.assertRaises(FloatingPointError):
                FakeCLIP(output=tensor).encode_from_tokens(object())
            self.assertFalse(torch.isfinite(tensor).all())
    def test_legitimate_allzero_is_observed_not_rewritten(self):
        tensor = torch.zeros(1, 2, 8)
        self.assertIs(FakeCLIP(output=tensor).encode_from_tokens(object()), tensor)
        self.assertTrue(G._STATE['last_encoding']['conditioning'][0]['all_zero_observed'])
    def test_exception_restores_nesting_depth(self):
        clip = FakeCLIP()
        clip.fail = True
        with self.assertRaises(RuntimeError):
            clip.encode_from_tokens(object())
        self.assertEqual(G._LOCAL.depth, 0)
    def test_idempotent_install_and_status_never_claim_GPU_validation(self):
        original = FakeCLIP.tokenize
        with patch.dict(sys.modules, {'comfy': fake_comfy, 'comfy.sd': fake_sd, 'server': fake_server}):
            G.install_in_memory()
        self.assertIs(FakeCLIP.tokenize, original)
        self.assertEqual(len(routes), 1)
        self.assertEqual(G.status()['current_patch_GPU_validation'], 'not_run')
        self.assertFalse(G.status()['censorship_bypass_implemented'])
    def temporary_root(self):
        temporary = tempfile.TemporaryDirectory(prefix='gateway-CPU-only-')
        base = Path(temporary.name).resolve()
        self.assertTrue(base.is_relative_to(Path(tempfile.gettempdir()).resolve()))
        self.addCleanup(temporary.cleanup)
        root = base / 'SparkAI/ComfyUI'
        (root / 'comfy').mkdir(parents=True)
        (root / 'main.py').write_text('# disposable CPU fixture\n')
        (root / 'comfy/sd.py').write_text('# disposable CPU fixture\n')
        return root
    def test_atomic_install_and_original_code_backup_in_temp_only(self):
        root = self.temporary_root()
        self.assertEqual(G.validate_root(root), root)
        G.install_file(root)
        target = root / 'custom_nodes/unaligned_gateway/__init__.py'
        self.assertEqual(target.read_bytes(), SOURCE.read_bytes())
        target.write_bytes(b'# old disposable fixture\n')
        G.install_file(root)
        backups = list(target.parent.glob('__init__.py.before-*'))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), b'# old disposable fixture\n')
        self.assertEqual(target.read_bytes(), SOURCE.read_bytes())
    def test_verified_workbench_waits_busy_then_uses_guarded_stop_and_start(self):
        root = self.temporary_root()
        G.install_file(root)
        bench = root.parent / 'Creative-Workbench'
        bench.mkdir()
        real_bench = ROOT.parent / 'workbench'
        for name in ('Start-ComfyUI.ps1', 'Stop-ComfyUI.ps1'):
            shutil.copy2(real_bench / name, bench / name)
        flags = {'running': True, 'started': False, 'queues': 0}
        calls = []
        def get(path, timeout=3):
            if path == '/queue':
                flags['queues'] += 1
                return {'queue_running': [object()] if flags['queues'] == 1 else [], 'queue_pending': []}
            if flags['started']:
                return {'patch_loaded': True, 'comfy_root': str(root), 'loaded_source_sha256': G.digest(root / 'custom_nodes/unaligned_gateway/__init__.py')}
            raise URLError('CPU route not loaded')
        def run(path, *args):
            calls.append((path.name, args))
            if path.name.startswith('Stop'):
                self.assertGreaterEqual(flags['queues'], 3)
                flags['running'] = False
            else:
                flags.update(running=True, started=True)
        with patch.object(G, 'healthy', side_effect=lambda: flags['running']), patch.object(G, 'get_json', side_effect=get), patch.object(G, 'run_ps', side_effect=run), patch.object(G.time, 'sleep'), patch.object(G.webbrowser, 'open'):
            G.launch(root)
        self.assertEqual(calls, [('Stop-ComfyUI.ps1', ()), ('Start-ComfyUI.ps1', ('-NoBrowser',))])
    def test_foreign_root_with_verified_sibling_scripts_is_not_stopped(self):
        original = self.temporary_root()
        root = original.with_name('OtherComfy')
        (root / 'custom_nodes/unaligned_gateway').mkdir(parents=True)
        (root / 'custom_nodes/unaligned_gateway/__init__.py').write_bytes(SOURCE.read_bytes())
        bench = root.parent / 'Creative-Workbench'
        bench.mkdir()
        real_bench = ROOT.parent / 'workbench'
        for name in ('Start-ComfyUI.ps1', 'Stop-ComfyUI.ps1'):
            shutil.copy2(real_bench / name, bench / name)
        with patch.object(G, 'healthy', return_value=True), patch.object(G, 'get_json', side_effect=URLError('fixture')), patch.object(G, 'run_ps', side_effect=AssertionError('Never stop another root')), self.assertRaisesRegex(RuntimeError, 'not the verified workbench'):
            G.launch(root)

if __name__ == '__main__':
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(GatewayCPU)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    receipt = {'status': 'CPU_fixtures_passed' if result.wasSuccessful() else 'failed', 'tests': result.testsRun, 'failures': len(result.failures), 'errors': len(result.errors), 'source_sha256': G.digest(SOURCE), 'GPU_validation': 'not_run', 'production_service_changes': 0, 'production_model_changes': 0}
    print(json.dumps(receipt))
    raise SystemExit(not result.wasSuccessful())
