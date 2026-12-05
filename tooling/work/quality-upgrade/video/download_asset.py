"""Download one public pinned model in resumable ranges; verify SHA256 before install."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.request import Request, urlopen
import hashlib, json, sys, threading, time

WORK = Path(__file__).parent
ASSETS = json.loads((WORK / 'wan14b-download-plan.json').read_text(encoding='utf-8-sig'))
asset = next(x for x in ASSETS if x['name'] == sys.argv[1])
workers = int(sys.argv[2]) if len(sys.argv) > 2 else 6
CACHE = Path(str(_spark_root / 'install-cache/quality-video')) / asset['name']
CACHE.mkdir(parents=True, exist_ok=True)
target = Path(asset['path'])
size = asset['size']
sha = asset['sha256']
url = asset['url']
lock = threading.Lock()
progress = {}
last = [0.0]

def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        while data := f.read(16 * 1024 * 1024): h.update(data)
    return h.hexdigest()

def mark_verified():
    result = dict(asset, status='downloaded_verified', verified=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))
    (WORK / (asset['name'] + '.verified.json')).write_text(json.dumps(result, indent=2), encoding='utf-8')
    print('VERIFIED', target, flush=True)

if target.exists():
    assert target.stat().st_size == size and digest(target) == sha, 'Installed model integrity mismatch'
    mark_verified()
    raise SystemExit(0)

chunk_size = 256 * 1024 * 1024
jobs = []
for i, start in enumerate(range(0, size, chunk_size)):
    end = min(size - 1, start + chunk_size - 1)
    path = CACHE / f'{i:04}.part'
    jobs.append((i, start, end, path))
    progress[i] = path.stat().st_size if path.exists() else 0

def download(job):
    i, start, end, path = job
    length = end - start + 1
    for attempt in range(10):
        current = path.stat().st_size if path.exists() else 0
        if current == length: return path
        assert current < length, 'Partial range too large'
        offset = start + current
        req = Request(url, headers={'Range': f'bytes={offset}-{end}', 'Accept-Encoding': 'identity'})
        try:
            with urlopen(req, timeout=120) as response:
                cr = response.headers.get('Content-Range', '')
                if response.status != 206 or cr != f'bytes {offset}-{end}/{size}':
                    raise RuntimeError(f'Range mismatch: HTTP {response.status} {cr}')
                with path.open('ab', buffering=0) as f:
                    while data := response.read(4 * 1024 * 1024):
                        f.write(data)
                        current += len(data)
                        with lock:
                            progress[i] = current
                            now = time.monotonic()
                            if now - last[0] >= 10:
                                done = sum(progress.values())
                                print(f'PROGRESS {done}/{size} ({done/size:.1%})', flush=True)
                                last[0] = now
                if current == length: return path
        except Exception as error:
            print(f'RETRY part={i} attempt={attempt+1} {error}', flush=True)
            time.sleep(min(30, 2 ** attempt))
    raise RuntimeError(f'Failed range {i}')

print('START', asset['name'], size, 'workers', workers, flush=True)
with ThreadPoolExecutor(max_workers=workers) as pool:
    for result in as_completed([pool.submit(download, job) for job in jobs]): result.result()

assembled = CACHE / 'model.assembled'
print('ASSEMBLING', flush=True)
with assembled.open('wb') as out:
    for _, _, _, path in jobs:
        with path.open('rb') as f:
            while data := f.read(16 * 1024 * 1024): out.write(data)
assert assembled.stat().st_size == size, 'Assembled size mismatch'
print('HASHING', flush=True)
assert digest(assembled) == sha, 'SHA256 mismatch'
target.parent.mkdir(parents=True, exist_ok=True)
assembled.rename(target)
mark_verified()
for _, _, _, path in jobs: path.unlink()
