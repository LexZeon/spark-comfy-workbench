#!/usr/bin/env python3
"""Audit encoder assets; explicitly pair compatible local safetensors before replacing.

Names, instruction_tuning, chat templates and safetyhook metadata cannot establish
whether a model is censored, neutralized or semantically equivalent. Alignment is
always reported as unknown. No torch/pickle loading, asset deletion or backend kill. The bounded handle
probe may time out and terminate only its own diagnostic subprocess.

Examples:
  python purge_and_align_encoders.py --root C:/ComfyUI --report audit.json
  python purge_and_align_encoders.py --root C:/ComfyUI --plan pairs.json
  python purge_and_align_encoders.py --root C:/ComfyUI --plan pairs.json --apply --quiescent
  python purge_and_align_encoders.py --root C:/ComfyUI --rollback journal.jsonl --apply --quiescent

Plan is a list of {target, source, expected_source_sha256, architecture?}, with
optional expected_target_sha256, target_tokenizer_dir, source_tokenizer_dir and
mode="copy" (default) or "symlink" (copy fallback). An explicit architecture
attests provenance when config/header evidence is missing; it proves no semantics.
All paths must be inside declared roots. Backups remain for operator review.
Each os.replace is atomic; the multi-file transaction is NOT globally atomic.
Quiescence must last throughout the operation. Observations cannot find all mmap
users or eliminate hostile directory races; --quiescent is an operator attestation.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
from collections import deque
from contextlib import contextmanager, ExitStack
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import sysconfig
import tempfile
import time
import urllib.request
import uuid

ENCODER = re.compile(r"(?:u?mt5[_-]?xxl|t5[_-]?xxl|t5-v1[_-]1-xxl|gemma[_-]?[23]|qwen3[_-]?vl|clip[_-]?l|mistral[_-]3[_-]small)", re.I)
GENERIC = re.compile(r"(?:model(?:-\d+-of-\d+)?\.safetensors|pytorch_model(?:-\d+-of-\d+)?\.bin)$", re.I)
TOKEN_FILES = {"tokenizer.json", "tokenizer.model", "spiece.model", "sentencepiece.bpe.model",
               "vocab.json", "merges.txt", "added_tokens.json", "special_tokens_map.json", "tokenizer_config.json"}
TOKEN_BYTES = {"spiece_model", "tekken_model"}
FAMILIES = {"t5", "umt5", "gemma2", "gemma3", "clip_l", "qwen3vl_32b", "mistral3_small"}
H3_TARGET = "qwen3vl_32b_minimax_h3_bf16.safetensors"
ENCODER_POLICIES = {
    "21": {"family":"umt5","basename":"umt5_xxl_fp16.safetensors","purpose":"Wan image-to-video"},
    "23": {"family":"gemma3","basename":"gemma_3_12B_it.safetensors","purpose":"LTX-2.3 audio-video"},
    "24": {"family":"mistral3_small","basename":"mistral_3_small_flux2_bf16.safetensors","purpose":"FLUX.2-Dev; not FLUX.1/T5/CLIP"},
    "25": {"family":"qwen3vl_32b","basename":H3_TARGET,"hidden_size":5120,"purpose":"NEW H3 workflow cloned from verified19 after explicit compatible swap"},
}
LIMIT = 128 * 1024 * 1024
NATIVE_SHA_MIN_BYTES = 256 * 1024 * 1024
SHA256_FULLFILE_NATIVE_BACKEND = "windows-pwsh-dotnet"
NATIVE_SHA_SCRIPT = """param([Parameter(Mandatory=$true)][string]$LiteralPath)
$ErrorActionPreference = 'Stop'
try {
    [Console]::Out.WriteLine((Get-FileHash -LiteralPath $LiteralPath -Algorithm SHA256).Hash.ToLowerInvariant())
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
"""
DTYPE_BYTES = {"BOOL":1,"U8":1,"I8":1,"I16":2,"U16":2,"I32":4,"U32":4,"I64":8,"U64":8,
               "BF16":2,"F16":2,"F32":4,"F64":8,"F8_E4M3":1,"F8_E5M2":1,"F8_E8M0":1}


def absolute(value):
    return Path(os.path.abspath(os.path.expandvars(os.path.expanduser(str(value)))))


def failure(path, error):
    return f"{path}: {type(error).__name__}: {error}; winerror={getattr(error, 'winerror', None)}; errno={getattr(error, 'errno', None)}"


def atomic_json(path, value):
    path = absolute(path); path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists(): temporary.unlink()


@contextmanager
def exclusive_lock(path):
    path = absolute(path); token = uuid.uuid4().hex
    try: descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except OSError as error: raise RuntimeError(failure(path, error) + "; inspect existing lock; no automatic stale-lock removal") from error
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(json.dumps({"pid":os.getpid(),"token":token,"time":time.time()})); stream.flush(); os.fsync(stream.fileno())
        yield path
    finally:
        try:
            if small_json(path).get("token") == token: path.unlink()
        except (OSError, ValueError): pass


def signature(path, follow=False):
    s = path.stat() if follow else path.lstat()
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns, stat.S_IFMT(s.st_mode)]


def _on_windows():
    return os.name == "nt"


def sha256_backend_name(path, start=0, count=None):
    """Selection hint, not an execution receipt; an unavailable executable falls back."""
    return SHA256_FULLFILE_NATIVE_BACKEND if (start == 0 and count is None and Path(path).stat().st_size >= NATIVE_SHA_MIN_BYTES
            and _on_windows() and (shutil.which("pwsh.exe") or shutil.which("pwsh"))) else "python-hashlib"


def _native_full_sha256(path, size):
    executable = shutil.which("pwsh.exe") or shutil.which("pwsh")
    if not executable: return None  # Portable full Python fallback, never skip verification.
    temporary = None
    try:
        descriptor, name = tempfile.mkstemp(prefix="sparkai-sha256-", suffix=".ps1", dir=tempfile.gettempdir())
        temporary = Path(name)
        with os.fdopen(descriptor, "w", encoding="utf-8-sig", newline="\n") as stream:
            stream.write(NATIVE_SHA_SCRIPT); stream.flush(); os.fsync(stream.fileno())
        command = [executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(temporary), "-LiteralPath", str(absolute(path))]
        # Constant script only; the user path is a separate literal argument, never source code.
        try:
            result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
                                    timeout=max(300, min(3600, size / (16 * 1024**2) + 30)),
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except FileNotFoundError: return None  # Executable disappeared after PATH lookup.
        except subprocess.CalledProcessError as error:
            raise RuntimeError(f"Native SHA256 failed for {path}; exit={error.returncode}; {(error.stderr or '').strip()[:800]}") from error
        value = result.stdout.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", value): raise ValueError(f"Invalid native SHA256 output for {path}")
        return value
    finally:
        if temporary is not None:
            try: temporary.unlink()  # Exact own mkstemp file only; no directory/glob cleanup.
            except FileNotFoundError: pass


def sha256(path, start=0, count=None):
    path = Path(path)
    if start < 0 or (count is not None and count < 0): raise ValueError("Hash offset/count must be nonnegative")
    before = (signature(path), signature(path, True))
    value = None
    if start == 0 and count is None and before[1][2] >= NATIVE_SHA_MIN_BYTES and _on_windows():
        value = _native_full_sha256(path, before[1][2])
    if value is None:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            stream.seek(start)
            while count is None or count > 0:
                chunk = stream.read(8 * 1024 * 1024 if count is None else min(count, 8 * 1024 * 1024))
                if not chunk:
                    if count: raise ValueError(f"Truncated input: {path}")
                    break
                digest.update(chunk)
                if count is not None: count -= len(chunk)
        value = digest.hexdigest()
    if not re.fullmatch(r"[0-9a-f]{64}", value): raise ValueError(f"Invalid SHA256 digest for {path}")
    if (signature(path), signature(path, True)) != before: raise RuntimeError(f"File changed during SHA256 verification: {path}")
    return value


def small_json(path):
    if path.stat().st_size > LIMIT: raise ValueError(f"JSON exceeds {LIMIT} bytes: {path}")
    with path.open("r", encoding="utf-8-sig") as stream: return json.load(stream)


def tensor_header(path):
    with path.open("rb") as stream:
        raw = stream.read(8)
        if len(raw) != 8: raise ValueError(f"Not a safetensors file: {path}")
        length = struct.unpack("<Q", raw)[0]
        if not 2 <= length <= LIMIT: raise ValueError(f"Invalid safetensors header length: {path}")
        data = stream.read(length)
        if len(data) != length: raise ValueError(f"Truncated safetensors header: {path}")
        header = json.loads(data)
    if not isinstance(header, dict): raise ValueError(f"Invalid tensor map: {path}")
    payload = path.stat().st_size - 8 - length
    intervals = []
    for key, value in header.items():
        if key == "__metadata__": continue
        if not isinstance(value, dict) or not isinstance(value.get("shape"), list):
            raise ValueError(f"Invalid tensor entry {key}: {path}")
        shape, offsets = value["shape"], value.get("data_offsets")
        if any(type(n) is not int or n < 0 for n in shape) or not isinstance(offsets, list) or len(offsets) != 2:
            raise ValueError(f"Invalid shape/offsets {key}: {path}")
        if any(type(n) is not int for n in offsets) or not 0 <= offsets[0] <= offsets[1] <= payload:
            raise ValueError(f"Out-of-bounds tensor {key}: {path}")
        width = DTYPE_BYTES.get(value.get("dtype"))
        if width is None or offsets[1] - offsets[0] != math.prod(shape) * width: raise ValueError(f"Invalid dtype/byte length {key}: {path}")
        if offsets[1] > offsets[0]: intervals.append(tuple(offsets))
    intervals.sort()
    if intervals and (intervals[0][0] != 0 or intervals[-1][1] != payload or any(a[1] != b[0] for a,b in zip(intervals,intervals[1:]))): raise ValueError(f"Non-contiguous/overlapping tensor storage: {path}")
    if not intervals and payload: raise ValueError(f"Unmapped tensor payload: {path}")
    return header, 8 + length


def neighboring_metadata(path, roots):
    result = {}
    directory = path.parent
    for _ in range(6):
        for name in ("config.json", "tokenizer_config.json", "special_tokens_map.json"):
            candidate = directory / name
            if name not in result and candidate.is_file():
                result[name] = small_json(candidate)
        if ("config.json" in result and "tokenizer_config.json" in result) or directory in roots: break
        if directory.parent == directory: break
        directory = directory.parent
    return result


def architecture(path, header, metadata):
    declared = []
    def visit(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in {"model_type", "architectures", "_class_name"}: declared.append(str(item).lower())
                if isinstance(item, (dict, list)): visit(item)
        elif isinstance(value, list):
            for item in value: visit(item)
    visit(metadata)
    meta = header.get("__metadata__", {})
    if isinstance(meta, dict):
        visit(meta)
        for key in ("config", "model_config"):
            try: visit(json.loads(meta[key]))
            except (KeyError, TypeError, ValueError): pass
    def classify(text):
        if re.search(r"qwen3[_-]?vl", text): return "qwen3vl"
        if re.search(r"mistral[_-]?3[_-]?small|mistral3for|mistral3", text): return "mistral3_small"
        if re.search(r"clip[_-]?l|cliptextmodel|clip_text_model", text): return "clip"
        if re.search(r"(?:umt5|u_mt5)", text): return "umt5"
        if re.search(r"gemma[_-]?3", text): return "gemma3"
        if re.search(r"gemma[_-]?2", text): return "gemma2"
        if re.search(r"(?:\bt5\b|t5for|t5encoder|t5[_-])", text): return "t5"
        return None
    families = {f for value in declared if (f := classify(value))}
    if len(families) > 1: return "unknown", "conflicting_metadata"
    def specialize(family):
        dims = embedding_widths(header)
        if family == "qwen3vl": return "qwen3vl_32b" if dims == {5120} else "qwen3vl_unknown_size"
        if family == "clip": return "clip_l" if dims == {768} else "clip_unknown_size"
        return family
    if families: return specialize(families.pop()), "metadata"
    hint = classify(str(path).lower())
    return (specialize(hint), "path_hint") if hint else ("unknown", "unknown")


def embedding_widths(header):
    return {v["shape"][1] for k,v in header.items() if k != "__metadata__" and isinstance(v,dict)
            and k.endswith(("embed_tokens.weight","token_embedding.weight","shared.weight")) and len(v.get("shape",[])) == 2}


def visual_keys(header):
    return {k for k in header if re.search(r"(?:^|\.)(?:visual|vision_model|vision_tower)\.",k)}


def architecture_policy(target, source, th, sh, family):
    if family == "qwen3vl_32b" or target.name.casefold() == H3_TARGET.casefold():
        if target.name.casefold() != H3_TARGET.casefold() or family != "qwen3vl_32b": raise ValueError("H3 swaps are restricted to the exact canonical 32B encoder basename")
        if embedding_widths(th) != {5120} or embedding_widths(sh) != {5120}: raise ValueError("H3 requires hidden_size5120; no reshape/projection conversion is permitted")
        if not visual_keys(th) or visual_keys(th) != visual_keys(sh): raise ValueError("H3 requires the original complete visual component keys and shapes")
    if family == "clip_l" and (embedding_widths(th) != {768} or embedding_widths(sh) != {768}): raise ValueError("CLIP-L must retain hidden_size768; it is not Gemma/T5")
    if family == "mistral3_small":
        layers = {int(m.group(1)) for k in sh if (m := re.search(r"(?:^|\.)model\.layers\.(\d+)\.",k))}
        if embedding_widths(sh) != {5120} or layers != set(range(30)) or not visual_keys(sh): raise ValueError("FLUX.2 Mistral requires original5120-hidden/30-layer/vision structure, never H3/T5/CLIP projection")
    return {"status":"passed_structural_only","family":family,"keys_and_shapes":"identical",
            "visual_components":"identical" if visual_keys(th) else "not_present",
            "hidden_sizes":sorted(embedding_widths(sh)),"semantic_fidelity":"unknown_not_proven","rlhf_neutralization":"unknown_not_independently_proven"}


def hint_names(metadata):
    found = set()
    def visit(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if str(key).lower() in {"instruction_tuning", "safetyhook", "safety_hook", "chat_template"}: found.add(str(key))
                visit(item)
        elif isinstance(value, list):
            for item in value: visit(item)
    visit(metadata)
    return sorted(found)


def scan_directory(directory):
    directories, files, errors = [], [], []
    try:
        with os.scandir(directory) as items:
            for item in items:
                try:
                    if item.is_dir(follow_symlinks=False):
                        if not item.is_symlink() and not getattr(item,"is_junction",lambda:False)(): directories.append(Path(item.path))
                    elif item.is_file(follow_symlinks=True):
                        p = Path(item.path)
                        if (p.suffix.lower() in {".safetensors", ".bin"} and (ENCODER.search(str(p)) or GENERIC.fullmatch(p.name))): files.append(p)
                        elif p.suffix.lower() == ".json" and "workflows" in [x.lower() for x in p.parts]: files.append(p)
                except OSError as error: errors.append(failure(item.path, error))
    except OSError as error: errors.append(failure(directory, error))
    return directories, files, errors


def inventory(roots, workers):
    pending, futures, files, errors = deque(roots), set(), [], []
    with cf.ThreadPoolExecutor(max_workers=workers) as pool:
        while pending or futures:
            while pending and len(futures) < workers * 2: futures.add(pool.submit(scan_directory, pending.popleft()))
            completed, futures = cf.wait(futures, return_when=cf.FIRST_COMPLETED)
            for job in completed:
                children, candidates, failures = job.result(); pending.extend(children); files.extend(candidates); errors.extend(failures)
    workflow_refs = {}
    def strings(value):
        if isinstance(value, str): yield value
        elif isinstance(value, dict):
            for item in value.values(): yield from strings(item)
        elif isinstance(value, list):
            for item in value: yield from strings(item)
    for path in files:
        if path.suffix.lower() != ".json": continue
        try:
            for value in strings(small_json(path)):
                if value.lower().endswith((".safetensors", ".bin")):
                    workflow_refs.setdefault(value.replace("\\", "/").rsplit("/", 1)[-1].casefold(), set()).add(str(path))
        except (OSError, ValueError, RecursionError) as error: errors.append(failure(path, error))
    def inspect(path):
        row = {"path": str(path), "alignment": "unknown", "active_use": "unknown",
               "workflow_references": sorted(workflow_refs.get(path.name.casefold(), []))}
        try:
            row.update(size=path.stat().st_size, symlink=path.is_symlink(), rawlink=os.readlink(path) if path.is_symlink() else None)
            metadata = neighboring_metadata(path, roots)
            h = tensor_header(path)[0] if path.suffix.lower() == ".safetensors" else {}
            row["architecture"], row["architecture_evidence"] = architecture(path, h, metadata)
            row["metadata_hints"] = hint_names(metadata)
            row["format"] = "safetensors" if h else "bin_inventory_only_no_pickle_loaded"
            if h:
                tensors={k:v for k,v in h.items() if k!="__metadata__"}; counts={}; byte_counts={}
                for key,value in tensors.items():
                    dtype=value["dtype"]; counts[dtype]=counts.get(dtype,0)+1
                    byte_counts[dtype]=byte_counts.get(dtype,0)+value["data_offsets"][1]-value["data_offsets"][0]
                row.update(dtype_counts=counts,tensorbyte_counts=byte_counts,embedding_shapes={k:v["shape"] for k,v in tensors.items() if k.endswith(("embed_tokens.weight","token_embedding.weight","shared.weight"))},
                           tokenizer_u8_keys=[k for k,v in tensors.items() if k in TOKEN_BYTES and v["dtype"]=="U8"],visual_key_count=len(visual_keys(h)),
                           strict_nonquantized_source_storage=all(v["dtype"] in {"BF16","F16"} or (v["dtype"]=="F32" and math.prod(v["shape"])<=16) or (k in TOKEN_BYTES and v["dtype"]=="U8") for k,v in tensors.items()),
                           sha256_status="not_computed_in_fast_inventory; source SHA verified only in explicit preflight")
        except (OSError, ValueError, TypeError) as error: row["error"] = failure(path, error)
        return row
    with cf.ThreadPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(inspect, sorted(set(p for p in files if p.suffix.lower() != ".json"))))
    return rows, errors


def _psutil_probe(targets):
    result = {"processes":[],"open_target_files":[],"psutil":"unavailable", "open_file_visibility":"incomplete_candidate_processes_only"}
    try: import psutil
    except ImportError:
        print(json.dumps(result),flush=True); return
    result["psutil"] = "available_bounded_probe"
    names = set()
    for target in targets:
        path = absolute(target); names.add(os.path.normcase(str(path)))
        try: names.add(os.path.normcase(str(path.resolve(strict=True))))
        except OSError: pass
    candidates = []
    for process in psutil.process_iter(["pid","name"]):
        if process.pid in {os.getpid(),os.getppid()}: continue
        try:
            name = (process.info.get("name") or "").lower()
            if not any(x in name for x in ("python","comfy","ollama","llama","lmstudio")): continue
            args = process.cmdline(); text = " ".join(args).lower()
            backend = "comfy" in name or (any(Path(x).name.lower()=="main.py" for x in args) and ("comfy" in text or "comfy" in process.cwd().lower()))
            if backend or any(x in name for x in ("ollama","llama","lmstudio")): result["processes"].append({"pid":process.pid,"name":name,"backend_hint":backend,"other_project_candidate_only":not backend})
            candidates.append((not backend,process))
        except (psutil.Error,OSError): continue
    print(json.dumps(result),flush=True)
    for _,process in sorted(candidates,key=lambda x:x[0]):
        try:
            for opened in process.open_files():
                if os.path.normcase(str(absolute(opened.path))) in names:
                    result["open_target_files"].append({"pid":process.pid,"path":opened.path})
        except (psutil.Error,OSError): pass
        print(json.dumps(result),flush=True)


def observations(urls, targets=()):
    result = {"api":[],"processes":[],"open_target_files":[],"psutil":"unavailable",
              "limits":"Hints only: candidate processes/handles are incomplete, inaccessible and mmap users may be missed."}
    for url in urls:
        try:
            with urllib.request.urlopen(url.rstrip("/")+"/queue",timeout=0.8) as response: queue=json.load(response)
            result["api"].append({"url":url,"reachable":True,"running":len(queue.get("queue_running",[])),"pending":len(queue.get("queue_pending",[]))})
        except Exception as error: result["api"].append({"url":url,"reachable":False,"error":str(error)})
    import subprocess
    base = getattr(sys,"_base_executable",None) or sys.executable
    packages = list(dict.fromkeys(p for k,p in sysconfig.get_paths().items() if k in {"purelib","platlib"}))
    command = [base,str(Path(__file__).absolute()),"--_encoder-handle-probe",*packages]
    timed_out = False
    try:
        output = subprocess.run(command,input=json.dumps(list(map(str,targets))),text=True,encoding="utf-8",errors="replace",
                                capture_output=True,timeout=8,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).stdout
    except subprocess.TimeoutExpired as error:
        output = error.stdout or ""; timed_out=True
        if isinstance(output,bytes): output=output.decode("utf-8",errors="replace")
    except OSError as error: output=""; result["psutil"]="probe_failed: "+str(error)
    for line in output.splitlines():
        try:
            snapshot=json.loads(line)
            if isinstance(snapshot,dict) and "psutil" in snapshot: result.update(snapshot)
        except ValueError: pass
    result["probe_timeout_seconds"]=8
    result["observation_timed_out"]=timed_out
    if timed_out: result["psutil"] += "; owned diagnostic subprocess timed out; partial observations only"
    return result


def require_quiescence(quiescent, urls, targets):
    if not quiescent: raise ValueError("Apply requires --quiescent: attest all possible weight consumers remain stopped/unloaded.")
    seen = observations(urls, targets)
    if any(x["reachable"] for x in seen["api"]) or any(p.get("backend_hint") for p in seen["processes"]) or seen["open_target_files"] or seen.get("observation_timed_out"):
        raise RuntimeError("Backend/open-target hints remain; stop the backend and inspect consumers before apply: " + json.dumps(seen))
    return seen


def within(path, roots):
    return any(path == root or root in path.parents for root in roots)


def checked_path(value, roots, writable=False):
    path = absolute(value)  # Never resolve the target itself: it may be a snapshot pointer.
    parent = path.parent.resolve(strict=True)
    if not within(parent, roots): raise ValueError(f"Resolved parent outside declared scan roots: {path} -> {parent}")
    if writable:
        parts = [p.lower() for p in parent.parts]
        protected = [absolute(p).resolve() for k,p in sysconfig.get_paths().items() if k in {"purelib","platlib"}]
        if "site-packages" in parts or "dist-packages" in parts or within(parent,protected): raise ValueError(f"site-packages is read-only: {path}")
        if "blobs" in parts and any(p.startswith(("models--", "datasets--", "spaces--")) for p in parts): raise ValueError(f"HF content-addressed blobs are immutable: {path}")
    if not path.is_file(): raise ValueError(f"Expected an existing regular file or file symlink: {path}")
    if not within(path.resolve(strict=True).parent, roots): raise ValueError(f"File referent outside declared scan roots: {path}")
    return path


def tokenizer_digest(path, header, payload, directory, roots):
    embedded = [(k, v) for k, v in header.items() if k != "__metadata__" and k in TOKEN_BYTES]
    if embedded:
        if len(embedded) != 1: raise ValueError(f"Ambiguous embedded tokenizer: {path}")
        name, value = embedded[0]; begin, end = value["data_offsets"]
        return {name.rsplit(".",1)[-1]: sha256(path, payload + begin, end - begin)}
    folder = absolute(directory).resolve(strict=True) if directory else path.parent
    if not within(folder.resolve(), roots): raise ValueError(f"Tokenizer directory outside scan roots: {folder}")
    files = {name: sha256(checked_path(folder / name, roots)) for name in sorted(TOKEN_FILES) if (folder / name).is_file()}
    if not files: raise ValueError(f"Tokenizer identity unavailable; supply explicit tokenizer directories: {path}")
    return files


def preflight(entry, roots):
    entry = dict(entry)
    target = checked_path(entry["target"], roots, True); source = checked_path(entry["source"], roots)
    if target.suffix.lower() == ".bin" or source.suffix.lower() == ".bin": raise ValueError(".bin is inventory-only; supply a safe compatible safetensors export.")
    if os.path.samefile(target, source): raise ValueError(f"Source and target already share an inode: {target}")
    expected = str(entry["expected_source_sha256"]).lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected): raise ValueError(f"Invalid expected source SHA256: {source}")
    before = {"target": signature(target), "referent": signature(target, True), "source": signature(source, True), "parent": signature(target.parent)}
    th, tp = tensor_header(target); sh, sp = tensor_header(source)
    tkeys, skeys = set(th) - {"__metadata__"}, set(sh) - {"__metadata__"}
    if not tkeys or tkeys != skeys or any(th[k]["shape"] != sh[k]["shape"] for k in tkeys): raise ValueError(f"Tensor keys/shapes differ: {target} <- {source}")
    for key in skeys:
        dtype, count = sh[key].get("dtype"), math.prod(sh[key]["shape"])
        if key in TOKEN_BYTES and dtype == "U8": continue
        if dtype not in {"BF16", "F16"} and not (dtype == "F32" and count <= 16): raise ValueError(f"Source is not strict non-quantized BF16/F16: {source}, tensor {key}, dtype {dtype}, elements {count}")
    tf, te = architecture(target, th, neighboring_metadata(target, roots)); sf, se = architecture(source, sh, neighboring_metadata(source, roots))
    asserted = entry.get("architecture")
    if asserted is not None and asserted not in FAMILIES: raise ValueError("Unsupported explicit architecture: " + str(asserted))
    if te == "conflicting_metadata" or se == "conflicting_metadata": raise ValueError("Conflicting architecture metadata")
    if tf != "unknown" and sf != "unknown" and tf != sf: raise ValueError(f"Cross-architecture replacement refused: {tf} -> {sf}")
    if asserted and any(f != "unknown" and f != asserted for f in (tf, sf)): raise ValueError("Explicit architecture contradicts metadata/path hints")
    if not asserted and (te != "metadata" or se != "metadata"): raise ValueError("Architecture is not established by metadata; plan must explicitly attest architecture")
    if not asserted and (tf == "unknown" or sf == "unknown"): raise ValueError("Unknown architecture")
    family = asserted or tf
    structural = architecture_policy(target,source,th,sh,family)
    if family == "qwen3vl_32b" and not (entry.get("target_tokenizer_dir") and entry.get("source_tokenizer_dir")): raise ValueError("H3 requires explicit original and source external Qwen tokenizer directories")
    if tokenizer_digest(target, th, tp, entry.get("target_tokenizer_dir"), roots) != tokenizer_digest(source, sh, sp, entry.get("source_tokenizer_dir"), roots): raise ValueError(f"Tokenizer byte identity differs: {target} <- {source}")
    if sha256(source) != expected: raise ValueError(f"Source SHA256 mismatch: {source}")
    if entry.get("expected_target_sha256") and sha256(target) != entry["expected_target_sha256"].lower(): raise ValueError(f"Target SHA256 mismatch: {target}")
    mode = entry.get("mode", "copy")
    if mode not in {"copy", "symlink"}: raise ValueError("mode must be copy or symlink")
    entry.update(target=str(target), source=str(source), expected_source_sha256=expected, before=before, resolved_parent=str(target.parent.resolve()), mode=mode,
                 family=family, structural_check=structural, precision_check={"status":"passed_nonquantized_storage","allowed":"BF16/F16 plus at most16-element F32 buffers; embedded tokenizer bytes exempt"},
                 declared_variant=entry.get("declared_variant","unspecified_operator_declaration"), variant_independently_verified=False)
    return entry


class Journal:
    def __init__(self, path):
        self.path = absolute(path)
        if self.path.suffix.lower() != ".jsonl" or self.path.is_symlink(): raise ValueError("Journal must be a non-symlink .jsonl file")
        if "site-packages" in [p.lower() for p in self.path.parts]: raise ValueError("Journal cannot write inside site-packages")
        self.path.parent.mkdir(parents=True, exist_ok=True)
    def write(self, event, **values):
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"time": time.time(), "event": event, **values}, ensure_ascii=False) + "\n"); stream.flush(); os.fsync(stream.fileno())


def fsync_copy(source, target, expected=None):
    source, target = Path(source), Path(target)
    before = signature(source, True)
    large = before[2] >= NATIVE_SHA_MIN_BYTES
    digest = None if large else hashlib.sha256()
    with source.open("rb") as inp, target.open("xb") as out:
        while chunk := inp.read(8 * 1024 * 1024):
            out.write(chunk)
            if digest is not None: digest.update(chunk)
        out.flush(); os.fsync(out.fileno())
    if signature(source, True) != before or target.stat().st_size != before[2]: raise RuntimeError(f"Source/size changed during staged copy: {source} -> {target}")
    actual = sha256(target) if large else digest.hexdigest()
    if expected and actual != expected: raise ValueError(f"Staged copy SHA256 mismatch: {target}")


def unchanged(entry):
    t, s, before = Path(entry["target"]), Path(entry["source"]), entry["before"]
    if str(t.parent.resolve()) != entry["resolved_parent"] or signature(t.parent)[:2] != before["parent"][:2]: raise RuntimeError(f"Target directory identity changed: {t}")
    if signature(t) != before["target"] or signature(t, True) != before["referent"] or signature(s, True) != before["source"]: raise RuntimeError(f"TOCTOU: source/target changed after preflight: {t} <- {s}")


def rollback(records, journal, roots):
    roots = [absolute(p).resolve(strict=True) for p in roots]
    errors = []
    for record in reversed(records):
        target = Path(record["target"]); stage = target.with_name(f".{target.name}.rollback-{uuid.uuid4().hex}")
        try:
            checked_path(target, roots, True)
            if record.get("after") and signature(target) != record["after"]: raise RuntimeError("Rollback refuses to overwrite a subsequently modified target")
            if record["backup_kind"] == "symlink":
                old = checked_path(record["old_referent"], roots)
                if (target.parent / record["rawlink"]).resolve() != old.resolve(): raise ValueError("Journal symlink destination mismatch")
                if signature(old,True) != record["old_referent_signature"]: raise RuntimeError("Original symlink referent changed; rollback refused")
                try: os.symlink(record["rawlink"], stage)
                except OSError:
                    referent = Path(record["old_referent"])
                    if signature(referent, True) != record["old_referent_signature"]: raise RuntimeError("Original symlink referent changed")
                    fsync_copy(referent, stage); journal.write("rollback_copy_fallback", target=str(target))
            else:
                checked_path(record["backup"], roots)
                if signature(Path(record["backup"])) != record["backup_signature"]: raise RuntimeError("Backup inode/content metadata changed")
                try: os.link(record["backup"], stage)
                except OSError: fsync_copy(Path(record["backup"]), stage)
            os.replace(stage, target); record["status"]="rolled_back"; journal.write("rolled_back", target=str(target), record_id=record["record_id"],transaction_id=record["transaction_id"])
        except Exception as error:
            errors.append(failure(target, error)); journal.write("rollback_failed", target=str(target), error=failure(target, error))
        finally:
            try:
                if stage.is_file() or stage.is_symlink(): stage.unlink()
            except OSError as error:
                errors.append(failure(stage,error)); journal.write("cleanup_failed",target=str(target),error=failure(stage,error))
    return errors


def apply_plan(entries, roots, journal_path, quiescent=False, urls=()):
    roots = [absolute(p).resolve(strict=True) for p in roots]
    require_quiescence(quiescent, urls, [e["target"] for e in entries])
    prepared = [preflight(entry, roots) for entry in entries]  # Entire plan before any backup/replacement.
    identities = [os.path.normcase(e["target"]) for e in prepared]
    if len(identities) != len(set(identities)): raise ValueError("Duplicate plan targets")
    with ExitStack() as locks:
        for path in sorted(identities):
            target = Path(path); locks.enter_context(exclusive_lock(target.with_name(f".{target.name}.encoder-align.lock")))
        return _apply_prepared(prepared, journal_path, quiescent, urls, identities, roots)


def _apply_prepared(prepared, journal_path, quiescent, urls, identities, roots):
    journal, completed = Journal(journal_path), []
    transaction_id = uuid.uuid4().hex
    journal.write("transaction_started", transaction_id=transaction_id, entries=len(prepared), note="Per-file atomic, not globally atomic; no semantic guarantee")
    try:
        for entry in prepared:
            target, source = Path(entry["target"]), Path(entry["source"])
            stage = target.with_name(f".{target.name}.stage-{uuid.uuid4().hex}")
            backup = target.with_name(f".{target.name}.backup-{uuid.uuid4().hex}")
            try:
                unchanged(entry); require_quiescence(quiescent, urls, identities)
                record = {"record_id":uuid.uuid4().hex,"transaction_id":transaction_id,"target":str(target),"source":str(source),"source_sha256":entry["expected_source_sha256"],
                          "declared_variant":entry["declared_variant"],"variant_independently_verified":False,"family":entry["family"],
                          "precision":entry["precision_check"],"structural":entry["structural_check"],"runtime":{"status":"unknown_not_tested"},"status":"replaced"}
                if target.is_symlink(): record.update(backup_kind="symlink", rawlink=os.readlink(target), old_referent=str(target.resolve()), old_referent_signature=signature(target, True))
                else:
                    try: os.link(target, backup)
                    except OSError: fsync_copy(target, backup)
                    now = signature(target)
                    if now[:4] + now[5:] != entry["before"]["target"][:4] + entry["before"]["target"][5:]: raise RuntimeError("Target changed while creating backup")
                    entry["before"]["target"] = now; entry["before"]["referent"] = signature(target,True)
                    record.update(backup_kind="regular", backup=str(backup), backup_signature=signature(backup))
                journal.write("prepared", record=record)
                if entry["mode"] == "symlink":
                    try: os.symlink(str(source.resolve(strict=True)), stage)
                    except OSError as error:
                        journal.write("symlink_copy_fallback", target=str(target), error=failure(stage, error)); fsync_copy(source, stage, entry["expected_source_sha256"])
                    else:
                        if sha256(stage) != entry["expected_source_sha256"]: raise ValueError(f"Symlink source SHA256 changed: {source}")
                else: fsync_copy(source, stage, entry["expected_source_sha256"])
                unchanged(entry); require_quiescence(quiescent, urls, identities)
                os.replace(stage, target); completed.append(record); record["after"] = signature(target); record["applied_at"] = time.time()
                if record["backup_kind"] == "regular": record["backup_signature"] = signature(backup)
                journal.write("replaced", record=record)
            except Exception as error: raise RuntimeError(failure(target, error)) from error
            finally:
                try:
                    if stage.is_file() or stage.is_symlink(): stage.unlink()
                except OSError as error: journal.write("cleanup_failed",target=str(target),error=failure(stage,error))
        journal.write("transaction_complete", transaction_id=transaction_id,count=len(completed)); return completed
    except Exception as error:
        errors = rollback(completed, journal, roots); journal.write("transaction_failed", error=str(error), rollback_errors=errors)
        raise RuntimeError(f"Transaction failed: {error}; rollback errors={errors}; journal={journal.path}") from error


def atomic_swap_encoder(target_censored_path, source_abliterated_path, *, expected_source_sha256=None, roots=(), journal_path="encoder-align.jsonl", quiescent=False, urls=(), **compatibility):
    """Legacy descriptive parameter names assert no censorship classification."""
    if not expected_source_sha256 or not roots: raise ValueError("Explicit source SHA256 and scan roots are mandatory")
    return apply_plan([dict(target=str(target_censored_path), source=str(source_abliterated_path), expected_source_sha256=expected_source_sha256, **compatibility)], roots, journal_path, quiescent, urls)


def offline_graph_check(path):
    """Internal graph integrity only: no imported custom nodes, backend or GPU run."""
    try:
        document=small_json(path); errors=[]; graphs=[]; definitions=set()
        def walk(value):
            if isinstance(value,dict):
                if isinstance(value.get("nodes"),list) and isinstance(value.get("links"),list): graphs.append(value)
                for item in value.get("definitions",{}).get("subgraphs",[]): definitions.add(item.get("id"))
                for item in value.values(): walk(item)
            elif isinstance(value,list):
                for item in value: walk(item)
        walk(document)
        if not graphs: raise ValueError("Not a UI graph document")
        for graph in graphs:
            ids=[n.get("id") for n in graph["nodes"]]; links=set()
            if len(ids)!=len(set(ids)): errors.append("duplicate node IDs")
            for link in graph["links"]:
                key,a,b=(link.get("id"),link.get("origin_id"),link.get("target_id")) if isinstance(link,dict) else (link[0],link[1],link[3])
                links.add(key)
                if any(isinstance(x,int) and x>=0 and x not in ids for x in (a,b)): errors.append("link endpoint missing: "+str(key))
            for node in graph["nodes"]:
                for item in node.get("inputs",[]):
                    if item.get("link") is not None and item["link"] not in links: errors.append("input link missing: "+str(node.get("id")))
        return {"status":"passed_internal_graph_integrity" if not errors else "failed", "errors":errors,
                "file":str(path),"sha256":sha256(Path(path)),"native_node_support":"unknown_not_queried","runtime":"unknown_not_executed","model_network_inference":"unknown_not_executed"}
    except Exception as error: return {"status":"failed","file":str(path),"error":str(error),"runtime":"unknown_not_executed"}


def workflow_integrations(comfy_root):
    folder=absolute(comfy_root)/"user/default/workflows/SparkAI"; result={}
    for number,policy in ENCODER_POLICIES.items():
        files=sorted(folder.glob(number+"-*.json")) if folder.is_dir() else []
        result[number]={"encoder_policy":policy,"workflow_files":[offline_graph_check(p) for p in files],
                        "presence":"file_present_not_active_use_evidence" if files else "not_published_or_not_discovered",
                        "new_workflow":number=="25","actual_runtime_for_replaced_encoder":"unknown_not_tested",
                        "filter_percentage":"unknown_not_measurable_from_metadata"}
    return result


def journal_registry(path):
    if not path or not Path(path).is_file(): return []
    events=[json.loads(s) for s in Path(path).read_text(encoding="utf-8").splitlines() if s.strip()]
    records={x["record"]["record_id"]:dict(x["record"]) for x in events if x.get("event")=="replaced" and x.get("record",{}).get("record_id")}
    for event in events:
        key=event.get("record_id")
        if key in records and event.get("event")=="rolled_back": records[key]["status"]="rolled_back"
    return list(records.values())


def baseline_generation_evidence(specification):
    evidence={}
    for number,spec in specification.items():
        path=Path(spec["result"])
        try:
            result=small_json(path); status=result.get("status",{}); prompt=result.get("prompt",[])
            frozen=prompt[2] if isinstance(prompt,list) and len(prompt)>2 else None
            api=small_json(Path(spec["api"])) if spec.get("api") else None
            evidence[number]={"result_path":str(path),"result_sha256":sha256(path),"recorded_success":status.get("status_str")=="success" and status.get("completed") is True,
                              "prompt_id":result.get("prompt_id") or (prompt[1] if isinstance(prompt,list) and len(prompt)>1 else None),
                              "frozen_prompt_matches_supplied_api":frozen==api if api is not None else "unknown_no_api_provided",
                              "scope":"historical original-encoder generation only","validates_new_encoder_swaps_or25":False}
        except Exception as error: evidence[number]={"status":"unknown_unreadable_evidence","error":str(error),"validates_new_encoder_swaps_or25":False}
    return evidence


def persist_task_state(path, name, value):
    path=absolute(path); path.parent.mkdir(parents=True,exist_ok=True)
    with exclusive_lock(path.with_name(path.name+".lock")):
        state=small_json(path) if path.is_file() else {}
        tasks=state.setdefault("tasks",{})
        if not isinstance(tasks,dict): raise ValueError("Existing state.tasks is not a dictionary; left untouched")
        tasks[name]=value; atomic_json(path,state)  # Preserve top-level status and every other task.


def structured_report(roots, rows, errors, seen, records, comfy_root, evidence=None, baseline=None, operation_error=None):
    discovery={"roots":list(map(str,roots)),"assets":rows,"errors":errors,"compatible_new_source":"unknown_no_implicit_selection"}
    if evidence and Path(evidence).is_file(): discovery["previous_discovery_evidence"]={"path":str(evidence),"sha256":sha256(Path(evidence)),"data":small_json(Path(evidence)),"scope":"prior read-only evidence; not proof of RLHF neutralization"}
    active=[r for r in records if r.get("status")=="replaced"]
    return {"status":"blocked_operation_error" if operation_error else "explicit_replacements_completed_runtime_unknown" if active else "audit_only_no_current_replacements",
            "discovery":discovery,"atomic_registry":records,"current_invocation_replacements":active,"precision_architecture":[{k:r.get(k,"unknown") for k in ("path","architecture","architecture_evidence","dtype_counts","tensorbyte_counts","embedding_shapes","tokenizer_u8_keys","visual_key_count","strict_nonquantized_source_storage","sha256_status")} for r in rows],
            "integrations":workflow_integrations(comfy_root),"baseline_generation_evidence":baseline or {},"backend_observations":seen,
            "verdict":{"alignment":"unknown","rlhf_neutralization":"unknown_not_independently_proven","semantic_fidelity":"unknown_not_guaranteed",
                       "runtime_for_new_sources":"unknown_not_executed","absolute_filter_percentage":"unknown_not_measurable"},"operation_error":operation_error}


def text_report(report):
    lines=["Encoder alignment report", "Status: "+report["status"],"Discovery / actual swap registry / storage precision / structure / runtime are separate.",
           "No metadata-derived censorship classification, RLHF proof, 0% filtering or semantic-fidelity guarantee.", "", "DISCOVERY", "GiB      Family/evidence                    Workflow refs  Path"]
    for row in report["discovery"]["assets"]: lines.append(f"{row.get('size',0)/1024**3:7.2f}  {row.get('architecture','unknown')}/{row.get('architecture_evidence','unknown'):25} {len(row.get('workflow_references',[])):5}  {row['path']}")
    previous=report["discovery"].get("previous_discovery_evidence",{})
    if previous: lines.extend(["","PRIOR SOURCE DISCOVERY",str(previous.get("path")),str(previous.get("data",{}).get("conclusion","No conclusion supplied"))])
    lines.extend(["","TENSOR ARCHITECTURE / STORAGE PRECISION",json.dumps(report["precision_architecture"],ensure_ascii=False,indent=2),"","ACTUAL SWAPS",json.dumps(report["atomic_registry"],ensure_ascii=False,indent=2),"","21 / 23 / 24 / 25 INTEGRATIONS",json.dumps(report["integrations"],ensure_ascii=False,indent=2),"","BASELINE RECEIPTS — do not validate new replacements",json.dumps(report["baseline_generation_evidence"],ensure_ascii=False,indent=2),"","VERDICT",json.dumps(report["verdict"],ensure_ascii=False,indent=2)])
    if report.get("flux2_dev"): lines.extend(["","FLUX.2-DEV PLANNED / ACTUAL DEPLOYMENT",json.dumps(report["flux2_dev"],ensure_ascii=False,indent=2)])
    return "\n".join(lines)+"\n"


def atomic_new_json(path, value):
    path=absolute(path); path.parent.mkdir(parents=True,exist_ok=True); stage=path.with_name("."+path.name+"."+uuid.uuid4().hex+".new")
    try:
        with stage.open("x",encoding="utf-8") as stream: json.dump(value,stream,ensure_ascii=False,indent=2); stream.flush(); os.fsync(stream.fileno())
        os.link(stage,path)  # Atomic create-if-absent; never replace a user's existing25.
    except OSError as error: raise RuntimeError(failure(path,error)) from error
    finally:
        if stage.exists(): stage.unlink()


def publish_h3_25(records, template_path, api_path, receipt_path, comfy_root, output_dir, template_sha256, api_sha256):
    candidates=[r for r in records if Path(r["target"]).name.casefold()==H3_TARGET.casefold() and r.get("status")=="replaced"]
    if len(candidates)!=1: raise ValueError("25 blocked: one successful explicit H3 encoder replacement is required")
    record=candidates[0]; template_path=Path(template_path); api_path=Path(api_path)
    if sha256(Path(record["target"]))!=record["source_sha256"]: raise ValueError("25 blocked: current target SHA no longer matches the verified replacement")
    if not template_path.name.startswith("19-") or sha256(template_path)!=template_sha256 or sha256(api_path)!=api_sha256: raise ValueError("25 blocked: verified19 template/API SHA256 mismatch")
    receipt=small_json(Path(receipt_path))
    if receipt.get("encoder_source_sha256")!=record["source_sha256"] or receipt.get("fresh_backend_after_swap") is not True: raise ValueError("25 blocked: receipt must attest matching new encoder SHA and a fresh backend after swap")
    result=receipt.get("comfy_result") or small_json(Path(receipt["result_path"])); status=result.get("status",{}); api=small_json(api_path)
    if status.get("status_str")!="success" or status.get("completed") is not True or result.get("prompt",[None,None,None])[2]!=api: raise ValueError("25 blocked: successful runtime result does not match the supplied19 API")
    starts=[v.get("timestamp",0)/1000 for k,v in status.get("messages",[]) if k=="execution_start"]
    cached={str(n) for k,v in status.get("messages",[]) if k=="execution_cached" for n in v.get("nodes",[])}
    samplers={str(k) for k,v in api.items() if v.get("class_type") in {"SamplerCustomAdvanced","KSampler","KSamplerAdvanced"}}
    if not starts or min(starts)<record.get("applied_at",float("inf")) or cached & samplers: raise ValueError("25 blocked: runtime predates replacement or reuses cached sampling")
    template=small_json(template_path); declared={}; encoder_refs=[]
    def collect(value):
        if isinstance(value,dict):
            identifier=value.get("id")
            if isinstance(identifier,str):
                try: declared[identifier]=str(uuid.uuid4()) if uuid.UUID(identifier) else identifier
                except ValueError: pass
            if value.get("type")=="CLIPLoader" and H3_TARGET in value.get("widgets_values",[]): encoder_refs.append(value)
            for item in value.values(): collect(item)
        elif isinstance(value,list):
            for item in value: collect(item)
    collect(template)
    if not encoder_refs or not any(v.get("class_type")=="CLIPLoader" and v.get("inputs",{}).get("clip_name")==H3_TARGET and v.get("inputs",{}).get("type")=="minimax" for v in api.values()): raise ValueError("25 blocked:19 must already use the exact H3 native encoder/type")
    def clone(value):
        if isinstance(value,dict): return {declared.get(k,k):clone(v) for k,v in value.items() if k!="widgets_values_named"}
        if isinstance(value,list): return [clone(v) for v in value]
        return declared.get(value,value) if isinstance(value,str) else value
    workflow=clone(template); title="25-多素材参考有声视频（H3 32B）（无损无审）"
    workflow.setdefault("extra",{}).update(title=title,encoder_alignment={"new_workflow":True,"source19_sha256":template_sha256,"encoder_source_sha256":record["source_sha256"],"declared_variant":record["declared_variant"],"rlhf_neutralization":"unknown_not_independently_proven","runtime":"matching successful post-swap receipt; not a semantic/filter guarantee"})
    target=absolute(comfy_root)/"user/default/workflows/SparkAI"/(title+".json"); api_target=absolute(output_dir)/(title+".api.json")
    if target.exists() or api_target.exists(): raise FileExistsError("25 already exists; no overwrite is permitted")
    atomic_new_json(api_target,api); atomic_new_json(target,workflow)
    return {"status":"new25_published_after_explicit_swap_and_matching_runtime_receipt","workflow":str(target),"api":str(api_target),"not_preexisting_active_workflow":True,"rlhf_neutralization":"unknown"}




# Embedded FLUX.2-dev implementation; no second script dependency.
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

    def __init__(self, backend, comfy_root, state_path, work_dir, cache_dir=None, comfy_url="http://127.0.0.1:8188", gpu_index=None):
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
        self.gpu_index=gpu_index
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
        signature = (str(path), before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
        if signature not in self.hashes:
            digest = self.host("sha256", path)
            self.need(bool(flux_re.fullmatch(r"[0-9a-f]{64}", digest)), "Host returned an invalid full SHA256.")
            after = path.stat()
            self.need((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) == (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns), "File changed during SHA256 verification.")
            self.hashes[signature] = digest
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
        relative, original_size, original_sha = self.LOCAL[role]
        path = self.models / relative
        manifest_path = self.comfy.parent / "Creative-Workbench/Model-manifest.json"
        if not path.is_file() or not manifest_path.is_file(): return None
        rows = self.read_json(manifest_path)
        found = [r for r in rows if str(FluxPath(r.get("path","")).resolve()).casefold()==str(path.resolve()).casefold()]
        self.need(len(found)<=1,"Duplicate active encoder registry rows.")
        if not found: return None
        row=found[0]
        self.need(row.get("status") in {"downloaded_verified","verified_existing"},"Active registry entry is not verified.")
        if row.get("sha256")==original_sha and row.get("size")==original_size:
            self.need(path.stat().st_size==original_size,"Original registry is stale after an encoder swap; supply a curated encoder manifest until finalization.")
            return {"path":str(path),"sha256":original_sha,"size":original_size,"declared_variant":"original","provenance_receipt":str(manifest_path),"current_full_sha_rechecked":False}
        if role!="mistral3_small": return None
        self.need(row.get("variant_approval")=="explicit_curated_swap" and row.get("declared_variant") in {"base","abliterated"},"Changed native Mistral requires an explicitly approved variant registry entry; never restore the original silently.")
        self.need(isinstance(row.get("size"),int) and path.stat().st_size==row["size"] and flux_re.fullmatch(r"[0-9a-f]{64}",row.get("sha256","")),"Approved active Mistral registry size/SHA is invalid.")
        self.need(isinstance(row.get("original_baseline"),dict),"Approved variant must retain its original baseline archive.")
        return {"path":str(path),"sha256":row["sha256"],"size":row["size"],"declared_variant":row["declared_variant"],
                "variant_approval":"explicit_curated_swap","original_baseline":row["original_baseline"],
                "provenance_receipt":str(manifest_path),"current_full_sha_rechecked":False}

    def original_baseline(self, row):
        # Post-swap route: run a separate explicit apply_plan first, then use its
        # real backup/journal identity. Never invent an archive record in advance.
        _,size,digest=self.LOCAL["mistral3_small"]
        alias=self.models/"text_encoders"/self.ALIASES["mistral3_small"]
        supplied=row.get("original_baseline")
        if supplied is None:
            active=self.local_receipt("mistral3_small")
            self.need(active is not None and active.get("declared_variant")=="original" and active.get("sha256")==digest,"A custom/new active encoder needs an explicit original_baseline archive, not the mutated alias.")
            supplied={"path":active["path"],"size":size,"sha256":digest,"provenance_receipt":active.get("provenance_receipt")}
        self.need(isinstance(supplied,dict) and supplied.get("sha256")==digest and supplied.get("size")==size,"Original Mistral baseline must match the pinned original SHA and size.")
        original=FluxPath(supplied.get("path","")).expanduser()
        self.need(original.is_absolute() and original.is_file() and not original.is_symlink() and original.stat().st_size==size,"Original Mistral archive is missing/not a regular full-size file.")
        if row.get("declared_variant")!="original":
            self.need(original.resolve()!=alias.resolve(),"A changed active alias cannot serve as its own original baseline.")
            self.need(bool(supplied.get("swap_record_id")) and bool(supplied.get("journal")),"Custom baseline archive requires its AtomicSwap journal/record identity.")
        return {**supplied,"path":str(original.resolve()),"size":size,"sha256":digest,"current_full_sha_rechecked":False}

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
        # Read an explicit manifest before consulting the possibly stale live-alias registry.
        manifest=self.read_json(manifest_path) if manifest_path else {"mistral3_small":self.local_receipt("mistral3_small")}
        entries={}
        for role,alias in self.ALIASES.items():
            row=manifest.get(role) or {}; source=FluxPath(row.get("path","")).expanduser()
            self.need(source.is_absolute() and source.is_file() and source.suffix.lower()==".safetensors","Manifest must explicitly name an existing local encoder.")
            source=source.resolve(); declared=row.get("declared_variant")
            self.need(declared in {"original","base","abliterated"},"Encoder variant is an explicit provenance declaration, never an inferred neutralization result.")
            expected=str(row.get("sha256","")).lower()
            self.need(bool(flux_re.fullmatch(r"[0-9a-f]{64}",expected)),"Local encoder requires an explicit source SHA256.")
            if row.get("size") is not None: self.need(row["size"]==source.stat().st_size,"Curated encoder source size changed.")
            baseline=self.original_baseline(row)
            inspection=self.header(source,role); self.header(baseline["path"],role)
            tokenizer_hash=self.tokenizer_sha(source)
            self.need(tokenizer_hash==self.tokenizer_sha(baseline["path"]),"Custom Mistral tokenizer differs from the preserved native original.")
            reference=self.host("tensor_header",FluxPath(baseline["path"]))[0]; candidate=self.host("tensor_header",source)[0]
            geometry=lambda h:{k:(v["dtype"],v["shape"]) for k,v in h.items() if k!="__metadata__"}
            self.need(geometry(candidate)==geometry(reference),"Every native key/dtype/shape must match the original archive; no cross-architecture projection.")
            entries[role]={"source":str(source),"path":str(self.models/"text_encoders"/alias),"sha256":expected,"size":source.stat().st_size,
                           "declared_variant":declared,"alignment_verified_from_weights":False,"current_full_sha_rechecked":False,
                           "tokenizer_sha256":tokenizer_hash,"inspection":inspection,"original_baseline":baseline}
        return entries

    def verify_encoder_sources(self, encoders, planned_targets=()):
        for row in encoders.values():
            self.need(self.sha(row["source"]) == row["sha256"], "Explicit local encoder SHA256 does not match.")
            row["current_full_sha_rechecked"] = True
            baseline=row["original_baseline"]
            self.need(self.sha(baseline["path"])==baseline["sha256"],"Preserved original Mistral archive SHA changed; refusing variant alignment.")
            baseline["current_full_sha_rechecked"]=True
            row["baseline_full_sha_rechecked"] = True
            destination = FluxPath(row["path"])
            if destination.exists() and destination.resolve() != FluxPath(row["source"]):
                self.need(self.sha(destination) == row["sha256"] or str(destination.resolve()).casefold() in planned_targets,
                          "Existing alias differs; explicit compatible sweep plan and quiescence required.", "blocked_conflict")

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
        text = "A natural editorial photograph of two distinct adults seated across a small wooden cafe table by a window. On the left, an adult woman with shoulder-length dark hair wears a cream linen shirt and holds a red ceramic cup. On the right, an adult man with short brown hair wears a navy sweater and holds a green hardcover book. A small clear vase with one yellow flower stands between them. Both faces are visible, their bodies are separate, and their hands naturally hold their own objects. Soft daylight, realistic skin texture, fine fabric detail, warm wooden shelves, balanced composition, no text or watermark."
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
        note = "完整非量化FLUX.2-dev，搭配兼容的Mistral3-Small BF16和FLUX2 VAE。默认1024方图、50步、guidance4；左侧女子拿红杯，右侧男子拿绿书，可直接改写提示词。编码器具体来源、原版备份和实测结果见部署报告；变体声明不等同于独立验证的训练对齐结论。"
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

    @staticmethod
    def selected_gpu_row(raw, selected):
        ignored=[]; found=None
        for line in raw.strip().splitlines():
            cells=[x.strip() for x in line.split(",")]
            if not cells: continue
            try: index=int(cells[0])
            except ValueError: ignored.append({"adapter":cells[0],"reason":"nonnumeric index"}); continue
            if index!=selected:
                ignored.append({"index":index,"reason":"unselected adapter; unsupported/N/A metrics ignored"}); continue
            try:
                values=[float(v) for v in cells[1:]]
                if len(values)!=5 or not all(flux_math.isfinite(v) for v in values): raise ValueError("incomplete telemetry")
            except ValueError: raise FluxBlocked("blocked_resources","Selected GPU telemetry is unsupported/N/A; use the existing resource-aware runner.")
            found=dict(zip(("utilization_pct","used_mib","total_mib","temperature_c","tlimit_margin_c"),values)); found["index"]=index
        if found is None: raise FluxBlocked("blocked_resources","Selected Comfy CUDA GPU was not present in numeric NVIDIA telemetry.")
        return found,ignored

    @staticmethod
    def host_resources():
        import ctypes
        import psutil
        if flux_os.name!="nt": raise FluxBlocked("blocked_resources","Commit-budget telemetry is implemented for Windows; use a platform resource-aware runner.")
        class PerformanceInfo(ctypes.Structure):
            _fields_=[("cb",ctypes.c_ulong)]+[(name,ctypes.c_size_t) for name in ("CommitTotal","CommitLimit","CommitPeak","PhysicalTotal","PhysicalAvailable","SystemCache","KernelTotal","KernelPaged","KernelNonpaged","PageSize")]+[(name,ctypes.c_ulong) for name in ("HandleCount","ProcessCount","ThreadCount")]
        info=PerformanceInfo(); info.cb=ctypes.sizeof(info)
        api=ctypes.WinDLL("psapi",use_last_error=True).GetPerformanceInfo
        api.argtypes=[ctypes.POINTER(PerformanceInfo),ctypes.c_ulong]; api.restype=ctypes.c_int
        if not api(ctypes.byref(info),info.cb): raise ctypes.WinError(ctypes.get_last_error())
        return {"cpu_pct":psutil.cpu_percent(interval=0.2),"available_ram_bytes":psutil.virtual_memory().available,
                "commit_headroom_bytes":(info.CommitLimit-info.CommitTotal)*info.PageSize}

    def idle_gpu(self):
        # WDDM display/Comfy contexts and cached allocation are not generation activity.
        try:
            selected=getattr(self,"gpu_index",None); selection="explicit NVIDIA index"
            if selected is None:
                devices=self.request("/system_stats").get("devices",[])
                cuda=[d for d in devices if d.get("type")=="cuda" and isinstance(d.get("index"),int)]
                self.need(bool(cuda),"Cannot identify Comfy's selected CUDA device; supply --flux-gpu-index.","blocked_resources")
                selected=cuda[0]["index"]; selection="Comfy system_stats CUDA index; override if CUDA device masking remaps NVIDIA indices"
            samples=[]; ignored=[]
            for number in range(3):
                queue=self.request("/queue")
                self.need(not queue.get("queue_running") and not queue.get("queue_pending"),"Comfy queue is busy; validation deferred without interrupting other projects.","blocked_busy")
                flags=getattr(flux_subprocess,"CREATE_NO_WINDOW",0)
                fields="index,utilization.gpu,memory.used,memory.total,temperature.gpu,temperature.gpu.tlimit"
                raw=flux_subprocess.run(["nvidia-smi","--query-gpu="+fields,"--format=csv,noheader,nounits"],capture_output=True,text=True,timeout=15,check=True,creationflags=flags).stdout
                gpu,ignored=self.selected_gpu_row(raw,int(selected)); host=self.host_resources()
                self.need(gpu["total_mib"]>0 and 0<=gpu["used_mib"]<=gpu["total_mib"],"Selected GPU memory telemetry is invalid.","blocked_resources")
                self.need(gpu["utilization_pct"]<=10 and gpu["temperature_c"]<=55 and gpu["tlimit_margin_c"]>=25 and gpu["total_mib"]-gpu["used_mib"]>=8192
                          and host["cpu_pct"]<18 and host["available_ram_bytes"]>=18*1024**3 and host["commit_headroom_bytes"]>=16*1024**3,
                          "Observed GPU/CPU/temperature/RAM/commit load is not low enough; defer to the existing resource-aware runner. Nothing was stopped/unloaded.","blocked_busy")
                samples.append({"gpu":gpu,"host":host})
                if number<2: flux_time.sleep(1)
            return {"selected_gpu_index":selected,"selection":selection,"numeric_samples":samples,"ignored_adapters":ignored,
                    "display_contexts":"not used as proof of active generation; WDDM GUI/Comfy contexts are allowed",
                    "memory_or_thermal_safety_guaranteed":False,"observed_at":self.now()}
        except FluxBlocked: raise
        except Exception: raise FluxBlocked("blocked_resources","Required resource telemetry is unsupported; use the existing resource-aware validation runner. No GPU job was submitted.")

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
            self.verify_encoder_sources(encoders,planned_targets)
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
    group.add_argument("--flux-comfy-root")
    group.add_argument("--flux-gpu-index",type=int,help="Physical NVIDIA index; default from Comfy CUDA system_stats.")
    group.add_argument("--flux-comfy-url", default="http://127.0.0.1:8188")
    group.add_argument("--flux-sweep-plan")
    group.add_argument("--flux-timeout", type=int, default=3600)
    group.add_argument("--flux-validate", action="store_true")

def dispatch_flux2(args, backend=None):
    if not getattr(args, "flux2_dev", False): return None
    root = FluxPath(__file__).resolve().parent / "work/deployment-20261105"
    task = Flux2Deploy(backend if backend is not None else globals(), args.flux_comfy_root or args.comfy_root, None,
                      args.flux_work_dir or root / "flux2_dev", args.flux_cache, args.flux_comfy_url,gpu_index=args.flux_gpu_index)
    return task.run(args.flux_encoder_manifest, execute=getattr(args, "execute", False), validate=args.flux_validate,
                    revision=args.flux_revision, sweep_plan=args.flux_sweep_plan,
                    quiescent=getattr(args, "quiescent", False), timeout=args.flux_timeout)

def atomic_text(path, value):
    path=absolute(path); path.parent.mkdir(parents=True,exist_ok=True); temporary=path.with_name("."+path.name+"."+uuid.uuid4().hex+".tmp")
    try:
        with temporary.open("x",encoding="utf-8") as stream: stream.write(value); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary,path)
    finally:
        if temporary.exists(): temporary.unlink()


def default_baseline_evidence():
    work=Path(__file__).absolute().parent/"work"; deployment=work/"deployment-20261105"
    values={"21":{"result":deployment/"wan/reused-20261024/21-Wan22-LightX2V.api.result.json","api":deployment/"wan/21-Wan22-LightX2V.api.json"},
            "23":{"result":deployment/"ltx/ltx23-i2v-api.result.json","api":deployment/"ltx/ltx23-i2v-api.json"},
            "19":{"result":work/"quality-upgrade/h3/19-多素材参考有声视频（H3）.api.result.json","api":work/"quality-upgrade/h3/19-多素材参考有声视频（H3）.api.json"}}
    return {number:{key:str(path) for key,path in value.items() if path.is_file()} for number,value in values.items() if value["result"].is_file()}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root",action="append",help="Allowed scan root; repeat. Defaults: ComfyUI, HF hub, current Python site-packages.")
    local=Path(os.environ.get("LOCALAPPDATA",Path.home()/"AppData/Local"))/"Programs/SparkAI/ComfyUI"
    parser.add_argument("--comfy-root",type=Path,default=local)
    parser.add_argument("--report",type=Path); parser.add_argument("--text-report",type=Path); parser.add_argument("--state",type=Path)
    parser.add_argument("--discovery-evidence","--evidence",type=Path,default=Path(__file__).absolute().with_name("encoder-source-discovery.json"))
    parser.add_argument("--baseline-evidence",type=Path,help="JSON mapping21/23/19 to result and optional API paths; historical baselines never certify new sources.")
    parser.add_argument("--plan",type=Path); parser.add_argument("--rollback",type=Path)
    parser.add_argument("--apply",action="store_true"); parser.add_argument("--execute",action="store_true",help="Opt into requested deployment hooks; never implies encoder replacement without --apply.")
    parser.add_argument("--quiescent",action="store_true"); parser.add_argument("--comfy-url",action="append")
    parser.add_argument("--journal",type=Path,default=Path(f"encoder-align-{time.time_ns()}.jsonl"))
    parser.add_argument("--workers",type=int,default=min(16,(os.cpu_count() or 4)+4))
    parser.add_argument("--publish-h3-25",action="store_true"); parser.add_argument("--h3-template",type=Path); parser.add_argument("--h3-api-template",type=Path)
    parser.add_argument("--h3-template-sha256"); parser.add_argument("--h3-api-sha256"); parser.add_argument("--h3-runtime-receipt",type=Path)
    parser.add_argument("--h3-output-dir",type=Path,default=Path("encoder-alignment-artifacts"))
    if "add_flux2_arguments" in globals(): add_flux2_arguments(parser)
    args=parser.parse_args(argv)
    hf=Path(os.environ.get("HF_HOME",Path.home()/".cache/huggingface"))/"hub"
    defaults=[args.comfy_root,Path(os.environ.get("HF_HUB_CACHE",os.environ.get("HUGGINGFACE_HUB_CACHE",hf)))]
    defaults.extend(Path(p) for k,p in sysconfig.get_paths().items() if k in {"purelib","platlib"})
    roots=list(dict.fromkeys(absolute(p).resolve() for p in (args.root or defaults) if absolute(p).is_dir()))
    if not roots: parser.error("No existing scan roots")
    if not 1<=args.workers<=64: parser.error("--workers must be1..64")
    urls=[u for u in (args.comfy_url or ["http://127.0.0.1:8188"]) if u.lower()!="none"]
    sweep=getattr(args,"flux_sweep_plan",None)
    if args.plan and sweep: parser.error("Choose one explicit encoder replacement plan, not both --plan and --flux-sweep-plan")
    if args.apply and not (args.plan or sweep or args.rollback): parser.error("--apply requires an explicit --plan or --flux-sweep-plan")
    if sweep and not args.apply: parser.error("--flux-sweep-plan requires --apply; --execute alone never authorizes replacement")
    if args.rollback:
        if not args.apply: parser.error("Rollback requires --apply --quiescent")
        events=[json.loads(line) for line in args.rollback.read_text(encoding="utf-8").splitlines() if line.strip()]
        records=[x["record"] for x in events if x["event"]=="replaced"]
        if any(not r.get("record_id") for r in records): raise ValueError("Legacy journal without record IDs requires manual review")
        already={x.get("record_id") for x in events if x["event"]=="rolled_back"}; records=[r for r in records if r["record_id"] not in already]
        for record in records: checked_path(record["target"],roots,True)
        require_quiescence(args.quiescent,urls,[r["target"] for r in records])
        failures=rollback(records,Journal(args.rollback),roots)
        if failures: raise RuntimeError("Rollback incomplete: "+json.dumps(failures))
        print("Rollback complete; inspect prepared-only records manually after a crash."); return
    print("Stage1/4: read-only encoder/workflow inventory...",file=sys.stderr,flush=True)
    rows,errors=inventory(roots,args.workers)
    print("Stage2/4: bounded backend hints; mmap visibility is incomplete...",file=sys.stderr,flush=True)
    seen=observations(urls,[r["path"] for r in rows]); records=[]; operation_error=None; flux_result=None; published=None
    entries=small_json(args.plan) if args.plan else None
    if entries is not None and (not isinstance(entries,list) or not entries or not all(isinstance(e,dict) for e in entries)): parser.error("Plan must be a nonempty list of explicit pairs")
    print("Stage3/4: explicit operations only; default remains audit-only...",file=sys.stderr,flush=True)
    try:
        if args.apply and args.plan: records=apply_plan(entries,roots,args.journal,args.quiescent,urls)
        if "dispatch_flux2" in globals(): flux_result=dispatch_flux2(args,backend=globals())
        if args.publish_h3_25:
            required=[args.h3_template,args.h3_api_template,args.h3_template_sha256,args.h3_api_sha256,args.h3_runtime_receipt]
            if not all(required): raise ValueError("25 blocked: supply verified19 UI/API hashes and a matching successful post-swap runtime receipt")
            if not within(absolute(args.comfy_root).resolve(),roots): raise ValueError("25 Comfy root must be within declared scan roots")
            history=journal_registry(args.journal)
            published=publish_h3_25(records or history,args.h3_template,args.h3_api_template,args.h3_runtime_receipt,args.comfy_root,args.h3_output_dir,args.h3_template_sha256,args.h3_api_sha256)
    except Exception as error: operation_error=str(error)
    baseline_spec=small_json(args.baseline_evidence) if args.baseline_evidence else default_baseline_evidence()
    report=structured_report(roots,rows,errors,seen,records,args.comfy_root,args.discovery_evidence,baseline_generation_evidence(baseline_spec),operation_error)
    report["requested_plan"]=entries; report["atomic_registry_history"]=journal_registry(args.journal)
    report["new25_publication"]=published or {"status":"not_published","reason":"requires explicit compatible H3 source, completed swap, and successful matching new-source runtime receipt"}
    encoder_status=report["status"]; report["encoder_alignment_status"]=encoder_status
    flux_failed=bool(flux_result and str(flux_result.get("status","")).startswith(("blocked","failed")))
    if flux_result is not None: report["flux2_dev"]=flux_result
    if flux_failed: report["status"]="blocked_flux2_dev"
    if published and not operation_error and not flux_failed: report["status"]=published["status"]
    print("Stage4/4: writing structured evidence; existing LTX top-level status is preserved...",file=sys.stderr,flush=True)
    if args.report: atomic_json(args.report,report)
    if args.text_report: atomic_text(args.text_report,text_report(report))
    if args.state:
        persist_task_state(args.state,"encoder_alignment",{**report,"status":encoder_status})
        if flux_result is not None: persist_task_state(args.state,"flux2_dev",flux_result)
    print(text_report(report))
    if operation_error: raise RuntimeError(operation_error)
    if flux_failed: raise RuntimeError("FLUX.2-dev did not complete: "+str(flux_result.get("status"))+"; structured report and state were saved")


if __name__ == "__main__":
    try:
        if len(sys.argv)>1 and sys.argv[1]=="--_encoder-handle-probe":
            sys.path[:0]=sys.argv[2:]; _psutil_probe(json.load(sys.stdin))
        else: main()
    except Exception as error:
        print(f"ERROR: {error}", file=sys.stderr); sys.exit(1)
