"""Mergeable FLUX.2-dev component. Importing it does not scan, download or write.

Flux2Deploy receives the host module namespace containing atomic_json,
exclusive_lock and apply_plan. The final monolithic backend embeds this block;
it must not import this staging component as a second user-script dependency.
Alignment labels are user provenance declarations, never inferred from configs.
The separate Gemma/LTX raw artifact is not a FLUX-compatible encoder framework.
"""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

import hashlib as flux_hashlib
import json as flux_json
import math as flux_math
import os as flux_os
import re as flux_re
import shutil as flux_shutil
import struct as flux_struct
import time as flux_time
import uuid as flux_uuid
from pathlib import Path as FluxPath
from datetime import datetime as FluxDatetime, timezone as FluxTimezone
from urllib import request as flux_request, parse as flux_parse
from concurrent.futures import ThreadPoolExecutor as FluxPool
import subprocess as flux_subprocess


class FluxBlocked(RuntimeError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Flux2Deploy:
    VERSION = 2
    REPO = "black-forest-labs/FLUX.2-dev"
    TITLE = "24-顶级写实生图（FLUX.2-Dev）（无损无审）"
    PINNED_REVISION = "26afe3a78bb242c0a8bb181dcc8937bb16e5c66c"
    PINNED_ARTIFACTS = {
        "flux2-dev.safetensors": {"size": 64446596128, "sha256": "6159a3f19f829c8e84ba6e9996b7afaf7c0a5f3428677f5b37445778a320d275"},
        "ae.safetensors": {"size": 336211292, "sha256": "868fe7b343cc8f3a19dbcfcafbc3d5f888802be3f89bd81b65b3621a066ce8f3"}}

    PHASES = ("authorized_download", "weights_verified", "encoders_mapped", "workflow_installed", "generated_verified")
    ALIASES = {"mistral3_small": "mistral_3_small_flux2_bf16.safetensors"}
    LOCAL = {"mistral3_small": ("text_encoders/mistral_3_small_flux2_bf16.safetensors", 35584897447, "7d79902f60b1aeb3a6de2cfad02f4367b5e300a1387de3d03ac717cfa3df117c"),
             "vae": ("vae/flux2-vae.safetensors", 336213556, "d64f3a68e1cc4f9f4e29b6e0da38a0204fe9a49f2d4053f0ec1fa1ca02f9c4b5")}
    QUANT = flux_re.compile(r"comfy_quant|quant_state|bitsandbytes|gguf|nvfp4|mxfp8|int8_convrot|fp8_scaled|_qdata|weight_scale_inv|absmax", flux_re.I)

    def __init__(self, backend, comfy_root, state_path, work_dir, cache_dir=None, comfy_url="http://127.0.0.1:8188"):
        self.backend = backend
        self.comfy = FluxPath(comfy_root).resolve()
        self.models = self.comfy / "models"
        self.state = FluxPath(state_path).resolve() if state_path else None
        self.work = FluxPath(work_dir).resolve()
        self.vae_name = "flux2-vae.safetensors"
        self.cache = FluxPath(cache_dir).resolve() if cache_dir else self.models.parent.parent / "install-cache/flux2-dev"
        parsed = flux_parse.urlparse(comfy_url)
        self.need(parsed.scheme in {"http", "https"} and parsed.hostname in {"localhost", "127.0.0.1", "::1"} and not parsed.username,
                  "Comfy validation URL must be local and contain no credentials.")
        self.url, self.execute, self.run_id = comfy_url.rstrip("/"), False, None
        self.flags, self.hashes = dict.fromkeys(self.PHASES, False), {}

    @staticmethod
    def need(value, message, status="blocked_compatibility"):
        if not value:
            raise FluxBlocked(status, message)

    @staticmethod
    def now():
        return FluxDatetime.now(FluxTimezone.utc).isoformat()

    @staticmethod
    def read_json(path):
        return flux_json.loads(FluxPath(path).read_text(encoding="utf-8-sig"))

    @staticmethod
    def canonical(value):
        return flux_json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)

    def host(self, name, *args, **kwargs):
        function = self.backend.get(name) if isinstance(self.backend, dict) else getattr(self.backend, name, None)
        self.need(callable(function), "Host backend is missing helper: " + name)
        return function(*args, **kwargs)

    def sha(self, path):
        path = FluxPath(path).resolve(); before = path.stat()
        signature = (str(path), before.st_size, before.st_mtime_ns, before.st_ctime_ns)
        if signature not in self.hashes:
            digest = flux_hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(8 * 1024**2), b""):
                    digest.update(block)
            after = path.stat()
            self.need((before.st_size, before.st_mtime_ns, before.st_ctime_ns) == (after.st_size, after.st_mtime_ns, after.st_ctime_ns), "File changed during SHA256 verification.")
            self.hashes[signature] = digest.hexdigest()
        return self.hashes[signature]

    @staticmethod
    def field(value, name, default=None):
        return value.get(name, default) if isinstance(value, dict) else getattr(value, name, default)

    def append(self, name, value):
        if not self.execute:
            return
        self.work.mkdir(parents=True, exist_ok=True)
        path = self.work / name
        with self.host("exclusive_lock", str(path) + ".lock"):
            with path.open("a", encoding="utf-8") as stream:
                stream.write(self.canonical(value) + "\n"); stream.flush(); flux_os.fsync(stream.fileno())

    def event(self, status, **details):
        if status in self.flags:
            self.flags[status] = True
        record = {"task": "flux2_dev", "task_id": self.run_id, "status": status, "time_utc": self.now(), **self.flags, **details}
        if self.execute:
            if self.state is not None:
                self.state.parent.mkdir(parents=True, exist_ok=True)
                with self.host("exclusive_lock", str(self.state) + ".lock"):
                    state = self.read_json(self.state) if self.state.exists() else {}
                    self.need(isinstance(state, dict) and isinstance(state.get("tasks", {}), dict), "Existing validation state is not an object.")
                    tasks = state.setdefault("tasks", {})
                    tasks["flux2_dev"] = {**tasks.get("flux2_dev", {}), **record}
                    self.host("atomic_json", self.state, state)  # Preserve every LTX/global field.
            self.append("FLUX2-dev.telemetry.jsonl", record)
            self.append("FLUX2-dev.task-manifest.jsonl", record)
        return record

    def header(self, path, role):
        path = FluxPath(path)
        header, _ = self.host("tensor_header", path)
        tensors = {k: v for k, v in header.items() if k != "__metadata__"}
        for name, value in header.get("__metadata__", {}).items():
            self.need(not self.QUANT.search(name + " " + str(value)), "Quantization metadata is not accepted.")
            if "quantization" in name.lower():
                self.need(str(value).lower() in {"", "none", "null", "false"}, "Quantization metadata is not accepted.")
        widths = {"BF16": 2, "F16": 2, "F32": 4, "I64": 8, "I32": 4, "BOOL": 1, "U8": 1}
        for name, tensor in tensors.items():
            dtype, shape, offsets = tensor["dtype"], tensor["shape"], tensor["data_offsets"]
            self.need(not self.QUANT.search(name) and dtype in widths, "Quantized/unsupported safetensors tensor.")
            if dtype == "U8":
                self.need(role == "mistral3_small" and name == "tekken_model", "Only the serialized Mistral tekken tokenizer may use U8; U8 weights are rejected.")
            if role == "mistral3_small" and name != "tekken_model":
                self.need(dtype == "BF16", "FLUX2 Mistral encoder weights must be genuine nonquantized BF16.")
            if role == "flux" and name.endswith((".weight", ".bias")):
                self.need(dtype in {"BF16", "F16"}, "FLUX transformer weights must remain original BF16/F16.")
        shape = lambda name: tensors.get(name, {}).get("shape")
        if role == "mistral3_small":
            self.need(shape("model.embed_tokens.weight") == [131072, 5120] and shape("model.norm.weight") == [5120]
                      and shape("model.layers.0.self_attn.q_proj.weight") == [4096, 5120] and "tekken_model" in tensors,
                      "Expected native FLUX2 Mistral3-Small geometry; T5/CLIP/Gemma cannot replace it.")
            layers = {int(m[1]) for name in tensors if (m := flux_re.match(r"model\.layers\.(\d+)\.", name))}
            self.need(layers == set(range(30)), "Expected the compatible30-layer pruned Mistral encoder and native10/20/30 hidden feature selection.")
        elif role == "flux":
            self.need(shape("img_in.weight") == [6144, 128] and shape("txt_in.weight") == [6144, 15360]
                      and shape("guidance_in.in_layer.weight") == [6144, 256], "Checkpoint is not native full FLUX.2-dev; FP8 mixed and FLUX1 are not accepted.")
        elif role == "vae":
            self.need(shape("decoder.conv_in.weight") == [512, 32, 3, 3] and shape("decoder.conv_out.weight") == [3, 128, 3, 3], "Expected FLUX2 internal32-channel VAE, packed to native128-channel latents; F32 original bytes stay unchanged.")
        return {"role": role, "tensor_count": len(tensors), "dtypes": sorted({v["dtype"] for v in tensors.values()}), "shape_check": "passed"}

    def local_receipt(self, role):
        relative, size, sha = self.LOCAL[role]
        path = self.models / relative
        manifest_path = self.comfy.parent / "Creative-Workbench/Model-manifest.json"
        if not path.is_file() or not manifest_path.is_file(): return None
        receipts = self.read_json(manifest_path)
        row = next((x for x in receipts if str(FluxPath(x.get("path", "")).resolve()).casefold() == str(path.resolve()).casefold()), None)
        if not row or row.get("sha256") != sha or row.get("size") != size or row.get("status") not in {"downloaded_verified", "verified_existing"}: return None
        self.need(path.stat().st_size == size, "Existing verified FLUX2 asset size has changed.")
        return {"path": str(path), "sha256": sha, "size": size, "declared_variant": "original", "provenance_receipt": str(manifest_path), "current_full_sha_rechecked": False}

    def tokenizer_sha(self, path):
        with FluxPath(path).open("rb") as stream:
            length = flux_struct.unpack("<Q", stream.read(8))[0]; header = flux_json.loads(stream.read(length))
            begin, end = header["tekken_model"]["data_offsets"]
            stream.seek(8 + length + begin)
            digest = flux_hashlib.sha256(); remaining = end - begin
            while remaining:
                block = stream.read(min(1024**2, remaining)); self.need(block, "Incomplete tokenizer tensor.")
                digest.update(block); remaining -= len(block)
        return digest.hexdigest()

    def encoders(self, manifest_path):
        baseline = self.local_receipt("mistral3_small")
        manifest = self.read_json(manifest_path) if manifest_path else {"mistral3_small": baseline}
        entries = {}
        for role, alias in self.ALIASES.items():
            row = manifest.get(role) or {}; source = FluxPath(row.get("path", "")).expanduser()
            self.need(source.is_absolute() and source.is_file() and source.suffix.lower() == ".safetensors", "Manifest must explicitly name each existing local safetensors encoder.")
            source = source.resolve()
            self.need(row.get("declared_variant") in {"original", "base", "abliterated"}, "Encoder provenance must be explicitly declared; original is never relabelled as base/abliterated.")
            expected = row.get("sha256", "").lower()
            self.need(flux_re.fullmatch(r"[0-9a-f]{64}", expected), "Local encoder requires an explicit source SHA256.")
            inspection = self.header(source, role)
            tokenizer_hash = self.tokenizer_sha(source)
            self.need(baseline is not None, "An independently verified native Mistral baseline is required to check tokenizer compatibility.")
            self.need(tokenizer_hash == self.tokenizer_sha(baseline["path"]), "Custom Mistral tokenizer does not match the verified native FLUX2 mapping.")
            reference = self.host("tensor_header", FluxPath(baseline["path"]))[0]
            candidate = self.host("tensor_header", source)[0]
            geometry = lambda h: {k: (v["dtype"], v["shape"]) for k, v in h.items() if k != "__metadata__"}
            self.need(geometry(candidate) == geometry(reference), "Custom Mistral must match every native key, dtype and shape; geometry alone is insufficient.")
            entries[role] = {"source": str(source), "path": str(self.models / "text_encoders" / alias), "sha256": expected,
                             "size": source.stat().st_size, "declared_variant": row["declared_variant"],
                             "alignment_verified_from_weights": False, "current_full_sha_rechecked": False,
                             "tokenizer_sha256": tokenizer_hash, "inspection": inspection}
        return entries

    def official(self, api, revision="main"):
        info = api.model_info(self.REPO, revision=revision, files_metadata=True)
        commit = self.field(info, "sha", "")
        self.need(flux_re.fullmatch(r"[0-9a-fA-F]{40,64}", commit), "HF metadata did not resolve an immutable commit.")
        if flux_re.fullmatch(r"[0-9a-fA-F]{40,64}", revision):
            self.need(commit.lower() == revision.lower(), "HF metadata resolved a different immutable commit.")
        files = {self.field(row, "rfilename"): row for row in self.field(info, "siblings", [])}
        primary = "flux2-dev.safetensors" if "flux2-dev.safetensors" in files else None
        self.need(primary and "ae.safetensors" in files, "Official repo lacks an unambiguous allowlisted original transformer/VAE.")
        result = []
        for name, target, role in ((primary, "diffusion_models/flux2-dev.safetensors", "flux"), ("ae.safetensors", "vae/flux2-ae-original.safetensors", "vae")):
            lfs = self.field(files[name], "lfs", {}) or {}; sha = self.field(lfs, "sha256", "")
            size = self.field(files[name], "size") or self.field(lfs, "size")
            self.need(flux_re.fullmatch(r"[0-9a-fA-F]{64}", sha) and isinstance(size, int) and size > 0, "Official LFS SHA256/size is missing.")
            if commit == self.PINNED_REVISION:
                self.need({"size": size, "sha256": sha.lower()} == self.PINNED_ARTIFACTS[name], "Pinned official metadata differs from the reviewed provenance.")
            result.append({"repo": self.REPO, "revision": commit, "remote_path": name, "sha256": sha.lower(), "size": size,
                           "path": str(self.models / target), "role": role})
        return result

    def sweep(self, plan_path, encoders, quiescent=False, execute=False):
        if not plan_path:
            return []
        entries = self.read_json(plan_path)
        if isinstance(entries, dict): entries = entries.get("entries")
        self.need(isinstance(entries, list) and entries, "Sweep plan must contain explicit entries.")
        expected = {str(FluxPath(e["path"]).resolve()).casefold(): e for e in encoders.values()}
        for entry in entries:
            target = str(FluxPath(entry["target"]).resolve()).casefold(); source = FluxPath(entry["source"]).resolve()
            row = expected.get(target)
            self.need(row and source == FluxPath(row["source"]) and entry.get("expected_source_sha256", "").lower() == row["sha256"], "Sweep plan may target only these explicit encoder aliases and exact sources.")
            self.need(entry.get("architecture") == "mistral3_small", "Sweep plan architecture must be exactly mistral3_small; decoder families are not interchangeable.")
            self.need(entry.get("expected_target_sha256"), "Sweep replacement must explicitly bind the old target SHA256.")
        if execute:
            roots = [self.models.resolve()] + [FluxPath(e["source"]).parent.resolve() for e in encoders.values()]
            return self.host("apply_plan", entries, roots, self.work / "FLUX2-dev.sweep.jsonl", quiescent=quiescent, urls=(self.url,))
        return entries

    def install_bytes(self, source, target, expected, size):
        source, target = FluxPath(source), FluxPath(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        with self.host("exclusive_lock", str(target) + ".flux2.lock"):
            if target.is_symlink() and not target.exists():
                raise FluxBlocked("blocked_conflict", "Dangling target link will not be overwritten.")
            if target.exists():
                self.need(target.stat().st_size == size and self.sha(target) == expected, "Existing target differs; an explicit verified sweep plan and quiescence are required.", "blocked_conflict")
                return "reused_verified"
            temporary = target.with_name("." + target.name + ".stage-" + flux_uuid.uuid4().hex)
            try:
                with source.open("rb") as incoming, temporary.open("xb") as outgoing:
                    flux_shutil.copyfileobj(incoming, outgoing, 8 * 1024**2); outgoing.flush(); flux_os.fsync(outgoing.fileno())
                self.need(temporary.stat().st_size == size and self.sha(temporary) == expected, "Staged copy failed SHA256/size verification.")
                self.need(not target.exists() and not target.is_symlink(), "Target appeared while staging; refusing overwrite.", "blocked_conflict")
                flux_os.replace(temporary, target)
            finally:
                if temporary.exists(): temporary.unlink()  # Only this operation's known temporary file.
        return "installed_verified"

    def workflow(self):
        # Same native sampler contract as verified workflow11; only the new full-BF16 UNET/name/UUID differ.
        text = "A natural editorial photograph of an adult woman in a cream linen shirt, seated by a cafe window, holding a ceramic cup. Soft daylight, realistic skin texture, fine linen weave, warm wooden shelves, gentle depth of field, balanced composition, no text or watermark."
        api = {"1": {"class_type": "UNETLoader", "inputs": {"unet_name": "flux2-dev.safetensors", "weight_dtype": "default"}},
               "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": self.ALIASES["mistral3_small"], "type": "flux2", "device": "default"}},
               "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": text}},
               "4": {"class_type": "FluxGuidance", "inputs": {"conditioning": ["3", 0], "guidance": 4.0}},
               "5": {"class_type": "BasicGuider", "inputs": {"model": ["1", 0], "conditioning": ["4", 0]}},
               "6": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
               "7": {"class_type": "Flux2Scheduler", "inputs": {"steps": 50, "width": 1024, "height": 1024}},
               "8": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": 1}},
               "9": {"class_type": "RandomNoise", "inputs": {"noise_seed": 20261105}},
               "10": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["9", 0], "guider": ["5", 0], "sampler": ["6", 0], "sigmas": ["7", 0], "latent_image": ["8", 0]}},
               "11": {"class_type": "VAELoader", "inputs": {"vae_name": self.vae_name}},
               "12": {"class_type": "VAEDecode", "inputs": {"samples": ["10", 0], "vae": ["11", 0]}},
               "13": {"class_type": "SaveImage", "inputs": {"images": ["12", 0], "filename_prefix": "SparkAI/FLUX2DevFull/Photo"}}}
        outputs = {"UNETLoader": ["MODEL"], "CLIPLoader": ["CLIP"], "CLIPTextEncode": ["CONDITIONING"], "FluxGuidance": ["CONDITIONING"], "BasicGuider": ["GUIDER"], "KSamplerSelect": ["SAMPLER"], "Flux2Scheduler": ["SIGMAS"], "EmptyFlux2LatentImage": ["LATENT"], "RandomNoise": ["NOISE"], "SamplerCustomAdvanced": ["LATENT", "LATENT"], "VAELoader": ["VAE"], "VAEDecode": ["IMAGE"], "SaveImage": ["IMAGE"]}
        widgets = {"UNETLoader": ["flux2-dev.safetensors", "default"], "CLIPLoader": [self.ALIASES["mistral3_small"], "flux2", "default"], "CLIPTextEncode": [text], "FluxGuidance": [4.0], "BasicGuider": [], "KSamplerSelect": ["euler"], "Flux2Scheduler": [50, 1024, 1024], "EmptyFlux2LatentImage": [1024, 1024, 1], "RandomNoise": [20261105, "fixed"], "SamplerCustomAdvanced": [], "VAELoader": [self.vae_name], "VAEDecode": [], "SaveImage": ["SparkAI/FLUX2DevFull/Photo"]}
        positions = [[20, 40], [20, 210], [440, 40], [950, 40], [1320, 40], [950, 200], [950, 370], [440, 450], [950, 570], [1700, 40], [20, 440], [2070, 40], [2400, 40]]
        nodes, links = [], []
        for number, entry in api.items():
            cls = entry["class_type"]; index = int(number)
            nodes.append({"id": index, "type": cls, "pos": positions[index - 1], "size": [420, 330] if index in {3, 10, 13} else [330, 135], "flags": {}, "order": index - 1, "mode": 0, "inputs": [], "outputs": [{"name": t, "type": t, "links": []} for t in outputs[cls]], "properties": {"Node name for S&R": cls}, "widgets_values": widgets[cls]})
        for number, entry in api.items():
            for name, value in entry["inputs"].items():
                if not isinstance(value, list): continue
                origin, slot = int(value[0]), value[1]; target = nodes[int(number) - 1]
                typ = nodes[origin - 1]["outputs"][slot]["type"]; link = len(links) + 1
                target["inputs"].append({"name": name, "type": typ, "link": link})
                nodes[origin - 1]["outputs"][slot]["links"].append(link)
                links.append([link, origin, slot, int(number), len(target["inputs"]) - 1, typ])
        note = "用户标签“无损无审”不保证无损画质或无限制使用，官方许可仍适用。此24只使用官方原版非量化FLUX.2-dev与兼容Mistral3-Small BF16/FLUX2 VAE，不用T5/CLIP/Gemma替代。原版Mistral不冒认为base/去对齐；额外替换需要兼容源和显式事务。默认1024方图、50步、guidance4、native128通道latent。未实际生成并解码不代表验证完成；64.45GB主模型不代表可全部常驻当前GPU。"
        nodes.append({"id": 14, "type": "MarkdownNote", "title": self.TITLE, "pos": [20, 830], "size": [1300, 240], "flags": {}, "order": 13, "mode": 0, "inputs": [], "outputs": [], "properties": {}, "widgets_values": [note]})
        ui = {"id": str(flux_uuid.uuid5(flux_uuid.NAMESPACE_URL, "SparkAI/FLUX2DevFull/24")), "revision": 0, "title": self.TITLE, "last_node_id": 14, "last_link_id": len(links), "nodes": nodes, "links": links, "groups": [], "config": {}, "version": 0.4, "extra": {"info": {"name": self.TITLE}, "ds": {"scale": 0.6, "offset": [30, 30]}}}
        return api, ui

    def request(self, route, value=None):
        body = None if value is None else self.canonical(value).encode("utf-8")
        request = flux_request.Request(self.url + route, body, {"Content-Type": "application/json"})
        with flux_request.urlopen(request, timeout=30) as response: return flux_json.load(response)

    def validate(self, api, timeout):
        from PIL import Image  # Verify optional decoding dependencies before any POST.
        import numpy as np
        queue = self.request("/queue")
        self.need(not queue.get("queue_running") and not queue.get("queue_pending"), "Comfy queue is not idle; other projects were not stopped.", "blocked_busy")
        ticket = self.request("/prompt", {"prompt": api, "client_id": "flux2-dev-explicit-validation"})
        self.need(ticket.get("prompt_id") and not ticket.get("node_errors"), "Comfy rejected FLUX validation.")
        prompt_id, start = ticket["prompt_id"], flux_time.monotonic()
        while flux_time.monotonic() - start < timeout:
            result = self.request("/history/" + prompt_id).get(prompt_id)
            if result:
                self.host("atomic_json", self.work / "24-FLUX2Dev.result.json", result)
                self.need(result.get("status", {}).get("status_str") == "success" and result.get("status", {}).get("completed") is True and result["prompt"][1] == prompt_id and self.canonical(result["prompt"][2]) == self.canonical(api), "FLUX generation did not succeed with the exact submitted graph.")
                from PIL import Image
                import numpy as np
                verified = []
                for output in result.get("outputs", {}).values():
                    for row in output.get("images", []):
                        path = (self.comfy / "output" / row.get("subfolder", "") / row["filename"]).resolve()
                        self.need(row.get("type") == "output" and path.is_relative_to((self.comfy / "output").resolve()) and path.is_file(), "Unexpected validation output path.")
                        with Image.open(path) as image:
                            image.load(); pixels = np.asarray(image.convert("RGB"))
                            self.need(image.format == "PNG" and image.size == (1024, 1024) and np.isfinite(pixels).all() and pixels.std() > 0, "Output failed PNG/dimension/finite/nonblank decoding.")
                        verified.append({"path": str(path), "sha256": self.sha(path), "bytes": path.stat().st_size, "decode_verified": True, "width": 1024, "height": 1024})
                self.need(verified, "No real generated PNG was decoded.")
                proof = {"prompt_id": prompt_id, "elapsed_seconds": flux_time.monotonic() - start, "outputs": verified, "visual_quality_reviewed": False}
                self.host("atomic_json", self.work / "24-FLUX2Dev.validation.json", proof)
                return proof
            self.append("FLUX2-dev.telemetry.jsonl", {"task_id": self.run_id, "prompt_id": prompt_id, "event": "own_job_pending_or_running", "elapsed_seconds": flux_time.monotonic() - start})
            flux_time.sleep(3)
        queue = self.request("/queue")
        if any(len(job) > 1 and job[1] == prompt_id for job in queue.get("queue_pending", [])): self.request("/queue", {"delete": [prompt_id]})
        if any(len(job) > 1 and job[1] == prompt_id for job in queue.get("queue_running", [])): self.request("/interrupt", {"prompt_id": prompt_id})
        raise FluxBlocked("validation_timeout", "Only this validation job was cancelled; no other project was stopped.")

    def space_preflight(self, assets):
        # Conservative cache+same-directory staging copies, plus2GiB reserve per volume.
        volumes = {}
        for asset in assets:
            locations = (FluxPath(asset["path"]).parent,) if asset.get("local_staging_only") else (self.cache, FluxPath(asset["path"]).parent)
            for location in locations:
                parent = location
                while not parent.exists() and parent != parent.parent: parent = parent.parent
                usage = flux_shutil.disk_usage(parent)
                key = str(parent.anchor).casefold() if parent.anchor else str(parent.stat().st_dev)
                volume = volumes.setdefault(key, {"free": usage.free, "required": 2 * 1024**3, "probe": str(parent)})
                volume["required"] += asset["size"]
        self.need(all(v["free"] >= v["required"] for v in volumes.values()), "Insufficient cache/staging disk space; no weights were downloaded.", "blocked_resources")
        return list(volumes.values())

    def idle_gpu(self):
        # A strict observable idle gate, not a promise of later memory/thermal safety.
        try:
            flags = getattr(flux_subprocess, "CREATE_NO_WINDOW", 0)
            common = {"capture_output": True, "text": True, "timeout": 15, "check": True, "creationflags": flags}
            raw = flux_subprocess.run(["nvidia-smi", "--query-gpu=index,utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"], **common).stdout
            rows = [[float(x.strip()) for x in line.split(",")] for line in raw.strip().splitlines()]
            processes = flux_subprocess.run(["nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader,nounits"], **common).stdout.strip()
            self.need(rows and all(len(r) == 4 and r[1] <= 2 and r[2] <= 2048 for r in rows) and not processes,
                      "GPU has active/cached allocations or compute processes; validation deferred without stopping any project.", "blocked_busy")
            return {"observed_idle_gpus": rows, "observed_at": self.now(), "memory_or_thermal_safety_guaranteed": False}
        except FluxBlocked: raise
        except Exception:
            raise FluxBlocked("blocked_resources", "Cannot reliably observe idle GPU state; use the existing resource-aware validation runner instead.")

    def run(self, encoder_manifest=None, *, execute=False, validate=False, revision="26afe3a78bb242c0a8bb181dcc8937bb16e5c66c", sweep_plan=None, quiescent=False, timeout=3600):
        self.execute, self.run_id = bool(execute), str(flux_uuid.uuid4())
        self.flags = dict.fromkeys(self.PHASES, False)
        report = {"version": 2, "repo": self.REPO, "workflow": self.TITLE, "mutation_performed": False,
                  "alignment": "unknown; provenance declarations do not establish alignment removal",
                  "runtime": "not_tested", "existing_01_to_23": "preserved",
                  "precision": "nonquantized model storage; native runtime intermediate dtypes are not guaranteed BF16",
                  "headroom_launcher_modified": False}
        try:
            self.need(not validate or execute, "Validation requires explicit --execute.")
            if execute: self.event("started", **report)
            encoders = self.encoders(encoder_manifest)
            sweep = self.sweep(sweep_plan, encoders)
            planned_targets = {str(FluxPath(e["target"]).resolve()).casefold() for e in sweep}
            for row in encoders.values():
                destination = FluxPath(row["path"])
                if destination.exists() and destination.resolve() != FluxPath(row["source"]):
                    row["existing_alias_sha_pending"] = True
            from huggingface_hub import HfApi, get_token, hf_hub_download, hf_hub_url, get_hf_file_metadata
            token = get_token()  # Existing local login/environment only; never serialized or printed.
            official = self.official(HfApi(token=token), revision)
            vae = self.local_receipt("vae")
            if vae:
                vae.update(role="vae", inspection=self.header(vae["path"], "vae"), reused_comfy_repack=True)
                assets = [official[0]]
                self.vae_name = "flux2-vae.safetensors"
            else:
                assets = official
                self.vae_name = "flux2-ae-original.safetensors"
            api, ui = self.workflow()
            artifacts = [(self.work / "24-FLUX2Dev.api.json", api), (self.comfy / "user/default/workflows/SparkAI" / (self.TITLE + ".json"), ui)]
            for path, data in artifacts:
                self.need(not path.exists() or self.canonical(self.read_json(path)) == self.canonical(data),
                          "Existing workflow/API differs; refusing to overwrite user edits.", "blocked_conflict")
            jobs, existing = [], []
            for asset in assets:
                destination = FluxPath(asset["path"])
                if destination.exists():
                    self.need(destination.is_file() and destination.stat().st_size == asset["size"], "Existing weight target differs; no overwrite attempted.", "blocked_conflict")
                    self.header(destination, asset["role"]); existing.append(asset)
                else: jobs.append(asset)
            local_staging = [{"path": row["path"], "size": row["size"] * 2, "local_staging_only": True}
                             for row in encoders.values() if FluxPath(row["source"]) != FluxPath(row["path"])]
            space = self.space_preflight(jobs + local_staging)
            report.update(official_revision=official[0]["revision"], official_allowlist=official, download_jobs=jobs,
                          local_weights_pending_fresh_sha=existing, encoders=encoders, reused_vae=vae,
                          disk_preflight=space, download_workers=min(2, len(jobs)), hf_native_parallelism="HF Xet may internally parallelize", authorization="no_local_token" if jobs and not token else "access_not_yet_checked" if jobs else "no_download_needed",
                          model_bytes_total=official[0]["size"] + sum(r["size"] for r in encoders.values()) + (vae["size"] if vae else official[1]["size"]),
                          model_bytes_is_not_vram_requirement=True, pending_workflow_paths=[str(x[0]) for x in artifacts])
            if not execute:
                return self.event("blocked_authorization" if jobs and not token else "planned_not_executed", **report)
            if jobs:
                self.need(bool(token), "Official FLUX.2-dev is gated; no local HF login token is available. No download or license bypass attempted.", "blocked_authorization")
                for asset in jobs:
                    access = get_hf_file_metadata(hf_hub_url(self.REPO, asset["remote_path"], revision=asset["revision"]), token=token)
                    self.need(access.commit_hash == asset["revision"] and access.size == asset["size"] and str(access.etag).strip('"').lower() == asset["sha256"], "Authorized HEAD differs from pinned official LFS metadata.")
                self.event("authorized_download", revision=official[0]["revision"], allowlisted_paths=[a["remote_path"] for a in jobs])
            # Source/target full hashes happen only after authorization, avoiding35GB audit reads.
            for row in encoders.values():
                self.need(self.sha(row["source"]) == row["sha256"], "Explicit local encoder SHA256 does not match.")
                row["current_full_sha_rechecked"] = True
                destination = FluxPath(row["path"])
                if destination.exists() and destination.resolve() != FluxPath(row["source"]):
                    self.need(self.sha(destination) == row["sha256"] or str(destination.resolve()).casefold() in planned_targets,
                              "Existing alias differs; explicit compatible sweep plan and quiescence required.", "blocked_conflict")
            if vae:
                self.need(self.sha(vae["path"]) == vae["sha256"], "Existing VAE SHA256 changed.")
                vae["current_full_sha_rechecked"] = True
            for asset in existing:
                self.need(self.sha(asset["path"]) == asset["sha256"], "Existing official target SHA256 differs; refusing overwrite.", "blocked_conflict")
            def download_one(asset):
                self.need(asset["repo"] == self.REPO and asset["remote_path"] in {"flux2-dev.safetensors", "ae.safetensors"}, "Nonallowlisted download refused.")
                source = FluxPath(hf_hub_download(repo_id=self.REPO, filename=asset["remote_path"], revision=asset["revision"], token=token, cache_dir=str(self.cache), etag_timeout=30))
                self.need(source.stat().st_size == asset["size"] and self.sha(source) == asset["sha256"], "Downloaded bytes differ from official LFS SHA256/size.")
                self.header(source, asset["role"])
                return source
            # No snapshot_download; HF resumes its cache; futures are consumed in stable allowlist order.
            with FluxPool(max_workers=min(2, max(1, len(jobs))), thread_name_prefix="flux2-allowlist") as pool:
                futures = [pool.submit(download_one, asset) for asset in jobs]
                cached = [future.result() for future in futures]
            self.event("weights_verified", assets=assets, reused_vae=vae)
            for source, asset in zip(cached, jobs):
                action = self.install_bytes(source, asset["path"], asset["sha256"], asset["size"])
                report["mutation_performed"] = True
                self.append("FLUX2-dev.task-manifest.jsonl", {"event": action, "task_id": self.run_id, **asset, "status": "downloaded_verified", "generated_verified": False})
            if sweep:
                report["sweep_results"] = self.sweep(sweep_plan, encoders, quiescent, execute=True)
                report["mutation_performed"] = True
            for row in encoders.values():
                action = self.install_bytes(row["source"], row["path"], row["sha256"], row["size"])
                self.append("FLUX2-dev.task-manifest.jsonl", {"event": action, "task_id": self.run_id, **row, "status": "local_source_verified", "generated_verified": False})
            self.event("encoders_mapped", encoders=encoders)
            for path, data in artifacts:
                path.parent.mkdir(parents=True, exist_ok=True)
                with self.host("exclusive_lock", str(path) + ".flux2.lock"):
                    self.need(not path.exists() or self.canonical(self.read_json(path)) == self.canonical(data), "Workflow changed during preparation; refusing overwrite.", "blocked_conflict")
                    self.host("atomic_json", path, data)
            report["mutation_performed"] = True
            self.event("workflow_installed", ui=str(artifacts[1][0]), api=str(artifacts[0][0]), installed_vs_generated="installed_not_generated")
            if validate:
                report["gpu_preflight"] = self.idle_gpu()
                proof = self.validate(api, timeout)
                return self.event("generated_verified", **report, installed_vs_generated="installed_and_generated_decoded", validation=proof, runtime_verification="PNG decoded; no human image-quality review")
            return self.event("installed_not_generated", **report, installed_vs_generated="installed_not_generated")
        except Exception as error:
            response = getattr(error, "response", None)
            authorization = type(error).__name__ == "GatedRepoError" or getattr(response, "status_code", None) in {401, 403}
            status = "blocked_authorization" if authorization else error.status if isinstance(error, FluxBlocked) else "failed"
            message = "Official gated access is unavailable; use a locally authenticated account with accepted terms. No bypass attempted." if authorization else str(error) if isinstance(error, FluxBlocked) else "Operation failed; credentials and external exception text are deliberately not logged."
            return self.event(status, **report, error_type=type(error).__name__, message=message, installed_vs_generated="generated_verified" if self.flags["generated_verified"] else "installed_not_generated" if self.flags["workflow_installed"] else "not_installed")


def add_flux2_arguments(parser):
    group = parser.add_argument_group("FLUX.2-dev explicit local integration")
    group.add_argument("--flux2-dev", action="store_true")
    group.add_argument("--flux-encoder-manifest")
    group.add_argument("--flux-revision", default="26afe3a78bb242c0a8bb181dcc8937bb16e5c66c")
    group.add_argument("--flux-cache")
    group.add_argument("--flux-work-dir")
    group.add_argument("--flux-comfy-root", default=str(_spark_root / 'ComfyUI'))
    group.add_argument("--flux-comfy-url", default="http://127.0.0.1:8188")
    group.add_argument("--flux-sweep-plan")
    group.add_argument("--flux-timeout", type=int, default=3600)
    group.add_argument("--flux-validate", action="store_true")


def dispatch_flux2(args, backend=None):
    if not getattr(args, "flux2_dev", False): return None
    root = FluxPath(__file__).resolve().parent / "work/deployment-20261105"
    task = Flux2Deploy(backend if backend is not None else globals(), args.flux_comfy_root, None,
                      args.flux_work_dir or root / "flux2_dev", args.flux_cache, args.flux_comfy_url)
    return task.run(args.flux_encoder_manifest, execute=getattr(args, "execute", False), validate=args.flux_validate,
                    revision=args.flux_revision, sweep_plan=args.flux_sweep_plan,
                    quiescent=getattr(args, "quiescent", False), timeout=args.flux_timeout)
