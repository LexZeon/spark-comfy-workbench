"""STAGED V3, CPU-only evidence aggregator for interfaces 21/23/24/25 and Control26.

Importing this module performs no I/O. It cannot submit prompts, start services,
replace weights, change registries/state, or overwrite an existing report.
Large full-file hashing requires an explicitly supplied native core callback.
Do not call build_report until the source/copy/runtime/view evidence is complete.
"""
from __future__ import annotations

from collections import Counter
import types
import ast
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import struct
import uuid

WORKFLOWS = ("21", "23", "24", "25", "26")
SWAP_ROLES = ("gemma3", "mistral3_small", "qwen3vl_32b")
H3_PROMPT = "649df5c8-5fd4-5857-bd37-cd726716dd36"
H3_API = "ac733ba4a795c843453c38551925aed439e722fb49da78ea7e35096cf3dc6dc3"
H3_STAGE = "7aaa7a4c4037953ead850d39ac19f23f6772347f1c6987d5d8a93195e29ad959"
H3_PACING = "5a4b8a3ec88a7c4504f912accc0028c8fdfddd5a032ed27d8852c3f6126ee3cd"
JLC_REVISION = "3de82c9acb8b10ae58451e129845fbc673ecbf52"
UNION_SHA = "516532a885d12ae84bb3c6b24ef4816ac05ffa1c9c7b93476f74652eb0a7a794"
UNION_SIZE = 8232506680
CONTROL26_API_SHA = "0b6eadf138743c6129026bd24ded3e16d8c45d160fdb25971a71f4d13248b5a1"
CONTROL26_UI_SHA = "f649509926c2e5b8fdb67ae5d1649b4d986ffa28b2870564a01e24c1e5758a9f"
CONTROL26_PREVIOUS_API_SHA = "565632c7d560e8fe48242606e1358bc1387c17977c0231460e7014fcfb773854"
CONTROL26_CONTRACT_SHA = "c0786646b30c3424204bbbe9e1ff6fe8cbe88b641c7a53f8a9f32671fd5ca929"
CONTROL26_ADAPTER_SHA = "4cba097c4934fb4013a0c6f712757e35aa25376187b94ecd4bfc77e2c241664d"
JLC_WRAPPER_SHA = "7b37558ba5ace662dc633e21a792024b6a1f281eb93ed2e2eee32851e583ccbe"
FAILED_CONTROL26_PROMPT = "81ae5388-f4b4-5588-9bdd-dc7d37570e41"
CANONICAL_PACING_HELPER_SHA = "12a5aac945c3ace4bb5aa732d8de75762c439535b918d43dcb9dd0e4b2eea76a"
LARGE = 64 * 1024**2


def need(condition, message):
    if not condition:
        raise ValueError(message)


def absolute(value):
    p = Path(value)
    need(p.is_absolute(), "Evidence path must be absolute: " + str(value))
    need(not p.is_symlink(), "Symlink evidence/asset is not accepted: " + str(p))
    return p.resolve()


def same(a, b):
    return str(absolute(a)).casefold() == str(absolute(b)).casefold()


def small_sha(path):
    p = absolute(path)
    need(p.is_file() and p.stat().st_size <= LARGE, "Large hash needs explicit native callback: " + str(p))
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load_json(path):
    return json.loads(absolute(path).read_text(encoding="utf-8-sig"))


def file_ref(ref):
    need(isinstance(ref, dict) and set(("path", "sha256")) <= set(ref), "Pinned file reference required")
    p = absolute(ref["path"])
    need(re.fullmatch(r"[0-9a-f]{64}", str(ref["sha256"])), "Invalid SHA256")
    need(small_sha(p) == ref["sha256"], "Evidence file differs: " + str(p))
    return {"path": str(p), "sha256": ref["sha256"], "size": p.stat().st_size}


def pinned_json(ref):
    pin = file_ref(ref)
    return load_json(pin["path"]), pin


def utc_seconds(value):
    if isinstance(value, (float, int)):
        need(math.isfinite(value), "Nonfinite timestamp")
        return float(value)
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()


def tensor_facts(path):
    """Read only safetensors metadata, never tensors or Torch."""
    p = absolute(path)
    with p.open("rb") as f:
        prefix = f.read(8)
        need(len(prefix) == 8, "Missing safetensors header")
        length = struct.unpack("<Q", prefix)[0]
        need(0 < length <= LARGE, "Unreasonable safetensors header")
        raw = f.read(length)
    need(len(raw) == length, "Incomplete safetensors header")
    h = json.loads(raw); counts = Counter(); sizes = Counter(); embeds = {}; skeleton = {}
    for key, row in h.items():
        if key == "__metadata__":
            continue
        dtype = row["dtype"]; begin, end = row["data_offsets"]
        need(0 <= begin <= end <= p.stat().st_size - 8 - length, "Tensor extends outside asset")
        counts[dtype] += 1; sizes[dtype] += end - begin
        skeleton[key] = {"dtype": dtype, "shape": row["shape"]}
        if key.endswith("embed_tokens.weight") or key.endswith("shared.weight"):
            embeds[key] = row["shape"]
    return {"header_sha256": hashlib.sha256(raw).hexdigest(), "schema_sha256": hashlib.sha256(json.dumps(skeleton, sort_keys=True, separators=(",", ":")).encode()).hexdigest(), "tensor_count": sum(counts.values()),
            "dtype_counts": dict(counts), "dtype_tensor_bytes": dict(sizes), "embedding_shapes": embeds}


class Verifier:
    def __init__(self, native_sha256=None):
        self.native_sha256 = native_sha256; self.hashes = {}

    def asset(self, spec):
        p = absolute(spec["path"]); before = p.stat()
        need(p.is_file() and before.st_size == spec["size"] and spec["size"] > 0, "Missing/incomplete asset: " + str(p))
        key = (str(p).casefold(), before.st_size, before.st_mtime_ns, before.st_ino)
        if key not in self.hashes:
            need(before.st_size <= LARGE or self.native_sha256 is not None, "Explicit native SHA callback required for large asset")
            digest = self.native_sha256(p) if self.native_sha256 else small_sha(p)
            after = p.stat()
            need((before.st_size, before.st_mtime_ns, before.st_ino) == (after.st_size, after.st_mtime_ns, after.st_ino), "Asset changed while hashing")
            self.hashes[key] = digest
        need(self.hashes[key] == spec["sha256"], "Full asset SHA differs: " + str(p))
        return {"path": str(p), "size": spec["size"], "sha256": spec["sha256"], "full_sha_rechecked": True}


def decode_media(path):
    """Full CPU decoding; no GPU/Torch. Called only after real generation."""
    p = absolute(path)
    if p.suffix.lower() == ".png":
        from PIL import Image, ImageStat
        with Image.open(p) as image:
            image.load(); need(image.format == "PNG", "Expected actual PNG")
            need(any(x > 0 for x in ImageStat.Stat(image.convert("RGB")).stddev), "Blank image")
            return {"kind": "image", "width": image.width, "height": image.height, "full_decode": True}
    import av
    import numpy as np
    frames = samples = values = 0; energy = 0.; nonblank = False
    with av.open(str(p)) as container:
        need(len(container.streams.video) == 1, "Expected one video stream")
        stream = container.streams.video[0]; width, height = stream.width, stream.height
        rate = float(stream.average_rate or 0); audio_streams = len(container.streams.audio)
        for frame in container.decode():
            pixels = frame.to_ndarray(format="rgb24") if isinstance(frame, av.VideoFrame) else frame.to_ndarray()
            need(np.isfinite(pixels).all(), "Nonfinite decoded media")
            if isinstance(frame, av.VideoFrame):
                frames += 1; nonblank = nonblank or float(pixels.std()) > 0
            else:
                raw = pixels.astype(np.float64)
                if np.issubdtype(pixels.dtype, np.integer):
                    raw /= max(1, np.iinfo(pixels.dtype).max)
                samples += frame.samples; values += raw.size; energy += float(np.square(raw).sum())
    need(frames and rate > 0 and nonblank, "Video did not completely decode")
    return {"kind": "audio_video" if audio_streams else "video", "width": width, "height": height,
            "frames": frames, "fps": rate, "audio_streams": audio_streams, "audio_samples": samples,
            "audio_rms": math.sqrt(energy / values) if values else 0., "full_decode": True}


def runtime(spec, number, comfy, catalog, swaps, asset_ids, decoder=decode_media):
    refs = {}; docs = {}
    for name in ("ui", "api", "result", "telemetry", "proof", "visual_review"):
        docs[name], refs[name] = pinned_json(spec[name])
    api, result, proof, telemetry, view = (docs[k] for k in ("api", "result", "proof", "telemetry", "visual_review"))
    ui_path = absolute(refs["ui"]["path"]); active = absolute(comfy) / "user/default/workflows/SparkAI"
    need(ui_path.parent == active and ui_path.name.startswith(number + "-"), "UI must be separately published in SparkAI: " + number)
    prompt = result.get("prompt", []); status = result.get("status", {})
    need(status.get("completed") is True and status.get("status_str") == "success" and len(prompt) > 2 and prompt[2] == api, number + " requires exact-API success")
    prompt_id = prompt[1]
    need(prompt_id == spec["expected_prompt_id"] == proof.get("prompt_id") == telemetry.get("prompt_id"), number + " prompt-ID mismatch")
    need(telemetry.get("guard_interrupted") is False, number + " thermal/memory guard interrupted")
    for k in ("api", "result", "telemetry"):
        need(proof.get(k + "_sha256") == refs[k]["sha256"], number + " decode proof does not bind " + k)
    events = status.get("messages", []); starts = [v["timestamp"] / 1000 for k, v in events if k == "execution_start"]
    need(len(starts) == 1, number + " needs exact execution_start")
    sampled = {str(k) for k, v in api.items() if v.get("class_type") in {"SamplerCustomAdvanced", "KSampler", "KSamplerAdvanced"}}
    cached = {str(n) for k, v in events if k == "execution_cached" for n in v.get("nodes", [])}
    need(sampled and not sampled.intersection(cached), number + " sampling was cached")
    need(set(spec["asset_ids"]) <= asset_ids, number + " references an unverified asset")
    bindings = spec["asset_bindings"]; loaded = set()
    for nid, node in api.items():
        for field in ("unet_name", "clip_name", "text_encoder", "ckpt_name", "vae_name", "lora_name", "model_name", "controlnet_name"):
            selection = node.get("inputs", {}).get(field)
            if isinstance(selection, str):
                key = str(nid) + "." + field
                need(key in bindings, number + " unbound model selection: " + key)
                aid = bindings[key]; need(aid in spec["asset_ids"], number + " missing selected asset")
                loaded.add(aid)
    need(loaded == set(spec["asset_ids"]), number + " asset list must exactly cover selected weights")
    modules = []; remote = []; custom = []
    for nid, node in api.items():
        cls = node["class_type"]; need(cls in catalog, number + " class missing from bound object_info: " + cls)
        module = catalog[cls].get("python_module", "")
        need(module, number + " class lacks python_module")
        modules.append({"node": str(nid), "class_type": cls, "python_module": module})
        if module.startswith("comfy_api_nodes"):
            remote.append(str(nid))
        elif module != "nodes" and not module.startswith("comfy_extras."):
            custom.append(module)
    need(not remote, number + " contains explicit remote API nodes")
    need(set(custom) <= set(spec.get("local_custom_module_reviews", {})), number + " custom-module review missing")
    module_reviews = {m: file_ref(spec["local_custom_module_reviews"][m]) for m in set(custom)}
    launch = None
    if number == "21" and spec.get("runtime_provenance") == "reused_exact_api":
        need(spec.get("reuse_explanation") and spec.get("asset_identity_unchanged") is True, "Historical21 needs explicit unchanged asset/API explanation")
    else:
        need(spec.get("runtime_provenance") == "new_after_required_swaps", number + " requires fresh runtime provenance")
        launch_doc, launch_ref = pinned_json(spec["fresh_backend_launch"])
        creation = utc_seconds(launch_doc["actual_created_utc"])
        need(creation <= starts[0] and launch_doc.get("actual_backend_pid") == proof.get("fresh_backend_actual_pid"), number + " launch does not bind runtime process")
        for role in spec["required_swaps"]:
            record = swaps[role]
            need(creation >= record["applied_at"] and starts[0] >= record["applied_at"] and record["record_id"] in launch_doc.get("swap_record_ids", []), number + " runtime predates required swap")
        env = launch_doc.get("child_environment_requested", {})
        need(all(env.get(k) == "1" for k in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_DATASETS_OFFLINE", "HF_HUB_DISABLE_TELEMETRY")), number + " child offline flags missing")
        need(all(env.get(k) == "http://127.0.0.1:9" for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")) and env.get("NO_PROXY") == "127.0.0.1,localhost,::1", number + " child proxy scope differs")
        launch = {**launch_ref, "actual_backend_pid": launch_doc["actual_backend_pid"], "created_utc": launch_doc["actual_created_utc"], "child_environment_requested": env}
    output_root = absolute(comfy) / "output"; possible = set()
    for group in result.get("outputs", {}).values():
        for key in ("images", "videos"):
            for row in group.get(key, []):
                p = (output_root / row.get("subfolder", "") / row["filename"]).resolve()
                need(row.get("type") == "output" and p.is_relative_to(output_root), "Runtime output leaves Comfy output folder")
                possible.add(str(p).casefold())
    media = []; proved = set()
    for row in proof.get("outputs", []):
        p = absolute(row["path"]); key = str(p).casefold()
        need(key in possible and row.get("decode_verified") is True and small_sha(p) == row["sha256"], number + " proof does not bind actual output bytes")
        decoded = decoder(p); expected = spec["expected_media"]
        need(decoded.get("full_decode") is True, number + " complete decode missing")
        for field in ("width", "height", "frames", "fps"):
            if field in expected:
                need(abs(decoded.get(field, -1) - expected[field]) < 1e-6, number + " decoded " + field + " differs")
        if expected.get("audio_required"):
            need(decoded.get("audio_streams", 0) > 0 and decoded.get("audio_samples", 0) > 0 and decoded.get("audio_rms", 0) > 1e-8, number + " complete nonzero audio missing")
        media.append({"path": str(p), "sha256": row["sha256"], "size": p.stat().st_size, **decoded}); proved.add(key)
    need(possible and proved == possible, number + " all saved media must be fully decoded")
    need(view.get("status") == "passed" and view.get("method") == "actual_view" and view.get("reviewer"), number + " actual-view attestation missing")
    viewed_path = view.get("media_path") or view.get("image_path"); viewed_sha = view.get("media_sha256") or view.get("image_sha256")
    need(viewed_path and any(same(m["path"], viewed_path) and m["sha256"] == viewed_sha for m in media), number + " actual view targets different bytes")
    if view.get("view_artifact_path"):
        file_ref({"path": view["view_artifact_path"], "sha256": view["view_artifact_sha256"]})
    return {"status": "generation_passed", "prompt_id": prompt_id, "executed_utc": datetime.fromtimestamp(starts[0], timezone.utc).isoformat(),
            "runtime_provenance": spec["runtime_provenance"], "reuse_explanation": spec.get("reuse_explanation"),
            "historical_input_scope": "Historical input bytes are not newly validated by this report" if spec["runtime_provenance"] == "reused_exact_api" else None,
            "references": refs, "asset_ids": spec["asset_ids"], "asset_bindings": bindings, "media": media,
            "explicit_remote_API_nodes": 0, "module_routing": modules, "local_custom_module_reviews": module_reviews,
            "fresh_backend": launch, "actual_view_scope": view.get("review_scope", "operator_attested_actual_view"),
            "audio_quality_listened": False, "semantic_quality_guarantee": "not_established"}


def verify_canonical_pacing(spec, h3):
    """Re-run only the pinned primary CPU auditor; no fallback summary gate."""
    helper = file_ref(spec["pacing_audit_helper"])
    need(helper["sha256"] == CANONICAL_PACING_HELPER_SHA, "Unreviewed canonical pacing helper")
    evidence, evidence_ref = pinned_json(spec["pacing_audit_input"])
    actual_receipt, receipt_ref = pinned_json(spec["pacing_audit"])
    module = types.ModuleType("unified_canonical_h3_pacing_auditor")
    module.__file__ = helper["path"]
    exec(compile(Path(helper["path"]).read_text(encoding="utf-8"), helper["path"], "exec"), module.__dict__)
    recomputed = module.audit(evidence)
    without_clock = lambda doc: json.dumps({k: v for k, v in doc.items() if k != "created_utc"}, sort_keys=True, separators=(",", ":"), allow_nan=False)
    need(without_clock(recomputed) == without_clock(actual_receipt), "Canonical pacing proof differs from raw-log recomputation")
    need(recomputed.get("status") == "passed_runtime_v2_pacing_coverage" and recomputed.get("prompt_id") == H3_PROMPT and recomputed.get("api_sha256") == H3_API and recomputed.get("pacing_node_sha256") == H3_PACING and recomputed.get("staging_manifest_sha256") == H3_STAGE, "Canonical H3 pacing proof binding differs")
    need(recomputed.get("result_sha256") == h3["references"]["result"]["sha256"] and recomputed.get("completed_native_forwards", 0) >= 25 and recomputed.get("capture_skips") == 0 and recomputed.get("observer_joined_and_exited_each") is True and recomputed.get("fixed_block_rests_each") == 50, "Canonical full-run H3 pacing coverage incomplete")
    need(same(evidence["api"], h3["references"]["api"]["path"]) and same(evidence["result"], h3["references"]["result"]["path"]), "Canonical pacing input targets a different API/result")
    return {"helper": helper, "input": evidence_ref, "receipt": receipt_ref, "recomputed_from_exact_source_log_bytes": True, "outer_telemetry": h3["references"]["telemetry"]}


def verify_control_dynamic_adapter(control, workflow, comfy):
    """Validate the new26 graph, installed adapter and actual scoped diagnostics.

    A log has no native prompt UUID tags. Exact byte-range reproduction is
    paired with an explicit exclusive-interval operator attestation, never
    described as an independent proof of universal runtime isolation.
    """
    contract, contract_ref = pinned_json(control["source_contract"])
    need(contract_ref["sha256"] == CONTROL26_CONTRACT_SHA, "Unreviewed dynamic26 source contract")
    deployment, deployment_ref = pinned_json(control["deployment_receipt"])
    published = deployment.get("workflow", {})
    need(published.get("api_sha256") == CONTROL26_API_SHA and published.get("ui_sha256") == CONTROL26_UI_SHA and published.get("source_contract_sha256") == CONTROL26_CONTRACT_SHA and same(published["source_contract_manifest"], contract_ref["path"]), "26 installation receipt still belongs to the old graph/contract")
    need(workflow["references"]["api"]["sha256"] == contract.get("api_sha256") == CONTROL26_API_SHA and workflow["references"]["ui"]["sha256"] == contract.get("ui_sha256") == CONTROL26_UI_SHA, "26 actual API/UI differs from reviewed dynamic graph")
    staged_api = file_ref({"path": contract["api"], "sha256": CONTROL26_API_SHA})
    api = load_json(workflow["references"]["api"]["path"])
    need(load_json(staged_api["path"]) == api, "26 executed API differs from staged dynamic26")
    old_api, old_ref = pinned_json(contract["previous_api"])
    need(old_ref["sha256"] == CONTROL26_PREVIOUS_API_SHA, "Original26 baseline API changed")
    need(api.get("19") == {"class_type": "SparkAIJLCFlux2DynamicAdapter", "inputs": {"model": ["1", 0], "conditioning": ["18", 0]}}, "Adapter19 must take exactly base1 and stock control18")
    need(api.get("5", {}).get("class_type") == "BasicGuider" and api["5"]["inputs"] == {"model": ["19", 0], "conditioning": ["19", 1]}, "Guider5 must use both adapter19 outputs")
    restored = deepcopy(api); restored.pop("19"); restored["5"]["inputs"] = {"model": ["1", 0], "conditioning": ["18", 0]}
    need(restored == old_api, "Dynamic26 changed an original weight/prompt/seed/step/control parameter beyond19 rewiring")
    installed_path = absolute(comfy) / "custom_nodes/SparkAI_JLCFlux2DynamicAdapter/__init__.py"
    installed = file_ref({"path": str(installed_path), "sha256": CONTROL26_ADAPTER_SHA})
    source = file_ref(contract["dynamic_adapter"]["source"])
    need(source["sha256"] == installed["sha256"], "Installed adapter differs from reviewed source")
    runtime = control["runtime_control"]
    need(runtime.get("status") == "actual_dual_branch_diagnostics_verified" and runtime.get("prompt_id") == workflow["prompt_id"] and runtime.get("api_sha256") == CONTROL26_API_SHA, "26 runtime diagnostics belong to a different API/prompt")
    need(workflow["prompt_id"] != FAILED_CONTROL26_PROMPT, "Previous failed26 cannot certify the dynamic fix")
    uuid.UUID(workflow["prompt_id"])
    need(all(runtime.get(k) is True for k in ("dense_checkpoint", "BF16_side_materialized", "two_active_branches", "two_branch_injection")), "Actual dense BF16 and both control branches still required")
    launch, launch_ref = pinned_json(runtime["fresh_launch"])
    need(same(launch_ref["path"], workflow["fresh_backend"]["path"]) and launch_ref["sha256"] == workflow["fresh_backend"]["sha256"], "26 adapter diagnostics target a different backend launch")
    scope, scope_ref = pinned_json(runtime["scope"]); log_ref = file_ref(runtime["log"])
    need(scope.get("prompt_id") == workflow["prompt_id"] and scope.get("api_sha256") == CONTROL26_API_SHA and scope.get("actual_backend_pid") == launch.get("actual_backend_pid") == workflow["fresh_backend"]["actual_backend_pid"], "26 log scope prompt/API/backend mismatch")
    need(scope.get("exclusive_prompt_interval") is True and isinstance(scope.get("scope_basis"), str) and scope["scope_basis"].strip(), "26 requires explicit exclusive prompt log-scope attribution")
    need(scope.get("log_slice_sha256") == log_ref["sha256"], "26 scoped log SHA changed")
    begin, end = scope.get("start_offset"), scope.get("end_offset")
    need(type(begin) is int and type(end) is int and 0 <= begin < end and end - begin == log_ref["size"], "26 log scope offsets do not match complete slice")
    source_log = absolute(scope["source_log"])
    need(same(source_log, launch["stderr_log"]), "26 log scope is not its actual owned backend log")
    with source_log.open("rb") as stream:
        stream.seek(begin); original = stream.read(end - begin)
    raw = Path(log_ref["path"]).read_bytes()
    need(original == raw and len(raw) == end - begin, "26 log slice differs from declared actual source byte interval")
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", raw.decode("utf-8-sig", errors="strict"))
    need(FAILED_CONTROL26_PROMPT not in text and "Processing interrupted" not in text and "Interrupting prompt" not in text, "26 scope contains a failed/interrupted prompt")
    attached = []
    for line in text.splitlines():
        marker = "[SparkAI JLC DynamicAdapter] "
        if marker in line:
            item = json.loads(line.split(marker, 1)[1]); attached.append(item)
    need(len(attached) == 1, "Exactly one actual adapter19 execution record is required")
    facts = attached[0]
    expected = {"event": "attached", "adapter_version": 1, "shared_base_model": True, "dynamic": True, "known_hooks_removed": 1, "control_branches": 2, "cond_has_hooks": False, "injection_wrappers": 1, "original_control_unchanged": True, "copied_control_hook_migrated": True, "stateless_wrapper": True, "node_source_sha256": CONTROL26_ADAPTER_SHA, "wrapper_source_sha256": JLC_WRAPPER_SHA}
    for key, value in expected.items():
        need(type(facts.get(key)) is type(value) and facts[key] == value, "26 actual adapter invariant differs: " + key)
    declared = runtime.get("dynamic_adapter", {})
    need(declared.get("status") == "actual_dynamic_shared_base_adapter_verified" and all(type(declared.get(k)) is type(v) and declared[k] == v for k, v in expected.items()), "26 adapter summary does not match the actual attached record")
    need(all(declared.get(k) == v for k, v in facts.items()), "26 adapter summary lost or changed actual diagnostics")
    need("Detected dense ControlNet checkpoint representation." in text and re.search(r"Lazily materialized compact side model: [^\n]*dtype=torch\.bfloat16\.", text), "26 scoped dense BF16 model materialization missing")
    need("Explicit non-recursive composition prepared: 2 configured branches, 2 active," in text, "26 scoped two-active-branch execution missing")
    matches = re.findall(r"Non-recursive composed residual injection confirmed at double blocks (.+?) from 2 branches with strengths=(.+?); combined dtype=torch\.bfloat16", text)
    strengths = [api["18"]["inputs"]["strength_1"], api["18"]["inputs"]["strength_2"]]
    need(matches and any(tuple(ast.literal_eval(blocks)) == (0, 2, 4, 6) and list(ast.literal_eval(weights)) == strengths for blocks, weights in matches), "26 actual BF16 dual-branch injection at all four blocks missing")
    base_loads = len(re.findall(r"Model storage policy: fast_disk=True paths=[^\n]*flux2-dev\.safetensors", text))
    need(base_loads <= 1, "26 scoped log still shows repeated base loading/static-delegate symptom")
    result = load_json(workflow["references"]["result"]["path"])
    cached = {str(n) for event, values in result["status"].get("messages", []) if event == "execution_cached" for n in values.get("nodes", [])}
    need("19" not in cached, "26 adapter19 was cached rather than actually executed")
    telemetry = load_json(workflow["references"]["telemetry"]["path"])
    need(telemetry.get("guard_interrupted") is False and ("timed_out" not in telemetry or telemetry["timed_out"] is False) and not telemetry.get("guard_reasons"), "26 guards or timeout indicate an incomplete attempt")
    return {"status": "actual_dynamic_shared_base_adapter_verified", "source_contract": contract_ref, "deployment_receipt": deployment_ref, "previous_api": old_ref, "executed_api": workflow["references"]["api"], "installed_node": installed, "reviewed_node_source": source,
            "runtime_scope": scope_ref, "runtime_log": log_ref, "fresh_launch": launch_ref, "attached_facts": facts, "native_base_load_messages_in_scope": base_loads,
            "two_branch_BF16_injection_at_blocks": [0, 2, 4, 6], "scope_attribution": "Exact source-byte interval plus explicit operator exclusive-prompt attestation; native diagnostics lack per-message UUID tags", "new_runtime_required": True}


def assert_state_preserved(before, after, allowed_task_keys=()):
    need({k: v for k, v in before.items() if k != "tasks"} == {k: v for k, v in after.items() if k != "tasks"}, "Global LTX baseline fields changed")
    need(all(after.get("tasks", {}).get(k) == v for k, v in before.get("tasks", {}).items() if k not in allowed_task_keys), "Unrelated LTX task changed")
    return True


def build_report(spec, *, native_sha256=None, decoder=decode_media):
    need(spec.get("schema_version") == 1 and spec.get("template_only") is False, "Incomplete/template evidence bundle")
    phase1, phase1_ref = pinned_json(spec["phase1_completion_report"])
    need(phase1.get("status") == "generation_passed" and set(("24", "25")) <= set(phase1.get("workflows", {})), "Actual phase1 Aligned completion report is not generation_passed")
    need(phase1["workflows"]["24"].get("prompt_id") == spec["workflows"]["24"]["expected_prompt_id"] and phase1["workflows"]["25"].get("prompt_id") == H3_PROMPT, "Phase1 report binds different runtime IDs")
    need(set(spec["workflows"]) == set(WORKFLOWS), "Exactly interfaces21/23/24/25/26 required")
    catalog, catalog_ref = pinned_json(spec["object_info"]); verifier = Verifier(native_sha256); assets = {}
    for aid, asset in spec["assets"].items():
        row = verifier.asset(asset); row.update({k: asset[k] for k in ("repo", "revision", "remote_path")})
        need(Path(asset["path"]).suffix.lower() != ".safetensors" or asset.get("safetensors") is True, "Safetensors asset must include actual storage/header facts")
        row["provenance"] = file_ref(asset["provenance"])
        if asset.get("source"):
            row["source"] = verifier.asset(asset["source"])
        if asset.get("original_backup"):
            row["original_backup"] = verifier.asset(asset["original_backup"])
        if asset.get("safetensors"):
            row["storage"] = tensor_facts(asset["path"])
            for kind in ("source", "original_backup"):
                if kind in row:
                    row[kind]["storage"] = tensor_facts(row[kind]["path"])
        assets[aid] = row
    swaps = {}; swap_refs = {}
    need(set(spec["encoder_swaps"]) == set(SWAP_ROLES), "Exactly three actual encoder swaps required; UMT5 is retained")
    for role, binding in spec["encoder_swaps"].items():
        records, pin = pinned_json(binding["records"]); records = records if isinstance(records, list) else records.get("records", [])
        found = [r for r in records if r.get("record_id") == binding["record_id"]]
        need(len(found) == 1 and found[0].get("status") == "replaced", "Actual successful swap record missing: " + role)
        record = found[0]; asset = assets[binding["asset_id"]]
        need(same(record["target"], asset["path"]) and same(record["source"], asset["source"]["path"]) and record["source_sha256"] == asset["sha256"] == asset["source"]["sha256"], "Swap asset/source mismatch")
        need(record.get("backup_kind") == "regular" and same(record["backup"], asset["original_backup"]["path"]), "Real original backup missing")
        need(isinstance(record.get("applied_at"), (float, int)) and math.isfinite(record["applied_at"]), "Swap timestamp missing")
        before, after = tensor_facts(asset["original_backup"]["path"]), asset["storage"]
        expected = {"gemma3": [262208, 3840], "mistral3_small": [131072, 5120], "qwen3vl_32b": [151936, 5120]}[role]
        need(expected in after["embedding_shapes"].values(), "Incorrect native encoder embedding geometry: " + role)
        need(before["embedding_shapes"] == after["embedding_shapes"] and before["schema_sha256"] == after["schema_sha256"], "Original/replacement native keys/dtypes/shapes differ")
        need(set(after["dtype_counts"]) <= {"BF16", "F16", "F32", "U8"}, "Quantized encoder storage is outside this deployment")
        swaps[role] = record; swap_refs[role] = pin
    need(len({r["record_id"] for r in swaps.values()}) == 3, "Duplicate swap IDs")
    umt5 = spec["umt5_retained"]; need(umt5["asset_id"] in assets and umt5.get("swap_performed") is False and umt5.get("status") == "retained_native_pretrained_base", "Original academic UMT5 retention must be explicit")
    need(not any(same(r["target"], assets[umt5["asset_id"]]["path"]) for r in swaps.values()), "UMT5 cannot count as a fourth swap")
    need(set(spec["workflows"]["23"]["required_swaps"]) == {"gemma3"} and set(spec["workflows"]["24"]["required_swaps"]) == {"mistral3_small"} and set(spec["workflows"]["25"]["required_swaps"]) == {"qwen3vl_32b"} and set(spec["workflows"]["26"]["required_swaps"]) == {"mistral3_small"}, "Required source/runtime routing changed")
    runtime_reports = {n: runtime(spec["workflows"][n], n, spec["comfy_root"], catalog, swaps, set(assets), decoder) for n in WORKFLOWS}
    if spec["workflows"]["21"]["runtime_provenance"] == "reused_exact_api":
        original_rows = []; original_refs = []
        for ref in spec["workflows"]["21"].get("reused_asset_manifests", []):
            doc, pin = pinned_json(ref); original_refs.append(pin)
            original_rows.extend(doc if isinstance(doc, list) else doc.get("assets", []))
        need(original_rows, "Reused21 needs historical exact-weight manifest receipts")
        for aid in runtime_reports["21"]["asset_ids"]:
            current = assets[aid]
            need(any(row.get("path") and same(row["path"], current["path"]) and row.get("sha256") == current["sha256"] and row.get("size") == current["size"] and row.get("status") in {"downloaded_verified", "verified_existing"} for row in original_rows), "Reused21 asset differs from historical receipt")
        runtime_reports["21"]["historical_asset_manifests"] = original_refs
    canonical_media = {"21": {"width": 1280, "height": 720, "frames": 81, "fps": 16}, "23": {"width": 1024, "height": 576, "frames": 121, "fps": 24, "audio_required": True}, "24": {"width": 1024, "height": 1024}, "25": {"width": 1344, "height": 768, "frames": 124, "fps": 24, "audio_required": True}, "26": {"width": 1024, "height": 1024}}
    for n in WORKFLOWS:
        need(spec["workflows"][n]["expected_media"] == canonical_media[n], "Reviewed default media contract changed: " + n)
    # Bind selected filenames to the verified absolute asset paths after runtime validation.
    for n in WORKFLOWS:
        api = load_json(runtime_reports[n]["references"]["api"]["path"])
        for key, aid in spec["workflows"][n]["asset_bindings"].items():
            node, field = key.split(".", 1)
            need(Path(api[node]["inputs"][field]).name == Path(assets[aid]["path"]).name, "Selected weight name differs from bound asset")
        required_role = {"23": "gemma3", "24": "mistral3_small", "25": "qwen3vl_32b", "26": "mistral3_small"}.get(n)
        if required_role:
            expected_id = spec["encoder_swaps"][required_role]["asset_id"]
            need(expected_id in spec["workflows"][n]["asset_ids"], "Runtime omits its replacement encoder")
            loader = "LTXAVTextEncoderLoader" if n == "23" else "CLIPLoader"
            need(any(v.get("class_type") == loader and v.get("inputs", {}).get("text_encoder" if n == "23" else "clip_name") == Path(assets[expected_id]["path"]).name and (n == "23" or v["inputs"].get("type") == ("minimax" if n == "25" else "flux2")) for v in api.values()), "Wrong actual encoder loader/type: " + n)
    h3 = runtime_reports["25"]; h3spec = spec["workflows"]["25"]
    need(h3["prompt_id"] == H3_PROMPT and h3["references"]["api"]["sha256"] == H3_API, "Only the reviewed current62a H3 run can complete this report")
    stage = file_ref(h3spec["staging_manifest"]); need(stage["sha256"] == H3_STAGE, "H3 reviewed stage changed")
    pacing_ref = verify_canonical_pacing(h3spec, h3)
    control = spec["control26"]; deployment, deployment_ref = pinned_json(control["deployment_receipt"])
    need(deployment.get("status") == "installed_not_generated" and deployment.get("planned_only") is False and deployment.get("file_installation_verified") is True, "26 actual installed receipt is required")
    union = assets[control["union_asset_id"]]; need(union["size"] == UNION_SIZE and union["sha256"] == UNION_SHA, "Wrong Union2602 asset")
    need(same(deployment["model"]["path"], union["path"]) and deployment["model"]["sha256"] == UNION_SHA, "26 install receipt binds different Union weights")
    code = control["code_snapshot"]; code_manifest, code_manifest_ref = pinned_json(code["manifest"])
    need(code["revision"] == code_manifest.get("revision") == JLC_REVISION and len(code["files"]) == len(code_manifest.get("files", [])) == 31, "Pinned JLC31 source snapshot required")
    code_root = absolute(code["installed_root"]); custom_root = absolute(spec["comfy_root"]) / "custom_nodes"
    need(code_root.is_relative_to(custom_root), "JLC code receipts must target the installed custom_nodes tree")
    code_files = [file_ref(row) for row in code["files"]]; need(len({p["path"].casefold() for p in code_files}) == 31, "Duplicate JLC source files")
    official_files = {str(Path(row["path"])): row["sha256"] for row in code_manifest["files"]}
    need(all(absolute(row["path"]).is_relative_to(code_root) and official_files.get(str(absolute(row["path"]).relative_to(code_root))) == row["sha256"] for row in code_files), "Installed JLC files differ from pinned source manifest")
    maps = {name: file_ref(row) for name, row in control["input_maps"].items()}; need(set(maps) == {"pose", "depth"}, "Both actual Pose and Depth control maps required")
    api26 = load_json(runtime_reports["26"]["references"]["api"]["path"])
    orchestration = [v["inputs"] for v in api26.values() if v.get("class_type") == "JLCFlux2ControlNetOrchestrator"]
    need(len(orchestration) == 1 and orchestration[0].get("slot_count") == 2, "26 must run both Union branches")
    for i, semantic in ((1, "pose"), (2, "depth")):
        inputs = orchestration[0]; link = inputs.get("control_image_" + str(i))
        need(isinstance(link, list) and len(link) == 2 and link[1] == 0 and api26[str(link[0])]["class_type"] == "LoadImage", "26 missing actual control image branch")
        image_path = (absolute(spec["comfy_root"]) / "input" / api26[str(link[0])]["inputs"]["image"]).resolve()
        need(same(image_path, maps[semantic]["path"]), "26 branch semantics do not bind selected Pose/Depth map")
        need(inputs.get("strength_" + str(i), 0) > 0 and 0 <= inputs.get("start_percent_" + str(i), -1) < inputs.get("end_percent_" + str(i), -1) <= 1, "26 control branch disabled")
    need(control["base24_api_sha256"] == runtime_reports["24"]["references"]["api"]["sha256"] and control["base24_ui_sha256"] == runtime_reports["24"]["references"]["ui"]["sha256"], "26 must preserve the separately published plain24")
    for n in ("24", "25"):
        need(phase1["workflows"][n].get("api_sha256") == runtime_reports[n]["references"]["api"]["sha256"] and phase1["workflows"][n].get("result_sha256") == runtime_reports[n]["references"]["result"]["sha256"], "Phase1 report does not bind current exact API/result")
    dynamic_adapter = verify_control_dynamic_adapter(control, runtime_reports["26"], spec["comfy_root"])
    gemma, gemma_ref = pinned_json(spec["gemma_integration_state"])
    need(gemma.get("status") == "generation_passed" or gemma.get("tasks", {}).get("gemma3_ltx", {}).get("status") == "generation_passed", "Actual Gemma23 integration state is incomplete")
    native_refs = {k: file_ref(v) for k, v in spec["native_source_evidence"].items()}
    need({"flux2_text_encoder", "h3_text_encoder", "h3_model"} <= set(native_refs), "Native source geometry/precision evidence missing")
    need("layer=[10, 20, 30]" in Path(native_refs["flux2_text_encoder"]["path"]).read_text(encoding="utf-8"), "Native FLUX2 layer contract changed")
    baseline, baseline_ref = pinned_json(spec["ltx_state_baseline"])
    precision_log = file_ref(spec["h3_precision_log"]); text = Path(precision_log["path"]).read_text(encoding="utf-8-sig")
    need("CLIP/text encoder model load device: cuda:0, offload device: cpu, current: cpu, dtype: torch.float16" in text and "model weight dtype torch.bfloat16" in text and "VAE load device: cuda:0, offload device: cpu, dtype: torch.float16" in text, "Observed native H3 TE/main/VAE precision log missing")
    return {"schema_version": 1, "status": "generation_passed", "report_scope": "four_creative_interfaces_plus_control26", "created_utc": datetime.now(timezone.utc).isoformat(),
            "phase1_completion_report": phase1_ref, "gemma_integration_state": gemma_ref, "assets": assets, "actual_encoder_swaps": swaps, "actual_swap_records": swap_refs, "new_encoder_swaps": 3,
            "umt5_retained": deepcopy(umt5), "workflows": runtime_reports, "object_info": catalog_ref,
            "h3_pacing_audit": pacing_ref, "h3_staging_manifest": stage,
            "control26": {"deployment_receipt": deployment_ref, "union_asset_id": control["union_asset_id"], "code_revision": code["revision"], "code_manifest": code_manifest_ref, "installed_code_root": str(code_root), "code_files": code_files, "input_maps": maps, "base24_preserved": True, "dynamic_adapter": dynamic_adapter},
            "native_source_evidence": native_refs, "conditioning_geometry": {"H3_Qwen3VL_embedding_width": 5120, "FLUX2_Mistral_embedding_width": 5120, "FLUX2_feature_layers": [10,20,30], "FLUX2_concatenated_width": 15360, "encoders_interchangeable": False},
            "precision_scope": {"storage": "per-asset actual dtype counts above; not uniformly BF16", "observed_native_H3": {"text_encoder_compute": "FP16", "diffusion_weight_dtype": "BF16", "video_VAE": "FP16", "log": precision_log}, "all_compute_BF16_claim": False},
            "offline_scope": {"explicit_remote_API_nodes": 0, "scope": "bound graph modules plus actual child library/proxy flags where launch evidence exists; custom code receipts retained", "OS_airgapped": False, "all_network_egress_proven_absent": False, "token_filter_percentage": "unknown_not_measured"},
            "neutralization": "author_declared_variants_not_independently_proven", "semantic_fidelity": "observed_samples_only_not_guaranteed",
            "ltx_baseline": {"reference": baseline_ref, "global_fields": {k: v for k, v in baseline.items() if k != "tasks"}, "task_keys": list(baseline.get("tasks", {})), "changed_by_this_module": False},
            "historical_reports_overwritten": False, "weight_mutations": 0, "service_changes": 0, "gpu_submissions": 0, "state_or_registry_writes": 0}


def write_new_report(path, report):
    """Create-only publication: a complete fsynced temp is linked without replacing."""
    p = absolute(path)
    need(p.name.startswith("Unified-Creative-Interfaces-Control26-") and p.suffix == ".json", "Use a NEW protected report namespace")
    need(report.get("schema_version") == 1 and report.get("status") == "generation_passed" and report.get("report_scope") == "four_creative_interfaces_plus_control26" and set(report.get("workflows", {})) == set(WORKFLOWS) and all(v.get("status") == "generation_passed" for v in report["workflows"].values()) and report.get("new_encoder_swaps") == 3, "Refusing incomplete unvalidated report")
    need(not p.exists(), "Refusing existing destination")
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name("." + p.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with tmp.open("x", encoding="utf-8", newline="\n") as f:
            json.dump(report, f, ensure_ascii=False, indent=2); f.write("\n"); f.flush(); os.fsync(f.fileno())
        os.link(tmp, p)  # atomic create-if-absent; never os.replace an old report
    finally:
        if tmp.exists():
            tmp.unlink()
    return {"path": str(p), "sha256": small_sha(p)}
