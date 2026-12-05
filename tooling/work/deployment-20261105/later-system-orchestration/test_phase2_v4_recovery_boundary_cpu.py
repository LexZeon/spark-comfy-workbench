"""Disposable CPU review-boundary fixtures; no production state or GPU calls."""
import importlib.util
from pathlib import Path
import types
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('v4_fixtures', HERE / 'test_phase2_v4_cpu.py')
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)
m = fixtures.m

class RecoveryBoundary(fixtures.CPU):
    def boundary(self, configured):
        task = self.task()
        task.gate = lambda: {}
        chain = self.json(self.root / 'synthetic-chain.json', {'synthetic_CPU_only': True})
        if configured:
            task.config['gemma_owner_stop_chain'] = chain
        ledger = task.root / 'later-encoder-expansion/gemma-swap-ledger.json'
        self.json(ledger, {'synthetic_CPU_only': True})
        state = {'runs': {}, 'phases': {}}
        views = {}
        for number in ('23', '26'):
            media = self.root / (number + '.synthetic')
            media.write_bytes(b'CPU fixture only')
            reference = m.ref(media)
            views[number] = self.json(self.root / (number + '-view.json'), {'status': 'passed', 'method': 'actual_view', 'reviewer': 'synthetic CPU fixture, not real media', 'media_path': str(media), 'media_sha256': reference['sha256']})
            state['runs'][number] = {'status': 'generated_decoded_pending_view', 'media': [reference], **{k: reference for k in ('api', 'result', 'telemetry', 'proof', 'fresh_launch')}}
        captured = []
        def verify(path, *, execute):
            captured.append(m.read(path))
            self.assertTrue(execute)
            self.json(ledger.with_name('gemma-integration-state.json'), {'synthetic_CPU_only': True})
            return {}
        task.gemma = lambda: types.SimpleNamespace(verify23=verify)
        task.state = lambda: state
        saved = []
        task.save = lambda row: saved.append(row)
        out = task.review(views['23']['path'], views['26']['path'])
        self.assertEqual(out['status'], 'actual_view_receipts_bound')
        self.assertEqual(len(captured), 1)
        self.assertEqual(len(saved), 1)
        self.assertEqual(captured[0]['fresh_launch'], state['runs']['23']['fresh_launch'])
        if configured:
            self.assertEqual(captured[0]['owner_stop_chain'], chain)
        else:
            self.assertNotIn('owner_stop_chain', captured[0])
    def test_explicit_chain_reaches_Gemma_without_rebinding_original23_launch(self):
        self.boundary(True)
    def test_absent_chain_retains_original_exact_stop_validation_contract(self):
        self.boundary(False)

if __name__ == '__main__':
    suite = unittest.TestSuite(RecoveryBoundary(name) for name in ('test_explicit_chain_reaches_Gemma_without_rebinding_original23_launch', 'test_absent_chain_retains_original_exact_stop_validation_contract'))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not result.wasSuccessful())
