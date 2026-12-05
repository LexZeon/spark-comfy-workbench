"""Download only the authorized FLUX Klein/SDXL files, with resumable parts."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import concurrent.futures
import hashlib
import json
import subprocess
import time

HERE = Path(__file__).resolve().parent
ROOT = Path(str(_spark_root / 'ComfyUI'))
SPECS = [
    ("black-forest-labs/FLUX.2-klein-4b-nvfp4", "flux-2-klein-4b-nvfp4.safetensors", "diffusion_models", "flux-official-metadata.json"),
    ("Comfy-Org/flux2-klein", "split_files/text_encoders/qwen_3_4b.safetensors", "text_encoders", "Comfy-Org_flux2-klein-metadata.json"),
    ("Comfy-Org/flux2-dev", "split_files/vae/flux2-vae.safetensors", "vae", "Comfy-Org_flux2-dev-metadata.json"),
    ("stabilityai/stable-diffusion-xl-base-1.0", "sd_xl_base_1.0.safetensors", "checkpoints", "stabilityai_stable-diffusion-xl-base-1.0-metadata.json"),
]

def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for data in iter(lambda: f.read(16 * 1024 * 1024), b""):
            h.update(data)
    return h.hexdigest()

def download(spec):
    repo, remote, folder, metadata_file = spec
    metadata = json.loads((HERE / metadata_file).read_text(encoding="utf-8-sig"))
    item = next(x for x in metadata["siblings"] if x["rfilename"] == remote)
    expected_size = item["size"]
    expected_sha = item["lfs"]["sha256"]
    path = ROOT / "models" / folder / Path(remote).name
    path.parent.mkdir(parents=True, exist_ok=True)
    result = {"repo": repo, "revision": metadata["sha"], "remote_path": remote,
              "path": str(path), "size": expected_size, "sha256": expected_sha,
              "url": f"https://huggingface.co/{repo}/resolve/{metadata['sha']}/{remote}?download=true"}
    if path.exists():
        if path.stat().st_size == expected_size and digest(path) == expected_sha:
            result["status"] = "verified_existing"
            return result
        raise RuntimeError(f"Existing file does not match expected official file; left untouched: {path}")
    part = path.with_suffix(path.suffix + ".part")
    log = HERE / (path.name + ".download.log")
    print(f"Downloading {path.name}: {expected_size / 1e9:.2f} GB", flush=True)
    # Preserve any valid partial Range response from the previous interrupted
    # downloader. Each chunk began exactly at the current part's EOF.
    chunk = part.with_suffix(part.suffix + ".chunk")
    if chunk.exists():
        with part.open("ab") as target, chunk.open("rb") as source:
            for data in iter(lambda: source.read(8 * 1024 * 1024), b""):
                target.write(data)
        chunk.unlink()
    # curl's meter is the reliable live progress source on Windows: the length
    # of an open output file can remain stale until the handle closes.
    with log.open("wb") as output:
        subprocess.run(["curl.exe", "--location", "--fail", "--show-error",
                        "--retry", "5", "--retry-delay", "3", "--connect-timeout", "30",
                        "--continue-at", "-", "--output", str(part), result["url"]],
                       stdout=output, stderr=output, check=True)
    if part.stat().st_size != expected_size:
        raise RuntimeError(f"Size mismatch: {part}")
    actual_sha = digest(part)
    if actual_sha != expected_sha:
        raise RuntimeError(f"SHA256 mismatch: {part}")
    part.rename(path)
    result["status"] = "downloaded_verified"
    print(f"Verified {path.name}", flush=True)
    return result

if __name__ == "__main__":
    started = time.time()
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for future in concurrent.futures.as_completed([pool.submit(download, spec) for spec in SPECS]):
            try:
                results.append(future.result())
            except Exception as exc:
                results.append({"status": "error", "error": str(exc)})
                print(f"ERROR: {exc}", flush=True)
            (HERE / "models-manifest.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Finished in {time.time() - started:.1f}s", flush=True)
    if any(result["status"] == "error" for result in results):
        raise SystemExit(1)
