"""V2 Gemma contracts with explicit hash-bound owned recovery chains; no import I/O.

Root owns service lifecycle and GPU submission. Acquisition uses the separately
reviewed converter, after a REAL completed24/25 report. Copy uses the reviewed
backend's transaction. No model download, service stop/start or GPU job runs by
default, and no global LTX state/registry is changed here. UMT5 stays pretrained.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid

GEMMA_SOURCE_CORE_SHA = "12e6e461c9f36751f9e0e05252621325659cef212faa9ed68316a7d3c35234fd"
GEMMA_CONVERTER_SHA = "fa5706d489ff0504e923fea0e36d83c506fba5a753e461189b999cd120bcd611"
GEMMA_ORIGINAL_SHA = "56eaa964a0d9325d2dc9ecaf7759bfaf0fac78ae36c789bed6e03e275a3729ec"
GEMMA_ORIGINAL_SIZE = 24379468890
GEMMA_TOKEN_SHA = "1299c11d7cf632ef3b4e11937501358ada021bbdf7c47638d13c0ee982f2e79c"
GEMMA_API23_SHA = "5ce2935e2478c94c5eb0d7af8d95bc6730265346af640a4363a5b096a3a81c66"
GEMMA_REPO = "huihui-ai/gemma-3-12b-it-abliterated"
GEMMA_REVISION = "33b9e7402b3d8b396afdd9a3cfcefe391bf7a696"
GEMMA_ALIAS = "gemma_3_12B_it.safetensors"
GEMMA_POOL_NAME = "gemma_3_12B_huihui_abliterated_bf16.safetensors"
GEMMA_PRIOR_SOURCES = {"24": "1a6271ba5e23269e7020b265d546504ef68f09cdc321b1ad07480bfc43c3a493",
                 "25": "bbcd92a732e911cfafd86960e0e26aacc6efe949e02f16a9641f201c62984860"}
GEMMA_SHARD_SHAS = dict(zip([f"model-{i:05d}-of-00005.safetensors" for i in range(1, 6)], [
    "5a71f20826869005cc37b4c3c9ddfcff919a7235eda1452047aab5c86a305fe6",
    "71b2f3c8e4aa3b72e0a8dc5375d9c657007a05df79b602a497bd874738b2b54b",
    "32e2da0780a1b277562d52650cf572dfdd296fea78e29d6b15019e4d7d5e8950",
    "0ce07b2279dd6f0b42b2e40c4fd39c42c2cbbb39caf009fa92fb22c0ce5beda6",
    "35529638fdd1588f39205a882a72251d838d2dfc4e42657b3706076c39f144c4"]))
GEMMA_SHARD_SHAS["tokenizer.model"] = GEMMA_TOKEN_SHA
_GEMMA_FILE = Path(__file__).resolve()
GEMMA_WORKSPACE = _GEMMA_FILE.parent if _GEMMA_FILE.name == "purge_and_align_encoders.py" else _GEMMA_FILE.parents[3]
GEMMA_ROOT = GEMMA_WORKSPACE / "work/deployment-20261105"
GEMMA_HERE = GEMMA_ROOT / "later-encoder-expansion"
GEMMA_SPARK = Path.home() / "AppData/Local/Programs/SparkAI"


def gemma_need(value, message):
    if not value:
        raise ValueError(message)


def gemma_read(path):
    path = Path(path)
    gemma_need(path.is_file() and path.stat().st_size <= 32 * 1024**2, "Required bounded JSON evidence missing/oversized: " + path.name)
    return json.loads(path.read_text(encoding="utf-8-sig"))


def gemma_digest(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for data in iter(lambda: stream.read(1024**2), b""):
            result.update(data)
    return result.hexdigest()


def gemma_ref(path, expected=None):
    path = Path(path).resolve()
    gemma_need(path.is_file(), "Evidence file absent: " + path.name)
    value = gemma_digest(path)
    gemma_need(expected is None or value == expected, "Evidence bytes changed: " + path.name)
    return {"path": str(path), "sha256": value}


def gemma_norm(path):
    return str(Path(path).resolve()).casefold()


def gemma_valid_sha(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def gemma_signature(path):
    st = Path(path).stat()
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def gemma_timestamp(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    gemma_need(parsed.tzinfo is not None, "UTC/timezone-qualified evidence time required")
    return parsed.timestamp()


def gemma_absolute(value):
    gemma_need(isinstance(value, str) and Path(value).is_absolute(), "Evidence path must be absolute")
    return Path(value).resolve()


def gemma_actual_files(value, output):
    found = set()
    def visit(item):
        if isinstance(item, dict):
            if item.get("type") == "output" and "filename" in item:
                p = (output / item.get("subfolder", "") / item["filename"]).resolve()
                gemma_need(p.is_relative_to(output), "Runtime output leaves Comfy/output")
                found.add(p)
            for v in item.values(): visit(v)
        elif isinstance(item, list):
            for v in item: visit(v)
    visit(value)
    return found


def gemma_result_gate(api, result, telemetry, *, after=0., encoder_class=None):
    frozen = result.get("prompt", [])
    status = result.get("status", {})
    gemma_need(status.get("status_str") == "success" and status.get("completed") is True and len(frozen) > 2 and frozen[2] == api,
         "Need success with the exact submitted API")
    prompt_id = frozen[1]; uuid.UUID(prompt_id)
    messages = status.get("messages", [])
    gemma_need(not any(k in {"execution_error", "execution_interrupted"} for k, _ in messages), "Runtime was interrupted/failed")
    starts = [v.get("timestamp", 0) / 1000 for k, v in messages if k == "execution_start"]
    gemma_need(starts and min(starts) >= after, "Runtime predates the required copy/fresh backend")
    gemma_need(max(starts) <= time.time() + 300, "Runtime start is in the future")
    cached = {str(i) for k, v in messages if k == "execution_cached" for i in v.get("nodes", [])}
    critical = {str(k) for k, v in api.items() if v.get("class_type") in {"SamplerCustomAdvanced", "KSampler", "KSamplerAdvanced", encoder_class}}
    gemma_need(not (critical & cached), "Encoder/sampling was served from an old cache")
    gemma_need(telemetry.get("prompt_id") == prompt_id and not telemetry.get("guard_interrupted") and not telemetry.get("timed_out"),
         "Telemetry is missing, interrupted or belongs to another job")
    gemma_need(isinstance(telemetry.get("elapsed_seconds"), (int, float)) and math.isfinite(telemetry["elapsed_seconds"]) and telemetry["elapsed_seconds"] > 0, "Completed telemetry elapsed time missing/nonfinite")
    return prompt_id, min(starts)


def gemma_view_gate(review_path, media):
    reference = gemma_ref(review_path); review = gemma_read(review_path)
    gemma_need(review.get("status") == "passed" and review.get("method") == "actual_view" and review.get("reviewer"), "Actual operator view receipt required")
    p = review.get("media_path") or review.get("image_path")
    sha = review.get("media_sha256") or review.get("image_sha256")
    gemma_need(p and any(gemma_norm(x["path"]) == gemma_norm(p) and x["sha256"] == sha for x in media), "View receipt does not bind the decoded output")
    return reference


def gemma_completion_gate(report_path, expected_sha, comfy_root):
    """Verify actual finalizer evidence, not a template or global historical status."""
    gemma_need(gemma_valid_sha(expected_sha), "Explicit completed-report SHA256 required")
    reference = gemma_ref(report_path, expected_sha); report = gemma_read(report_path)
    gemma_need(report.get("status") == "generation_passed" and not report.get("template_only"), "24/25 completion report is not final")
    gemma_need(report.get("new_encoder_swaps") == 2 and report.get("ltx_baseline_fields_preserved") is True
         and report.get("metadata_and_original_workflow_backup"), "Need the applied24/25 finalization report")
    gemma_need(report.get("core_sha256") == GEMMA_SOURCE_CORE_SHA, "Prior completion belongs to a different reviewed deployment")
    created = gemma_timestamp(report["created_utc"])
    gemma_need(created >= datetime(2026, 11, 5, tzinfo=timezone.utc).timestamp(), "Completion report predates this deployment")
    gemma_need(created <= time.time() + 300, "Completion report is in the future")
    swaps = report.get("actual_swaps", [])
    gemma_need(len(swaps) == 2 and all(r.get("status") == "replaced" and r.get("record_id") and r.get("applied_at") for r in swaps), "Actual prior swap ledger missing")
    output = (Path(comfy_root) / "output").resolve(); runtime = {}
    for number, source_sha in GEMMA_PRIOR_SOURCES.items():
        item = report.get("workflows", {}).get(number, {})
        gemma_need(item.get("status") == "generation_passed" and item.get("encoder_source_sha256") == source_sha, "Prior workflow/source not passed: " + number)
        matching = [r for r in swaps if r["record_id"] == item.get("swap_record_id") and r.get("source_sha256") == source_sha]
        gemma_need(len(matching) == 1, "Prior runtime does not bind a real swap")
        api_ref = gemma_ref(item["api"], item["api_sha256"]); result_ref = gemma_ref(item["result"], item["result_sha256"])
        api, result = gemma_read(api_ref["path"]), gemma_read(result_ref["path"])
        telemetry_path = item.get("telemetry", {}).get("path") if isinstance(item.get("telemetry"), dict) else item.get("telemetry")
        telemetry_path = telemetry_path or str(Path(item["api"]).with_suffix(".telemetry.json"))
        telemetry_ref = gemma_ref(telemetry_path)
        pid, started = gemma_result_gate(api, result, gemma_read(telemetry_path), after=matching[0]["applied_at"], encoder_class="CLIPLoader")
        gemma_need(started <= created, "Completion report predates its claimed runtime")
        gemma_need(item.get("fresh_backend_after_swap") in {True, "operator_attested"}, "Prior runtime lacks fresh post-swap backend evidence")
        gemma_need(pid == item.get("prompt_id"), "Prior prompt ID mismatch")
        possible = gemma_actual_files(result.get("outputs", {}), output); media = item.get("media", [])
        gemma_need(media, "Prior fully decoded media absent")
        for row in media:
            p = gemma_absolute(row["path"])
            gemma_need(p in possible and row.get("full_decode") is True and p.stat().st_size == row["size"], "Prior decode proof/path/size mismatch")
            gemma_ref(p, row["sha256"])
        view = item.get("actual_view", {})
        view_ref = gemma_ref(view["path"], view["sha256"]); gemma_view_gate(view_ref["path"], media)
        runtime[number] = {"prompt_id": pid, "api": api_ref, "result": result_ref, "telemetry": telemetry_ref, "view": view_ref}
    return {"status": "real24_25_completion_verified", "report": reference, "created_utc": report["created_utc"], "workflows": runtime}


class LaterGemmaIntegration:
    """Deferred actor; root/owner alone stops, starts and submits generation."""
    def __init__(self, backend=None, *, comfy_root=GEMMA_SPARK / "ComfyUI", work_dir=GEMMA_HERE,
                 backend_path=GEMMA_WORKSPACE / "purge_and_align_encoders.py", backend_sha256=GEMMA_SOURCE_CORE_SHA,
                 converter=GEMMA_HERE / "create_gemma_encoder.pending.py", comfy_url="http://127.0.0.1:8188"):
        self.backend = backend; self.comfy = Path(comfy_root).resolve(); self.work = Path(work_dir).resolve()
        self.backend_path = Path(backend_path).resolve(); self.backend_sha = backend_sha256
        self.converter = Path(converter).resolve(); self.pool = self.comfy.parent / "encoder-pool" / GEMMA_POOL_NAME
        self.target = self.comfy / "models/text_encoders" / GEMMA_ALIAS
        parsed = urllib.parse.urlparse(comfy_url)
        gemma_need(parsed.scheme in {"http", "https"} and parsed.hostname in {"127.0.0.1", "localhost", "::1"} and not parsed.username, "Only credential-free local Comfy URL accepted")
        self.url = comfy_url.rstrip("/")

    def host(self, name, *args, **kwargs):
        if self.backend is None:
            gemma_ref(self.backend_path, self.backend_sha)
            spec = importlib.util.spec_from_file_location("reviewed_later_gemma_backend", self.backend_path)
            self.backend = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.backend)
        function = self.backend.get(name) if isinstance(self.backend, dict) else getattr(self.backend, name)
        return function(*args, **kwargs)

    def save(self, filename, value):
        self.work.mkdir(parents=True, exist_ok=True)
        self.host("atomic_json", self.work / filename, value)

    def acquisition_command(self, report_path, report_sha):
        gate = gemma_completion_gate(report_path, report_sha, self.comfy)
        gemma_ref(self.converter, GEMMA_CONVERTER_SHA); gemma_ref(self.backend_path, GEMMA_SOURCE_CORE_SHA)
        command = [sys.executable, str(self.converter), "--execute", "--after-24-25-qa", "--backend", str(self.backend_path), "--backend-sha256", GEMMA_SOURCE_CORE_SHA]
        return {"task": "gemma3_ltx", "status": "prior_complete_acquisition_planned", "prior_completion": gate,
                "command": command, "executed": False, "source_classification": "IT-derived author-declared abliteration, not PT"}

    def acquire(self, report_path, report_sha, *, execute=False):
        plan = self.acquisition_command(report_path, report_sha)
        if not execute: return plan
        gemma_need(gemma_norm(self.comfy) == gemma_norm(GEMMA_SPARK / "ComfyUI"), "Frozen acquisition actor is bound to the reviewed SparkAI installation; a different installation needs a separately reviewed actor")
        self.work.mkdir(parents=True, exist_ok=True)
        with self.host("exclusive_lock", self.work / "gemma-integration.lock"):
            run_id = uuid.uuid4().hex
            with (self.work / ("acquisition-"+run_id+".stdout.log")).open("x", encoding="utf-8") as out, (self.work / ("acquisition-"+run_id+".stderr.log")).open("x", encoding="utf-8") as err:
                result = subprocess.run(plan["command"], stdout=out, stderr=err, check=False,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0)
            gemma_need(result.returncode == 0, "Verified acquisition actor did not complete; preserve cache/checkpoint and inspect its progress")
            source = self.derived_source(self.converter.parent / "gemma-build/build-manifest.json")
            state = {"task": "gemma3_ltx", "status": "source_acquired_verified", "source": source,
                     "actual_swaps": [], "runtime_verified": False, "prior_completion": plan["prior_completion"]}
            self.save("gemma-integration-state.json", state); return state

    def derived_source(self, manifest_path):
        manifest_ref = gemma_ref(manifest_path); row = gemma_read(manifest_path)
        gemma_need(row.get("status") == "derived_verified_not_runtime_tested" and row.get("repo") == GEMMA_REPO and row.get("revision") == GEMMA_REVISION, "Derived manifest is incomplete or from another source")
        gemma_need(gemma_norm(row.get("path", "")) == gemma_norm(self.pool) and self.pool.is_file() and not self.pool.is_symlink(), "Derived source is not the exact isolated pool file")
        gemma_need(row.get("size") == self.pool.stat().st_size and gemma_valid_sha(row.get("sha256")) and len(set(row["sha256"])) > 1, "Derived size/SHA missing")
        gemma_need(len(row.get("per_key_provenance", [])) == 1066 and row.get("projection_parameters_written") is False, "Derived source lacks full native provenance or altered the trained projection")
        provenance = row["per_key_provenance"]
        gemma_need(len({r.get("key") for r in provenance}) == 1066 and all(r.get("source_file") in GEMMA_SHARD_SHAS and r.get("source_sha256") == GEMMA_SHARD_SHAS[r["source_file"]] for r in provenance), "Derived provenance lacks pinned full-source SHA identity")
        gemma_need({r["source_file"] for r in provenance} == set(GEMMA_SHARD_SHAS) and [r["source_file"] for r in provenance if r["key"] == "spiece_model"] == ["tokenizer.model"], "Derived provenance does not cover every pinned source and the exact serialized tokenizer")
        gemma_need(row.get("native_all_layer_feature_width") == 188160 and row.get("preserved_trained_ltx_conditioning_width") == 6144, "Derived native projection interface changed")
        return {"path": str(self.pool), "size": row["size"], "sha256": row["sha256"], "manifest": manifest_ref,
                "repo": GEMMA_REPO, "revision": GEMMA_REVISION, "declared_variant": "abliterated", "variant_independently_verified": False}

    def copy_plan(self, report_path, report_sha, manifest_path, *, write=False):
        prior = gemma_completion_gate(report_path, report_sha, self.comfy); source = self.derived_source(manifest_path)
        th, tp = self.host("tensor_header", self.target); sh, sp = self.host("tensor_header", self.pool)
        geometry = lambda h: {k: (v["dtype"], v["shape"]) for k, v in h.items() if k != "__metadata__"}
        tensors = geometry(sh)
        gemma_need(len(tensors) == 1066 and tensors == geometry(th) and sum(v[0] == "BF16" for v in tensors.values()) == 1065 and tensors.get("spiece_model", (None,))[0] == "U8", "Gemma source is not the complete native1065BF16+spiece schema")
        provenance = {r["key"]: r for r in gemma_read(source["manifest"]["path"])["per_key_provenance"]}
        gemma_need(set(provenance) == set(tensors) and all((provenance[k].get("dtype"), provenance[k].get("shape"), provenance[k].get("output_data_offsets")) == (sh[k]["dtype"], sh[k]["shape"], sh[k]["data_offsets"]) for k in tensors), "Per-key provenance differs from actual output tensor geometry")
        for path, header, start in ((self.target, th, tp), (self.pool, sh, sp)):
            begin, end = header["spiece_model"]["data_offsets"]
            gemma_need(self.host("sha256", path, start + begin, end - begin) == GEMMA_TOKEN_SHA, "Embedded SentencePiece bytes differ")
        plan = [{"target": str(self.target), "source": str(self.pool), "expected_source_sha256": source["sha256"],
                 "expected_target_sha256": GEMMA_ORIGINAL_SHA, "architecture": "gemma3", "mode": "copy", "declared_variant": "abliterated"}]
        if write: self.save("gemma-copy-plan.not-applied.json", plan)
        return {"task": "gemma3_ltx", "status": "copy_plan_ready_not_applied", "entries": plan, "source": source, "prior_completion": prior}

    def stopped_owner_receipt(self, path):
        proof_ref = gemma_ref(path); proof = gemma_read(path)
        gemma_need(proof.get("status") == "owned_backend_stopped_after_queue_idle" and proof.get("identity_verified_by_owner") is True, "Owner-verified stopped backend receipt required")
        gemma_need(gemma_norm(proof.get("owned_script", "")) == gemma_norm(self.comfy / "main.py") and isinstance(proof.get("owned_pid"), int) and proof["owned_pid"] > 0 and proof.get("owned_create_time", 0) > 0, "Stopped process identity is not this owned Comfy backend")
        samples = proof.get("queue_snapshots", [])
        gemma_need(len(samples) >= 2 and all(r.get("running") == 0 and r.get("pending") == 0 for r in samples), "Wait for the user queue; do not stop an active job")
        times = [gemma_timestamp(s["observed_utc"]) for s in samples]
        gemma_need(all(b >= a for a, b in zip(times, times[1:])) and times[-1] - times[0] >= 1 and gemma_timestamp(proof["stopped_utc"]) >= times[-1] and gemma_timestamp(proof["stopped_utc"]) <= time.time()+300, "Idle observations/stop chronology invalid")
        gemma_need(not proof.get("other_processes_stopped"), "Other projects must remain untouched")
        return proof_ref, proof

    def apply_copy(self, report_path, report_sha, manifest_path, owner_stop_receipt, *, execute=False):
        plan = self.copy_plan(report_path, report_sha, manifest_path)
        if not execute: return plan
        self.work.mkdir(parents=True, exist_ok=True)
        with self.host("exclusive_lock", self.work / "gemma-integration.lock"):
            return self._apply_copy(plan, owner_stop_receipt)

    def _apply_copy(self, plan, owner_stop_receipt):
        owner_ref, owner = self.stopped_owner_receipt(owner_stop_receipt)
        gemma_need(gemma_timestamp(owner["stopped_utc"]) >= gemma_timestamp(plan["prior_completion"]["created_utc"]), "Owner stop receipt predates24/25 completion")
        journal = self.work / "gemma-actual-swaps.jsonl"
        gemma_need(not journal.exists(), "Existing Gemma journal must be inspected/recovered; do not replay a swap")
        records = self.host("apply_plan", plan["entries"], [self.comfy, self.pool.parent], journal, quiescent=True, urls=(self.url,))
        gemma_need(len(records) == 1 and records[0].get("status") == "replaced" and records[0].get("family") == "gemma3", "Gemma transaction did not return one real replacement")
        record = records[0]
        gemma_need(gemma_norm(record["target"]) == gemma_norm(self.target) and gemma_norm(record["source"]) == gemma_norm(self.pool) and record.get("source_sha256") == plan["source"]["sha256"], "Returned transaction targets/source differ")
        gemma_need(record.get("backup_kind") == "regular" and record.get("record_id") and record.get("applied_at"), "Actual original backup record missing")
        backup = Path(record["backup"])
        gemma_need(backup.stat().st_size == GEMMA_ORIGINAL_SIZE and self.host("sha256", backup) == GEMMA_ORIGINAL_SHA, "Actual original Gemma backup failed full SHA")
        gemma_need(self.target.stat().st_size == plan["source"]["size"] and self.host("sha256", self.target) == plan["source"]["sha256"], "New canonical alias failed fresh full SHA")
        self.save("gemma-actual-swaps.records.json", records)
        ledger = {"task": "gemma3_ltx", "status": "copied_verified_pending_runtime", "source": plan["source"],
                  "target": {"path": str(self.target), "size": self.target.stat().st_size, "sha256": plan["source"]["sha256"], "stat_signature": gemma_signature(self.target)},
                  "backup": {"path": str(backup.resolve()), "size": GEMMA_ORIGINAL_SIZE, "sha256": GEMMA_ORIGINAL_SHA, "stat_signature": gemma_signature(backup)},
                  "actual_swaps": records, "records": gemma_ref(self.work / "gemma-actual-swaps.records.json"), "journal": gemma_ref(journal), "owner_stop": owner_ref, "prior_completion": plan["prior_completion"],
                  "runtime_verified": False, "rlhf_neutralization": "unknown_not_independently_proven"}
        ledger["source"]["stat_signature"] = gemma_signature(self.pool)
        self.save("gemma-swap-ledger.json", ledger); self.save("gemma-integration-state.json", ledger); return ledger

    def runtime_api_contract(self, original_api=GEMMA_ROOT / "ltx/ltx23-i2v-api.json", *, write=False):
        reference = gemma_ref(original_api, GEMMA_API23_SHA); graph = gemma_read(original_api)
        loaders = [v for v in graph.values() if v.get("class_type") == "LTXAVTextEncoderLoader"]
        gemma_need(len(loaders) == 1 and loaders[0]["inputs"].get("text_encoder") == GEMMA_ALIAS and loaders[0]["inputs"].get("ckpt_name") == "ltx-2.3-22b-dev.safetensors", "23 is not the frozen native Gemma/LTX trained-projection graph")
        snapshot = self.work / "23-Gemma-new-source.api.pending.json"
        if write:
            self.work.mkdir(parents=True, exist_ok=True)
            if snapshot.exists(): gemma_ref(snapshot, GEMMA_API23_SHA)
            else:
                data = Path(original_api).read_bytes(); gemma_need(hashlib.sha256(data).hexdigest() == GEMMA_API23_SHA, "Original23 changed during snapshot")
                with snapshot.open("xb") as stream: stream.write(data)
        return {"original_api": reference, "staged_api": {"path": str(snapshot), "sha256": GEMMA_API23_SHA},
                "required_evidence": ["exact_API_success_after_copy", "fresh_owned_backend_after_queue_idle", "uncached_encoder_and_both_samplers", "matching_noninterrupted_telemetry", "full_video_audio_decode", "actual_view_receipt"],
                "projection_change": False, "raw_token_node_installed": False}

    def validate_owner_stop_chain(self, chain_reference, launch_path, launch, applied_at, original_owner_stop):
        """Read-only proof of original-stop -> postcopy recovery stop(s) -> launch.

        Stops and the final launch remain immutable historical documents. Process
        ownership is the recorded owner attestation plus PID/create/argv identity,
        not a newly invented operating-system observation of exited processes.
        """
        gemma_need(isinstance(chain_reference, dict) and set(("path", "sha256")) <= set(chain_reference), "Explicit pinned owner_stop_chain reference required")
        chain_ref = gemma_ref(chain_reference["path"], chain_reference["sha256"])
        chain = gemma_read(chain_ref["path"])
        gemma_need(chain.get("schema_version") == 1 and chain.get("kind") == "actual_intervening_owned_backend_recovery" and chain.get("template_only") is False, "Owner recovery chain is not a completed factual reference bundle")
        def same_ref(a, b):
            return isinstance(a, dict) and isinstance(b, dict) and gemma_norm(a.get("path", "")) == gemma_norm(b.get("path", "")) and a.get("sha256") == b.get("sha256") and gemma_valid_sha(a.get("sha256"))
        gemma_need(same_ref(chain.get("original_owner_stop"), original_owner_stop), "Recovery chain does not bind the original copy-ledger stop")
        final_ref = gemma_ref(launch_path)
        gemma_need(same_ref(chain.get("final_fresh_launch"), final_ref), "Recovery chain does not bind this exact final fresh launch")
        expected_python = self.comfy.parent / "envs/creative/Scripts/python.exe"
        gemma_need(gemma_norm(chain.get("expected_python", "")) == gemma_norm(expected_python), "Recovery chain must use this reviewed creative Python launcher")
        original_ref, original = self.stopped_owner_receipt(original_owner_stop["path"])
        gemma_need(same_ref(original_ref, original_owner_stop), "Original owner stop SHA changed")
        gemma_need(all(gemma_timestamp(row["observed_utc"]) >= original["owned_create_time"] for row in original["queue_snapshots"]), "Original idle observations predate the recorded owned process creation")
        previous_stop_time = gemma_timestamp(original["stopped_utc"])
        gemma_need(previous_stop_time <= applied_at, "Original owner stop must precede the actual Gemma copy")
        steps = chain.get("intervening")
        gemma_need(isinstance(steps, list) and len(steps) == 1, "Exactly one evidenced intervening recovery is supported by this reviewed version")
        def process_command(identity):
            argv = identity.get("argv"); cwd = identity.get("cwd")
            gemma_need(isinstance(argv, list) and argv and all(isinstance(x, str) for x in argv), "Recorded owned process argv is missing")
            gemma_need(gemma_norm(argv[0]) == gemma_norm(expected_python), "Recovery uses a different Python launcher")
            gemma_need(cwd and gemma_norm(cwd) == gemma_norm(self.comfy), "Recovery process cwd differs from this Comfy")
            indices = [i for i, value in enumerate(argv[1:], 1) if Path(value).name.casefold() == "main.py"]
            gemma_need(len(indices) == 1, "Exactly one owned main.py argument required")
            index = indices[0]; script = Path(argv[index]); script = script if script.is_absolute() else Path(cwd) / script
            gemma_need(gemma_norm(script) == gemma_norm(self.comfy / "main.py"), "Recovery process is a different script")
            gemma_need("--listen" in argv and argv[argv.index("--listen") + 1] == "127.0.0.1" and "--port" in argv and argv[argv.index("--port") + 1] == "8188", "Recovery listener arguments differ")
            digest = hashlib.sha256(json.dumps(argv).encode()).hexdigest()
            gemma_need(identity.get("argv_sha256") == digest, "Recorded process argv SHA differs")
            normalized = list(argv); normalized[0] = gemma_norm(expected_python); normalized[index] = gemma_norm(self.comfy / "main.py")
            return normalized, digest
        normalized_command = None; previous_ref = original_owner_stop; verified = []; identities = set()
        for item in steps:
            gemma_need(isinstance(item, dict) and item.get("recovery") and item.get("stop"), "Each recovery step needs its actual recovery and stop references")
            event_ref = gemma_ref(item["recovery"]["path"], item["recovery"]["sha256"]); event = gemma_read(event_ref["path"])
            gemma_need(event.get("status") == "conflicting_owned_backend_stopped_after_idle" and event.get("other_project_processes_stopped") is False and type(event.get("GPU_submissions_before_failure")) is int and event["GPU_submissions_before_failure"] == 0, "Recovery ownership/idle provenance is incomplete")
            identity = event.get("identity", {}); pid = identity.get("pid"); created = identity.get("create_time")
            gemma_need(type(pid) is int and pid > 0 and isinstance(created, (int, float)) and math.isfinite(created) and max(applied_at, previous_stop_time) < created <= time.time() + 300, "Intervening backend is not a new postcopy process")
            gemma_need((pid, created) not in identities, "Duplicate recovery process identity"); identities.add((pid, created))
            command, argv_sha = process_command(identity)
            gemma_need(identity.get("exe") and Path(identity["exe"]).is_absolute() and Path(identity["exe"]).name.casefold() == "python.exe", "Actual recovery OS executable observation missing")
            if normalized_command is None: normalized_command = command
            else: gemma_need(command == normalized_command, "Intervening recovery command changed")
            stop_ref, stop = self.stopped_owner_receipt(item["stop"]["path"])
            gemma_need(same_ref(stop_ref, item["stop"]) and same_ref(event.get("stop"), stop_ref), "Recovery event and stop receipt do not bind the same bytes")
            gemma_need(stop.get("other_processes_stopped") is False and stop.get("owned_pid") == pid and abs(stop.get("owned_create_time", -1) - created) < .01 and stop.get("argv_sha256") == argv_sha, "Recovery stop belongs to another process/command")
            gemma_need(all(gemma_timestamp(row["observed_utc"]) >= created for row in stop["queue_snapshots"]), "Recovery idle observations predate the recorded process creation")
            stopped = gemma_timestamp(stop["stopped_utc"]); recorded = gemma_timestamp(event["created_utc"])
            gemma_need(created < stopped <= recorded <= launch["create_time"], "Recovery create/stop/record/final-start chronology is invalid")
            logs = event.get("failed_launch_logs", []); gemma_need(isinstance(logs, list) and logs, "Actual failed-start logs must be retained")
            log_refs = []
            for row in logs:
                path = Path(row["path"]); gemma_need(path.is_file() and path.stat().st_size <= 32 * 1024**2, "Failed-start log missing/oversized")
                log_refs.append(gemma_ref(path, row["sha256"]))
            verified.append({"recovery": event_ref, "stop": stop_ref, "pid": pid, "create_time": created, "stopped_utc": stop["stopped_utc"], "recorded_OS_exe": identity["exe"], "argv_sha256": argv_sha, "failed_launch_logs": log_refs})
            previous_stop_time = stopped; previous_ref = stop_ref
        gemma_need(same_ref(launch.get("owner_stop"), previous_ref) and launch["create_time"] > previous_stop_time, "Final fresh launch does not follow the last verified recovery stop")
        final_argv = launch.get("argv", [])
        gemma_need(isinstance(final_argv, list) and any(Path(value).name.casefold() == "main.py" and Path(value).is_absolute() for value in final_argv[1:]), "Final recovery launch must record absolute main.py; no historical cwd observation is invented")
        final_identity = {"argv": final_argv, "cwd": str(self.comfy), "argv_sha256": launch.get("ownership", {}).get("argv_sha256")}
        final_command, _ = process_command(final_identity)
        gemma_need(final_command == normalized_command, "Final launch is not the same owned Python/main.py command")
        own = launch.get("ownership", {})
        gemma_need(own.get("pid") == launch["pid"] == launch.get("actual_backend_pid") and abs(own.get("create_time", -1) - launch["create_time"]) < .01 and abs(gemma_timestamp(launch["actual_created_utc"]) - launch["create_time"]) < .01, "Final fresh launch PID/create identity differs")
        return {"status": "verified_explicit_owned_recovery_chain", "evidence": chain_ref, "original_copy_owner_stop": original_ref, "actual_copy_applied_at": applied_at,
                "intervening": verified, "final_fresh_launch": final_ref, "final_recovery_owner_stop": previous_ref, "historical_documents_modified": False,
                "interpreter_identity_scope": "Same recorded creative Python argv0 and normalized owned main.py command; intermediate OS exe/cwd recorded, final main.py is explicit absolute and final OS exe/cwd were not separately saved"}

    def validate_fresh_launch(self, path, applied_at, *, owner_stop, owner_stop_chain=None):
        reference = gemma_ref(path); row = gemma_read(path)
        gemma_need(row.get("status") == "fresh_owned_backend_started" and row.get("identity_verified_by_owner") is True and row.get("owned_backend") is True, "Fresh owned-backend identity receipt required")
        gemma_need(gemma_norm(row.get("owned_script", "")) == gemma_norm(self.comfy / "main.py") and row.get("pid", 0) > 0 and row.get("create_time", 0) > applied_at, "Backend identity is stale or unrelated")
        gemma_need(row["create_time"] <= time.time()+300, "Fresh launch timestamp is in the future")
        if row.get("owner_stop") == owner_stop:
            gemma_ref(owner_stop["path"], owner_stop["sha256"])
        else:
            gemma_need(owner_stop_chain is not None, "Fresh launch must bind the exact verified owner stop receipt or an explicit verified recovery chain")
            self.validate_owner_stop_chain(owner_stop_chain, path, row, applied_at, owner_stop)
        gemma_need(row.get("queue_before_restart", {}).get("running") == 0 and row.get("queue_before_restart", {}).get("pending") == 0 and not row.get("other_processes_stopped"), "Fresh start must follow an empty user queue without stopping other projects")
        return reference, row

    def verify23(self, evidence, *, execute=False, decode=None):
        spec = gemma_read(evidence); ledger_ref = gemma_ref(spec["ledger"]["path"], spec["ledger"]["sha256"]); ledger = gemma_read(ledger_ref["path"])
        gemma_need(ledger.get("task") == "gemma3_ltx" and ledger.get("status") == "copied_verified_pending_runtime" and len(ledger.get("actual_swaps", [])) == 1, "Real copied Gemma ledger required")
        record = ledger["actual_swaps"][0]
        journal_ref = gemma_ref(ledger["journal"]["path"], ledger["journal"]["sha256"])
        records_ref = gemma_ref(ledger["records"]["path"], ledger["records"]["sha256"])
        gemma_need(gemma_read(records_ref["path"]) == ledger["actual_swaps"], "Actual swap list differs from the copied ledger")
        current = self.host("journal_registry", journal_ref["path"])
        identity = ("record_id", "transaction_id", "target", "source", "source_sha256", "backup", "applied_at")
        gemma_need(any(all(r.get(k) == record.get(k) for k in identity) and r.get("status") == "replaced" for r in current), "Gemma swap journal is absent/rolled back/different")
        for role in ("source", "target", "backup"):
            row = ledger[role]; path = gemma_absolute(row["path"])
            gemma_need(path.is_file() and path.stat().st_size == row["size"] and gemma_signature(path) == row.get("stat_signature"), "Verified asset changed after copy: "+role)
        gemma_need(gemma_norm(ledger["source"]["path"]) == gemma_norm(self.pool) and gemma_norm(ledger["target"]["path"]) == gemma_norm(self.target) and ledger["backup"]["sha256"] == GEMMA_ORIGINAL_SHA, "Ledger physical aliases/baseline mismatch")
        gemma_need(record.get("family") == "gemma3" and record.get("status") == "replaced" and record.get("source_sha256") == ledger["source"]["sha256"] == ledger["target"]["sha256"] and gemma_norm(record["target"]) == gemma_norm(self.target) and gemma_norm(record["source"]) == gemma_norm(self.pool) and gemma_norm(record["backup"]) == gemma_norm(ledger["backup"]["path"]), "Runtime ledger/source mismatch")
        gemma_ref(ledger["source"]["manifest"]["path"], ledger["source"]["manifest"]["sha256"])
        derived = self.derived_source(ledger["source"]["manifest"]["path"])
        gemma_need(derived["sha256"] == ledger["source"]["sha256"] and derived["size"] == ledger["source"]["size"], "Runtime source differs from the actual pinned derived manifest")
        refs = {k: gemma_ref(spec[k]["path"], spec[k]["sha256"]) for k in ("api", "result", "telemetry", "proof", "visual_review")}
        gemma_need(refs["api"]["sha256"] == GEMMA_API23_SHA, "New23 quality settings differ from the frozen native graph")
        launch_ref, launch = self.validate_fresh_launch(spec["fresh_launch"]["path"], record["applied_at"], owner_stop=ledger["owner_stop"], owner_stop_chain=spec.get("owner_stop_chain"))
        gemma_need(launch_ref["sha256"] == spec["fresh_launch"]["sha256"], "Fresh launch evidence changed")
        api, result, telemetry, proof = (gemma_read(refs[k]["path"]) for k in ("api", "result", "telemetry", "proof"))
        pid, _ = gemma_result_gate(api, result, telemetry, after=launch["create_time"], encoder_class="LTXAVTextEncoderLoader")
        gemma_need(proof.get("prompt_id") == pid, "Decode proof belongs to another runtime")
        possible = gemma_actual_files(result.get("outputs", {}), (self.comfy / "output").resolve()); media = []
        for row in proof.get("outputs", []):
            path = gemma_absolute(row["path"])
            if path.suffix.lower() not in {".mp4", ".mkv", ".webm", ".mov"}: continue
            gemma_need(path in possible and row.get("decode_verified") is True, "Decode proof is not a real returned output")
            artifact = gemma_ref(path, row["sha256"])
            checked = (decode or gemma_decode_video)(path)
            gemma_need(checked.get("full_decode") is True and checked.get("frames") == 121 and checked.get("width") == 1024 and checked.get("height") == 576 and abs(checked.get("fps", 0)-24) < .01 and checked.get("audio_samples", 0) > 0 and checked.get("audio_rms", 0) > 1e-8, "New23 full media verification failed")
            media.append({**artifact, "size": path.stat().st_size, **checked})
        gemma_need(media, "No actual decoded23 video/audio output")
        view_ref = gemma_view_gate(refs["visual_review"]["path"], media)
        runtime = {"prompt_id": pid, **refs, "fresh_launch": launch_ref, "media": media, "actual_view": view_ref,
                   "audio_quality_listened": gemma_read(refs["visual_review"]["path"]).get("audio_listened") is True, "semantic_fidelity": "unknown_not_guaranteed"}
        state = {**ledger, "status": "generation_passed", "runtime_verified": True, "runtime": runtime,
                 "refs": {"source_manifest": ledger["source"]["manifest"], "swap_ledger": ledger_ref, "swap_records": records_ref, "swap_journal": ledger["journal"], **refs, "fresh_launch": launch_ref}}
        if spec.get("owner_stop_chain") is not None:
            chain_proof = self.validate_owner_stop_chain(spec["owner_stop_chain"], spec["fresh_launch"]["path"], launch, record["applied_at"], ledger["owner_stop"])
            state["runtime"]["owner_stop_chain"] = chain_proof
            state["refs"]["owner_stop_chain"] = chain_proof["evidence"]
        if execute: self.save("gemma-integration-state.json", state)
        return state


def gemma_decode_video(path):
    """Lazy CPU-only full decode; no Torch/CUDA imports or GPU submission."""
    import av
    import numpy as np
    frames = samples = values = 0; energy = 0.; nonblank = False; width = height = 0
    with av.open(str(path)) as container:
        gemma_need(container.streams.video and container.streams.audio, "Video and audio streams required")
        width = container.streams.video[0].width; height = container.streams.video[0].height
        fps = float(container.streams.video[0].average_rate or 0)
        for frame in container.decode():
            if isinstance(frame, av.VideoFrame):
                data = frame.to_ndarray(format="rgb24"); gemma_need(np.isfinite(data).all(), "Nonfinite video frame")
                frames += 1; nonblank |= bool(data.std() > 0)
            elif isinstance(frame, av.AudioFrame):
                data = frame.to_ndarray(); gemma_need(np.isfinite(data).all(), "Nonfinite audio")
                floats = data.astype(np.float64)
                if np.issubdtype(data.dtype, np.integer): floats /= max(1, np.iinfo(data.dtype).max)
                samples += frame.samples; values += floats.size; energy += float(np.square(floats).sum())
    gemma_need(nonblank and values > 0, "Blank/silent media")
    return {"full_decode": True, "frames": frames, "width": width, "height": height, "fps": fps, "audio_samples": samples, "audio_rms": math.sqrt(energy / values), "audio_quality_listened": False}


GEMMA_UMT5_RETENTION = {"task": "wan_umt5", "status": "retained_native_pretrained_base", "actual_swaps": [],
                  "physical_swap_performed": False, "source": "https://huggingface.co/google/umt5-xxl",
                  "classification_basis": "Google explicitly says pretraining only, excluding supervised training", "rlhf_neutralization": "not_claimed"}
