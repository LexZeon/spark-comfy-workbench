"""Resumable ranged download, reusing the prefix from curl; stdlib only."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.request import Request, urlopen
import hashlib
import json
import math
import os
import threading
import time

WORK = Path(__file__).parent
CACHE = Path(str(_spark_root / 'install-cache/wan'))
NAME = "wan2.2_ti2v_5B_fp16.safetensors"
SIZE = 9999658848
SHA = "456f901338bd9eadbded3828b819109a9b68e8a525ca5cf8d0049a69fcfeca1e"
URL = "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/" + NAME
OUT = CACHE / NAME
INSTALLED = Path(str(_spark_root / 'ComfyUI/models/diffusion_models')) / NAME
if INSTALLED.exists():
    OUT = INSTALLED
PLAN = CACHE / (NAME + ".range-plan.json")
PREFIX = CACHE / (NAME + ".prefix")
PART = CACHE / (NAME + ".part")
LOCK = threading.Lock()
PROGRESS = {}
LAST = [0.0]

def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        while b := f.read(16 * 1024 * 1024):
            h.update(b)
    return h.hexdigest()

def verified_record():
    record = {"name": NAME, "path": str(OUT), "sha256": SHA, "size": SIZE, "source": URL,
              "verified": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "download_method": "resumable HTTP ranges, reused curl prefix"}
    (WORK / (NAME + ".verified.json")).write_text(json.dumps(record, indent=2), encoding="utf-8")

if OUT.exists():
    assert OUT.stat().st_size == SIZE and sha256(OUT) == SHA, "Existing model integrity failed"
    verified_record()
    print("VERIFIED", OUT, flush=True)
    raise SystemExit(0)

if PLAN.exists():
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
else:
    prefix_size = PART.stat().st_size if PART.exists() else 0
    plan = {"prefix_size": prefix_size, "size": SIZE, "url": URL, "sha256": SHA, "chunk_size": 512 * 1024 * 1024}
    PLAN.write_text(json.dumps(plan, indent=2), encoding="utf-8")
if PART.exists() and not PREFIX.exists():
    PART.rename(PREFIX)
prefix_size = plan["prefix_size"]
assert prefix_size == (PREFIX.stat().st_size if PREFIX.exists() else 0), "Prefix size changed"
jobs = []
for i, start in enumerate(range(prefix_size, SIZE, plan["chunk_size"]), 1):
    end = min(SIZE - 1, start + plan["chunk_size"] - 1)
    jobs.append((i, start, end, CACHE / (NAME + f".range-{i:03}")))
    PROGRESS[i] = min(jobs[-1][3].stat().st_size, end - start + 1) if jobs[-1][3].exists() else 0

def download(job):
    i, start, end, path = job
    length = end - start + 1
    for attempt in range(10):
        current = path.stat().st_size if path.exists() else 0
        if current == length:
            return path
        assert current < length, "Range partial exceeds expected size"
        offset = start + current
        request = Request(URL, headers={"Range": f"bytes={offset}-{end}", "Accept-Encoding": "identity"})
        try:
            with urlopen(request, timeout=90) as response:
                content_range = response.headers.get("Content-Range", "")
                if response.status != 206 or not content_range.startswith(f"bytes {offset}-"):
                    raise RuntimeError(f"Range not honored: {response.status} {content_range}")
                with path.open("ab", buffering=0) as f:
                    while data := response.read(4 * 1024 * 1024):
                        f.write(data)
                        current += len(data)
                        with LOCK:
                            PROGRESS[i] = current
                            now = time.monotonic()
                            if now - LAST[0] > 5:
                                complete = prefix_size + sum(PROGRESS.values())
                                print(f"PROGRESS {complete}/{SIZE} ({complete/SIZE:.1%})", flush=True)
                                LAST[0] = now
            if current == length:
                return path
        except Exception as e:
            print(f"RETRY range={i} attempt={attempt+1}: {e}", flush=True)
            time.sleep(min(30, 2 ** attempt))
    raise RuntimeError(f"Failed range {i}")

print(f"Reusing {prefix_size} bytes, {len(jobs)} ranges, 8 workers", flush=True)
with ThreadPoolExecutor(max_workers=8) as pool:
    for future in as_completed([pool.submit(download, j) for j in jobs]):
        print("COMPLETE", future.result().name, flush=True)

joined = CACHE / (NAME + ".joined")
with joined.open("wb") as output:
    pieces = ([PREFIX] if prefix_size else []) + [j[3] for j in jobs]
    for piece in pieces:
        with piece.open("rb") as source:
            while data := source.read(16 * 1024 * 1024):
                output.write(data)
assert joined.stat().st_size == SIZE, "Joined size mismatch"
assert sha256(joined) == SHA, "Joined SHA256 mismatch"
joined.rename(OUT)
verified_record()
for piece in pieces:
    piece.unlink()
PLAN.unlink()
print("VERIFIED", OUT, flush=True)
