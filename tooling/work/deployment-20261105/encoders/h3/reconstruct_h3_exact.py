"""Authorized exact-byte reconstruction trial; isolated NEW stage, no live writes.

The sole acceptance digest is the publisher's WHOLE candidate SHA256. Refusal
behavior and video quality remain unverified. Original full-download chunks stay
untouched. This version manages only the reconstruction stage.
"""
import argparse
from datetime import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import struct
import sys
import time
import uuid

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("h3_acquire_reconstruction_helpers", HERE / "acquire_h3_heretic.py")
acquire = importlib.util.module_from_spec(spec); spec.loader.exec_module(acquire)
REVIEWED_CORE_SHA = "4cedbccf7eabd23e28118f22f8db3381c4e272e91f321df4279602b0aca521cd"
TRANSPORT = "verified_byte_reconstruction_from_original_plus_source_ranges"


def signature(path):
    s = path.stat()
    return {"dev": s.st_dev, "ino": s.st_ino, "size": s.st_size, "mtime_ns": s.st_mtime_ns, "ctime_ns": s.st_ctime_ns}


def build_exact_stage(original, stage, raw_remote_header, original_payload_start, patches, fetch, expected_size, progress):
    """Copy existing payload, then patch exact reviewed ranges into a fresh inode."""
    before = signature(original)
    if len(raw_remote_header) + before["size"] - original_payload_start != expected_size:
        raise ValueError("Original payload size does not fit the pinned candidate")
    with original.open("rb") as source, stage.open("xb") as out:
        source.seek(original_payload_start); out.write(raw_remote_header)
        copied = 0
        while True:
            block = source.read(8 * 1024**2)
            if not block: break
            out.write(block); copied += len(block); progress("copying_native_payload", copied, 0)
        out.flush(); os.fsync(out.fileno())
    after = signature(original)
    if before != after: raise ValueError("Native source changed while copying; no publication")
    if stage.stat().st_nlink != 1 or stage.is_symlink(): raise ValueError("New stage is not an exclusive regular inode")
    network = 0
    with stage.open("r+b") as out:
        for patch in patches:
            begin, end = patch["relative_offsets"]
            first, last = len(raw_remote_header) + begin, len(raw_remote_header) + end - 1
            out.seek(first); remaining = end - begin
            with fetch(first, last) as response:
                while remaining:
                    block = response.read(min(4 * 1024**2, remaining))
                    if not block: raise ValueError("Candidate patch range truncated")
                    out.write(block); remaining -= len(block); network += len(block)
                    progress("patching_candidate_o_proj", copied, network)
            if remaining: raise ValueError("Patch length differs")
        out.flush(); os.fsync(out.fileno())
    if signature(original) != before: raise ValueError("Native source changed during reconstruction")
    if stage.stat().st_size != expected_size or stage.stat().st_nlink != 1: raise ValueError("Exclusive stage geometry changed")
    return {"original_input_stat_before": before, "original_input_stat_after": signature(original),
            "copied_native_payload_bytes": copied, "candidate_patch_network_bytes": network,
            "raw_candidate_header_bytes": len(raw_remote_header), "patches": patches}


def validate_tokenizers():
    contract = json.loads((HERE / "tokenizer-contract.json").read_text(encoding="utf-8"))
    for row in contract["files"]:
        for key in ("path", "snapshot_path"):
            if acquire.small_sha(Path(row[key])) != row["sha256"]: raise ValueError("External tokenizer changed")
    for row in contract["runtime_sources"]:
        if acquire.small_sha(Path(row["path"])) != row["sha256"]: raise ValueError("Native tokenizer implementation changed")
    return {"status": "verified_external_native_binding", "source_tokenizer_dir": contract["source_tokenizer_dir"],
            "target_tokenizer_dir": contract["target_tokenizer_dir"], "contract_sha256": acquire.small_sha(HERE / "tokenizer-contract.json")}


def load_reviewed_core():
    if acquire.small_sha(acquire.CORE) != REVIEWED_CORE_SHA: raise ValueError("Reviewed core changed")
    receipt = HERE / "native-sha-verification.bound.json"
    proof = json.loads(receipt.read_text(encoding="utf-8")); actual = proof.get("actual_readonly_asset", {})
    if not (proof.get("status") == "passed" and proof.get("subject_sha256") == REVIEWED_CORE_SHA
            and proof.get("backend_strategy") == "windows-pwsh-dotnet" and actual.get("size", 0) >= 256 * 1024**2
            and actual.get("actual_sha256") == actual.get("expected_sha256") and actual.get("native_process_observed") is True
            and actual.get("digest_identity_verified") is True and actual.get("before_after_stat_identical") is True):
        raise ValueError("Native full-file SHA proof does not bind the reviewed core")
    spec = importlib.util.spec_from_file_location("h3_exact_reviewed_core", acquire.CORE)
    core = importlib.util.module_from_spec(spec); spec.loader.exec_module(core)
    if core.SHA256_FULLFILE_NATIVE_BACKEND != "windows-pwsh-dotnet": raise ValueError("Native hashing backend changed")
    return core, receipt


def retained_chunks():
    seen = {}
    for path in acquire.CACHE.iterdir():
        match = re.fullmatch(r"(\d{14})\.(bin|downloading)", path.name)
        if match and acquire.regular_file(path):
            start = int(match[1]); size = path.stat().st_size
            if start not in seen or match[2] == "bin": seen[start] = size
    return sum(seen.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if not args.execute: raise SystemExit("Metadata already prepared; --execute is required for the authorized reconstruction trial")
    core, receipt = load_reviewed_core(); tokenizer = validate_tokenizers()
    contract = json.loads((HERE / "native-contract.json").read_text(encoding="utf-8")); reviewed = contract["source_header"]
    if acquire.read_header(acquire.LIVE) != reviewed: raise ValueError("Native H3 payload geometry changed")
    patches = [{"key": k, "shape": v["shape"], "dtype": v["dtype"], "relative_offsets": v["data_offsets"]}
               for k, v in reviewed.items() if re.fullmatch(r"model\.layers\.3[1-9]\.self_attn\.o_proj\.weight", k)]
    patches.sort(key=lambda x: x["relative_offsets"][0])
    if len(patches) != 9 or any(x["dtype"] != "BF16" for x in patches): raise ValueError("Reviewed nine edit tensors are ambiguous")
    payload = max(v["data_offsets"][1] for v in reviewed.values()); prefix_size = acquire.SIZE - payload
    with acquire.range_bytes(acquire.URL, 0, prefix_size - 1, acquire.SIZE) as response: raw_prefix = response.read(prefix_size)
    if len(raw_prefix) != prefix_size or struct.unpack("<Q", raw_prefix[:8])[0] != prefix_size - 8:
        raise ValueError("Exact raw candidate prefix length differs")
    parsed = json.loads(raw_prefix[8:]); parsed.pop("__metadata__", None)
    if parsed != reviewed: raise ValueError("Exact candidate header differs from reviewed source")
    with acquire.LIVE.open("rb") as source: native_payload_start = 8 + struct.unpack("<Q", source.read(8))[0]
    if prefix_size - native_payload_start != 184: raise ValueError("Reviewed payload start delta changed")
    cache = acquire.CACHE / "exact-reconstruction"; cache.mkdir(parents=True, exist_ok=True)
    if cache.resolve() != cache.absolute() or acquire.SOURCE.parent.resolve() != acquire.SOURCE.parent.absolute():
        raise ValueError("Isolated stage/pool resolves through a reparse point")
    stage = cache / ("candidate-" + uuid.uuid4().hex + ".assembled")
    last = [0.0]
    def progress(status, copied, network):
        if time.monotonic() - last[0] >= 5:
            acquire.atomic_json(HERE / "reconstruction-progress.json", {"timestamp": acquire.now(), "status": status,
                "native_payload_bytes_copied": copied, "candidate_patch_network_bytes": network, "candidate_size": acquire.SIZE})
            last[0] = time.monotonic()
    started = time.monotonic()
    result = build_exact_stage(acquire.LIVE, stage, raw_prefix, native_payload_start, patches,
              lambda first, last: acquire.range_bytes(acquire.URL, first, last, acquire.SIZE), acquire.SIZE, progress)
    if acquire.read_header(stage) != reviewed: raise ValueError("Reconstructed 902-key BF16 schema differs")
    tokenizer = validate_tokenizers()
    acquire.atomic_json(HERE / "reconstruction-progress.json", {"timestamp": acquire.now(), "status": "verifying_native_full_sha256", **result})
    timing = {}
    def measured_sha(path):
        before = time.monotonic(); value = core.sha256(path)
        timing.update(full_sha_seconds=time.monotonic()-before, actual_sha256=value, backend=core.sha256_backend_name(path))
        return value
    # This calls the real full-file digest once and atomically creates only if absent.
    acquire.publish_verified(stage, acquire.SOURCE, acquire.SIZE, acquire.EXPECTED, measured_sha)
    # Publish the manifest only after the whole digest matches.
    historical = retained_chunks()
    row = acquire.asset("downloaded_verified")
    row.update(transport=TRANSPORT, verified_at=acquire.now(), source_tokenizer_dir=tokenizer["source_tokenizer_dir"],
               target_tokenizer_dir=tokenizer["target_tokenizer_dir"], core_sha256=REVIEWED_CORE_SHA,
               sha256_backend="windows-pwsh-dotnet", native_large_file_receipt=str(receipt), native_large_file_receipt_sha256=acquire.small_sha(receipt),
               original_full_download_bytes_retained_as_partial_historical=historical, candidate_patch_network_bytes=result["candidate_patch_network_bytes"],
               raw_candidate_header_network_bytes=len(raw_prefix), live_replacement_performed=False)
    result.update(status="downloaded_verified", transport=TRANSPORT, asset=row, tokenizer=tokenizer, sha256_verification=timing,
                  total_trial_seconds=time.monotonic()-started, background_downloader_terminated=False,
                  original_full_download_bytes_retained_as_partial_historical=historical, stage=str(stage), gpu_used=False, live_replacement_performed=False)
    acquire.atomic_json(HERE / "reconstruction-result.json", result)
    acquire.atomic_json(HERE / "models-manifest.json", [row]); acquire.atomic_json(HERE / "acquisition-result.json", row)
    provenance = json.loads((HERE / "source-provenance.json").read_text(encoding="utf-8")); provenance.update(asset=row, acquired_at=acquire.now(), acquisition_transport=TRANSPORT)
    acquire.atomic_json(HERE / "source-provenance.json", provenance)
    acquire.atomic_json(HERE / "reconstruction-progress.json", {"timestamp": acquire.now(), "status": "downloaded_verified", "asset_size": acquire.SIZE, "transport": TRANSPORT})
    acquire.atomic_json(HERE / "progress.json", {"timestamp": acquire.now(), "status": "downloaded_verified", "bytes_complete_or_staged": acquire.SIZE,
                "bytes_total": acquire.SIZE, "fraction": 1.0, "sha256_verified": True, "transport": TRANSPORT,
                "original_full_download_bytes_retained_as_partial_historical": historical, "candidate_patch_network_bytes": result["candidate_patch_network_bytes"],
                "note": "51GB describes the verified final artifact, not bytes downloaded over the network."})
    # The verified pool link now owns this inode. Keep original partial cache and directories.
    stage.unlink()
    print(json.dumps(result, ensure_ascii=True), flush=True)


if __name__ == "__main__": main()
