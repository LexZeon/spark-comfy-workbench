"""Build a separate BF16 LTX Gemma3 encoder from pinned Huihui IT-derived weights.

No torch, model execution, quantization or replacement of live assets. Default is
plan-only. --execute requires the SHA of the reviewed native-hash backend. This is deferred until current24/25 QA and explicit operator go. It
retains native Gemma3 schema/tokenizer; IT-derived abliteration is NOT PT/base. Its
semantic effectiveness and audio-video quality remain unverified until runtime regression.
"""
from __future__ import annotations
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))


import argparse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import shutil
import struct
import tempfile
import time

REPO = "huihui-ai/gemma-3-12b-it-abliterated"
REVISION = "33b9e7402b3d8b396afdd9a3cfcefe391bf7a696"
SPARK = Path(str(_spark_root))
WORK = Path(__file__).resolve().parent / "gemma-build"
BASELINE = SPARK / "ComfyUI/models/text_encoders/gemma_3_12B_it.safetensors"
BASELINE_SHA = "56eaa964a0d9325d2dc9ecaf7759bfaf0fac78ae36c789bed6e03e275a3729ec"
DESTINATION = SPARK / "encoder-pool/gemma_3_12B_huihui_abliterated_bf16.safetensors"
CACHE = SPARK / "install-cache/encoder-sources/gemma-ltx"
BACKEND = Path(__file__).resolve().parents[3] / "purge_and_align_encoders.py"
TOKEN_SHA = "1299c11d7cf632ef3b4e11937501358ada021bbdf7c47638d13c0ee982f2e79c"
PINNED = {
    "model-00001-of-00005.safetensors": [
        4979902192,
        "5a71f20826869005cc37b4c3c9ddfcff919a7235eda1452047aab5c86a305fe6"
    ],
    "model-00002-of-00005.safetensors": [
        4931296592,
        "71b2f3c8e4aa3b72e0a8dc5375d9c657007a05df79b602a497bd874738b2b54b"
    ],
    "model-00003-of-00005.safetensors": [
        4931296656,
        "32e2da0780a1b277562d52650cf572dfdd296fea78e29d6b15019e4d7d5e8950"
    ],
    "model-00004-of-00005.safetensors": [
        4931296656,
        "0ce07b2279dd6f0b42b2e40c4fd39c42c2cbbb39caf009fa92fb22c0ce5beda6"
    ],
    "model-00005-of-00005.safetensors": [
        4601000928,
        "35529638fdd1588f39205a882a72251d838d2dfc4e42657b3706076c39f144c4"
    ],
    "tokenizer.model": [
        4689074,
        "1299c11d7cf632ef3b4e11937501358ada021bbdf7c47638d13c0ee982f2e79c"
    ]
}
CHUNK = 8 * 1024**2


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def gemma_native_key(key):
    return key.removeprefix("language_model.").removeprefix("vision_tower.")


def small_sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def signature(path):
    st = Path(path).stat()
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def load_backend(path, expected_sha):
    require(expected_sha and len(expected_sha) == 64, "Specify the reviewed native-hash backend SHA256.")
    require(small_sha(path) == expected_sha.lower(), "Backend changed since review; no execution.")
    spec = importlib.util.spec_from_file_location("reviewed_encoder_backend", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ("sha256", "tensor_header", "atomic_json", "exclusive_lock"):
        require(callable(getattr(module, name, None)), "Backend missing helper: " + name)
    return module


class Build:
    def __init__(self, backend, *, work=WORK, cache=CACHE, baseline=BASELINE, output=DESTINATION):
        self.b = backend
        self.work, self.cache = Path(work), Path(cache)
        self.baseline, self.output = Path(baseline), Path(output)
        self.baseline_signature = None
        self.progress = {"task": "gemma_ltx_bf16_derived_encoder", "revision": REVISION,
                         "author_declared_variant": "text-only abliteration", "semantic_effectiveness": "not_independently_proven",
                         "runtime_verified": False, "live_target_replaced": False, "status": "prepared"}

    def event(self, status, **details):
        self.progress.update(status=status, time_utc=datetime.now(timezone.utc).isoformat(), **details)
        self.b.atomic_json(self.work / "progress.json", self.progress)
        with (self.work / "events.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(canonical(self.progress).decode("utf-8") + "\n")
            stream.flush(); os.fsync(stream.fileno())

    def verify(self, path, size, expected_sha):
        require(path.is_file() and path.stat().st_size == size, "Source size mismatch: " + path.name)
        before = signature(path)
        require(self.b.sha256(path) == expected_sha, "Source SHA256 mismatch: " + path.name)
        require(before == signature(path), "Source changed while hashing: " + path.name)
        return before

    def acquire(self):
        # Process-local resource limits, before importing HF/Xet. No global settings changed.
        os.environ["HF_XET_HIGH_PERFORMANCE"] = "0"
        os.environ["HF_XET_NUM_CONCURRENT_RANGE_GETS"] = "2"
        os.environ["HF_XET_CACHE"] = str(self.cache / "xet")
        os.environ["HF_XET_CHUNK_CACHE_SIZE_BYTES"] = "0"
        os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "60")
        from huggingface_hub import HfApi, hf_hub_download
        info = HfApi().model_info(REPO, revision=REVISION, files_metadata=True)
        require(info.sha == REVISION, "Official source revision did not resolve to pinned commit.")
        files = {x.rfilename: x for x in info.siblings}
        for name, (size, sha) in PINNED.items():
            row = files.get(name)
            require(row and row.size == size and row.lfs and row.lfs.sha256 == sha,
                    "Pinned author source metadata mismatch: " + name)
        self.b.atomic_json(self.work / "source-manifest.json", [
            {"repo": REPO, "revision": REVISION, "filename": name, "size": size, "sha256": sha,
             "url": f"https://huggingface.co/{REPO}/resolve/{REVISION}/{name}"}
            for name, (size, sha) in PINNED.items()])
        need = sum(x[0] for x in PINNED.values()) + self.baseline.stat().st_size + 4 * 1024**3
        parent = self.cache
        while not parent.exists(): parent = parent.parent
        require(shutil.disk_usage(parent).free >= need, "Insufficient disk space for sources, output stage and reserve.")
        self.event("source_download_started", allowlisted_files=len(PINNED), required_source_bytes=sum(x[0] for x in PINNED.values()), max_file_download_workers=2)
        def one(name):
            size, sha = PINNED[name]
            path = Path(hf_hub_download(REPO, name, revision=REVISION, cache_dir=str(self.cache / "hub"), etag_timeout=30))
            stat = self.verify(path, size, sha)
            if name.endswith(".safetensors"): self.b.tensor_header(path)
            return {"path": str(path), "size": size, "sha256": sha, "signature": stat, "status": "downloaded_verified"}
        found = {}
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="gemma-ltx-source") as pool:
            jobs = {pool.submit(one, name): name for name in PINNED}
            pending = set(jobs)
            try:
                while pending:
                    done, pending = wait(pending, timeout=30, return_when=FIRST_COMPLETED)
                    for future in sorted(done, key=lambda x: jobs[x]):
                        name = jobs[future]; found[name] = future.result()
                        self.b.atomic_json(self.work / "verified-sources.json", found)
                        self.event("source_verified", completed_files=len(found), completed_bytes=sum(x["size"] for x in found.values()), last_completed=name)
            except Exception:
                for future in pending: future.cancel()
                raise
        return {name: found[name] for name in PINNED}

    def mapping(self, sources):
        baseline, base_start = self.b.tensor_header(self.baseline)
        model = {k: v for k, v in baseline.items() if k != "__metadata__"}
        require(len(model) == 1066 and sum(v["dtype"] == "BF16" for v in model.values()) == 1065 and model["spiece_model"]["dtype"] == "U8", "Baseline is not the expected native1065BF16+tokenizer schema.")
        require(model["model.embed_tokens.weight"]["shape"] == [262208, 3840], "Unexpected native embedding geometry.")
        lookup = {}
        for filename, row in sources.items():
            if filename == "tokenizer.model": continue
            h, start = self.b.tensor_header(Path(row["path"]))
            for key, value in h.items():
                if key == "__metadata__": continue
                mapped = gemma_native_key(key)
                require(mapped in model and mapped != "spiece_model", "Unexpected source tensor outside complete native Gemma schema: " + key)
                require(mapped not in lookup and value["dtype"] == "BF16" and (value["dtype"], value["shape"]) == (model[mapped]["dtype"], model[mapped]["shape"]), "Duplicate/incompatible source tensor: " + key)
                lookup[mapped] = (filename, key, start + value["data_offsets"][0], value["data_offsets"][1] - value["data_offsets"][0])
        require(set(lookup) == set(model) - {"spiece_model"}, "Source does not supply every native model tensor.")
        token = sources["tokenizer.model"]
        require(token["size"] == model["spiece_model"]["shape"][0] and token["sha256"] == TOKEN_SHA, "Tokenizer shape/SHA differs.")
        # Native embedded tokenizer bytes, not only a config declaration.
        offsets = model["spiece_model"]["data_offsets"]
        require(self.b.sha256(self.baseline, start=base_start + offsets[0], count=offsets[1] - offsets[0]) == TOKEN_SHA, "Native tokenizer bytes differ from author source.")
        lookup["spiece_model"] = ("tokenizer.model", "<whole serialized tokenizer>", 0, token["size"])
        tensors, provenance, offset = {}, [], 0
        for key, value in model.items():
            filename, original, begin, length = lookup[key]
            tensors[key] = {"dtype": value["dtype"], "shape": value["shape"], "data_offsets": [offset, offset + length]}
            provenance.append({"key": key, "source_file": filename, "source_tensor": original, "source_offset": begin,
                               "length": length, "output_data_offsets": [offset, offset + length], "dtype": value["dtype"], "shape": value["shape"], "source_sha256": sources[filename]["sha256"]})
            offset += length
        metadata = {"format": "pt", "source_repo": REPO, "source_revision": REVISION,
                    "conversion": "native_LTX_Gemma3_full48_schema_v1", "variant": "author-declared_text-only_abliteration; runtime_unverified"}
        raw = canonical({"__metadata__": metadata, **tensors}); raw += b" " * ((-len(raw)) % 8)
        header = struct.pack("<Q", len(raw)) + raw
        return header, provenance, len(header) + offset

    def repack(self, sources, header, provenance, expected_size):
        self.output.parent.mkdir(parents=True, exist_ok=True)
        stage = self.output.with_name(self.output.name + ".partial")
        checkpoint = self.work / "repack-checkpoint.json"
        require(not stage.is_symlink(), "Partial must be an owned regular file, not a link.")
        fingerprint = hashlib.sha256(canonical({"revision": REVISION, "sources": {k: r["sha256"] for k, r in sources.items()}, "header_sha256": hashlib.sha256(header).hexdigest(), "version": 1})).hexdigest()
        receipt = self.work / "build-manifest.json"
        if self.output.exists() or self.output.is_symlink():
            require(not self.output.is_symlink(), "Pool output is an unexpected link; refusing to replace or reuse it.")
            require(receipt.is_file(), "Existing output has no matching build receipt; refusing overwrite.")
            prior = json.loads(receipt.read_text(encoding="utf-8"))
            require(prior.get("fingerprint") == fingerprint and self.output.stat().st_size == expected_size and self.b.sha256(self.output) == prior.get("sha256"), "Existing output differs from verified derived file; refusing overwrite.")
            return prior
        if stage.exists():
            require(checkpoint.is_file(), "Existing partial has no ownership checkpoint; manual review required.")
            cp = json.loads(checkpoint.read_text(encoding="utf-8"))
            require(cp.get("fingerprint") == fingerprint, "Partial belongs to another source/schema; refusing overwrite.")
            completed = cp["completed_tensors"]
            require(type(completed) is int and 0 <= completed <= len(provenance), "Invalid checkpoint count.")
            boundary = len(header) + (provenance[completed - 1]["output_data_offsets"][1] if completed else 0)
            require(cp["verified_boundary"] == boundary and stage.stat().st_size >= boundary, "Partial boundary mismatch.")
            with stage.open("r+b") as stream:
                require(stream.read(len(header)) == header, "Partial header differs.")
                # Recheck committed bytes against freshly SHA-verified inputs before resuming.
                for row in provenance[:completed]:
                    with Path(sources[row["source_file"]]["path"]).open("rb") as original:
                        original.seek(row["source_offset"])
                        stream.seek(len(header) + row["output_data_offsets"][0])
                        remaining = row["length"]
                        while remaining:
                            length = min(CHUNK, remaining)
                            require(stream.read(length) == original.read(length), "Committed partial bytes changed; refusing silent recovery.")
                            remaining -= length
                stream.truncate(boundary)
        else:
            require(not stage.is_symlink(), "Partial path is an unexpected link.")
            with stage.open("xb") as stream:
                stream.write(header); stream.flush(); os.fsync(stream.fileno())
            completed, boundary = 0, len(header)
            self.b.atomic_json(checkpoint, {"fingerprint": fingerprint, "completed_tensors": 0, "verified_boundary": boundary})
        with ExitStack() as stack:
            readers = {name: stack.enter_context(Path(row["path"]).open("rb")) for name, row in sources.items()}
            writer = stack.enter_context(stage.open("r+b")); writer.seek(boundary)
            for index, row in enumerate(provenance[completed:], completed):
                source = readers[row["source_file"]]; source.seek(row["source_offset"]); remaining = row["length"]
                while remaining:
                    block = source.read(min(CHUNK, remaining)); require(block, "Truncated source during stream copy.")
                    writer.write(block); remaining -= len(block)
                writer.flush(); os.fsync(writer.fileno())
                boundary = writer.tell()
                self.b.atomic_json(checkpoint, {"fingerprint": fingerprint, "completed_tensors": index + 1, "verified_boundary": boundary})
                if index % 20 == 0 or index + 1 == len(provenance):
                    self.event("repacking", copied_tensors=index + 1, total_tensors=len(provenance), output_bytes=boundary)
        require(stage.stat().st_size == expected_size, "Output stage byte count differs.")
        for row in sources.values(): require(signature(row["path"]) == row["signature"], "Source changed after verification.")
        output_header, _ = self.b.tensor_header(stage)
        native, _ = self.b.tensor_header(self.baseline)
        geometry = lambda h: {k: (v["dtype"], v["shape"]) for k, v in h.items() if k != "__metadata__"}
        require(geometry(output_header) == geometry(native), "Final schema differs from native encoder.")
        if self.baseline_signature is not None:
            require(signature(self.baseline) == self.baseline_signature, "Native baseline changed during conversion.")
        token_row = next(row for row in provenance if row["key"] == "spiece_model")
        if token_row["source_file"] == "tokenizer.model":
            require(self.b.sha256(stage, start=len(header) + token_row["output_data_offsets"][0], count=token_row["length"]) == sources["tokenizer.model"]["sha256"], "Output embedded tokenizer bytes differ.")
        digest = self.b.sha256(stage)
        manifest = {"path": str(self.output), "size": expected_size, "sha256": digest, "fingerprint": fingerprint,
                    "repo": REPO, "revision": REVISION, "status": "derived_verified_not_runtime_tested", "precision": "1065BF16_model_tensors_plus1U8_serialized_tokenizer",
                    "author_declared_variant": "text-only abliteration", "independently_proven_alignment_removal": False,
                    "native_all_layer_feature_width": 188160, "preserved_trained_ltx_conditioning_width": 6144, "projection_parameters_written": False, "runtime_verified": False, "live_target_replaced": False, "per_key_provenance": provenance}
        self.b.atomic_json(receipt, manifest)  # Ready-to-publish receipt also recovers a crash after publish.
        os.link(stage, self.output)  # Atomic create-if-absent, same directory/volume; never replace a target.
        stage.unlink()  # Only this build's now-published staging hardlink.
        return manifest

    def run(self):
        self.work.mkdir(parents=True, exist_ok=True)
        with self.b.exclusive_lock(self.work / "build.lock"):
            try:
                require(self.baseline.is_file(), "Verified native baseline is absent.")
                self.baseline_signature = self.verify(self.baseline, 24379468890, BASELINE_SHA)
                sources = self.acquire()
                header, provenance, size = self.mapping(sources)
                self.b.atomic_json(self.work / "tensor-map.json", provenance)
                result = self.repack(sources, header, provenance, size)
                self.event("derived_file_verified_not_applied", output=str(self.output), size=result["size"], sha256=result["sha256"])
                return result
            except Exception as error:
                # External error text can contain signed URLs; do not serialize it.
                self.event("failed", error_type=type(error).__name__, error_category="local_validation_or_acquisition_failed")
                raise RuntimeError("Gemma build failed; inspect local progress/category. External exception details are not logged.") from None


def dry_test(backend):
    """Exercise real stream/restart/atomic-publish code with tiny synthetic bytes only."""
    require(gemma_native_key("language_model.model.layers.47.self_attn.q_proj.weight") == "model.layers.47.self_attn.q_proj.weight", "Text prefix mapping failed.")
    require(gemma_native_key("vision_tower.vision_model.encoder.layers.26.mlp.fc1.weight") == "vision_model.encoder.layers.26.mlp.fc1.weight", "Vision prefix mapping failed.")
    with tempfile.TemporaryDirectory(prefix="gemma-ltx-repack-fixture-") as directory:
        root = Path(directory); src = root / "source"; src.write_bytes(b"abcdTOKEN")
        sources = {"fixture": {"path": str(src), "signature": signature(src), "sha256": small_sha(src)}}
        header_map = {"a": {"dtype": "BF16", "shape": [2], "data_offsets": [0, 4]}, "spiece_model": {"dtype": "U8", "shape": [5], "data_offsets": [4, 9]}}
        raw = canonical(header_map); raw += b" " * ((-len(raw)) % 8); header = struct.pack("<Q", len(raw)) + raw
        baseline = root / "native.safetensors"; baseline.write_bytes(header + src.read_bytes())
        build = Build(backend, work=root, baseline=baseline, output=root / "out.safetensors")
        provenance = [{"key": "a", "source_file": "fixture", "source_offset": 0, "length": 4, "output_data_offsets": [0, 4]}, {"key": "spiece_model", "source_file": "fixture", "source_offset": 4, "length": 5, "output_data_offsets": [4, 9]}]
        result = build.repack(sources, header, provenance, len(header) + 9)
        require(build.output.read_bytes() == baseline.read_bytes(), "Tiny stream copy differs.")
        require(build.repack(sources, header, provenance, len(header) + 9)["sha256"] == result["sha256"], "Exact existing output cannot be reused.")
        build.output.write_bytes(b"wrong")
        try: build.repack(sources, header, provenance, len(header) + 9)
        except RuntimeError: pass
        else: raise AssertionError("Existing different output was not blocked.")
        # New destination: simulate a crash after writing first tensor plus uncommitted garbage.
        build.output = root / "resumed.safetensors"
        cp = json.loads((root / "repack-checkpoint.json").read_text()); cp.update(completed_tensors=1, verified_boundary=len(header) + 4)
        backend.atomic_json(root / "repack-checkpoint.json", cp)
        stage = build.output.with_name(build.output.name + ".partial"); stage.write_bytes(header + b"abcdUNCOMMITTED")
        build.repack(sources, header, provenance, len(header) + 9)
        require(build.output.read_bytes() == baseline.read_bytes(), "Resume did not trim uncommitted bytes and finish exact copy.")
        return {"status": "passed", "checks": ["text_and_vision_namespace_mapping", "stream_bytes_equal", "exact_existing_reuse", "different_existing_refused", "checkpoint_resume_exact"], "gpu_jobs": 0, "network_calls": 0, "live_asset_mutations": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--dry-test", action="store_true")
    parser.add_argument("--after-24-25-qa", action="store_true", help="Operator attests current24/25 actualQA is complete and a later acquisition run is explicitly authorized.")
    parser.add_argument("--backend", type=Path, default=BACKEND)
    parser.add_argument("--backend-sha256")
    args = parser.parse_args()
    if not args.execute and not args.dry_test:
        print(json.dumps({"status": "plan_only_deferred_until_24_25_QA_and_explicit_go", "repo": REPO, "revision": REVISION, "source_bytes": sum(x[0] for x in PINNED.values()), "output": str(DESTINATION), "live_target_replaced": False})); return
    if args.execute:
        require(args.after_24_25_qa, "Deferred task: execution requires completed24/25 QA and explicit --after-24-25-qa operator authorization.")
    backend = load_backend(args.backend, args.backend_sha256)
    if args.dry_test: print(json.dumps(dry_test(backend))); return
    require(getattr(backend, "SHA256_FULLFILE_NATIVE_BACKEND", None) == "windows-pwsh-dotnet"
            and backend.sha256_backend_name(BASELINE) == "windows-pwsh-dotnet", "Production build requires the reviewed Windows native full-file SHA backend.")
    result = Build(backend).run()
    print(json.dumps({k: result[k] for k in ("path", "size", "sha256", "status", "runtime_verified", "live_target_replaced")}))


if __name__ == "__main__":
    main()
