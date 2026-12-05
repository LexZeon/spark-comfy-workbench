"""Local BF16 Gemma3-12B raw conditioning for the trained LTX2.3 dual projector.

Place this file in ComfyUI/custom_nodes only when intentionally installing it.
Supply a COMPLETE Comfy-format BF16 Gemma3-12B checkpoint with spiece_model,
and the BF16 LTX2.3 checkpoint containing its original learned dual projection.
The variant is a user provenance declaration, not inferred from a filename.
Raw tokenization does not turn IT weights into base/abliterated weights. There
is no separate removable RLHF layer. T5/Gemma2/Llama or other architectures
need a trained adapter; matching shapes alone do not guarantee semantic quality.
No download, chat template, LLM generation, prompt rewriting or silent truncation.
Native pooled output remains None; the separate mean pool is auxiliary/untrained.
"""
from pathlib import Path
from types import SimpleNamespace
from threading import RLock
import hashlib
import json
import math
import os
import re
import struct

import torch
import comfy.sd
import comfy.utils
from comfy.text_encoders import lt

BF16 = torch.bfloat16
HANDLE = "LTX23_LOCAL_RAW_GEMMA"
_CACHE, _CACHE_LOCK = {}, RLock()
_QUANT = re.compile(r"comfy_quant|quant_state|bitsandbytes|gguf|nvfp4|mxfp8|int8_convrot|fp8_scaled|_qdata|weight_scale_inv|quant_map|absmax", re.I)
_PROJ = "text_embedding_projection."


def _need(condition, message):
    if not condition:
        raise ValueError(message)


def _local_path(value, label):
    _need(isinstance(value, str) and value.strip(), f"{label}: supply a local .safetensors path; no model is selected automatically.")
    _need("://" not in value and not value.startswith(("\\\\", "//")), f"{label}: URLs and network shares are not allowed.")
    path = Path(value).expanduser().resolve(strict=True)
    _need(path.is_file() and path.suffix.lower() == ".safetensors", f"{label}: only local safetensors files are accepted; pickle is forbidden.")
    if os.name == "nt":
        import ctypes
        _need(ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor)) != 4, f"{label}: mapped network drives are not allowed.")
    return path


def _stat(path):
    s = path.stat()
    return (str(path), s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_ino)


def _file_info(path):
    signature = _stat(path)
    with _CACHE_LOCK:
        if signature in _CACHE:
            return _CACHE[signature]
        with path.open("rb") as stream:
            raw = stream.read(8)
            _need(len(raw) == 8, f"Invalid safetensors header: {path.name}")
            size = struct.unpack("<Q", raw)[0]
            _need(0 < size <= min(64 * 1024**2, signature[1] - 8), f"Invalid header length: {path.name}")
            header = json.loads(stream.read(size))
            stream.seek(0)
            sha = hashlib.sha256()
            for block in iter(lambda: stream.read(8 * 1024**2), b""):
                sha.update(block)
        _need(_stat(path) == signature, f"File changed while fingerprinting: {path.name}")
        info = {"signature": signature, "sha256": sha.hexdigest(), "header": header}
        _CACHE[signature] = info
        return info


def _tensors(info):
    return {k: v for k, v in info["header"].items() if k != "__metadata__"}


def _reject_quant(info, label, tokenizer=False, lora=False):
    for name, value in info["header"].get("__metadata__", {}).items():
        _need(not _QUANT.search(name + " " + str(value)), f"{label}: quantization metadata is not supported.")
        if "quantization" in name.lower():
            _need(str(value).lower() in {"", "none", "null", "false"}, f"{label}: quantization metadata is not supported.")
    for name, value in _tensors(info).items():
        _need(not _QUANT.search(name), f"{label}: quantized tensor marker: {name}")
        if tokenizer and name == "spiece_model" and value["dtype"] == "U8":
            continue  # Serialized SentencePiece bytes, never an 8-bit model weight.
        if lora and name.endswith((".alpha", ".lora_alpha")) and value["dtype"] in {"BF16", "F32"}:
            continue
        allowed = {"BF16"} if tokenizer or lora else {"BF16", "F32", "I64", "I32", "BOOL"}
        _need(value["dtype"] in allowed, f"{label}: unexpected dtype {value['dtype']} for {name}; no automatic conversion.")


def _validate_gemma(info):
    _reject_quant(info, "Gemma", tokenizer=True)
    tensors = _tensors(info)
    _need(tensors.get("spiece_model", {}).get("dtype") == "U8", "Gemma must include its original U8 spiece_model tokenizer.")
    _need(sum(v["dtype"] == "BF16" for v in tensors.values()) == 1065, "Expected the complete 1065-weight BF16 Comfy-format Gemma3-12B checkpoint.")
    _need(tensors.get("model.embed_tokens.weight", {}).get("shape") == [262208, 3840], "Gemma3-12B embedding geometry must be [262208,3840].")
    layers = {int(m[1]) for k in tensors if (m := re.match(r"model\.layers\.(\d+)\.", k))}
    _need(layers == set(range(48)), "Gemma3-12B must contain exactly transformer layers 0..47.")
    _need(tensors.get("model.norm.weight", {}).get("shape") == [3840], "Missing/incompatible Gemma final norm.")
    for i in range(48):
        _need(tensors.get(f"model.layers.{i}.self_attn.q_proj.weight", {}).get("shape") == [4096, 3840], f"Incompatible Gemma layer {i}.")


def _projection(info):
    _reject_quant(info, "LTX checkpoint")
    tensors, dims, biases = _tensors(info), [], []
    for kind in ("video", "audio"):
        prefix = _PROJ + kind + "_aggregate_embed."
        weight = tensors.get(prefix + "weight", {})
        shape = weight.get("shape", [])
        _need(weight.get("dtype") == "BF16" and len(shape) == 2 and shape[1] == 49 * 3840 and shape[0] > 0,
              f"Missing trained BF16 {kind} projection with input dimension188160; no random projection fallback.")
        dims.append(shape[0])
        bias = tensors.get(prefix + "bias")
        _need(bias is None or (bias["dtype"] == "BF16" and bias["shape"] == [shape[0]]), f"Incompatible {kind} projection bias.")
        biases.append(bias is not None)
    return tuple(dims + biases)  # Header-driven: actual LTX2.3 is4096+2048, not a hardcoded5888.


class RawGemma3BF16(lt.Gemma3_12BModel):
    """Bypass SDClipModel's hardcoded FP32 embedding/hidden-state path."""
    raw_layout = None

    def load_sd(self, sd):
        missing, unexpected = super().load_sd({k: v for k, v in sd.items() if k != "spiece_model"})
        _need(not missing and not unexpected, "Gemma state keys are incomplete/incompatible; refusing uninitialized weights.")
        return missing, unexpected

    def forward(self, tokens):
        _need(self.raw_layout is not None and len(tokens) == 1, "Raw Gemma requires one explicitly described token sequence.")
        padding, real = self.raw_layout
        _need(len(tokens[0]) == padding + real, "Token layout changed unexpectedly.")
        device = self.execution_device
        ids = torch.tensor(tokens, device=device, dtype=torch.long)
        embeds = self.transformer.get_input_embeddings()(ids, out_dtype=BF16)
        _need(embeds.dtype == BF16, "Embedding path is not BF16.")
        mask = torch.ones_like(ids)
        mask[:, :padding] = 0  # ONLY our added left padding; internal0/control IDs remain visible.
        outputs = self.transformer(None, mask, embeds=embeds, num_tokens=[real],
                                   intermediate_output="all", final_layer_norm_intermediate=False,
                                   dtype=BF16, embeds_info=[])
        hidden = outputs[1]
        _need(hidden.dtype == BF16 and tuple(hidden.shape) == (1, 49, padding + real, 3840),
              "Expected49 BF16 hidden states including the embedding state.")
        return hidden, None, {"attention_mask": mask}


class RawDualProjection(lt.DualLinearProjection):
    def forward(self, x):
        source_dim = x.shape[-1]
        x = x.movedim(1, -1)  # [B,T,3840,49], preserve trained flatten order.
        accumulator = x.float()
        normalized = accumulator * torch.rsqrt(accumulator.square().mean(dim=2, keepdim=True) + 1e-6)
        x = normalized.to(BF16).flatten(start_dim=2)
        video = self.video_aggregate_embed(x * math.sqrt(self.video_aggregate_embed.out_features / source_dim))
        audio = self.audio_aggregate_embed(x * math.sqrt(self.audio_aggregate_embed.out_features / source_dim))
        return torch.cat((video, audio), dim=-1)


class RawLTXModel(lt.LTXAVTEModel):
    def __init__(self, video_dim, audio_dim, video_bias, audio_bias, device="cpu", dtype=None, model_options=None):
        torch.nn.Module.__init__(self)
        self.dtypes, self.compat_mode = {BF16}, False
        self.text_projection_type, self.text_encoder_key = "dual_linear", "gemma3_12b"
        self.execution_device = None
        self._gemma_loaded = self._projection_loaded = False
        self.gemma3_12b = RawGemma3BF16(device=device, dtype=BF16, model_options=model_options or {}, layer="all")
        self.text_embedding_projection = RawDualProjection(49 * 3840, video_dim, audio_dim,
                                                          video_bias, audio_bias, dtype=BF16, device=device,
                                                          operations=self.gemma3_12b.operations)

    def load_sd(self, sd):
        missing, unexpected = super().load_sd(sd)
        _need(not missing and not unexpected, "Native Gemma/projector loading was incomplete; refusing uninitialized weights.")
        self._gemma_loaded |= "model.layers.0.self_attn.q_norm.weight" in sd
        self._projection_loaded |= _PROJ + "video_aggregate_embed.weight" in sd
        return missing, unexpected

    def encode_token_weights(self, token_weight_pairs):
        hidden, pooled, extra = self.gemma3_12b.encode_token_weights(token_weight_pairs[self.text_encoder_key])
        padding, real = self.gemma3_12b.raw_layout
        _need(pooled is None, "Unexpected learned pooled output; this Gemma interface should return None.")
        destination = hidden.device
        hidden = hidden[:, :, padding:padding + real].to(device=self.execution_device, dtype=BF16)
        result = self.text_embedding_projection(hidden)
        _need(result.dtype == BF16 and result.shape[1] == real, "Projection changed token count or BF16 dtype.")
        return result.to(destination), None, {"unprocessed_ltxav_embeds": True}


class RawHandle:
    def __init__(self, clip, audit):
        self.clip, self.audit, self.lock = clip, audit, RLock()


class LTX23LocalRawGemmaLoader:
    CATEGORY = "conditioning/LTX2.3 raw local"
    RETURN_TYPES, RETURN_NAMES, FUNCTION = (HANDLE,), ("raw_local_te",), "load"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"gemma_path": ("STRING", {"default": ""}),
                             "ltx_checkpoint_path": ("STRING", {"default": ""}),
                             "declared_variant": (["base", "abliterated"],)},
                "optional": {"lora_path": ("STRING", {"default": ""}),
                             "lora_strength": ("FLOAT", {"default": 1.0, "min": -20.0, "max": 20.0, "step": 0.05})}}

    @classmethod
    def IS_CHANGED(cls, gemma_path, ltx_checkpoint_path, declared_variant, lora_path="", lora_strength=1.0):
        paths = [_local_path(gemma_path, "Gemma"), _local_path(ltx_checkpoint_path, "LTX checkpoint")]
        if lora_path.strip():
            paths.append(_local_path(lora_path, "Gemma LoRA"))
        values = [(str(p), _file_info(p)["sha256"], _stat(p)) for p in paths]
        return hashlib.sha256(json.dumps([values, declared_variant, lora_strength], sort_keys=True).encode()).hexdigest()

    def load(self, gemma_path, ltx_checkpoint_path, declared_variant, lora_path="", lora_strength=1.0):
        gemma = _local_path(gemma_path, "Gemma")
        checkpoint = _local_path(ltx_checkpoint_path, "LTX checkpoint")
        gi, ci = _file_info(gemma), _file_info(checkpoint)
        _validate_gemma(gi)
        vd, ad, vb, ab = _projection(ci)
        _need(declared_variant in {"base", "abliterated"}, "Declare the supplied checkpoint's actual provenance.")
        gemma_sd = comfy.utils.load_torch_file(str(gemma), safe_load=True)
        ckpt_sd = comfy.utils.load_torch_file(str(checkpoint), safe_load=True)
        target = SimpleNamespace(clip=RawLTXModel, tokenizer=lt.LTXAVGemmaTokenizer,
                                 params={"video_dim": vd, "audio_dim": ad, "video_bias": vb, "audio_bias": ab})
        clip = comfy.sd.CLIP(target=target, embedding_directory=[], tokenizer_data={"spiece_model": gemma_sd["spiece_model"]},
                             state_dict=[gemma_sd, ckpt_sd],
                             model_options={"dtype": BF16, "initial_device": torch.device("cpu")})
        _need(not clip.cond_stage_model.compat_mode, "Only the native LTX2.3 trained dual projector is supported.")
        _need(clip.cond_stage_model._gemma_loaded and clip.cond_stage_model._projection_loaded,
              "Both original trained components must be loaded successfully.")
        clip.patcher.set_model_compute_dtype(BF16)
        audit = {"declared_variant": declared_variant, "provenance_is_user_declaration": True,
                 "gemma_path": str(gemma), "gemma_sha256": gi["sha256"], "ltx_path": str(checkpoint),
                 "ltx_sha256": ci["sha256"], "video_dim": vd, "audio_dim": ad,
                 "encoding_precision": "BF16 embeddings/transformer/projection/outputs; FP32 norm/reduction accumulators", "lora_matched_weights": 0}
        if lora_path.strip():
            lora_file = _local_path(lora_path, "Gemma LoRA")
            li = _file_info(lora_file)
            _reject_quant(li, "Gemma LoRA", lora=True)
            _need(math.isfinite(lora_strength) and lora_strength != 0, "Requested LoRA strength must be finite and nonzero.")
            lora = comfy.utils.load_torch_file(str(lora_file), safe_load=True)
            _, clip = comfy.sd.load_lora_for_models(None, clip, lora, 0, lora_strength)
            matches = set(clip.patcher.patches)
            _need(matches and all(isinstance(k, str) and k.startswith("gemma3_12b.transformer.model.") for k in matches),
                  "LoRA matched zero Gemma text weights or targets incompatible modules; refusing silent fallback.")
            _need(_stat(lora_file) == li["signature"], "LoRA changed during loading.")
            clip.patcher.set_model_compute_dtype(BF16)
            audit.update(lora_path=str(lora_file), lora_sha256=li["sha256"], lora_strength=lora_strength, lora_matched_weights=len(matches))
        _need(_stat(gemma) == gi["signature"] and _stat(checkpoint) == ci["signature"], "Source weights changed during loading.")
        return (RawHandle(clip, audit),)


class LTX23RawTextEncode:
    CATEGORY = "conditioning/LTX2.3 raw local"
    RETURN_TYPES = ("CONDITIONING", "TENSOR", "TENSOR", "STRING")
    RETURN_NAMES = ("conditioning", "prompt_embeddings_bf16", "auxiliary_mean_pooled_bf16", "audit_json")
    FUNCTION = "encode"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"raw_local_te": (HANDLE,),
                             "text": ("STRING", {"multiline": True, "dynamicPrompts": False}),
                             "max_tokens": ("INT", {"default": 4096, "min": 1, "max": 131072})}}

    def encode(self, raw_local_te, text, max_tokens=4096):
        _need(isinstance(raw_local_te, RawHandle) and isinstance(text, str), "A raw local loader handle and text are required.")
        _need(isinstance(max_tokens, int) and 1 <= max_tokens <= 131072, "max_tokens must be1..131072; no silent truncation.")
        with raw_local_te.lock, torch.inference_mode():
            clip = raw_local_te.clip
            sp = clip.tokenizer.gemma3_12b.tokenizer.tokenizer
            _need(sp.bos_id() == 2 and sp.pad_id() == 0, "Tokenizer must retain native BOS2/PAD0 semantics.")
            ids = [2] + list(sp.encode(text, out_type=int, add_bos=False, add_eos=False))
            _need(len(ids) <= max_tokens, f"Prompt needs {len(ids)} tokens including BOS; limit is {max_tokens}. Nothing was truncated.")
            _need(all(isinstance(i, int) and 0 <= i < 262208 for i in ids), "Tokenizer produced an invalid embedding ID.")
            real, padding = len(ids), max(0, 1024 - len(ids))
            tokens = {"gemma3_12b": [[(i, 1.0) for i in [0] * padding + ids]]}
            model = clip.cond_stage_model.gemma3_12b
            previous_layout = model.raw_layout
            model.raw_layout = (padding, real)
            try:
                result = clip.encode_from_tokens(tokens, return_dict=True)
            finally:
                model.raw_layout = previous_layout
            prompt = result["cond"]
            _need(prompt.dtype == BF16 and tuple(prompt.shape[:2]) == (1, real), "Output dtype/token count mismatch.")
            _need(bool(torch.isfinite(prompt).all().item()), "Nonfinite prompt embeddings; refusing corrupted conditioning.")
            _need(not bool((prompt == 0).all(dim=-1).any().item()), "An entire real token embedding is zero; refusing silent zero substitution.")
            _need(result.get("pooled_output") is None and result.get("unprocessed_ltxav_embeds") is True,
                  "Native LTX metadata or pooled semantics changed.")
            auxiliary = prompt.float().mean(dim=1).to(BF16)
            _need(bool(torch.isfinite(auxiliary).all().item()), "Auxiliary mean pool became nonfinite.")
            metadata = {k: v for k, v in result.items() if k != "cond"}
            audit = dict(raw_local_te.audit, real_tokens_including_bos=real, added_left_padding=padding,
                         prompt_shape=list(prompt.shape), prompt_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                         tokenization="whole-text SentencePiece, no added EOS/template/parser; standard SentencePiece normalization remains",
                         pooled="native=None; separately returned BF16 arithmetic mean is auxiliary and untrained")
            return ([[prompt, metadata]], prompt, auxiliary, json.dumps(audit, ensure_ascii=False, sort_keys=True))


NODE_CLASS_MAPPINGS = {"LTX23LocalRawGemmaLoader": LTX23LocalRawGemmaLoader, "LTX23RawTextEncode": LTX23RawTextEncode}
NODE_DISPLAY_NAME_MAPPINGS = {"LTX23LocalRawGemmaLoader": "LTX2.3 Local Raw Gemma BF16", "LTX23RawTextEncode": "LTX2.3 Raw Full-Text BF16 Encode"}
