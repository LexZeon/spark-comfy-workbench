"""Install the authorized official H3 T2V assets with resumable range downloads."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import time
import requests

HERE = Path(__file__).resolve().parent
COMFY = Path(str(_spark_root / 'ComfyUI'))
META = json.loads((HERE / "model-metadata.json").read_text(encoding="utf-8-sig"))
FILES = [
    "diffusion_models/minimax_h3_fl2va_pruned_bf16.safetensors",
    "text_encoders/qwen3vl_32b_minimax_h3_bf16.safetensors",
    "vae/minimax_h3_video_vae_fp16.safetensors",
    "diffusion_models/minimax_h3_ref2va_pruned_bf16.safetensors",
]
def sha256(path):
    import re
    import subprocess
    helper = HERE.parent / "hash-file.ps1"
    pwsh = r"pwsh.exe"
    completed = subprocess.run([pwsh, "-NoProfile", "-NonInteractive", "-File", str(helper), "-Path", str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    found = re.search(r"\b[0-9a-fA-F]{64}\b", completed.stdout)
    if not found:
        raise RuntimeError("Native SHA256 did not return a digest")
    return found.group().lower()

def download(remote):
    info = next(x for x in META["siblings"] if x["rfilename"] == remote)
    size = info["size"]
    expected = info["lfs"]["sha256"]
    target = COMFY / "models" / remote
    target.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/{META['id']}/resolve/{META['sha']}/{remote}?download=true"
    result = {"path": str(target), "remote_path": remote, "size": size,
              "sha256": expected, "repo": META["id"], "revision": META["sha"], "url": url}
    if target.exists():
        if target.stat().st_size == size and sha256(target) == expected:
            result["status"] = "verified_existing"
            return result
        raise RuntimeError(f"Existing asset differs, preserved: {target}")
    partial = target.with_suffix(target.suffix + ".part")
    offset = partial.stat().st_size if partial.exists() else 0
    if offset > size:
        raise RuntimeError(f"Oversize partial preserved: {partial}")
    chunks_dir = COMFY.parent / "install-cache" / "quality-h3" / target.name
    chunks_dir.mkdir(parents=True, exist_ok=True)
    state_path = chunks_dir / "state.json"
    if state_path.exists():
        state = json.loads(state_path.read_text())
        if state["sha256"] != expected:
            raise RuntimeError("Segment manifest differs from official file")
        offset = state["prefix_size"]
    else:
        state_path.write_text(json.dumps({"sha256": expected, "prefix_size": offset}))
    ranges = [(start, min(start + 32 * 1024 * 1024, size) - 1) for start in range(offset, size, 32 * 1024 * 1024)]

    def get_range(bounds):
        start, end = bounds
        chunk = chunks_dir / f"{start:014d}.bin"
        if chunk.exists() and chunk.stat().st_size == end - start + 1:
            return chunk
        for attempt in range(5):
            try:
                response = requests.get(url, headers={"Range": f"bytes={start}-{end}"}, timeout=(25, 120))
                response.raise_for_status()
                block = response.content
                content_range = response.headers.get("Content-Range", "")
                if len(block) != end - start + 1 or (response.status_code == 206 and not content_range.startswith(f"bytes {start}-")):
                    raise RuntimeError(f"Unexpected range response: {response.status_code} {content_range} {len(block)} bytes")
                temp = chunk.with_suffix(".downloading")
                temp.write_bytes(block)
                temp.replace(chunk)
                return chunk
            except Exception:
                if attempt == 4:
                    raise
                time.sleep(2 * (attempt + 1))

    done = offset
    last_report = 0.0
    with ThreadPoolExecutor(max_workers=8) as chunk_pool:
        for future in as_completed([chunk_pool.submit(get_range, bounds) for bounds in ranges]):
            done += future.result().stat().st_size
            if time.monotonic() - last_report > 30:
                print(f"{target.name}: {done / size:.1%} ({done / 1e9:.2f}/{size / 1e9:.2f} GB)", flush=True)
                last_report = time.monotonic()
    assembled = target.with_suffix(target.suffix + ".assembled")
    with assembled.open("wb") as output:
        if offset:
            with partial.open("rb") as prefix:
                remaining = offset
                while remaining:
                    block = prefix.read(min(16 * 1024 * 1024, remaining))
                    if not block:
                        raise RuntimeError("Saved partial prefix is truncated")
                    output.write(block)
                    remaining -= len(block)
        for start, end in ranges:
            with (chunks_dir / f"{start:014d}.bin").open("rb") as chunk:
                for block in iter(lambda: chunk.read(16 * 1024 * 1024), b""):
                    output.write(block)
    if assembled.stat().st_size != size or sha256(assembled) != expected:
        raise RuntimeError(f"SHA256 or size mismatch, assets preserved: {assembled}")
    assembled.rename(target)
    if partial.exists():
        partial.unlink()
    for chunk in chunks_dir.glob("*.bin"):
        chunk.unlink()
    state_path.unlink()
    # Empty cache directories are intentionally retained.
    result["status"] = "downloaded_verified"
    print(f"Verified {target.name}", flush=True)
    return result

if __name__ == "__main__":
    results = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {pool.submit(download, remote): remote for remote in FILES}
        for future in as_completed(futures):
            try:
                results.append(future.result())
            except Exception as exc:
                results.append({"remote_path": futures[future], "status": "error", "error": str(exc)})
                print(f"ERROR: {exc}", flush=True)
            (HERE / "models-manifest.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    if any(r["status"] == "error" for r in results):
        raise SystemExit(1)
