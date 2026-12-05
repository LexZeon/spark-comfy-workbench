"""V3 synthetic CPU contracts; no actual model/runtime/view is certified."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec); spec.loader.exec_module(value)
    return value


U = load("CPU_ONLY_unified_v3", HERE / "unified_completion_v3.py")
PRIOR = load("CPU_ONLY_prior_contract_tests", HERE / "test_unified_completion_v2.py")
PRIOR.V2 = U; PRIOR.LEGACY_TESTS.m = U
_old_complete = PRIOR.LEGACY_TESTS.Gates.test_complete_synthetic_bundle_and_required_three_swaps


def complete_bundle_with_independently_tested_v3_gate(self):
    # Preserve the old full-bundle orchestration test's explicit heavy mocks.
    # The newly required helper is exercised below against the real pinned API.
    with patch.object(U, "verify_control_dynamic_adapter", return_value={"synthetic_contract_only": True}) as required:
        _old_complete(self); required.assert_called_once()


PRIOR.LEGACY_TESTS.Gates.test_complete_synthetic_bundle_and_required_three_swaps = complete_bundle_with_independently_tested_v3_gate


class Dynamic26(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="unified-v3-CPU-"); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve(); self.comfy = self.root / "Comfy"
        self.stage = ROOT / "later-controlnet-union/dynamic-adapter-v1"
        self.contract_path = self.stage / "26-contract-manifest.v2.json"
        self.contract = U.load_json(self.contract_path)
        node = self.comfy / "custom_nodes/SparkAI_JLCFlux2DynamicAdapter/__init__.py"; node.parent.mkdir(parents=True)
        node.write_bytes(Path(self.contract["dynamic_adapter"]["source"]["path"]).read_bytes()); self.installed = node
        self.prompt = str(uuid.uuid4())
        self.source = self.root / "unique-backend.stderr.log"; self.log = self.root / "actual-synthetic-job.slice.log"
        self.launch = {"actual_backend_pid": 12345, "stderr_log": str(self.source)}
        self.launch_ref = self.put("launch.json", self.launch)
        self.result = {"prompt": [0, self.prompt, U.load_json(self.contract["api"])], "status": {"completed": True, "status_str": "success", "messages": [["execution_cached", {"nodes": []}]]}}
        self.telemetry = {"prompt_id": self.prompt, "guard_interrupted": False}
        self.workflow = {"prompt_id": self.prompt, "references": {"api": self.ref(self.contract["api"]), "ui": self.ref(self.contract["ui"]), "result": self.put("result.json", self.result), "telemetry": self.put("telemetry.json", self.telemetry)}, "fresh_backend": {**self.launch_ref, "actual_backend_pid": 12345}}
        self.facts = {"event": "attached", "adapter_version": 1, "shared_base_model": True, "dynamic": True, "known_hooks_removed": 1, "control_branches": 2, "cond_has_hooks": False, "injection_wrappers": 1, "original_control_unchanged": True, "copied_control_hook_migrated": True, "stateless_wrapper": True, "node_source_sha256": U.CONTROL26_ADAPTER_SHA, "wrapper_source_sha256": U.JLC_WRAPPER_SHA, "precision_policy": "unchanged native runtime; not all intermediates BF16"}
        self.lines = ["[INFO] [SparkAI JLC DynamicAdapter] " + json.dumps(self.facts, sort_keys=True), "[JLC Flux2 ControlNet] Detected dense ControlNet checkpoint representation.", "[JLC Flux2 ControlNet] Lazily materialized compact side model: 4.116B params, 4 blocks, hidden=6144, heads=48, dtype=torch.bfloat16. Shared model ownership is active.", "[JLC Flux2 ControlNet] Explicit non-recursive composition prepared: 2 configured branches, 2 active, strengths=[0.5, 0.5], ranges=[(0.0, 1.0), (0.0, 1.0)].", "[JLC Flux2 ControlNet] Non-recursive composed residual injection confirmed at double blocks (0, 2, 4, 6) from 2 branches with strengths=[0.5, 0.5]; combined dtype=torch.bfloat16, device=cuda:0.", "Model storage policy: fast_disk=True paths=['CPU_SYNTHETIC/flux2-dev.safetensors']"]
        installation = {"workflow": {"api_sha256": U.CONTROL26_API_SHA, "ui_sha256": U.CONTROL26_UI_SHA, "source_contract_sha256": U.CONTROL26_CONTRACT_SHA, "source_contract_manifest": str(self.contract_path)}}
        self.control = {"source_contract": self.ref(self.contract_path), "deployment_receipt": self.put("deployment.v2.json", installation), "runtime_control": {"status": "actual_dual_branch_diagnostics_verified", "prompt_id": self.prompt, "api_sha256": U.CONTROL26_API_SHA, "fresh_launch": self.launch_ref, **{k: True for k in ("dense_checkpoint", "BF16_side_materialized", "two_active_branches", "two_branch_injection")}}}
        self.refresh()

    def ref(self, path):
        path = Path(path).resolve(); return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

    def put(self, name, data):
        p = self.root / name; p.write_text(json.dumps(data), encoding="utf-8"); return self.ref(p)

    def refresh(self):
        raw = ("\n".join(self.lines) + "\n").encode(); prefix = b"CPU_FIXTURE_NOT_A_REAL_GPU_RUNTIME\n"
        self.source.write_bytes(prefix + raw); self.log.write_bytes(raw)
        self.scope = {"prompt_id": self.prompt, "api_sha256": U.CONTROL26_API_SHA, "actual_backend_pid": 12345, "source_log": str(self.source), "start_offset": len(prefix), "end_offset": len(prefix) + len(raw), "log_slice_sha256": self.ref(self.log)["sha256"], "exclusive_prompt_interval": True, "scope_basis": "Synthetic CPU contract fixture only, no real execution"}
        rt = self.control["runtime_control"]; rt.update(scope=self.put("scope.json", self.scope), log=self.ref(self.log), dynamic_adapter={**self.facts, "status": "actual_dynamic_shared_base_adapter_verified"})

    def gate(self):
        return U.verify_control_dynamic_adapter(self.control, self.workflow, self.comfy)

    def test_exact_real_frozen_graph_code_and_synthetic_scoped_facts_pass(self):
        result = self.gate(); self.assertEqual(result["installed_node"]["sha256"], U.CONTROL26_ADAPTER_SHA); self.assertEqual(result["two_branch_BF16_injection_at_blocks"], [0, 2, 4, 6]); self.assertEqual(result["native_base_load_messages_in_scope"], 1)

    def test_original_api_or_wrong_UI_cannot_certify_dynamic26(self):
        self.workflow["references"]["api"] = self.contract["previous_api"]
        with self.assertRaisesRegex(ValueError, "actual API/UI"): self.gate()
        self.workflow["references"]["api"] = self.ref(self.contract["api"]); self.workflow["references"]["ui"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "actual API/UI"): self.gate()

    def test_installed_code_or_contract_changed_rejected(self):
        self.installed.write_bytes(self.installed.read_bytes() + b"#changed\n")
        with self.assertRaisesRegex(ValueError, "Evidence file differs"): self.gate()

    def test_old_deployment_receipt_cannot_certify_new_graph(self):
        old = {"workflow": {"api_sha256": U.CONTROL26_PREVIOUS_API_SHA, "ui_sha256": U.CONTROL26_UI_SHA, "source_contract_sha256": U.CONTROL26_CONTRACT_SHA, "source_contract_manifest": str(self.contract_path)}}
        self.control["deployment_receipt"] = self.put("old-deployment.json", old)
        with self.assertRaisesRegex(ValueError, "old graph/contract"): self.gate()

    def test_failed26_prompt_is_not_new_success(self):
        self.workflow["prompt_id"] = U.FAILED_CONTROL26_PROMPT
        self.control["runtime_control"]["prompt_id"] = U.FAILED_CONTROL26_PROMPT
        with self.assertRaisesRegex(ValueError, "Previous failed26"): self.gate()

    def test_missing_summary_or_other_source_API_rejected(self):
        rt = self.control["runtime_control"]; original = deepcopy(rt)
        for change in ({"api_sha256": "0"*64}, {"dynamic_adapter": {}}, {"dense_checkpoint": False}):
            rt.clear(); rt.update(deepcopy(original)); rt.update(change)
            with self.subTest(change=change), self.assertRaises(ValueError): self.gate()

    def test_scope_identity_exclusivity_and_offsets_required(self):
        for change in ({"prompt_id": str(uuid.uuid4())}, {"api_sha256": "0"*64}, {"actual_backend_pid": 9}, {"exclusive_prompt_interval": False}, {"scope_basis": ""}, {"end_offset": 99999999}):
            self.refresh(); self.scope.update(change); self.control["runtime_control"]["scope"] = self.put("scope.json", self.scope)
            with self.subTest(change=change), self.assertRaises(ValueError): self.gate()

    def test_log_sha_can_not_hide_wrong_source_byte_range(self):
        self.log.write_bytes(self.log.read_bytes() + b"fake\n"); self.scope["end_offset"] += 5; self.scope["log_slice_sha256"] = self.ref(self.log)["sha256"]
        self.control["runtime_control"].update(scope=self.put("scope.json", self.scope), log=self.ref(self.log))
        with self.assertRaisesRegex(ValueError, "source byte interval"): self.gate()

    def test_each_actual_adapter_invariant_is_required(self):
        original_facts = deepcopy(self.facts)
        for key, wrong in (("dynamic", False), ("shared_base_model", False), ("known_hooks_removed", 0), ("control_branches", 1), ("cond_has_hooks", True), ("injection_wrappers", 2), ("original_control_unchanged", False), ("copied_control_hook_migrated", False), ("stateless_wrapper", False), ("node_source_sha256", "0"*64)):
            self.facts = {**original_facts, key: wrong}; self.lines[0] = "[SparkAI JLC DynamicAdapter] " + json.dumps(self.facts); self.refresh()
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "actual adapter invariant"): self.gate()

    def test_summary_does_not_override_raw_record(self):
        self.control["runtime_control"]["dynamic_adapter"]["dynamic"] = False
        with self.assertRaisesRegex(ValueError, "summary"): self.gate()

    def test_exactly_one_adapter_execution_and_no_old_interrupt_scope(self):
        self.lines.append(self.lines[0]); self.refresh()
        with self.assertRaisesRegex(ValueError, "Exactly one"): self.gate()
        self.lines.pop(); self.lines.append("Interrupting prompt " + U.FAILED_CONTROL26_PROMPT); self.refresh()
        with self.assertRaisesRegex(ValueError, "failed/interrupted"): self.gate()

    def test_dense_BF16_active_and_full_injection_still_required(self):
        original = self.lines.copy()
        for index in (1, 2, 3, 4):
            self.lines = original.copy(); self.lines.pop(index); self.refresh()
            with self.subTest(index=index), self.assertRaises(ValueError): self.gate()
        self.lines = original.copy(); self.lines[4] = self.lines[4].replace("(0, 2, 4, 6)", "(0, 2)"); self.refresh()
        with self.assertRaisesRegex(ValueError, "all four blocks"): self.gate()

    def test_second_base_load_symptom_rejected(self):
        self.lines.append(self.lines[-1]); self.refresh()
        with self.assertRaisesRegex(ValueError, "repeated base loading"): self.gate()

    def test_cached_adapter19_or_timeout_rejected(self):
        self.result["status"]["messages"][0][1]["nodes"] = ["19"]; self.workflow["references"]["result"] = self.put("result.json", self.result)
        with self.assertRaisesRegex(ValueError, "cached"): self.gate()
        self.result["status"]["messages"][0][1]["nodes"] = []; self.workflow["references"]["result"] = self.put("result.json", self.result)
        self.telemetry["timed_out"] = True; self.workflow["references"]["telemetry"] = self.put("telemetry.json", self.telemetry)
        with self.assertRaisesRegex(ValueError, "guards or timeout"): self.gate()


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([loader.loadTestsFromTestCase(PRIOR.LEGACY_TESTS.Gates), loader.loadTestsFromTestCase(PRIOR.CanonicalJSONBoundary), loader.loadTestsFromTestCase(Dynamic26)])


if __name__ == "__main__": unittest.main(verbosity=2)
