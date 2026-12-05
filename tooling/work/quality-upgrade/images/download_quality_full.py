from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import subprocess
import time

from download_quality_images import SPECS, HERE, ROOT, CACHE, write_json

HASH_HELPER = HERE.parent / "hash-file.ps1"

def install(spec, prior):
    repo, remote = spec
    meta = json.loads((HERE / (repo.replace("/", "_") + "-metadata.json")).read_text(encoding="utf-8-sig"))
    item = next(x for x in meta["siblings"] if x["rfilename"] == remote)
    size, sha = item["size"], item["lfs"]["sha256"]
    destination = ROOT / "models" / remote.split("/")[-2] / Path(remote).name
    result = {"repo": repo, "revision": meta["sha"], "remote_path": remote,
              "path": str(destination), "size": size, "sha256": sha,
              "url": f"https://huggingface.co/{repo}/resolve/{meta['sha']}/{remote}?download=true"}
    old = next((x for x in prior if x.get("path") == str(destination)), None)
    if destination.exists():
        if destination.stat().st_size == size and old and old.get("sha256") == sha and old.get("status") in ("verified", "downloaded_verified", "verified_existing"):
            return old
        raise RuntimeError(f"Existing target left untouched: {destination}")
    parts = CACHE / "files"
    parts.mkdir(parents=True, exist_ok=True)
    part = parts / (destination.name + ".part")
    probe = CACHE / "qwen_image_2.1_vae_bf16.fullpart"
    if destination.name == "qwen_image_2.1_vae_bf16.safetensors" and probe.exists() and not part.exists():
        probe.replace(part)
    print(f"Download {destination.name}: {size / 1e9:.2f} GB", flush=True)
    if not part.exists() or part.stat().st_size != size:
        with (CACHE / (destination.name + ".curl.log")).open("wb") as log:
            subprocess.run(["curl.exe", "--location", "--fail", "--show-error", "--retry", "5",
                            "--retry-delay", "4", "--connect-timeout", "30", "--continue-at", "-",
                            "--output", str(part), result["url"]], stdout=log, stderr=log, check=True)
    if part.stat().st_size != size:
        raise RuntimeError(f"Downloaded size mismatch: {destination.name}")
    print(f"Verify SHA256 {destination.name}", flush=True)
    check = subprocess.run(["pwsh.exe", "-NoLogo", "-NoProfile", "-File", str(HASH_HELPER),
                            "-Path", str(part)], capture_output=True, text=True, check=True)
    actual_sha = check.stdout.strip().lower()
    if actual_sha != sha:
        raise RuntimeError(f"SHA256 mismatch; file retained: {destination.name}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    part.replace(destination)
    result.update(status="downloaded_verified", verified_at=time.time(), verification="SHA256 via native PowerShell")
    print(f"Verified and installed {destination.name}", flush=True)
    return result

if __name__ == "__main__":
    CACHE.mkdir(parents=True, exist_ok=True)
    manifest_path = HERE / "models-manifest.json"
    prior = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else []
    manifest, errors = list(prior), []
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {pool.submit(install, spec, prior): spec for spec in SPECS}
        for future in as_completed(futures):
            try:
                result = future.result()
                manifest = [x for x in manifest if x.get("path") != result["path"]] + [result]
                write_json(manifest_path, manifest)
            except Exception as error:
                errors.append({"spec": futures[future], "error": str(error)})
                write_json(HERE / "download-errors.json", errors)
                print(f"ERROR {futures[future][1]}: {error}", flush=True)
    print(f"Finished: {len(manifest)} verified files, {len(errors)} errors", flush=True)
    raise SystemExit(bool(errors))
