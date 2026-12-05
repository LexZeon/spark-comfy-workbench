"""Acquire one pinned public BF16 H3 encoder into an isolated source pool.

Default: metadata/tokenizer preparation only. --execute requires a reviewed core
SHA and the native large-file hashing receipt. Never changes a live Comfy model,
workflow, process, package, or GPU state. A declared Heretic variant is not proof
of complete refusal removal or of video quality.
"""
from __future__ import annotations
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))


import argparse
import ast
import concurrent.futures
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import sys
import threading
import time
import urllib.request
import uuid

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[3]
SPARK = Path(str(_spark_root))
COMFY = SPARK / "ComfyUI"
CORE = WORKSPACE / "work/deployment-20261105/backups/purge_and_align_encoders.4cedbccf7eabd23e28118f22f8db3381c4e272e91f321df4279602b0aca521cd.py"
SOURCE = SPARK / "encoder-pool/qwen3vl_32b_h3_heretic_bf16.safetensors"
CACHE = SPARK / "install-cache/encoder-sources/h3"
LIVE = COMFY / "models/text_encoders/qwen3vl_32b_minimax_h3_bf16.safetensors"
TOKENIZER = COMFY / "comfy/text_encoders/qwen25_tokenizer"
SNAPSHOT = HERE / "native-h3-tokenizer"
REPO = "ethanfel/Qwen3-VL-32B-Ultra-Heretic-H3-ComfyUI-INT8-ConvRot"
REVISION = "e8967f6a39ea5b4939a1aff81be3e8706490c0e8"
REMOTE = "qwen3vl_32b_h3_ultra_uncensored_heretic_bf16.safetensors"
SIZE = 51506295440
EXPECTED = "bbcd92a732e911cfafd86960e0e26aacc6efe949e02f16a9641f201c62984860"
URL = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{REMOTE}"
UPSTREAM_REPO = "llmfan46/Qwen3-VL-32B-Instruct-ultra-uncensored-heretic"
UPSTREAM_REV = "c44b949b30d111666a5ed9851c5cd633ed39b070"
ORIGINAL_REPO = "Qwen/Qwen3-VL-32B-Instruct"
ORIGINAL_REV = "0cfaf48183f594c314753d30a4c4974bc75f3ccb"
TOKEN_FILES = ("vocab.json", "merges.txt", "tokenizer_config.json")
CHUNK_SIZE = 32 * 1024**2


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def small_sha(path):
    if path.stat().st_size > 128 * 1024**2:
        raise ValueError("small_sha refuses a model-sized file")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_name("." + path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with stage.open("x", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.flush(); os.fsync(f.fileno())
        os.replace(stage, path)
    finally:
        if stage.exists(): stage.unlink()


def get_json(url):
    with urllib.request.urlopen(url, timeout=45) as response:
        if int(response.headers.get("Content-Length", "0")) > 32 * 1024**2:
            raise ValueError("Unexpected oversized metadata")
        raw = response.read(32 * 1024**2 + 1)
    if len(raw) > 32 * 1024**2: raise ValueError("Oversized metadata")
    return json.loads(raw)


def read_header(path):
    with path.open("rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        if not 2 <= n <= 2 * 1024**2: raise ValueError("Unexpected header size")
        header = json.loads(f.read(n))
    header.pop("__metadata__", None)
    return header


def range_bytes(url, start, end, total):
    request = urllib.request.Request(url, headers={"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"})
    response = urllib.request.urlopen(request, timeout=90)
    if response.status != 206 or response.headers.get("Content-Range") != f"bytes {start}-{end}/{total}":
        response.close(); raise ValueError("Server did not honor the exact immutable range")
    return response


def remote_header():
    with range_bytes(URL, 0, 7, SIZE) as response: n = struct.unpack("<Q", response.read(8))[0]
    if not 2 <= n <= 2 * 1024**2: raise ValueError("Unexpected remote header size")
    with range_bytes(URL, 8, n + 7, SIZE) as response: h = json.loads(response.read(n))
    metadata = h.pop("__metadata__", {})
    return h, metadata


def snapshot_tokenizer():
    SNAPSHOT.mkdir(parents=True, exist_ok=True)
    facts = []
    for name in TOKEN_FILES:
        source, target = TOKENIZER / name, SNAPSHOT / name
        raw = source.read_bytes()
        if target.exists() and target.read_bytes() != raw:
            raise ValueError("Existing tokenizer snapshot differs; preserved")
        if not target.exists():
            stage = target.with_name("." + target.name + "." + uuid.uuid4().hex + ".tmp")
            try:
                with stage.open("xb") as f: f.write(raw); f.flush(); os.fsync(f.fileno())
                os.link(stage, target)
            finally:
                if stage.exists(): stage.unlink()
        facts.append({"path": str(source), "snapshot_path": str(target), "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
    return facts


def tokenizer_evidence():
    qwen_source = (COMFY / "comfy/text_encoders/qwen3vl.py").read_text(encoding="utf-8")
    tree = ast.parse(qwen_source)
    klass = next(x for x in tree.body if isinstance(x, ast.ClassDef) and x.name == "Qwen3VLSDTokenizer")
    if not any(isinstance(x, ast.Constant) and x.value == "qwen25_tokenizer" for x in ast.walk(klass)):
        raise ValueError("Native external tokenizer path changed; review source before binding")
    h3_source = (COMFY / "comfy/text_encoders/minimax.py").read_text(encoding="utf-8")
    if "class MiniMaxQwenSDTokenizer(Qwen3VLSDTokenizer)" not in h3_source or "class MiniMaxH3Tokenizer(" not in h3_source:
        raise ValueError("Native H3 tokenizer class binding changed")
    h3_tree = ast.parse(h3_source)
    actual_extra = next(ast.literal_eval(x.value) for x in h3_tree.body if isinstance(x, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "MINIMAX_EXTRA_TOKENS" for t in x.targets))
    expected_extra = {"<d>": 151669, "</d>": 151670, "<|cutoff|>": 151671, "<|lyrics_start|>": 151672, "<|lyrics_end|>": 151673, "<|caption_start|>": 151674, "<|caption_end|>": 151675}
    if actual_extra != expected_extra: raise ValueError("Native H3 extra token ID contract changed")
    files = snapshot_tokenizer()
    native_vocab = json.loads((TOKENIZER / "vocab.json").read_text(encoding="utf-8"))
    native_config = json.loads((TOKENIZER / "tokenizer_config.json").read_text(encoding="utf-8"))
    native_added = {x["content"]: int(k) for k, x in native_config["added_tokens_decoder"].items()}
    # Match Qwen2Tokenizer's newline parsing; str.splitlines splits token chars.
    native_merges = [tuple(x.split()) for x in (TOKENIZER / "merges.txt").read_text(encoding="utf-8").split("\n")[1:-1]]
    sources = []
    for repo, revision in ((UPSTREAM_REPO, UPSTREAM_REV), (ORIGINAL_REPO, ORIGINAL_REV)):
        url = f"https://huggingface.co/{repo}/resolve/{revision}/tokenizer.json"
        tokenizer = get_json(url)
        merges = [tuple(x) if isinstance(x, list) else tuple(x.split()) for x in tokenizer["model"]["merges"]]
        equal = tokenizer["model"]["vocab"] == native_vocab and merges == native_merges
        if not equal: raise ValueError("Candidate/upstream base vocabulary or merge order differs")
        added = {x["content"]: x["id"] for x in tokenizer["added_tokens"]}
        if added != native_added: raise ValueError("Candidate/native added token IDs differ")
        sources.append({"repo": repo, "revision": revision, "url": url, "base_vocab_count": len(native_vocab), "merge_count": len(merges), "base_vocab_and_merge_order_equal_native": True, "added_token_ids_equal_native": True, "vision_start": 151652, "vision_end": 151653})
    source_facts = []
    for rel in ("comfy/text_encoders/minimax.py", "comfy/text_encoders/qwen3vl.py"):
        path = COMFY / rel
        source_facts.append({"path": str(path), "sha256": small_sha(path)})
    return {"source_tokenizer_dir": str(SNAPSHOT), "target_tokenizer_dir": str(TOKENIZER),
            "binding": "Candidate Comfy checkpoint has no embedded/external tokenizer. Bind it explicitly to a byte-identical snapshot of the existing native H3 external tokenizer, after semantic upstream checks.",
            "class_chain": ["MiniMaxH3Tokenizer", "MiniMaxQwenSDTokenizer", "Qwen3VLSDTokenizer", "transformers.Qwen2Tokenizer"],
            "runtime_sources": source_facts, "files": files, "remote_tokenizer_comparison": sources,
            "runtime_extra_tokens": actual_extra,
            "native_h3_presentation": "Raw H3 prompts/reference labels, multimodal blocks, unnormalized layer-50 hidden states and modality tags; no candidate chat template substitution."}


def asset(status):
    return {"path": str(SOURCE), "size": SIZE, "sha256": EXPECTED, "repo": REPO, "revision": REVISION,
            "remote_path": REMOTE, "url": URL, "status": status, "role": "isolated_h3_encoder_source",
            "declared_variant": "heretic_abliterated", "variant_independently_verified": False,
            "rlhf_neutralization": "unknown_not_independently_proven", "generated_verified": False}


def prepare():
    metadata = get_json(f"https://huggingface.co/api/models/{REPO}/revision/{REVISION}?blobs=true")
    row = next(x for x in metadata["siblings"] if x["rfilename"] == REMOTE)
    if metadata["sha"] != REVISION or row["size"] != SIZE or row["lfs"]["sha256"] != EXPECTED:
        raise ValueError("Pinned Hugging Face metadata differs")
    source_header, source_metadata = remote_header(); target_header = read_header(LIVE)
    if set(source_header) != set(target_header) or len(source_header) != 902:
        raise ValueError("Native H3 key identity differs")
    if any(v["dtype"] != "BF16" or target_header[k]["dtype"] != "BF16" or (v["shape"], v["data_offsets"]) != (target_header[k]["shape"], target_header[k]["data_offsets"]) for k, v in source_header.items()):
        raise ValueError("Native H3 shape/storage identity differs")
    if source_metadata.get("source_revision") != UPSTREAM_REV: raise ValueError("Source checkpoint provenance differs")
    tokenizer = tokenizer_evidence()
    atomic_json(HERE / "download-plan.json", [asset("planned_not_downloaded")])
    manifest = HERE / "models-manifest.json"
    manifest_asset = asset("planned_not_downloaded")
    if manifest.exists():
        existing = json.loads(manifest.read_text(encoding="utf-8"))
        if len(existing) != 1 or any(existing[0].get(k) != asset("")[k] for k in ("path", "size", "sha256", "repo", "revision")):
            raise ValueError("Existing source manifest belongs to another asset")
        manifest_asset = existing[0]  # A later metadata-only run preserves the acquisition receipt.
    else:
        atomic_json(manifest, [asset("planned_not_downloaded")])
    atomic_json(HERE / "native-contract.json", {"timestamp": now(), "source_header": source_header, "source_metadata": source_metadata,
                "target": str(LIVE), "matched_keys": 902, "all_bf16": True, "visual_keys": 351,
                "embedding_shape": [151936, 5120], "key_shape_dtype_offsets_equal": True, "runtime_verified_here": False})
    atomic_json(HERE / "tokenizer-contract.json", tokenizer)
    atomic_json(HERE / "replacement-plan.not-applied.json", [{"target": str(LIVE), "source": str(SOURCE),
                "expected_source_sha256": EXPECTED, "expected_target_sha256": "600d567f6a9629c8574e8e7041b199bdd9c59a986afa7906910a81919610607d",
                "expected_target_sha256_provenance": "Historical official LFS and installation SHA receipt; apply must reverify through core.",
                "source_tokenizer_dir": str(SNAPSHOT), "target_tokenizer_dir": str(TOKENIZER), "architecture": "qwen3vl_32b",
                "declared_variant": "heretic_abliterated", "mode": "copy", "applied": False}])
    atomic_json(HERE / "source-provenance.json", {"timestamp": now(), "asset": manifest_asset,
                "source_chain": [{"repo": REPO, "revision": REVISION}, {"repo": UPSTREAM_REPO, "revision": UPSTREAM_REV}, {"repo": ORIGINAL_REPO, "revision": ORIGINAL_REV}],
                "license": "Apache-2.0 declared for Qwen-derived encoder; separate H3 model license remains applicable to H3.",
                "license_reference": "https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/main/LICENSE",
                "upstream_claim": "Heretic v1.2.0 ARA; attn.o_proj edits within retained language layers. Chat refusal metrics are author-reported, not video guarantees.",
                "native_sha_gate": "SHA256_FULLFILE_NATIVE_BACKEND=windows-pwsh-dotnet plus root-reviewed exact core SHA and native large-file receipt required before --execute.",
                "acquisition_transport": manifest_asset.get("transport", "not_acquired"),
                "live_replacement_performed": False, "gpu_used": False})
    return source_header


def regular_file(path):
    return path.exists() and not path.is_symlink() and stat.S_ISREG(path.lstat().st_mode)


def assembly_rebuild_allowed(path):
    if path.is_symlink() or (path.exists() and (not regular_file(path) or path.stat().st_nlink != 1)):
        raise ValueError("Refusing to truncate a symlink, hardlinked or non-regular assembled cache path")


def publish_verified(stage, target, size, expected, sha):
    """Only create a new directory entry; never replace an existing path/link."""
    if not regular_file(stage) or stage.stat().st_size != size: raise ValueError("Invalid assembled stage")
    before = stage.stat()
    if sha(stage) != expected: raise ValueError("Assembled SHA256 mismatch; cache preserved")
    after = stage.stat()
    if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
        raise ValueError("Stage changed while hashing")
    with stage.open("r+b") as f: os.fsync(f.fileno())
    os.link(stage, target)  # Atomic create-if-absent on the same NTFS volume.
    if not os.path.samefile(stage, target): raise RuntimeError("Published source identity differs")


class Progress:
    def __init__(self, total, initial=0):
        self.total, self.done, self.lock, self.last = total, initial, threading.Lock(), 0.0

    def update(self, count=0, status="downloading", force=False):
        with self.lock:
            self.done += count
            if force or time.monotonic() - self.last >= 5:
                atomic_json(HERE / "progress.json", {"timestamp": now(), "status": status, "bytes_complete_or_staged": self.done,
                            "bytes_total": self.total, "fraction": self.done / self.total, "path": str(SOURCE), "sha256_verified": status == "downloaded_verified"})
                self.last = time.monotonic()


def download_chunk(url, start, end, total, folder, progress):
    chunk = folder / f"{start:014d}.bin"; stage = folder / f"{start:014d}.downloading"
    need = end - start + 1
    if chunk.exists():
        if not regular_file(chunk) or chunk.stat().st_size != need: raise ValueError("Conflicting cached chunk preserved")
        if stage.exists() and regular_file(stage) and os.path.samefile(stage, chunk): stage.unlink()
        return chunk
    for attempt in range(5):
        offset = stage.stat().st_size if stage.exists() else 0
        if stage.exists() and (not regular_file(stage) or offset > need): raise ValueError("Conflicting partial chunk preserved")
        try:
            if offset < need:
                with range_bytes(url, start + offset, end, total) as response, stage.open("ab") as out:
                    remaining = need - offset
                    while remaining:
                        block = response.read(min(4 * 1024**2, remaining))
                        if not block: raise OSError("Range ended before expected byte count")
                        out.write(block); progress.update(len(block)); remaining -= len(block)
                    out.flush(); os.fsync(out.fileno())
            if stage.stat().st_size != need: raise ValueError("Partial chunk size differs")
            os.link(stage, chunk); stage.unlink()
            return chunk
        except (OSError, ValueError):
            if attempt == 4: raise
            time.sleep(min(10, attempt + 1))


def execute(args, expected_header):
    if not args.expected_core_sha256 or not args.native_sha_receipt:
        raise ValueError("--execute needs the reviewed core SHA and native large-file receipt")
    if small_sha(CORE) != args.expected_core_sha256.lower(): raise ValueError("Core changed since review")
    receipt = Path(args.native_sha_receipt).resolve(strict=True)
    if receipt.suffix.lower() != ".json": raise ValueError("Native SHA receipt must be reviewed JSON")
    receipt_sha = small_sha(receipt)
    proof = json.loads(receipt.read_text(encoding="utf-8")); actual = proof.get("actual_readonly_asset", {})
    if not (proof.get("status") == "passed" and proof.get("subject_sha256") == args.expected_core_sha256.lower()
            and proof.get("backend_strategy") == "windows-pwsh-dotnet" and actual.get("size", 0) >= 256 * 1024**2
            and actual.get("actual_sha256") == actual.get("expected_sha256") and actual.get("digest_identity_verified") is True
            and actual.get("native_process_observed") is True and actual.get("before_after_stat_identical") is True):
        raise ValueError("Reviewed native large-file verification receipt is incomplete")
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("h3_reviewed_core", CORE); core = importlib.util.module_from_spec(spec); spec.loader.exec_module(core)
    if getattr(core, "SHA256_FULLFILE_NATIVE_BACKEND", None) != "windows-pwsh-dotnet":
        raise ValueError("Reviewed native full-file SHA backend is not installed")
    CACHE.mkdir(parents=True, exist_ok=True); SOURCE.parent.mkdir(parents=True, exist_ok=True)
    if CACHE.resolve() != CACHE.absolute() or SOURCE.parent.resolve() != SOURCE.parent.absolute():
        raise ValueError("Isolated source/cache directories must not resolve through a junction or symlink")
    if CACHE.resolve().drive.lower() != SOURCE.parent.resolve().drive.lower(): raise ValueError("Source/cache must share a volume for atomic creation")
    with core.exclusive_lock(CACHE / "acquisition.lock"):
        if SOURCE.exists() or SOURCE.is_symlink():
            if not regular_file(SOURCE) or SOURCE.stat().st_size != SIZE or core.sha256(SOURCE) != EXPECTED:
                raise ValueError("Existing source pool path differs; preserved")
            result = asset("verified_existing")
        else:
            identity = {"repo": REPO, "revision": REVISION, "remote_path": REMOTE, "sha256": EXPECTED, "size": SIZE, "target": str(SOURCE), "chunk_size": CHUNK_SIZE}
            state = CACHE / "state.json"
            if state.exists() and json.loads(state.read_text(encoding="utf-8")) != identity: raise ValueError("Cached download belongs to another asset")
            if not state.exists(): atomic_json(state, identity)
            bounds = [(start, min(start + CHUNK_SIZE, SIZE) - 1) for start in range(0, SIZE, CHUNK_SIZE)]
            initial = 0
            for start, end in bounds:
                chunk, partial = CACHE / f"{start:014d}.bin", CACHE / f"{start:014d}.downloading"
                if chunk.exists():
                    if not regular_file(chunk) or chunk.stat().st_size != end - start + 1: raise ValueError("Cached chunk size differs")
                    initial += chunk.stat().st_size
                elif partial.exists():
                    if not regular_file(partial) or partial.stat().st_size > end - start + 1: raise ValueError("Invalid partial chunk")
                    initial += partial.stat().st_size
            progress = Progress(SIZE, initial); progress.update(force=True)
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                futures = [pool.submit(download_chunk, URL, start, end, SIZE, CACHE, progress) for start, end in bounds]
                try:
                    for future in concurrent.futures.as_completed(futures): future.result()
                except Exception:
                    for future in futures: future.cancel()
                    raise
            assembled = CACHE / "payload.assembled"
            assembly_rebuild_allowed(assembled)
            with assembled.open("wb") as out:
                for start, _ in bounds:
                    with (CACHE / f"{start:014d}.bin").open("rb") as incoming: shutil.copyfileobj(incoming, out, 8 * 1024**2)
                out.flush(); os.fsync(out.fileno())
            progress.update(status="verifying_native_sha256", force=True)
            if read_header(assembled) != expected_header: raise ValueError("Assembled H3 header differs from reviewed metadata")
            publish_verified(assembled, SOURCE, SIZE, EXPECTED, core.sha256)
            result = asset("downloaded_verified")
            progress.update(status="downloaded_verified", force=True)
            # Delete only this runner's explicitly identified staging files. Keep directories.
            assembled.unlink()
            for start, _ in bounds: (CACHE / f"{start:014d}.bin").unlink()
        result.update(verified_at=now(), core_sha256=args.expected_core_sha256.lower(), sha256_backend="windows-pwsh-dotnet",
                      native_large_file_receipt=str(receipt), native_large_file_receipt_sha256=receipt_sha,
                      source_tokenizer_dir=str(SNAPSHOT), target_tokenizer_dir=str(TOKENIZER), live_replacement_performed=False)
        atomic_json(HERE / "models-manifest.json", [result])
        atomic_json(HERE / "acquisition-result.json", result)
        provenance = json.loads((HERE / "source-provenance.json").read_text(encoding="utf-8"))
        provenance.update(asset=result, acquired_at=now())
        atomic_json(HERE / "source-provenance.json", provenance)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--expected-core-sha256")
    parser.add_argument("--native-sha-receipt")
    args = parser.parse_args()
    header = prepare()
    result = execute(args, header) if args.execute else {"status": "prepared_no_weight_download", "source": str(SOURCE), "source_exists": SOURCE.exists(), "live_replacement_performed": False, "gpu_used": False}
    atomic_json(HERE / "last-run.json", {"timestamp": now(), **result})
    print(json.dumps(result, ensure_ascii=True), flush=True)


if __name__ == "__main__": main()
