"""Original Gemma gates plus explicit one-recovery-chain CPU fixtures only."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


M = load("CPU_ONLY_gemma_chain_v2", HERE / "gemma_integration_candidate_v2.py")
OLD = load("CPU_ONLY_original_gemma_tests", HERE / "test_gemma_integration_cpu.py")
OLD.M = M


class RecoveryChain(OLD.GemmaCPU):
    def chain_fixture(self):
        evidence, spec, ledger, record, old_sha, api_sha = self.runtime()
        expected = self.comfy.parent / "envs/creative/Scripts/python.exe"
        argv = [str(expected), "-u", "main.py", "--listen", "127.0.0.1", "--port", "8188", "--disable-auto-launch", "--use-pytorch-cross-attention", "--vram-headroom", "8", "--disable-smart-memory"]
        argv_sha = hashlib.sha256(json.dumps(argv).encode()).hexdigest()
        identity = {"pid": 789, "create_time": self.now - 18, "exe": str(self.root / "managed/python.exe"), "cwd": str(self.comfy), "argv": argv, "argv_sha256": argv_sha}
        stop = {"status": "owned_backend_stopped_after_queue_idle", "identity_verified_by_owner": True, "owned_script": str(self.comfy / "main.py"), "owned_pid": 789, "owned_create_time": self.now - 18, "argv_sha256": argv_sha,
                "queue_snapshots": [{"observed_utc": OLD.utc(self.now - 16), "running": 0, "pending": 0}, {"observed_utc": OLD.utc(self.now - 15), "running": 0, "pending": 0}], "stopped_utc": OLD.utc(self.now - 14), "other_processes_stopped": False}
        stop_path = OLD.put(self.root / "recovery-stop.json", stop)
        log = self.root / "failed-start.log"; log.write_text("CPU synthetic startup failure, no server/model/GPU", encoding="utf-8")
        event = {"status": "conflicting_owned_backend_stopped_after_idle", "created_utc": OLD.utc(self.now - 13), "identity": identity, "stop": M.gemma_ref(stop_path), "failed_launch_logs": [M.gemma_ref(log)], "GPU_submissions_before_failure": 0, "other_project_processes_stopped": False}
        event_path = OLD.put(self.root / "recovery.json", event)
        launch_path = Path(spec["fresh_launch"]["path"]); launch = M.gemma_read(launch_path); final_argv = argv.copy(); final_argv[2] = str(self.comfy / "main.py")
        launch.update(owner_stop=M.gemma_ref(stop_path), argv=final_argv, actual_backend_pid=456, actual_created_utc=OLD.utc(launch["create_time"]), ownership={"pid": 456, "create_time": launch["create_time"], "argv_sha256": hashlib.sha256(json.dumps(final_argv).encode()).hexdigest()})
        OLD.put(launch_path, launch); spec["fresh_launch"] = M.gemma_ref(launch_path)
        chain = {"schema_version": 1, "kind": "actual_intervening_owned_backend_recovery", "template_only": False, "expected_python": str(expected), "original_owner_stop": ledger["owner_stop"], "intervening": [{"recovery": M.gemma_ref(event_path), "stop": M.gemma_ref(stop_path)}], "final_fresh_launch": M.gemma_ref(launch_path)}
        chain_path = OLD.put(self.root / "chain.json", chain); spec["owner_stop_chain"] = M.gemma_ref(chain_path); OLD.put(evidence, spec)
        return {"evidence": evidence, "spec": spec, "ledger": ledger, "record": record, "old_sha": old_sha, "api_sha": api_sha, "chain": chain, "chain_path": chain_path, "event": event, "event_path": event_path, "stop": stop, "stop_path": stop_path, "launch": launch, "launch_path": launch_path}

    def refresh(self, data):
        OLD.put(data["stop_path"], data["stop"])
        data["event"]["stop"] = M.gemma_ref(data["stop_path"]); OLD.put(data["event_path"], data["event"])
        OLD.put(data["launch_path"], data["launch"])
        data["chain"]["intervening"][0].update(recovery=M.gemma_ref(data["event_path"]), stop=M.gemma_ref(data["stop_path"]))
        data["chain"]["final_fresh_launch"] = M.gemma_ref(data["launch_path"]); OLD.put(data["chain_path"], data["chain"])
        data["spec"].update(owner_stop_chain=M.gemma_ref(data["chain_path"]), fresh_launch=M.gemma_ref(data["launch_path"])); OLD.put(data["evidence"], data["spec"])

    def gate(self, data):
        return self.actor.validate_fresh_launch(data["launch_path"], data["record"]["applied_at"], owner_stop=data["ledger"]["owner_stop"], owner_stop_chain=data["spec"].get("owner_stop_chain"))

    def test_chain_accepts_exact_owned_postcopy_recovery_and_keeps_old_documents(self):
        d = self.chain_fixture(); before = {p: p.read_bytes() for p in [Path(d["spec"]["ledger"]["path"]), d["launch_path"], Path(d["ledger"]["owner_stop"]["path"]), d["stop_path"], d["event_path"]]}
        self.gate(d)
        with patch.object(M, "GEMMA_API23_SHA", d["api_sha"]), patch.object(M, "GEMMA_ORIGINAL_SHA", d["old_sha"]):
            state = self.actor.verify23(d["evidence"], decode=self.decoder)
        self.assertEqual(state["status"], "generation_passed")
        self.assertEqual(state["runtime"]["owner_stop_chain"]["original_copy_owner_stop"], d["ledger"]["owner_stop"])
        self.assertNotEqual(state["runtime"]["owner_stop_chain"]["final_recovery_owner_stop"], d["ledger"]["owner_stop"])
        self.assertEqual(state["refs"]["owner_stop_chain"], d["spec"]["owner_stop_chain"])
        self.assertTrue(all(p.read_bytes() == value for p, value in before.items())); self.assertFalse((self.work / "gemma-integration-state.json").exists())

    def test_missing_chain_still_uses_original_exact_match(self):
        d = self.chain_fixture(); d["spec"].pop("owner_stop_chain")
        with self.assertRaisesRegex(ValueError, "exact verified owner stop"): self.gate(d)

    def test_wrong_chain_or_link_SHA_refused(self):
        d = self.chain_fixture(); d["spec"]["owner_stop_chain"]["sha256"] = "0" * 64
        with self.assertRaises(ValueError): self.gate(d)
        d = self.chain_fixture(); d["chain"]["intervening"][0]["recovery"]["sha256"] = "0" * 64; OLD.put(d["chain_path"], d["chain"]); d["spec"]["owner_stop_chain"] = M.gemma_ref(d["chain_path"])
        with self.assertRaises(ValueError): self.gate(d)

    def test_original_stop_identity_cannot_be_replaced_with_recovery(self):
        d = self.chain_fixture(); d["chain"]["original_owner_stop"] = M.gemma_ref(d["stop_path"]); OLD.put(d["chain_path"], d["chain"]); d["spec"]["owner_stop_chain"] = M.gemma_ref(d["chain_path"])
        with self.assertRaisesRegex(ValueError, "original copy-ledger"): self.gate(d)

    def test_intervening_creation_before_copy_refused(self):
        d = self.chain_fixture(); d["event"]["identity"]["create_time"] = d["record"]["applied_at"] - 1; self.refresh(d)
        with self.assertRaisesRegex(ValueError, "postcopy"): self.gate(d)

    def test_stop_PID_create_and_argv_identity_required(self):
        for field, value in (("owned_pid", 999), ("owned_create_time", self.now - 19), ("argv_sha256", "0" * 64)):
            d = self.chain_fixture(); d["stop"][field] = value; self.refresh(d)
            with self.subTest(field=field), self.assertRaises(ValueError): self.gate(d)

    def test_queue_identity_and_other_projects_never_relaxed(self):
        for change in ("busy", "other", "owner"):
            d = self.chain_fixture()
            if change == "busy": d["stop"]["queue_snapshots"][0]["running"] = 1
            if change == "other": d["event"]["other_project_processes_stopped"] = True
            if change == "owner": d["stop"]["identity_verified_by_owner"] = False
            self.refresh(d)
            with self.subTest(change=change), self.assertRaises(ValueError): self.gate(d)

    def test_idle_observations_before_process_creation_refused(self):
        d = self.chain_fixture()
        d["stop"]["queue_snapshots"] = [{"observed_utc": OLD.utc(self.now - 19.9), "running": 0, "pending": 0}, {"observed_utc": OLD.utc(self.now - 18.8), "running": 0, "pending": 0}]
        self.refresh(d)
        with self.assertRaisesRegex(ValueError, "idle observations predate"): self.gate(d)

    def test_original_idle_observations_also_belong_to_its_process(self):
        d = self.chain_fixture(); original_path = Path(d["ledger"]["owner_stop"]["path"])
        old = M.gemma_read(original_path); old["owned_create_time"] = self.now - 24; OLD.put(original_path, old)
        d["ledger"]["owner_stop"] = M.gemma_ref(original_path); d["chain"]["original_owner_stop"] = M.gemma_ref(original_path); self.refresh(d)
        with self.assertRaisesRegex(ValueError, "Original idle observations predate"): self.gate(d)

    def test_final_launch_before_recovery_stop_refused(self):
        d = self.chain_fixture(); d["launch"]["create_time"] = self.now - 15; d["launch"]["actual_created_utc"] = OLD.utc(self.now - 15); d["launch"]["ownership"]["create_time"] = self.now - 15; self.refresh(d)
        with self.assertRaises(ValueError): self.gate(d)

    def test_expected_Python_and_final_script_must_match_owned_command(self):
        for change in ("python", "script", "flag"):
            d = self.chain_fixture()
            if change == "python": d["chain"]["expected_python"] = str(self.root / "other/python.exe")
            if change == "script": d["launch"]["argv"][2] = str(self.root / "other/main.py")
            if change == "flag": d["launch"]["argv"].append("--lowvram")
            d["launch"]["ownership"]["argv_sha256"] = hashlib.sha256(json.dumps(d["launch"]["argv"]).encode()).hexdigest(); self.refresh(d)
            with self.subTest(change=change), self.assertRaises(ValueError): self.gate(d)

    def test_final_relative_script_does_not_invent_unrecorded_cwd(self):
        d = self.chain_fixture(); d["launch"]["argv"][2] = "main.py"
        d["launch"]["ownership"]["argv_sha256"] = hashlib.sha256(json.dumps(d["launch"]["argv"]).encode()).hexdigest(); self.refresh(d)
        with self.assertRaisesRegex(ValueError, "absolute main.py"): self.gate(d)

    def test_lost_logs_multiple_recovery_or_template_refused(self):
        for change in ("logs", "multiple", "template"):
            d = self.chain_fixture()
            if change == "logs": d["event"]["failed_launch_logs"] = []
            if change == "multiple": d["chain"]["intervening"].append(deepcopy(d["chain"]["intervening"][0]))
            if change == "template": d["chain"]["template_only"] = True
            self.refresh(d)
            with self.subTest(change=change), self.assertRaises(ValueError): self.gate(d)

    def test_final_launch_reference_and_actual_PID_cannot_change(self):
        d = self.chain_fixture(); d["launch"]["actual_backend_pid"] = 999; self.refresh(d)
        with self.assertRaisesRegex(ValueError, "PID/create"): self.gate(d)


def load_tests(loader, tests, pattern):
    # RecoveryChain inherits the originals; run each original only once.
    selected = [name for name in loader.getTestCaseNames(RecoveryChain) if name not in loader.getTestCaseNames(OLD.GemmaCPU)]
    return unittest.TestSuite([loader.loadTestsFromTestCase(OLD.GemmaCPU), unittest.TestSuite(RecoveryChain(name) for name in selected)])


if __name__ == "__main__": unittest.main(verbosity=2)
