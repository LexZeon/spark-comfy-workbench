from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import re
import subprocess
import time
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = Path(str(_spark_root / 'ComfyUI'))
CACHE = Path(str(_spark_root / 'install-cache/quality-images'))
CHUNK = 64 * 1024 * 1024
WORKERS = 8
SPECS = [
    ("Comfy-Org/Qwen-Image-2.1", "vae/qwen_image_2.1_vae_bf16.safetensors"),
    ("Comfy-Org/Qwen-Image-2.1", "diffusion_models/qwen_image_2.1_bf16.safetensors"),
    ("Comfy-Org/Qwen-Image-2.1", "text_encoders/qwen3vl_8b_bf16.safetensors"),
    ("Comfy-Org/Qwen-Image-2.1", "text_encoders/qwen3.5_9b_qwen_image_2.1_pe_t2i.int8_convrot.safetensors"),
    ("Comfy-Org/flux2-dev", "split_files/diffusion_models/flux2_dev_fp8mixed.safetensors"),
    ("Comfy-Org/flux2-dev", "split_files/text_encoders/mistral_3_small_flux2_bf16.safetensors"),
]

def write_json(path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)

def download_range(url, cache_dir, index, total):
    start = index * CHUNK
    end = min(total, start + CHUNK) - 1
    length = end - start + 1
    ready = cache_dir / f"{index:05d}.ready"
    if ready.exists() and ready.stat().st_size == length:
        return ready, length
    partial = cache_dir / f"{index:05d}.partial"
    headers = cache_dir / f"{index:05d}.headers"
    for attempt in range(8):
        try:
            response = subprocess.run([
                "curl.exe", "--location", "--fail", "--silent", "--show-error",
                "--connect-timeout", "30", "--max-time", "180",
                "--range", f"{start}-{end}", "--dump-header", str(headers),
                "--output", str(partial), url], capture_output=True, text=True)
            if response.returncode:
                raise RuntimeError(response.stderr.strip())
            ranges = re.findall(r"(?im)^content-range:\s*([^\r\n]+)", headers.read_text(encoding="utf-8", errors="replace"))
            if not ranges or ranges[-1].strip() != f"bytes {start}-{end}/{total}":
                raise RuntimeError(f"Unexpected range header: {ranges[-1:]}")
            if partial.stat().st_size != length:
                raise RuntimeError(f"Short range {index}: {partial.stat().st_size}/{length}")
            partial.replace(ready)
            return ready, length
        except Exception as error:
            print(f"Retry range {cache_dir.name}/{index} ({attempt + 1}): {error}", flush=True)
            if attempt == 7:
                raise
            time.sleep(min(20, 2 + 3 * attempt))

def install(spec, manifest):
    repo, remote = spec
    meta = json.loads((HERE / (repo.replace("/", "_") + "-metadata.json")).read_text(encoding="utf-8-sig"))
    item = next(x for x in meta["siblings"] if x["rfilename"] == remote)
    size, sha = item["size"], item["lfs"]["sha256"]
    folder = remote.split("/")[-2]
    destination = ROOT / "models" / folder / Path(remote).name
    result = {"repo": repo, "revision": meta["sha"], "remote_path": remote,
              "path": str(destination), "size": size, "sha256": sha,
              "url": f"https://huggingface.co/{repo}/resolve/{meta['sha']}/{remote}",
              "status": "downloading"}
    old = next((x for x in manifest if x.get("path") == str(destination)), None)
    if destination.exists():
        if destination.stat().st_size == size and old and old.get("sha256") == sha and old.get("status") == "verified":
            print(f"Already verified: {destination.name}", flush=True)
            return old
        raise RuntimeError(f"Existing target left unchanged pending verification: {destination}")
    cache_dir = CACHE / (destination.stem + "-" + sha[:12])
    cache_dir.mkdir(parents=True, exist_ok=True)
    destination.parent.mkdir(parents=True, exist_ok=True)
    count = (size + CHUNK - 1) // CHUNK
    completed = 0
    print(f"Downloading {destination.name}: {size / 1e9:.2f} GB in {count} ranges", flush=True)
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        pending = [pool.submit(download_range, result["url"], cache_dir, index, size) for index in range(count)]
        for number, future in enumerate(as_completed(pending), 1):
            _, length = future.result()
            completed += length
            write_json(CACHE / "progress.json", {"file": destination.name, "completed_bytes": completed,
                       "total_bytes": size, "completed_ranges": number, "total_ranges": count, "updated": time.time()})
            if number % 16 == 0 or number == count:
                print(f"{destination.name}: {completed / 1e9:.2f}/{size / 1e9:.2f} GB", flush=True)
    assembled = cache_dir / (destination.name + ".assembled.part")
    digest = hashlib.sha256()
    print(f"Assembling and verifying SHA256: {destination.name}", flush=True)
    with assembled.open("wb") as output:
        for index in range(count):
            with (cache_dir / f"{index:05d}.ready").open("rb") as source:
                while block := source.read(8 * 1024 * 1024):
                    output.write(block)
                    digest.update(block)
    if assembled.stat().st_size != size or digest.hexdigest() != sha:
        raise RuntimeError(f"Verification failed; cached ranges retained: {destination.name}")
    assembled.replace(destination)
    result["status"] = "verified"
    result["verified_at"] = time.time()
    print(f"Verified and installed: {destination.name}", flush=True)
    # These are exact temporary files owned by this download, never directories.
    for index in range(count):
        (cache_dir / f"{index:05d}.ready").unlink()
    return result

if __name__ == "__main__":
    CACHE.mkdir(parents=True, exist_ok=True)
    path = HERE / "models-manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    errors = []
    for spec in SPECS:
        try:
            result = install(spec, manifest)
            manifest = [x for x in manifest if x.get("path") != result["path"]] + [result]
            write_json(path, manifest)
        except Exception as error:
            errors.append({"spec": spec, "error": str(error)})
            write_json(HERE / "download-errors.json", errors)
            print(f"ERROR {spec[1]}: {error}", flush=True)
    print(f"Finished: {len(manifest)} verified files, {len(errors)} errors", flush=True)
    raise SystemExit(bool(errors))
