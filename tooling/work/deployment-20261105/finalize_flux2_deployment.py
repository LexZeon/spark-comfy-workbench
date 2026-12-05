#!/usr/bin/env python3
"""Finalize an actually completed FLUX2 deployment; never download or run a GPU job.

Default verifies and prints a plan. --apply backs up the existing model registry,
state and other workflows, then appends the verified official main model and
writes NEW completion reports. Historical blocked reports remain unchanged.

Run only after purge_and_align_encoders.py --flux2-dev --execute --flux-validate
has succeeded (or an equivalent exact-API result/proof has been saved).

--visual-review must name an actual-view receipt, for example:
{"status":"passed","method":"actual_view","reviewer":"Codex image inspection",
 "image_path":"C:/.../output/flux2/....png","image_sha256":"...",
 "reviewed_at":"2026-11-05T...Z","notes":"Actual output was displayed and checked."}
This is an operator attestation of viewing, not independent aesthetic proof.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import types
import urllib.request
import uuid

HERE = Path(__file__).resolve().parent
BACKEND_SHA = "1a3b6228f26e8a4f85b47d20a50164db53c3935e2a20ee710f88df62f7870ceb"


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def small_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def require(value, message):
    if not value: raise ValueError(message)


def stable_sha(path, helper):
    """Full payload digest; no tensor loader, source writes or GPU imports."""
    path = Path(path)
    before = path.stat()
    fingerprint = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
    executable = shutil.which("pwsh.exe") or shutil.which("pwsh")
    if helper and Path(helper).is_file() and executable:
        result = subprocess.run([executable, "-NoLogo", "-NoProfile", "-File", str(helper), "-Path", str(path)],
                                capture_output=True, text=True, check=True,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        digest = result.stdout.strip().lower()
        require(bool(re.fullmatch(r"[0-9a-f]{64}", digest)), "Unexpected native SHA helper output")
    else:
        digestor = hashlib.sha256()
        with path.open("rb") as stream:
            for data in iter(lambda: stream.read(16 * 1024**2), b""): digestor.update(data)
        digest = digestor.hexdigest()
    require(fingerprint(path.stat()) == fingerprint(before), "Asset changed during SHA verification: " + str(path))
    return digest


def load_backend(path, expected_sha):
    path = Path(path).resolve()
    require(small_sha(path) == expected_sha, "Delivered backend SHA changed; review before finalizing")
    module = types.ModuleType("flux2_completion_backend")
    module.__file__ = str(path)
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), module.__dict__)
    return module


def checked_asset(task, role, path, size, expected, helper):
    path = Path(path)
    require(path.is_file() and path.stat().st_size == size, "Missing/incomplete asset: " + str(path))
    require(not path.is_symlink(), "Final registered asset must be a local regular file: " + str(path))
    inspection = task.header(path, role)
    actual = stable_sha(path, helper)
    require(actual == expected, "Full SHA256 mismatch: " + str(path))
    return {"path": str(path.resolve()), "size": size, "sha256": actual,
            "status": "downloaded_verified" if role == "flux" else "verified_existing",
            "inspection": inspection, "full_sha_rechecked": True}


def validate_result(task, api_path, result_path, proof_path, ui_path, review_path, main_path):
    from PIL import Image
    import numpy as np
    api, result, proof, ui, review = map(read, (api_path, result_path, proof_path, ui_path, review_path))
    expected_api, expected_ui = task.workflow()
    require(task.canonical(api) == task.canonical(expected_api), "Saved API is not the reviewed native FLUX2 graph")
    require(task.canonical(ui) == task.canonical(expected_ui), "Installed24 UI differs from its reviewed API/graph")
    status, frozen = result.get("status", {}), result.get("prompt", [])
    require(status.get("status_str") == "success" and status.get("completed") is True, "A real successful result is required")
    require(len(frozen) > 2 and frozen[2] == api, "Result frozen prompt does not equal the installed API")
    prompt_id = frozen[1]
    require(proof.get("prompt_id") == prompt_id, "Decoded proof and runtime result belong to different prompts")
    cached = {str(n) for event, value in status.get("messages", []) if event == "execution_cached" for n in value.get("nodes", [])}
    samplers = {str(k) for k, value in api.items() if value.get("class_type") in {"SamplerCustomAdvanced", "KSampler", "KSamplerAdvanced"}}
    require(not (cached & samplers), "Cached sampling is insufficient for this new raw-model completion receipt")
    starts = [value.get("timestamp", 0) / 1000 for event, value in status.get("messages", []) if event == "execution_start"]
    require(starts and min(starts) >= Path(main_path).stat().st_mtime - 2, "Runtime result predates the current main-model file")
    output_root = (task.comfy / "output").resolve()
    result_files = set()
    for value in result.get("outputs", {}).values():
        for row in value.get("images", []):
            path = (output_root / row.get("subfolder", "") / row["filename"]).resolve()
            require(row.get("type") == "output" and path.is_relative_to(output_root), "Unexpected output location")
            result_files.add(path)
    decoded = []
    for row in proof.get("outputs", []):
        path = Path(row["path"]).resolve()
        require(path in result_files and path.is_file(), "Decode proof references a different output")
        digest = small_sha(path)
        require(row.get("sha256") == digest and row.get("decode_verified") is True, "Output bytes/decode receipt changed")
        with Image.open(path) as image:
            image.load(); pixels = np.asarray(image.convert("RGB"))
            require(image.format == "PNG" and image.size == (1024, 1024) and np.isfinite(pixels).all() and pixels.std() > 0,
                    "Actual PNG failed full decoding/dimensions/nonblank verification")
        decoded.append({"path": str(path), "sha256": digest, "size": path.stat().st_size, "decoded": True, "width": 1024, "height": 1024})
    require(decoded, "No actual generated output was fully decoded")
    require(review.get("status") == "passed" and review.get("method") == "actual_view" and bool(review.get("reviewer")),
            "An actual-view receipt is required; decoding alone is not visual review")
    reviewed_path = Path(review["image_path"]).resolve()
    require(any(Path(row["path"]) == reviewed_path and row["sha256"] == review.get("image_sha256") for row in decoded),
            "Actual-view receipt does not match a freshly decoded output")
    return {"status": "generated_decoded_and_view_receipt_checked", "prompt_id": prompt_id,
            "api_path": str(api_path), "api_sha256": small_sha(api_path), "result_path": str(result_path),
            "result_sha256": small_sha(result_path), "proof_path": str(proof_path), "proof_sha256": small_sha(proof_path),
            "output": decoded, "visual_review": {"path": str(review_path), "sha256": small_sha(review_path),
                "reviewer": review["reviewer"], "method": "operator_attested_actual_view", "notes": str(review.get("notes", ""))[:2000]},
            "human_or_codex_view_attestation_is_not_independent_aesthetic_proof": True}


def registry_row(path, field, name):
    with urllib.request.urlopen("http://127.0.0.1:8188/object_info/" + path, timeout=10) as response:
        metadata = json.load(response)[path]["input"]["required"][field]
    choices = metadata[0] if isinstance(metadata[0], list) else metadata[1]["options"]
    require(name in choices, "Current Comfy dropdown does not recognize " + name)
    return {"node": path, "field": field, "value": name, "recognized": True}


def copy_backup(source, destination):
    source, destination = Path(source), Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as incoming, destination.open("xb") as outgoing:
        shutil.copyfileobj(incoming, outgoing, 1024**2); outgoing.flush(); os.fsync(outgoing.fileno())
    require(small_sha(source) == small_sha(destination), "Metadata backup verification failed: " + str(source))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "Programs/SparkAI"
    parser.add_argument("--comfy-root", type=Path, default=local / "ComfyUI")
    parser.add_argument("--workbench-root", type=Path, default=local / "Creative-Workbench")
    parser.add_argument("--backend", type=Path, default=HERE.parents[1] / "purge_and_align_encoders.py")
    parser.add_argument("--expected-backend-sha256", default=BACKEND_SHA)
    parser.add_argument("--task-dir", type=Path, default=HERE / "flux2")
    parser.add_argument("--state", type=Path, default=HERE / "LTX-validation-state.json")
    parser.add_argument("--visual-review", type=Path, required=True)
    parser.add_argument("--browser-download-receipt", type=Path)
    parser.add_argument("--hash-helper", type=Path, default=HERE.parent / "quality-upgrade/hash-file.ps1")
    parser.add_argument("--report-prefix", type=Path, default=HERE / "Flux2-Deployment-Completion-Report")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    require(not (args.report_prefix.resolve().parent == HERE.resolve() and args.report_prefix.name.startswith("Encoder-Deployment-Verification")),
            "Historical blocked report names are protected; choose a NEW completion-report prefix")
    backend = load_backend(args.backend, args.expected_backend_sha256)
    task = backend.Flux2Deploy(backend.__dict__, args.comfy_root, None, args.task_dir)
    api_path = args.task_dir / "24-FLUX2Dev.api.json"
    result_path = args.task_dir / "24-FLUX2Dev.result.json"
    proof_path = args.task_dir / "24-FLUX2Dev.validation.json"
    ui_path = args.comfy_root / "user/default/workflows/SparkAI" / (task.TITLE + ".json")
    manifest_path = args.workbench_root / "Model-manifest.json"
    require(manifest_path.is_file() and args.state.is_file(), "Existing registry/state must be present; never replace them with a new empty baseline")
    manifest_bytes, state_bytes = manifest_path.read_bytes(), args.state.read_bytes()
    manifest, state = read(manifest_path), read(args.state)
    require(isinstance(manifest, list) and isinstance(state, dict), "Unexpected existing registry/state schema")
    main_path = args.comfy_root / "models/diffusion_models/flux2-dev.safetensors"
    expected = task.PINNED_ARTIFACTS["flux2-dev.safetensors"]
    print("Verifying complete original main-model SHA256...", file=sys.stderr, flush=True)
    main_asset = checked_asset(task, "flux", main_path, expected["size"], expected["sha256"], args.hash_helper)
    mistral = task.local_receipt("mistral3_small")
    require(mistral is not None, "Original verified Mistral registry receipt is required")
    text_asset = checked_asset(task, "mistral3_small", Path(mistral["path"]), mistral["size"], mistral["sha256"], args.hash_helper)
    api = read(api_path)
    vae_names = {v["inputs"]["vae_name"] for v in api.values() if v.get("class_type") == "VAELoader"}
    require(len(vae_names) == 1, "Unambiguous native FLUX2 VAE required")
    task.vae_name = next(iter(vae_names))
    if task.vae_name == "flux2-vae.safetensors":
        _, size, digest = task.LOCAL["vae"]
    elif task.vae_name == "flux2-ae-original.safetensors":
        size, digest = (task.PINNED_ARTIFACTS["ae.safetensors"][k] for k in ("size", "sha256"))
    else: raise ValueError("Unsupported VAE; FLUX1 VAE is not accepted")
    vae_asset = checked_asset(task, "vae", args.comfy_root / "models/vae" / task.vae_name, size, digest, args.hash_helper)
    runtime = validate_result(task, api_path, result_path, proof_path, ui_path, args.visual_review, main_path)
    registration = [registry_row("UNETLoader", "unet_name", "flux2-dev.safetensors"),
                    registry_row("CLIPLoader", "clip_name", "mistral_3_small_flux2_bf16.safetensors"),
                    registry_row("VAELoader", "vae_name", task.vae_name)]
    workflow_dir = ui_path.parent
    workflows = sorted(workflow_dir.glob("*.json"))
    other_workflows = [p for p in workflows if p.resolve() != ui_path.resolve()]
    existing = [r for r in manifest if Path(r.get("path", "")).resolve() == main_path.resolve()]
    require(len(existing) <= 1, "Duplicate main-model registry rows require manual review")
    if existing: require(existing[0].get("sha256") == expected["sha256"] and existing[0].get("size") == expected["size"], "Existing main-model registry row conflicts")
    original_rows = [r for r in manifest if r not in existing]
    row = {**main_asset, "repo": task.REPO, "revision": task.PINNED_REVISION, "remote_path": "flux2-dev.safetensors",
           "source_url": f"https://huggingface.co/{task.REPO}/resolve/{task.PINNED_REVISION}/flux2-dev.safetensors",
           "quantized": False, "storage_precision": "official original BF16 checkpoint; exact source SHA",
           "runtime_verification": runtime, "registered_workflow": str(ui_path)}
    updated_manifest = list(manifest) if existing else [*manifest, row]
    require([r for r in updated_manifest if Path(r.get("path", "")).resolve() != main_path.resolve()] == original_rows,
            "An unrelated original registry row would change")
    browser_evidence = None
    if args.browser_download_receipt:
        receipt = read(args.browser_download_receipt)
        require(receipt.get("status") == "download_completed", "Browser download receipt must confirm observed completion")
        browser_evidence = {"path": str(args.browser_download_receipt), "sha256": small_sha(args.browser_download_receipt),
                            "transport": "operator_recorded_authenticated_browser", "secrets_copied": False}
    history = HERE / "Encoder-Deployment-Verification-Report.json"
    report = {"status": "verified_plan_ready" if not args.apply else "completed_generated_decoded_and_viewed",
              "checked_at_utc": datetime.now(timezone.utc).isoformat(), "backend_sha256": args.expected_backend_sha256,
              "assets": {"main": main_asset, "text_encoder": text_asset, "vae": vae_asset}, "runtime": runtime,
              "registration": registration, "browser_download_evidence": browser_evidence,
              "model_registry_count_before": len(manifest), "model_registry_count_after": len(updated_manifest),
              "unrelated_original_model_rows_preserved": len(original_rows), "workflow_count": len(workflows),
              "other_workflows_preserved": len(other_workflows), "new_encoder_swaps": 0,
              "workflow25_created_by_this_finalizer": False, "alignment_neutralization": "unknown_not_independently_proven",
              "historical_blocked_report": {"path": str(history), "sha256": small_sha(history), "scope": "immutable historical pre-acquisition snapshot"} if history.is_file() else None,
              "weights_downloaded_or_modified_by_finalizer": False, "gpu_jobs_submitted_by_finalizer": 0}
    if not args.apply:
        print(json.dumps(report, ensure_ascii=False, indent=2)); return
    backup = args.workbench_root / "backups" / ("flux2-raw-completion-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
    require(not backup.exists(), "Backup destination unexpectedly exists")
    with backend.exclusive_lock(manifest_path.with_name(manifest_path.name + ".finalize.lock")), backend.exclusive_lock(args.state.with_name(args.state.name + ".lock")):
        require(manifest_path.read_bytes() == manifest_bytes and args.state.read_bytes() == state_bytes, "Registry/state changed during verification; rerun instead of overwriting")
        copy_backup(manifest_path, backup / "Model-manifest.before.json")
        copy_backup(args.state, backup / "LTX-validation-state.before.json")
        backend.atomic_json(backup / "original-model-rows-preserved.json", original_rows)
        for path in other_workflows: copy_backup(path, backup / "workflows" / path.name)
        report["backups"] = str(backup)
        updated_state = dict(state); tasks = dict(updated_state.get("tasks", {}))
        tasks["flux2_dev"] = {"task": "flux2_dev", "status": "generated_verified_visually_reviewed", "workflow_installed": True,
                              "generated_verified": True, "weights_verified": True, "encoders_mapped": True,
                              "authorization": "existing_local_exact_official_file; no local token or new download required",
                              "completion_report": str(args.report_prefix.with_suffix(".json")), "verification": report}
        updated_state["tasks"] = tasks
        require(all(updated_state[k] == v for k, v in state.items() if k != "tasks"), "Existing LTX baseline fields would change")
        report["baseline_ltx_fields_preserved"] = True
        report["other_state_tasks_preserved"] = [name for name in state.get("tasks", {}) if name != "flux2_dev"]
        backend.atomic_json(manifest_path, updated_manifest)
        backend.atomic_json(args.state, updated_state)
        backend.atomic_json(args.report_prefix.with_suffix(".json"), report)
        text = ("FLUX.2-Dev 原始非量化版完成报告\n\n"
                "24已安装，真实生成结果已完整解码，并检查了与输出SHA一致的实际查看记录。\n"
                f"原始主模型：{expected['size']:,}字节；SHA256：{expected['sha256']}\n"
                f"登记模型共{len(updated_manifest)}项；工作流共{len(workflows)}项。原有{len(original_rows)}项其他模型记录及{len(other_workflows)}个其他工作流已备份，未改写。\n"
                "复用原始Mistral3 Small文本编码器和匹配的FLUX2 VAE。没有把Gemma/T5/CLIP映射为FLUX2文本编码器。\n"
                "LTX既有顶层状态保持不变；历史blocked报告保留为先前时间点的事实，不代表当前完成状态。\n"
                "本次新编码器替换为0；没有独立证明RLHF中立化，也不声明绝对无过滤。此finalizer没有下载/修改权重或提交GPU任务。\n\n"
                + json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        backend.atomic_text(args.report_prefix.with_suffix(".txt"), text)
    print(json.dumps({"status": report["status"], "report": str(args.report_prefix.with_suffix(".json")),
                      "models": len(updated_manifest), "workflows": len(workflows), "backups": str(backup)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try: main()
    except Exception as error:
        print(f"FINALIZATION BLOCKED: {type(error).__name__}: {error}; winerror={getattr(error,'winerror',None)}", file=sys.stderr)
        sys.exit(1)
