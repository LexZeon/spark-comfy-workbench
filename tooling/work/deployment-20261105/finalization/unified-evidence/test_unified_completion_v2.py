"""V2 regressions: real pinned c835 audit -> JSON disk -> real re-audit, CPU only."""
import importlib.util
import json
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


V2 = load("CPU_ONLY_unified_v2", HERE / "unified_completion_v2.py")
ORIGINAL = load("CPU_ONLY_frozen_unified_ec69", HERE / "unified_completion.py")
LEGACY_TESTS = load("CPU_ONLY_unified_legacy_tests", HERE / "test_unified_completion.py")
LEGACY_TESTS.m = V2
CANONICAL_FIXTURE = load("CPU_ONLY_canonical_fixture", HERE.parent / "test_finalizer_v2_cpu.py")


class CanonicalJSONBoundary(unittest.TestCase):
    def setUp(self):
        # This reuses only the small synthetic fixture generator; no model/GPU.
        self.case = CANONICAL_FIXTURE.FinalizerV2CPU("test_exact_pinned_canonical_audit_and_refs_pass")
        self.case.setUp(); self.addCleanup(self.case.doCleanups)
        c = self.case
        c.result["prompt"][1] = V2.H3_PROMPT
        c.evidence["scope"]["prompt_id"] = V2.H3_PROMPT
        CANONICAL_FIXTURE.put(c.result_path, c.result); c.refresh()
        self.spec = {"pacing_audit_helper": {"path": str(V2.absolute(HERE.parent / "h3-pacing-v2/audit_pacing_runtime.py")), "sha256": V2.CANONICAL_PACING_HELPER_SHA}, "pacing_audit_input": {"path": str(c.evidence_path), "sha256": V2.small_sha(c.evidence_path)}, "pacing_audit": {"path": str(c.proof_path), "sha256": V2.small_sha(c.proof_path)}}
        self.h3 = {"references": {"api": {"path": str(c.api_path), "sha256": V2.small_sha(c.api_path)}, "result": {"path": str(c.result_path), "sha256": V2.small_sha(c.result_path)}, "telemetry": {"path": str(c.root / "synthetic-not-real.telemetry.json"), "sha256": "a" * 64}}}

    def rewrite_proof(self, value):
        CANONICAL_FIXTURE.put(self.case.proof_path, value)
        self.spec["pacing_audit"]["sha256"] = V2.small_sha(self.case.proof_path)

    def test_real_c835_tuple_json_list_roundtrip_passes_v2(self):
        self.assertIsInstance(self.case.canonical["previous_failed_prompt_ids_excluded"], tuple)
        saved = V2.load_json(self.case.proof_path)
        self.assertIsInstance(saved["previous_failed_prompt_ids_excluded"], list)
        self.assertTrue(V2.verify_canonical_pacing(self.spec, self.h3)["recomputed_from_exact_source_log_bytes"])
        with self.assertRaisesRegex(ValueError, "raw-log recomputation"):
            ORIGINAL.verify_canonical_pacing(self.spec, self.h3)

    def test_real_c835_fake_receipt_rejected_despite_matching_file_sha(self):
        saved = V2.load_json(self.case.proof_path); saved["actual_conditional_waits"] = 999
        self.rewrite_proof(saved)
        with self.assertRaisesRegex(ValueError, "raw-log recomputation"):
            V2.verify_canonical_pacing(self.spec, self.h3)

    def test_only_created_utc_ignored_nan_or_other_change_rejected(self):
        saved = V2.load_json(self.case.proof_path); saved["created_utc"] = "2000-01-01T00:00:00Z"
        self.rewrite_proof(saved)
        self.assertTrue(V2.verify_canonical_pacing(self.spec, self.h3)["recomputed_from_exact_source_log_bytes"])
        saved["actual_conditional_wait_seconds"] = float("nan"); self.rewrite_proof(saved)
        with self.assertRaises(ValueError): V2.verify_canonical_pacing(self.spec, self.h3)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([loader.loadTestsFromTestCase(LEGACY_TESTS.Gates), loader.loadTestsFromTestCase(CanonicalJSONBoundary)])


if __name__ == "__main__": unittest.main(verbosity=2)
