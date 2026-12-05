"""Resume public H3 assets with native Windows curl and SHA256, reusing saved segments."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import re
import subprocess
import threading
import time

HERE = Path(__file__).resolve().parent
ROOT = Path(str(_spark_root))
META = json.loads((HERE / "model-metadata.json").read_text(encoding="utf-8-sig"))
FILES = ["diffusion_models/minimax_h3_fl2va_pruned_bf16.safetensors",
         "text_encoders/qwen3vl_32b_minimax_h3_bf16.safetensors",
         "vae/minimax_h3_video_vae_fp16.safetensors",
         "diffusion_models/minimax_h3_ref2va_pruned_bf16.safetensors"]
STEP = 32 * 1024 * 1024
finished = threading.Event()
states = {}

def digest(path):
    pwsh = r"pwsh.exe"
    result = subprocess.run([pwsh, "-NoProfile", "-NonInteractive", "-File", str(HERE.parent / "hash-file.ps1"), "-Path", str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    found = re.search(r"\b[0-9a-fA-F]{64}\b", result.stdout)
    if not found:
        raise RuntimeError("Native SHA256 failed")
    return found.group().lower()

def curl(url, path, *, resume=False, byte_range=None):
    args = ["curl.exe", "--location", "--fail", "--show-error", "--retry", "8", "--retry-delay", "3", "--connect-timeout", "30", "--speed-limit", "1024", "--speed-time", "120", "--output", str(path)]
    if resume:
        args += ["--continue-at", "-"]
    if byte_range:
        args += ["--range", byte_range]
    with (HERE / (path.name + ".curl.log")).open("ab") as log:
        subprocess.run(args + [url], stdout=log, stderr=log, check=True)

def file_length(path):
    try:
        with path.open("rb") as stream:
            return stream.seek(0, 2)
    except FileNotFoundError:
        return 0

def progress():
    while not finished.wait(45):
        snapshot = []
        for remote in FILES:
            final = ROOT / "ComfyUI/models" / remote
            partial = final.with_suffix(final.suffix + ".part")
            info = next(x for x in META["siblings"] if x["rfilename"] == remote)
            size = file_length(final) or file_length(partial)
            snapshot.append({"asset": final.name, "GB": round(size/1e9, 2), "total_GB": round(info["size"]/1e9, 2), "stage": states.get(remote, "waiting")})
        (HERE / "download-progress.json").write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
        print(json.dumps(snapshot), flush=True)

def download(remote):
    info = next(x for x in META["siblings"] if x["rfilename"] == remote)
    target = ROOT / "ComfyUI/models" / remote
    target.parent.mkdir(parents=True, exist_ok=True)
    expected_size, expected_sha = info["size"], info["lfs"]["sha256"]
    url = f"https://huggingface.co/{META['id']}/resolve/{META['sha']}/{remote}?download=true"
    result = {"path": str(target), "remote_path": remote, "repo": META["id"], "revision": META["sha"], "size": expected_size, "sha256": expected_sha, "url": url}
    if target.exists():
        if target.stat().st_size != expected_size or digest(target) != expected_sha:
            raise RuntimeError(f"Preserving differing existing model: {target}")
        result["status"] = "verified_existing"
        states[remote] = "verified"
        return result
    partial = target.with_suffix(target.suffix + ".part")
    segments = ROOT / "install-cache/quality-h3" / target.name
    segments.mkdir(parents=True, exist_ok=True)
    offset = file_length(partial)
    if offset > expected_size:
        raise RuntimeError("Oversize partial preserved")
    # Recover every previously completed chunk before returning to full-file resume.
    cached = sorted(int(path.stem) for path in segments.glob("*.bin"))
    if cached and offset == 0:
        states[remote] = "recovering saved bytes"
        with partial.open("wb") as output:
            for start in range(0, max(cached) + STEP, STEP):
                end = min(start + STEP, expected_size) - 1
                chunk = segments / f"{start:014d}.bin"
                if not chunk.exists() or chunk.stat().st_size != end-start+1:
                    temporary = chunk.with_suffix(".recovery")
                    curl(url + f"&range_start={start}", temporary, byte_range=f"{start}-{end}")
                    if temporary.stat().st_size != end-start+1:
                        raise RuntimeError("Recovery range size mismatch")
                    temporary.replace(chunk)
                with chunk.open("rb") as source:
                    for block in iter(lambda: source.read(16 * 1024 * 1024), b""):
                        output.write(block)
                output.flush()
        offset = file_length(partial)
        print(f"Recovered {target.name}: {offset/1e9:.2f} GB", flush=True)
    states[remote] = "downloading"
    if offset < expected_size:
        curl(url, partial, resume=True)
    if file_length(partial) != expected_size:
        raise RuntimeError("Downloaded size differs from official metadata")
    states[remote] = "SHA256 verification"
    if digest(partial) != expected_sha:
        raise RuntimeError("Downloaded SHA256 differs from official metadata; partial preserved")
    partial.rename(target)
    result["status"] = "downloaded_verified"
    states[remote] = "verified"
    # Delete only this installer's individually known redundant chunk files.
    for chunk in segments.glob("*.bin"):
        chunk.unlink()
    print(f"SHA256 verified {target.name}", flush=True)
    return result

if __name__ == "__main__":
    threading.Thread(target=progress, daemon=True).start()
    results = []
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            pending = {pool.submit(download, remote): remote for remote in FILES}
            for future in as_completed(pending):
                try:
                    results.append(future.result())
                except Exception as exc:
                    remote = pending[future]
                    states[remote] = "error"
                    results.append({"remote_path": remote, "status": "error", "error": str(exc)})
                    print(f"ERROR {remote}: {exc}", flush=True)
                (HERE / "models-manifest.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    finally:
        finished.set()
    if any(item["status"] == "error" for item in results):
        raise SystemExit(1)
