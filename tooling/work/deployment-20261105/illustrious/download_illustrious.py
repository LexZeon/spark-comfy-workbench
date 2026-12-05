"""Resumable official checkpoint installation; no package or GPU operations."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import json
import subprocess
import time
import urllib.request

HERE = Path(__file__).resolve().parent
SPARK = Path(str(_spark_root))
TARGET = SPARK / "ComfyUI/models/checkpoints/Illustrious-XL-v2.0.safetensors"
CACHE = SPARK / "install-cache/deployment-20261105/illustrious"
META = json.loads((HERE / "official-model-metadata.json").read_text(encoding="utf-8"))
REMOTE = "Illustrious-XL-v2.0.safetensors"
SOURCE = next(x for x in META["siblings"] if x["rfilename"] == REMOTE)
SIZE, SHA = SOURCE["size"], SOURCE["lfs"]["sha256"]
URL = f"https://huggingface.co/{META['id']}/resolve/{META['sha']}/{REMOTE}?download=true"


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def native_sha(path):
    helper = HERE / "hash-file.ps1"
    result = subprocess.run(["pwsh.exe", "-NoLogo", "-NoProfile", "-File", str(helper), "-Path", str(path)],
                            text=True, capture_output=True, check=True)
    return result.stdout.strip().lower()


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    state = {"status": "downloading", "repo": META["id"], "revision": META["sha"],
             "path": str(TARGET), "size": SIZE, "sha256": SHA, "url": URL,
             "temporary_directory": str(CACHE), "gated": META.get("gated"),
             "license": META.get("cardData", {}).get("license"), "gpu_submissions": 0}
    write_json(HERE / "install-state.json", state)
    if TARGET.exists():
        if TARGET.stat().st_size != SIZE:
            raise RuntimeError("An existing checkpoint has a different size; it was left untouched.")
        print("Verifying existing checkpoint SHA256", flush=True)
        actual = native_sha(TARGET)
        if actual != SHA:
            raise RuntimeError("Existing checkpoint SHA256 differs; it was left untouched.")
        status = "verified_existing"
    else:
        part = CACHE / (REMOTE + ".part")
        if not part.exists() or part.stat().st_size != SIZE:
            print(f"Downloading official stable checkpoint: {SIZE} bytes", flush=True)
            with (CACHE / "checkpoint.curl.log").open("wb") as log:
                subprocess.run(["curl.exe", "--location", "--fail", "--show-error", "--retry", "5",
                                "--retry-all-errors", "--retry-delay", "4", "--connect-timeout", "30",
                                "--continue-at", "-", "--output", str(part), URL],
                               stdout=log, stderr=log, check=True)
        if part.stat().st_size != SIZE:
            raise RuntimeError("Downloaded size does not match official metadata; partial bytes retained.")
        print("Verifying checkpoint SHA256", flush=True)
        actual = native_sha(part)
        if actual != SHA:
            raise RuntimeError("Downloaded SHA256 differs from official LFS metadata; file retained.")
        TARGET.parent.mkdir(parents=True, exist_ok=True)
        if TARGET.exists():
            raise RuntimeError("Target appeared during download; target and cached download left untouched.")
        part.replace(TARGET)
        status = "downloaded_verified"
    receipt = {"repo": META["id"], "revision": META["sha"], "remote_path": REMOTE,
               "path": str(TARGET), "size": SIZE, "sha256": actual, "url": URL,
               "status": status, "verified_at_unix": time.time(),
               "verification": "SHA256 via native PowerShell compared with official HF LFS metadata"}
    write_json(HERE / "models-manifest.json", [receipt])
    state.update(status="weights_verified_workflow_staged", asset_status=status)
    write_json(HERE / "install-state.json", state)
    print(f"Verified and installed: {TARGET}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        write_json(HERE / "download-error.json", {"status": "failed_bytes_preserved", "error": str(error)})
        raise
