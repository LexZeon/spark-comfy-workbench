"""Tiny, local-only deferred-integration contract tests; no real backend imported."""
from contextlib import nullcontext
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

SPEC = importlib.util.spec_from_file_location("gemma_candidate_cpu", Path(__file__).with_name("gemma_integration_candidate.py"))
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def utc(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


class GemmaCPU(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="gemma-integration-CPU-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.comfy = self.root / "SparkAI/ComfyUI"
        self.work = self.root / "later"
        self.now = time.time()
        self.host_calls = []
        self.backend = {"atomic_json": put, "exclusive_lock": lambda p: nullcontext(),
                        "apply_plan": lambda *a, **k: self.fail("Transaction must not run in plan mode")}
        self.actor = M.LaterGemmaIntegration(self.backend, comfy_root=self.comfy, work_dir=self.work)

    def result(self, api, *, start=None, cached=()):
        pid = str(uuid.uuid4())
        messages = [["execution_start", {"timestamp": int((start or self.now-15)*1000)}],
                    ["execution_cached", {"nodes": list(cached)}]]
        return {"prompt": [1, pid, api], "status": {"completed": True, "status_str": "success", "messages": messages}, "outputs": {}}, {"prompt_id": pid, "elapsed_seconds": 5.}

    def complete(self):
        report = {"status": "generation_passed", "created_utc": utc(self.now-5), "core_sha256": M.GEMMA_SOURCE_CORE_SHA,
                  "new_encoder_swaps": 2, "ltx_baseline_fields_preserved": True,
                  "metadata_and_original_workflow_backup": str(self.root / "backup"), "actual_swaps": [], "workflows": {}}
        for n, sha in M.GEMMA_PRIOR_SOURCES.items():
            folder = self.root / n
            api = {"1": {"class_type": "CLIPLoader", "inputs": {}}, "2": {"class_type": "SamplerCustomAdvanced", "inputs": {}}}
            result, telemetry = self.result(api)
            media = self.comfy / "output" / (n+".mp4")
            media.parent.mkdir(parents=True, exist_ok=True); media.write_bytes(b"tiny completed media fixture")
            result["outputs"] = {"3": {"videos": [{"type": "output", "filename": media.name, "subfolder": ""}]}}
            api_path = put(folder / "test.api.json", api)
            result_path = put(folder / "test.result.json", result)
            put(folder / "test.api.telemetry.json", telemetry)
            view = put(folder / "view.json", {"status": "passed", "method": "actual_view", "reviewer": "CPU_fixture_only", "media_path": str(media), "media_sha256": M.gemma_digest(media)})
            record = {"record_id": uuid.uuid4().hex, "source_sha256": sha, "applied_at": self.now-30, "status": "replaced"}
            report["actual_swaps"].append(record)
            report["workflows"][n] = {"status": "generation_passed", "prompt_id": result["prompt"][1], "api": str(api_path), "api_sha256": M.gemma_digest(api_path),
                "result": str(result_path), "result_sha256": M.gemma_digest(result_path), "encoder_source_sha256": sha, "swap_record_id": record["record_id"],
                "fresh_backend_after_swap": "operator_attested", "media": [{**M.gemma_ref(media), "size": media.stat().st_size, "full_decode": True}], "actual_view": M.gemma_ref(view)}
        path = put(self.root / "completion.json", report)
        return path, M.gemma_digest(path), report

    def stop_receipt(self):
        return put(self.root / "stop.json", {"status": "owned_backend_stopped_after_queue_idle", "identity_verified_by_owner": True,
            "owned_script": str(self.comfy / "main.py"), "owned_pid": 123, "owned_create_time": self.now-50,
            "queue_snapshots": [{"observed_utc": utc(self.now-25), "running": 0, "pending": 0}, {"observed_utc": utc(self.now-23), "running": 0, "pending": 0}],
            "stopped_utc": utc(self.now-22), "other_processes_stopped": False})

    def source(self):
        self.actor.pool.parent.mkdir(parents=True, exist_ok=True)
        self.actor.pool.write_bytes(b"tiny derived source fixture")
        shards = [n for n in M.GEMMA_SHARD_SHAS if n != "tokenizer.model"]
        provenance = [{"key": "tensor_"+str(i), "source_file": shards[i % 5], "source_sha256": M.GEMMA_SHARD_SHAS[shards[i % 5]], "dtype": "BF16", "shape": [1], "output_data_offsets": [i*2, i*2+2]} for i in range(1065)]
        provenance.append({"key": "spiece_model", "source_file": "tokenizer.model", "source_sha256": M.GEMMA_TOKEN_SHA, "dtype": "U8", "shape": [3], "output_data_offsets": [2130, 2133]})
        manifest = {"path": str(self.actor.pool), "size": self.actor.pool.stat().st_size, "sha256": M.gemma_digest(self.actor.pool), "repo": M.GEMMA_REPO,
            "revision": M.GEMMA_REVISION, "status": "derived_verified_not_runtime_tested", "per_key_provenance": provenance,
            "projection_parameters_written": False, "native_all_layer_feature_width": 188160, "preserved_trained_ltx_conditioning_width": 6144}
        return put(self.root / "source-manifest.json", manifest), manifest

    def runtime(self):
        manifest_path, manifest = self.source()
        self.actor.target.parent.mkdir(parents=True, exist_ok=True)
        self.actor.target.write_bytes(self.actor.pool.read_bytes())
        backup = self.actor.target.with_name(".gemma.backup-fixture")
        backup.write_bytes(b"original tiny fixture")
        stop = self.stop_receipt()
        record = {"record_id": uuid.uuid4().hex, "transaction_id": uuid.uuid4().hex, "family": "gemma3", "status": "replaced",
                  "source": str(self.actor.pool), "target": str(self.actor.target), "source_sha256": manifest["sha256"], "backup": str(backup), "applied_at": self.now-20}
        journal = self.root / "swaps.jsonl"; journal.write_text(json.dumps({"event": "replaced", "record": record})+"\n")
        records_path = put(self.root / "records.json", [record])
        asset = lambda p: {**M.gemma_ref(p), "size": p.stat().st_size, "stat_signature": M.gemma_signature(p)}
        ledger = {"task": "gemma3_ltx", "status": "copied_verified_pending_runtime", "actual_swaps": [record], "journal": M.gemma_ref(journal), "records": M.gemma_ref(records_path),
                  "source": {**asset(self.actor.pool), "manifest": M.gemma_ref(manifest_path)}, "target": asset(self.actor.target), "backup": asset(backup), "owner_stop": M.gemma_ref(stop)}
        ledger_path = put(self.root / "ledger.json", ledger)
        launch = put(self.root / "launch.json", {"status": "fresh_owned_backend_started", "identity_verified_by_owner": True, "owned_backend": True,
            "owned_script": str(self.comfy / "main.py"), "pid": 456, "create_time": self.now-10, "owner_stop": M.gemma_ref(stop),
            "queue_before_restart": {"running": 0, "pending": 0}, "other_processes_stopped": False})
        api = {"3": {"class_type": "LTXAVTextEncoderLoader", "inputs": {"text_encoder": M.GEMMA_ALIAS, "ckpt_name": "ltx-2.3-22b-dev.safetensors"}},
               "19": {"class_type": "SamplerCustomAdvanced", "inputs": {}}, "29": {"class_type": "SamplerCustomAdvanced", "inputs": {}}}
        result, telemetry = self.result(api, start=self.now-8)
        video = self.comfy / "output/test.mp4"; video.parent.mkdir(parents=True, exist_ok=True); video.write_bytes(b"tiny video, decoder is injected only in fixture")
        result["outputs"] = {"30": {"videos": [{"type": "output", "filename": video.name, "subfolder": ""}]}}
        refs = {"api": M.gemma_ref(put(self.root / "api.json", api)), "result": M.gemma_ref(put(self.root / "result.json", result)),
                "telemetry": M.gemma_ref(put(self.root / "telemetry.json", telemetry)),
                "proof": M.gemma_ref(put(self.root / "proof.json", {"prompt_id": result["prompt"][1], "outputs": [{**M.gemma_ref(video), "decode_verified": True}]})),
                "visual_review": M.gemma_ref(put(self.root / "view.json", {"status": "passed", "method": "actual_view", "reviewer": "CPU_fixture_only", "media_path": str(video), "media_sha256": M.gemma_digest(video)}))}
        spec = {"ledger": M.gemma_ref(ledger_path), "fresh_launch": M.gemma_ref(launch), **refs}
        spec_path = put(self.root / "evidence.json", spec)
        self.backend["journal_registry"] = lambda p: [record]
        return spec_path, spec, ledger, record, M.gemma_digest(backup), refs["api"]["sha256"]

    def decoder(self, p):
        return {"full_decode": True, "frames": 121, "width": 1024, "height": 576, "fps": 24., "audio_samples": 100, "audio_rms": .1, "audio_quality_listened": False}

    def test_import_constructor_has_no_heavy_or_mutating_work(self):
        self.assertFalse(self.work.exists())
        self.assertFalse(self.comfy.exists())
        self.assertNotIn("torch", M.__dict__)
        self.assertNotIn("av", M.__dict__)
        self.assertEqual(M.GEMMA_UMT5_RETENTION["actual_swaps"], [])

    def test_native_timestamp_success_and_hash_binding(self):
        api = {"3": {"class_type": "LTXAVTextEncoderLoader"}, "19": {"class_type": "SamplerCustomAdvanced"}}
        result, tele = self.result(api)
        pid, start = M.gemma_result_gate(api, result, tele, after=self.now-20, encoder_class="LTXAVTextEncoderLoader")
        self.assertEqual(pid, result["prompt"][1]); self.assertGreater(start, self.now-20)

    def test_interrupted_cached_wrong_telemetry_or_api_rejected(self):
        api = {"3": {"class_type": "LTXAVTextEncoderLoader"}, "19": {"class_type": "SamplerCustomAdvanced"}}
        for change in ("cache", "guard", "id", "graph", "interrupt"):
            result, tele = self.result(api, cached=["3"] if change == "cache" else [])
            if change == "guard": tele["guard_interrupted"] = True
            if change == "id": tele["prompt_id"] = str(uuid.uuid4())
            if change == "graph": result["prompt"][2] = {}
            if change == "interrupt": result["status"]["messages"].append(["execution_interrupted", {}])
            with self.subTest(change=change), self.assertRaises(ValueError):
                M.gemma_result_gate(api, result, tele, encoder_class="LTXAVTextEncoderLoader")

    def test_prior_completion_requires_actual_two_swap_runtime(self):
        path, sha, _ = self.complete()
        self.assertEqual(M.gemma_completion_gate(path, sha, self.comfy)["status"], "real24_25_completion_verified")

    def test_historical_status_plan_wrong_source_and_hash_rejected(self):
        path, sha, report = self.complete()
        for change in ("plan", "missing", "source", "hash", "future"):
            copy = json.loads(json.dumps(report))
            if change == "plan": copy["status"] = "verified_plan_ready"
            if change == "missing": copy = {"status": "generation_passed"}
            if change == "source": copy["workflows"]["25"]["encoder_source_sha256"] = "0"*64
            if change == "future": copy["created_utc"] = utc(self.now+3600)
            put(path, copy)
            with self.subTest(change=change), self.assertRaises(ValueError):
                M.gemma_completion_gate(path, "0"*64 if change == "hash" else M.gemma_digest(path), self.comfy)

    def test_acquisition_command_is_pinned_and_plan_does_not_spawn(self):
        path, sha, _ = self.complete()
        converter = self.root / "converter.py"; converter.write_text("# tiny reviewed fixture\n")
        backend = self.root / "backend.py"; backend.write_text("# tiny reviewed backend\n")
        self.actor.converter = converter; self.actor.backend_path = backend
        with patch.object(M, "GEMMA_CONVERTER_SHA", M.gemma_digest(converter)), patch.object(M, "GEMMA_SOURCE_CORE_SHA", M.gemma_digest(backend)):
            report = M.gemma_read(path); report["core_sha256"] = M.gemma_digest(backend); put(path, report)
            with patch.object(M.subprocess, "run", side_effect=AssertionError("must not spawn")):
                plan = self.actor.acquire(path, M.gemma_digest(path), execute=False)
            self.assertFalse(plan["executed"]); self.assertIn("--after-24-25-qa", plan["command"])
            self.assertEqual(plan["command"][-1], M.gemma_digest(backend))
        self.assertFalse(self.work.exists())

    def test_incomplete_gate_blocks_before_subprocess(self):
        path = put(self.root / "not-complete.json", {"status": "generation_passed"})
        with patch.object(M.subprocess, "run", side_effect=AssertionError("must not spawn")), self.assertRaises(ValueError):
            self.actor.acquire(path, M.gemma_digest(path), execute=True)
        self.assertFalse(self.work.exists())

    def test_owner_stop_busy_identity_and_chronology(self):
        path = self.stop_receipt(); reference, good = self.actor.stopped_owner_receipt(path)
        self.assertEqual(reference["sha256"], M.gemma_digest(path))
        for change in ("busy", "identity", "order", "other"):
            row = json.loads(json.dumps(good))
            if change == "busy": row["queue_snapshots"][0]["pending"] = 1
            if change == "identity": row["owned_script"] = str(self.root / "other/main.py")
            if change == "order": row["queue_snapshots"].reverse()
            if change == "other": row["other_processes_stopped"] = [999]
            put(path, row)
            with self.subTest(change=change), self.assertRaises(ValueError): self.actor.stopped_owner_receipt(path)

    def test_derived_source_requires_pins_and_no_projection_changes(self):
        path, good = self.source()
        self.assertEqual(self.actor.derived_source(path)["declared_variant"], "abliterated")
        for change in ("pin", "projection", "width", "duplicate", "size"):
            row = json.loads(json.dumps(good))
            if change == "pin": row["per_key_provenance"][0]["source_sha256"] = "0"*64
            if change == "projection": row["projection_parameters_written"] = True
            if change == "width": row["preserved_trained_ltx_conditioning_width"] = 5888
            if change == "duplicate": row["per_key_provenance"][0]["key"] = row["per_key_provenance"][1]["key"]
            if change == "size": row["size"] += 1
            put(path, row)
            with self.subTest(change=change), self.assertRaises(ValueError): self.actor.derived_source(path)

    def test_copy_plan_stages_only_when_explicit_and_no_apply(self):
        prior, sha, _ = self.complete(); manifest, _ = self.source()
        header = {"tensor_"+str(i): {"dtype": "BF16", "shape": [1], "data_offsets": [i*2, i*2+2]} for i in range(1065)}
        header["spiece_model"] = {"dtype": "U8", "shape": [3], "data_offsets": [2130, 2133]}
        self.backend["tensor_header"] = lambda p: (header, 8)
        self.backend["sha256"] = lambda *a: M.GEMMA_TOKEN_SHA
        planned = self.actor.apply_copy(prior, sha, manifest, self.root / "absent-stop.json", execute=False)
        self.assertEqual(planned["entries"][0]["expected_target_sha256"], M.GEMMA_ORIGINAL_SHA)
        self.assertFalse(self.work.exists())
        self.actor.copy_plan(prior, sha, manifest, write=True)
        self.assertTrue((self.work / "gemma-copy-plan.not-applied.json").is_file())

    def test_runtime_contract_snapshot_is_data_only(self):
        api = {"3": {"class_type": "LTXAVTextEncoderLoader", "inputs": {"text_encoder": M.GEMMA_ALIAS, "ckpt_name": "ltx-2.3-22b-dev.safetensors"}}}
        path = put(self.root / "native23.json", api)
        with patch.object(M, "GEMMA_API23_SHA", M.gemma_digest(path)):
            contract = self.actor.runtime_api_contract(path, write=True)
        self.assertFalse(contract["projection_change"]); self.assertFalse(contract["raw_token_node_installed"])
        self.assertEqual(Path(contract["staged_api"]["path"]).read_bytes(), path.read_bytes())

    def test_tiny_copy_records_backup_ledger_and_no_runtime_claim(self):
        prior, sha, _ = self.complete(); manifest, source = self.source()
        self.actor.target.parent.mkdir(parents=True, exist_ok=True)
        original = b"tiny original Gemma fixture"; self.actor.target.write_bytes(original)
        stop = self.stop_receipt(); owner = M.gemma_read(stop)
        owner["queue_snapshots"] = [{"observed_utc": utc(self.now-4), "running": 0, "pending": 0}, {"observed_utc": utc(self.now-3), "running": 0, "pending": 0}]
        owner["stopped_utc"] = utc(self.now-2); put(stop, owner)
        header = {"tensor_"+str(i): {"dtype": "BF16", "shape": [1], "data_offsets": [i*2, i*2+2]} for i in range(1065)}
        header["spiece_model"] = {"dtype": "U8", "shape": [3], "data_offsets": [2130, 2133]}
        self.backend["tensor_header"] = lambda p: (header, 8)
        self.backend["sha256"] = lambda p, *a: M.GEMMA_TOKEN_SHA if a else M.gemma_digest(p)
        def tiny_transaction(entries, roots, journal, *, quiescent, urls):
            self.assertTrue(quiescent); self.assertEqual(urls, (self.actor.url,))
            self.assertEqual(entries[0]["expected_source_sha256"], source["sha256"])
            backup = self.actor.target.with_name(".tiny-original-backup")
            backup.write_bytes(self.actor.target.read_bytes())
            self.actor.target.write_bytes(self.actor.pool.read_bytes())
            record = {"record_id": uuid.uuid4().hex, "transaction_id": uuid.uuid4().hex, "status": "replaced", "family": "gemma3",
                "target": str(self.actor.target), "source": str(self.actor.pool), "source_sha256": source["sha256"], "backup_kind": "regular", "backup": str(backup), "applied_at": self.now-1}
            journal.write_text(json.dumps({"event": "replaced", "record": record})+"\n")
            return [record]
        self.backend["apply_plan"] = tiny_transaction
        with patch.object(M, "GEMMA_ORIGINAL_SHA", hashlib.sha256(original).hexdigest()), patch.object(M, "GEMMA_ORIGINAL_SIZE", len(original)):
            state = self.actor.apply_copy(prior, sha, manifest, stop, execute=True)
            with self.assertRaises(ValueError): self.actor.apply_copy(prior, sha, manifest, stop, execute=True)
        self.assertEqual(state["status"], "copied_verified_pending_runtime")
        self.assertFalse(state["runtime_verified"])
        self.assertEqual(Path(state["backup"]["path"]).read_bytes(), original)
        self.assertEqual(M.gemma_read(state["records"]["path"]), state["actual_swaps"])
        self.assertEqual(M.gemma_read(self.work / "gemma-integration-state.json")["status"], "copied_verified_pending_runtime")

    def test_new_runtime_pass_is_separate_and_does_not_persist_by_default(self):
        evidence, spec, ledger, record, old_sha, api_sha = self.runtime()
        with patch.object(M, "GEMMA_API23_SHA", api_sha), patch.object(M, "GEMMA_ORIGINAL_SHA", old_sha):
            state = self.actor.verify23(evidence, decode=self.decoder)
        self.assertEqual(state["status"], "generation_passed")
        self.assertEqual(state["actual_swaps"][0]["record_id"], record["record_id"])
        self.assertFalse(state["runtime"]["audio_quality_listened"])
        self.assertIn("swap_records", state["refs"])
        self.assertFalse((self.work / "gemma-integration-state.json").exists())

    def test_new_runtime_rejects_wrong_launch_copy_or_media(self):
        evidence, spec, ledger, record, old_sha, api_sha = self.runtime()
        original_launch = M.gemma_read(spec["fresh_launch"]["path"])
        for change in ("launch", "journal", "asset", "fps"):
            if change == "launch":
                bad = dict(original_launch, owner_stop={"path": str(self.root/"wrong"), "sha256": "0"*64}); put(Path(spec["fresh_launch"]["path"]), bad)
                spec["fresh_launch"] = M.gemma_ref(spec["fresh_launch"]["path"]); put(evidence, spec)
            if change == "journal":
                put(Path(spec["fresh_launch"]["path"]), original_launch); spec["fresh_launch"] = M.gemma_ref(spec["fresh_launch"]["path"]); put(evidence, spec)
                self.backend["journal_registry"] = lambda p: [dict(record, status="rolled_back")]
            if change == "asset":
                self.backend["journal_registry"] = lambda p: [record]
                self.actor.target.write_bytes(b"changed")
            if change == "fps":
                # Rebuild a clean fixture because metadata signatures must never be faked after a change.
                evidence, spec, ledger, record, old_sha, api_sha = self.runtime()
            decoder = (lambda p: dict(self.decoder(p), fps=30)) if change == "fps" else self.decoder
            with self.subTest(change=change), patch.object(M, "GEMMA_API23_SHA", api_sha), patch.object(M, "GEMMA_ORIGINAL_SHA", old_sha), self.assertRaises(ValueError):
                self.actor.verify23(evidence, decode=decoder)


if __name__ == "__main__":
    unittest.main(verbosity=2)
