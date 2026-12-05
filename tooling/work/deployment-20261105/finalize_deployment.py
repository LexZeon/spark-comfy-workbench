"""Finalize this local deployment only after its saved evidence passes every gate.

No HTTP requests, generation, GPU queries, package changes, hardware changes or
shutdown operations occur. Merely importing this module makes no changes.
Run with --check-only for a read-only preflight; otherwise completion is published
last, after backups and all inventory/evidence/guide writes have succeeded.
"""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
from datetime import datetime, timezone, timedelta
import argparse
import collections
import copy
import hashlib
import json
import math
import os
import re
import shutil
import struct
import sys
import uuid

HERE = Path(__file__).resolve().parent
SPARK = Path(str(_spark_root))
COMFY = SPARK / "ComfyUI"
BENCH = SPARK / "Creative-Workbench"
MODELS = (COMFY / "models").resolve()
OUTPUT = (COMFY / "output").resolve()
WORKFLOWS = COMFY / "user/default/workflows/SparkAI"
BACKUPS = BENCH / "backups/deployment-20261105-before"
ARCHIVE = BENCH / "deployments/20261105"
GUIDE_NAME = "三项模型使用指南-20261105.txt"
REPORT_NAME = "Deployment-20261105-report.json"
OLD_SPEED = HERE.parent / "quality-upgrade/video/speed"
OLD_WAN_STEM = "21-快速图片变视频（Wan14B）.api"
EXPECTED_NEW = {
    "Illustrious-XL-v2.0.safetensors",
    "ltx-2.3-22b-dev.safetensors",
    "gemma_3_12B_it.safetensors",
    "ltx_2.3_22b_distilled_1.1_lora_dynamic_fro09_avg_rank_111_bf16.safetensors",
    "ltx-2.3-spatial-upscaler-x2-1.1.safetensors",
}
SPECS = [
    {"number": 21, "api": HERE / "wan/21-Wan22-LightX2V.api.json",
     "result": HERE / "wan/reused-20261024/21-Wan22-LightX2V.api.result.json",
     "original_result": OLD_SPEED / (OLD_WAN_STEM + ".result.json"),
     "telemetry": OLD_SPEED / (OLD_WAN_STEM + ".telemetry.json"),
     "evidence_status": "reused_previous_success", "kind": "video", "audio_required": False},
    {"number": 22, "api": HERE / "illustrious/22-IllustriousXL2.api.json",
     "result": HERE / "illustrious/22-IllustriousXL2.api.result.json",
     "telemetry": HERE / "illustrious/22-IllustriousXL2.api.telemetry.json",
     "evidence_status": "new_success", "kind": "image", "audio_required": False},
    {"number": 23, "api": HERE / "ltx/ltx23-i2v-api.json",
     "result": HERE / "ltx/ltx23-i2v-api.result.json",
     "telemetry": HERE / "ltx/ltx23-i2v-api.telemetry.json",
     "evidence_status": "new_success", "kind": "video", "audio_required": True},
]
INPUT_DIGESTS = {}
MEDIA_DIGESTS = {}
SHA = re.compile(r"^[0-9a-fA-F]{64}$")
QUANT_MARKER = re.compile(r"quant_state|bitsandbytes|gguf|nvfp4|mxfp8|int8_convrot|fp8_scaled|_qdata|weight_scale_inv|quant_map|absmax", re.I)


class GateError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise GateError(message)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest_bytes(value):
    return hashlib.sha256(value).hexdigest()


def read_bytes(path):
    path = Path(path).resolve()
    require(path.is_file(), f"Required evidence is missing: {path}")
    value = path.read_bytes()
    INPUT_DIGESTS[path] = digest_bytes(value)
    return value


def read_json(path):
    try:
        return json.loads(read_bytes(path).decode("utf-8-sig"))
    except (ValueError, UnicodeError) as error:
        raise GateError(f"Invalid JSON evidence: {Path(path).name}") from error


def key(path):
    return str(Path(path).resolve()).casefold()


def positive(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def file_sha(path):
    path = Path(path).resolve()
    if path not in MEDIA_DIGESTS:
        before = path.stat()
        hasher = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                hasher.update(chunk)
        after = path.stat()
        require((before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns),
                f"Output changed while being verified: {path.name}")
        MEDIA_DIGESTS[path] = hasher.hexdigest()
    return MEDIA_DIGESTS[path]


def returned_files(value):
    if isinstance(value, dict):
        if "filename" in value and value.get("type") == "output":
            yield value
        for child in value.values():
            yield from returned_files(child)
    elif isinstance(value, list):
        for child in value:
            yield from returned_files(child)


def media_gate(output, prompt_id, result_path, media_rows, reviews, audio_required=False):
    path = (OUTPUT / output.get("subfolder", "") / output["filename"]).resolve()
    require(path.is_relative_to(OUTPUT) and path.is_file() and path.stat().st_size > 0,
            f"Output is missing or outside ComfyUI/output: {path.name}")
    matches = [row for row in media_rows if key(row.get("path", "")) == key(path) and row.get("prompt_id") == prompt_id]
    require(len(matches) == 1, f"Expected exactly one decode record: {path.name}")
    decoded = matches[0]
    require(decoded.get("decode_verified") is True, f"Decode not verified: {path.name}")
    require(decoded.get("bytes") == path.stat().st_size, f"Decode-record file size differs: {path.name}")
    require(key(decoded.get("history", "")) == key(result_path), f"Decode record refers to a different history: {path.name}")
    extension = path.suffix.lower()
    image = extension in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
    video = extension in {".mp4", ".webm", ".mkv", ".mov", ".avi", ".gif"}
    audio_file = extension in {".wav", ".flac", ".mp3", ".ogg", ".m4a", ".aac", ".opus"}
    require(image or video or audio_file, f"Unsupported output-verification type: {path.name}")
    if image or video:
        require(positive(decoded.get("width")) and positive(decoded.get("height")), f"Invalid decoded dimensions: {path.name}")
    if video:
        require(positive(decoded.get("video_frames")), f"No decoded video frames: {path.name}")
        require(any(row.get("type") == "video" for row in decoded.get("streams", [])), f"No video-stream record: {path.name}")
    has_audio = any(row.get("type") == "audio" for row in decoded.get("streams", []))
    require(not audio_required or has_audio, f"LTX23 audio stream not verified: {path.name}")
    if audio_file or has_audio:
        require(positive(decoded.get("audio_samples")) and positive(decoded.get("normalized_audio_peak"))
                and positive(decoded.get("audio_rms")), f"Audio must decode to nonempty, non-silent finite samples: {path.name}")
    actual_sha = file_sha(path)
    if decoded.get("sha256") is not None:
        require(decoded["sha256"].lower() == actual_sha, f"Decode record hash differs: {path.name}")
    review = None
    if image or video:
        matches = [row for row in reviews if key(row.get("path", "")) == key(path) and row.get("prompt_id") == prompt_id]
        require(len(matches) == 1, f"Expected exactly one visual review: {path.name}")
        review = matches[0]
        require(review.get("review_passed") is True and review.get("sha256", "").lower() == actual_sha,
                f"Visual review is missing, failed, or bound to other bytes: {path.name}")
        require(isinstance(review.get("method"), str) and review["method"].strip()
                and isinstance(review.get("observations"), str) and review["observations"].strip(),
                f"Visual review method/observations are required: {path.name}")
    return {"path": str(path), "size": path.stat().st_size, "sha256": actual_sha,
            "kind": "image" if image else "video" if video else "audio", "decode": decoded,
            "visual_review": review, "audio_decoded_non_silent": has_audio or audio_file,
            "human_audio_listening_claimed": False}


def generation_gate(spec, media_rows, reviews):
    graph, result, telemetry = (read_json(spec[name]) for name in ("api", "result", "telemetry"))
    if "original_result" in spec:
        original_bytes = read_bytes(spec["original_result"])
        require(digest_bytes(original_bytes) == INPUT_DIGESTS[spec["result"].resolve()],
                "Wan21 reused result must be an exact byte copy of its verified Oct24 original")
    prompt = result.get("prompt", [])
    require(len(prompt) >= 3, f"Incomplete saved history for workflow {spec['number']}")
    prompt_id = prompt[1]
    try:
        uuid.UUID(prompt_id)
    except (ValueError, TypeError, AttributeError) as error:
        raise GateError(f"Invalid prompt UUID for workflow {spec['number']}") from error
    require(result.get("status", {}).get("status_str") == "success" and result.get("status", {}).get("completed") is True,
            f"Workflow {spec['number']} has no completed success history")
    require(canonical(prompt[2]) == canonical(graph), f"Workflow {spec['number']} saved API differs from its successful history")
    require(telemetry.get("prompt_id") == prompt_id, f"Workflow {spec['number']} telemetry UUID differs")
    for flag in ("guard_interrupted", "timed_out", "interrupted"):
        require(telemetry.get(flag) is None or telemetry.get(flag) is False,
                f"Workflow {spec['number']} evidence was interrupted or timed out")
    messages = result.get("status", {}).get("messages", [])
    require(not any(name in {"execution_error", "execution_interrupted"} for name, _ in messages),
            f"Workflow {spec['number']} history contains an error/interruption")
    require(positive(telemetry.get("elapsed_seconds")) and isinstance(telemetry.get("readings"), list)
            and telemetry["readings"], f"Workflow {spec['number']} successful monitoring evidence is incomplete")
    successful_times = [data.get("timestamp") for name, data in messages if name == "execution_success"]
    require(successful_times and positive(successful_times[-1]), f"Workflow {spec['number']} lacks an execution-success timestamp")
    execution_time = datetime.fromtimestamp(successful_times[-1] / 1000, timezone.utc)
    evidence_date = execution_time.isoformat()
    if spec["evidence_status"] == "reused_previous_success":
        require(evidence_date.startswith("2026-10-24"), "Wan21 reusable success must be its verified 2026-10-24 run")
    else:
        require(datetime(2026, 11, 5, tzinfo=timezone.utc) <= execution_time <= datetime.now(timezone.utc) + timedelta(minutes=5),
                f"Workflow {spec['number']} requires a real success on/after Nov5, within five minutes of current UTC")
    seen, outputs = set(), []
    for item in returned_files(result.get("outputs", {})):
        output_key = key(OUTPUT / item.get("subfolder", "") / item["filename"])
        if output_key not in seen:
            seen.add(output_key)
            outputs.append(media_gate(item, prompt_id, spec["result"], media_rows, reviews,
                                      audio_required=spec["audio_required"]))
    require(outputs and any(row["kind"] == spec["kind"] for row in outputs),
            f"Workflow {spec['number']} did not save its required {spec['kind']} output")
    return {"workflow_number": spec["number"], "evidence_status": spec["evidence_status"],
            "prompt_id": prompt_id, "evidence_execution_success_utc": evidence_date,
            "api": str(spec["api"]), "api_graph_sha256": digest_bytes(canonical(graph).encode("utf-8")),
            "result": str(spec["result"]), "telemetry": str(spec["telemetry"]),
            "original_reused_result": str(spec["original_result"]) if "original_result" in spec else None,
            "reused_result_byte_copy_verified": "original_result" in spec,
            "guard_interrupted": False, "outputs": outputs,
            "observed_metrics": {name: value for name, value in telemetry.items() if not isinstance(value, (dict, list))},
            "metrics_scope": "Historical machine observation; not current GPU allocation/performance" if spec["number"] == 21 else "This deployment run",
            "_graph": graph}


def check_manifest(record):
    path = Path(record.get("path", "")).resolve()
    require(path.is_relative_to(MODELS) and path.is_file(), f"Model file is missing/outside model directory: {path.name}")
    require(record.get("status") in {"downloaded_verified", "verified_existing"}, f"Model is not SHA-verified: {path.name}")
    require(isinstance(record.get("size"), int) and record["size"] > 0 and path.stat().st_size == record["size"], f"Model size differs: {path.name}")
    require(SHA.fullmatch(str(record.get("sha256", ""))) is not None and record.get("repo") and record.get("revision"),
            f"Model verification/source metadata is incomplete: {path.name}")


def header_precision(path):
    path = Path(path)
    with path.open("rb") as stream:
        first = stream.read(8)
        require(len(first) == 8, f"Invalid safetensors header: {path.name}")
        length = struct.unpack("<Q", first)[0]
        require(0 < length <= min(64 * 1024 * 1024, path.stat().st_size - 8), f"Invalid safetensors header length: {path.name}")
        header = json.loads(stream.read(length))
    tensors = {name: value for name, value in header.items() if name != "__metadata__"}
    dtypes = collections.Counter(value["dtype"] for value in tensors.values())
    # These pinned official files embed SentencePiece bytes, not8-bit weights.
    # The exact tensor name, rank and byte count are checked for each file.
    tokenizer_bytes = {"gemma_3_12B_it.safetensors": 4689074,
                       "umt5_xxl_fp16.safetensors": 4548313}
    serialized_tokenizers = {name: {"dtype": value["dtype"], "shape": value["shape"],
                                    "classification": "serialized_tokenizer_not_model_weight"}
                             for name, value in tensors.items()
                             if path.name in tokenizer_bytes and name == "spiece_model" and value["dtype"] == "U8"
                             and value["shape"] == [tokenizer_bytes[path.name]]
                             and value["data_offsets"][1] - value["data_offsets"][0] == tokenizer_bytes[path.name]}
    weight_dtypes = collections.Counter(value["dtype"] for name, value in tensors.items() if name not in serialized_tokenizers)
    quantized_dtypes = {name: count for name, count in weight_dtypes.items() if name not in {"F16", "BF16", "F32", "F64", "I64", "I32", "I16", "BOOL"}}
    markers = [name for name in header if QUANT_MARKER.search(name)]
    metadata = header.get("__metadata__", {})
    markers += ["metadata:" + name for name, value in metadata.items()
                if QUANT_MARKER.search(name + " " + str(value)) or ("quantization" in name.lower() and str(value).lower() not in {"", "none", "null", "false"})]
    require(not quantized_dtypes and not markers, f"A specified nonquantized model has quantization markers/dtypes: {path.name}")
    if path.name in {"ltx-2.3-22b-dev.safetensors", "ltx_2.3_22b_distilled_1.1_lora_dynamic_fro09_avg_rank_111_bf16.safetensors"}:
        require(dtypes.get("BF16", 0) > 0, f"Expected BF16 LTX main/LoRA weights: {path.name}")
    return {"path": str(path), "tensor_count": len(tensors), "dtype_counts": dict(dtypes),
            "model_tensor_dtype_counts": dict(weight_dtypes), "serialized_tokenizer_tensors": serialized_tokenizers,
            "quantization_markers": [], "inspection": "Safetensors JSON header only; no weight rehash or model loading"}


def model_gate(generations):
    baseline_path = BACKUPS / "Model-manifest.json"
    baseline = read_json(baseline_path if baseline_path.exists() else BENCH / "Model-manifest.json")
    current = read_json(BENCH / "Model-manifest.json")
    illustrious = read_json(HERE / "illustrious/models-manifest.json")
    ltx = read_json(HERE / "ltx/models-manifest.json")  # Mandatory: never invent an unfinished manifest.
    require(isinstance(baseline, list) and len(baseline) == 37, "Expected the preserved 37-asset baseline manifest")
    require(isinstance(current, list) and isinstance(illustrious, list) and isinstance(ltx, list), "Model manifests must be lists")
    additions = illustrious + ltx
    require(len(additions) == 5 and {Path(x["path"]).name for x in additions} == EXPECTED_NEW,
            "Expected exactly the five requested nonquantized Illustrious/LTX assets")
    for record in baseline + current + additions:
        check_manifest(record)
    metadata = read_json(HERE / "illustrious/official-model-metadata.json")
    official = next(x for x in metadata["siblings"] if x["rfilename"] == "Illustrious-XL-v2.0.safetensors")
    require(illustrious[0]["sha256"] == official["lfs"]["sha256"] and illustrious[0]["size"] == official["size"]
            and illustrious[0]["revision"] == metadata["sha"], "Illustrious manifest differs from its official pinned metadata")
    plan = read_json(HERE / "ltx/download-plan.json")
    for record in ltx:
        expected = next((x for x in plan if key(x["path"]) == key(record["path"])), None)
        require(expected and all(record.get(field) == expected.get(field) for field in ("size", "sha256", "repo", "revision")),
                f"LTX manifest differs from its official pinned download plan: {Path(record['path']).name}")
    merged = {key(row["path"]): copy.deepcopy(row) for row in baseline}
    require(len(merged) == 37, "Baseline manifest contains duplicate paths")
    for record in additions:
        require(key(record["path"]) not in merged, "A new asset unexpectedly replaces an old asset")
        merged[key(record["path"])] = copy.deepcopy(record)
    require(len(merged) == 42, "Merged verified inventory must contain exactly 42 assets")
    for record in current:
        expected = merged.get(key(record["path"]))
        require(expected and all(record.get(field) == expected.get(field) for field in ("size", "sha256", "repo", "revision")),
                "Current model inventory changed outside this deployment; do not overwrite it")
    referenced = set()
    for generation in generations:
        for node in generation["_graph"].values():
            for value in node.get("inputs", {}).values():
                if isinstance(value, str) and value.lower().endswith(".safetensors"):
                    referenced.add(Path(value.replace("\\", "/")).name.casefold())
    precision = []
    inspected = {key(row["path"]): row for row in additions}
    for name in referenced:
        matches = [row for row in merged.values() if Path(row["path"]).name.casefold() == name]
        require(len(matches) == 1, f"Referenced model is missing or ambiguous in verified inventory: {name}")
        inspected[key(matches[0]["path"])] = matches[0]
    for record in inspected.values():
        precision.append(header_precision(record["path"]))
    return sorted(merged.values(), key=lambda x: key(x["path"])), additions, precision


def interrupted_attempts():
    paths = [HERE / "wan/thermal-first-attempt/telemetry.json", HERE / "wan/21-Wan22-LightX2V.api.telemetry.json"]
    attempts = []
    for path in paths:
        telemetry = read_json(path)
        require(telemetry.get("guard_interrupted") is True, "Expected the two honestly recorded additional Wan21 guard interruptions")
        attempts.append({"telemetry": str(path), "prompt_id": telemetry.get("prompt_id"),
                         "status": "guard_interrupted_not_a_success", "counts_as_success": False,
                         "observed_device_max_temperature_C": max((row.get("temperature_C", 0) for row in telemetry.get("readings", [])), default=None),
                         "metric_scope": "Whole-device readings may include other concurrent project activity; not an isolated performance benchmark"})
    require(len({row["prompt_id"] for row in attempts}) == 2, "Wan21 interruption records must refer to two distinct attempts")
    return attempts


def workflow_inventory():
    files = sorted(WORKFLOWS.glob("*.json"))
    require(len(files) == 23, "Expected exactly 23 published SparkAI workflow files")
    numbers, old_identities, new_identities, entries = [], [], [], []
    old_identity_sources = collections.defaultdict(list)
    for path in files:
        match = re.match(r"^(\d{2})-", path.name)
        require(match is not None, f"Unexpected workflow filename in SparkAI: {path.name}")
        number = int(match[1]); numbers.append(number)
        graph = read_json(path)
        identities = new_identities if number in {21, 22, 23} else old_identities
        if graph.get("id"):
            identities.append(graph["id"])
            if number <= 20:
                old_identity_sources[graph["id"]].append({"workflow": path.name, "scope": "workflow"})
        identities.extend(x["id"] for x in graph.get("definitions", {}).get("subgraphs", []))
        if number <= 20:
            for subgraph in graph.get("definitions", {}).get("subgraphs", []):
                old_identity_sources[subgraph["id"]].append({"workflow": path.name, "scope": "subgraph"})
        if number in {21, 22, 23}:
            require(path.stem.endswith("（无审）"), f"New workflow label suffix differs: {path.name}")
        entries.append({"number": number, "name": path.stem, "path": str(path), "sha256": INPUT_DIGESTS[path.resolve()]})
    require(sorted(numbers) == list(range(1, 24)), "Workflow numbers must be unique from 01 through 23")
    require(len(new_identities) == len(set(new_identities)) and not set(new_identities).intersection(old_identities),
            "New workflow/subgraph UUIDs collide with each other or existing workflows")
    preserved_collisions = [{"id": identifier, "occurrences": locations, "status": "preserved_existing_01_to_20_unchanged"}
                            for identifier, locations in old_identity_sources.items() if len(locations) > 1]
    return entries, preserved_collisions


def verify_inputs_unchanged():
    for path, expected in INPUT_DIGESTS.items():
        require(path.is_file() and digest_bytes(path.read_bytes()) == expected, f"Evidence changed during finalization: {path.name}")


def atomic_bytes(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".pending-" + uuid.uuid4().hex)
    with temporary.open("xb") as stream:
        stream.write(value); stream.flush(); os.fsync(stream.fileno())
    os.replace(temporary, path)


def atomic_json(path, value):
    atomic_bytes(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8"))


def backup_once(path):
    destination = BACKUPS / path.name
    if not destination.exists():
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as stream:
            stream.write(path.read_bytes()); stream.flush(); os.fsync(stream.fileno())


def main(check_only=False):
    # All prerequisites and gates are read before any directory, backup or output is written.
    media = read_json(HERE / "Media-verification.json")
    visual = read_json(HERE / "Visual-review.json")
    require(isinstance(media, list) and isinstance(visual, dict) and isinstance(visual.get("entries"), list),
            "Media must be a list and Visual-review must contain an entries list")
    generations = [generation_gate(spec, media, visual["entries"]) for spec in SPECS]
    attempts = interrupted_attempts()
    models, additions, precision = model_gate(generations)
    workflows, old_uuid_collisions = workflow_inventory()
    inventory = read_json(BENCH / "Installed-software.json")
    old_readme = read_bytes(BENCH / "README.txt").decode("utf-8-sig")
    guide_template = read_bytes(HERE / "Deployment-20261105-guide.txt").decode("utf-8-sig")
    now = datetime.now(timezone.utc).isoformat()
    guide = (guide_template.replace("{{STATUS_LINE}}", "部署完成；证据门禁已通过。")
             .replace("{{MODEL_COUNT}}", str(len(models))).replace("{{WORKFLOW_COUNT}}", str(len(workflows)))
             .replace("{{COMPLETED_AT_UTC}}", now))
    require("{{" not in guide, "An unfilled guide placeholder remains")
    new_runs = [row for row in generations if row["evidence_status"] == "new_success"]
    for generation in generations:
        del generation["_graph"]
    guide_path = BENCH / GUIDE_NAME
    report = {"status": "complete", "completed_at_utc": now,
              "scope": "2026-11-05: Wan21 previous identical-API success reused; Illustrious22 and nonquantized LTX23 newly validated",
              "total_unique_model_assets": len(models), "total_model_bytes": sum(x["size"] for x in models),
              "preserved_previous_assets": 37, "new_asset_count": len(additions), "new_asset_bytes": sum(x["size"] for x in additions),
              "published_workflow_count": len(workflows), "new_success_count": 2, "reused_previous_success_count": 1,
              "hardware_settings_changed_by_finalizer": False, "gpu_tasks_submitted_by_finalizer": 0,
              "quantization_scope": "Only the three requested families use specified nonquantized weights; all 37 previous assets, including quantized models, are retained.",
              "weight_verification": "Prior official full SHA256 receipts + current sizes + header inspection; weights are not rehashed here.",
              "new_completed_run_max_temperature_C": max(row["observed_metrics"].get("max_temperature_C", 0) for row in new_runs),
              "audio_validation": "LTX audio fully decoded and non-silent; no human listening or artistic-audio-quality claim.",
              "visual_validation": "Hash-bound human image inspection and representative video-frame inspection recorded by root.",
              "wan21_additional_attempts": attempts, "wan21_current_load_context": "User stated concurrent work in other projects contributed to thermal guard stops; other projects were not interrupted. Old timing/resources are historical observations, not current hardware measurements.",
              "model_precision_headers": precision, "generations": generations, "workflows": workflows,
              "preserved_existing_uuid_collisions": old_uuid_collisions,
              "guide": str(guide_path), "backup_directory": str(BACKUPS), "evidence_directory": str(ARCHIVE)}
    inventory.update(ModelCount=len(models), ModelBytes=report["total_model_bytes"], UserWorkflowCount=len(workflows),
                     ValidationStatus="Complete: Nov5 deployment gates passed; 22/23 new successes, 21 identical-API Oct24 success reused with fresh media/visual checks.",
                     Deployment20261105Report=str(BENCH / REPORT_NAME), Deployment20261105Guide=str(guide_path),
                     Deployment20261105CompletedAtUTC=now)
    families = list(inventory.get("ModelFamilies", []))
    for family in ("Illustrious XL v2.0-STABLE (nonquantized FP16 / BF16 VAE)", "LTX-2.3 22B BF16 / nonquantized Gemma / BF16 distilled LoRA"):
        if family not in families:
            families.append(family)
    inventory["ModelFamilies"] = families
    marker = "\n\n2026-11-05 三项部署\n"
    end_marker = "部署索引结束（2026-11-05）\n"
    deployment_section = marker + (
        f"当前核验清单：{len(models)} 个模型资产、{len(workflows)} 个中文工作流。旧资产完整保留。\n"
        "21：上传图片，用 Wan14B FP16 + LightX2V 生成无声短视频；复用相同 API 的 2026-10-24 成功证据，本次两次额外验证被软件温控护栏中断。\n"
        "22：Illustrious XL v2.0-STABLE 二次元插画；官方非量化 FP16 主模型/文本编码器，内置 BF16 VAE。\n"
        "23：上传图片，用 LTX2.3 BF16 + 非量化 Gemma + BF16 蒸馏 LoRA 生成有声视频；蒸馏不等于量化。\n"
        f"用法、验证范围和示例提示见 {GUIDE_NAME}；完整完成证据见 {REPORT_NAME}。\n") + end_marker
    if marker in old_readme:
        start = old_readme.index(marker)
        end = old_readme.find(end_marker, start)
        require(end >= 0, "Existing deployment README section has no end marker; preserve it for manual review")
        readme = old_readme[:start] + deployment_section + old_readme[end + len(end_marker):]
    else:
        readme = old_readme.rstrip() + deployment_section
    verify_inputs_unchanged()
    if check_only:
        print(json.dumps({"status": "all_gates_passed_check_only", "model_assets": len(models), "workflows": len(workflows),
                          "new_successes": 2, "reused_previous_successes": 1, "writes": 0}, ensure_ascii=False))
        return
    for name in ("Installed-software.json", "Model-manifest.json", "README.txt"):
        backup_once(BENCH / name)
    evidence = [(spec[field], Path(str(spec["number"])) / spec[field].name)
                for spec in SPECS for field in ("api", "result", "telemetry")]
    evidence += [(HERE / name, Path(name)) for name in ("Media-verification.json", "Visual-review.json")]
    evidence += [(HERE / folder / "models-manifest.json", Path(folder) / "models-manifest.json") for folder in ("illustrious", "ltx")]
    evidence += [(Path(row["path"]), Path("workflows") / Path(row["path"]).name)
                 for row in workflows if row["number"] in {21, 22, 23}]
    evidence += [(spec["original_result"], Path("21-original-20261024") / spec["original_result"].name)
                 for spec in SPECS if "original_result" in spec]
    for relative in ("thermal-validation-policy.json", "illustrious/provenance.json", "illustrious/official-model-metadata.json",
                     "illustrious/official-model-card.md", "illustrious/checkpoint-inspection.json", "ltx/source-records.json", "ltx/download-plan.json"):
        source = HERE / relative
        if source.is_file():
            evidence.append((source, Path(relative)))
    for attempt in attempts:
        source = Path(attempt["telemetry"])
        evidence.append((source, Path("21-additional-interrupted-attempts") / (source.parent.name + "-" + source.name)))
    for source, relative in evidence:
        value = source.read_bytes()
        expected = INPUT_DIGESTS.get(source.resolve())
        require(expected is None or digest_bytes(value) == expected, f"Evidence changed during archival: {source.name}")
        atomic_bytes(ARCHIVE / relative, value)
    atomic_json(ARCHIVE / "Model-precision-headers.json", precision)
    atomic_json(ARCHIVE / "Published-workflows.json", workflows)
    atomic_bytes(guide_path, guide.encode("utf-8"))
    verify_inputs_unchanged()  # Recheck receipts/current APIs before inventory publication.
    atomic_json(BENCH / "Model-manifest.json", models)
    atomic_json(BENCH / "Installed-software.json", inventory)
    atomic_bytes(BENCH / "README.txt", readme.encode("utf-8"))
    mutable_inventory_files = {(BENCH / name).resolve() for name in ("Model-manifest.json", "Installed-software.json", "README.txt")}
    report["evidence_files"] = [{"path": str(path), "sha256": sha} for path, sha in sorted(INPUT_DIGESTS.items(), key=lambda x: str(x[0]))
                                if path not in mutable_inventory_files]
    report["backup_files"] = [{"path": str(BACKUPS / name), "sha256": digest_bytes((BACKUPS / name).read_bytes())}
                              for name in ("Model-manifest.json", "Installed-software.json", "README.txt")]
    atomic_json(BENCH / REPORT_NAME, report)  # COMPLETE is the final atomic publication.
    print(json.dumps({"status": "complete", "report": str(BENCH / REPORT_NAME), "guide": str(guide_path),
                      "model_assets": len(models), "workflows": len(workflows)}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true", help="Validate all gates without writing any files")
    arguments = parser.parse_args()
    try:
        main(check_only=arguments.check_only)
    except (GateError, OSError, KeyError, TypeError, ValueError, StopIteration) as error:
        print(f"Not finalized: {error}", file=sys.stderr)
        raise SystemExit(1)
