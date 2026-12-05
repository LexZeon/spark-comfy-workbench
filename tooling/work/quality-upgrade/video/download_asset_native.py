"""Native curl tails around immutable 256 MiB prefixes; pinned source and full SHA256."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import json, os, re, shutil, subprocess, sys, threading, time, uuid

WORK = Path(__file__).parent
asset = next(x for x in json.loads((WORK / 'wan14b-download-plan.json').read_text(encoding='utf-8-sig')) if x['name'] == sys.argv[1])
workers = int(sys.argv[2])
CACHE = Path(str(_spark_root / 'install-cache/quality-video')) / asset['name']
NATIVE = CACHE / 'native-fragments'
NATIVE.mkdir(parents=True, exist_ok=True)
TARGET = _spark_root / 'ComfyUI' / asset['path'] if not Path(asset['path']).is_absolute() else Path(asset['path'])
SIZE = asset['size']
CHUNK = 256 * 1024 * 1024
PWSh = shutil.which('pwsh.exe') or r'pwsh.exe'
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
LOCK = threading.Lock()
PROGRESS = {}
INFLIGHT = {}
STAGE = ['downloading']
STOP = threading.Event()

def live_size(path):
    try:
        with path.open('rb') as f: return f.seek(0, os.SEEK_END)
    except (OSError, FileNotFoundError): return path.stat().st_size if path.exists() else 0

def digest(path):
    result = subprocess.run([PWSh, '-NoLogo', '-NoProfile', '-File', str(WORK.parent / 'hash-file.ps1'), '-Path', str(path)], capture_output=True, text=True, creationflags=NO_WINDOW, check=True)
    value = result.stdout.strip().lower()
    assert re.fullmatch('[a-f0-9]{64}', value), 'Unexpected native hash output'
    return value

def record_verified():
    record = dict(asset, status='downloaded_verified', verified=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), download_method='native curl absolute ranges preserving immutable urllib prefixes')
    (WORK / (asset['name'] + '.verified.json')).write_text(json.dumps(record, indent=2), encoding='utf-8')
    print('VERIFIED', TARGET, flush=True)

if TARGET.exists():
    assert live_size(TARGET) == SIZE and digest(TARGET) == asset['sha256']
    record_verified()
    raise SystemExit(0)

SNAPSHOT = CACHE / 'native-original-prefixes.json'
jobs = []
for i, start in enumerate(range(0, SIZE, CHUNK)):
    end = min(SIZE - 1, start + CHUNK - 1)
    path = CACHE / f'{i:04}.part'
    jobs.append({'index': i, 'start': start, 'end': end, 'path': str(path), 'prefix_bytes': live_size(path)})
if SNAPSHOT.exists():
    old = json.loads(SNAPSHOT.read_text(encoding='utf-8'))
    assert old['sha256'] == asset['sha256'] and old['chunks'] == jobs, 'Original prefix sizes changed'
else:
    SNAPSHOT.write_text(json.dumps({'model': asset['name'], 'sha256': asset['sha256'], 'chunks': jobs}, indent=2), encoding='utf-8')

def valid_header(path, absolute_start, end, body_bytes):
    if not path.exists() or body_bytes <= 0: return False
    text = path.read_text(encoding='latin-1', errors='replace')
    codes = re.findall(r'HTTP/\S+\s+(\d+)', text)
    ranges = re.findall(r'content-range:\s*bytes\s+(\d+)-(\d+)/(\d+)', text, re.I)
    if not codes or codes[-1] != '206' or not ranges: return False
    a, b, total = map(int, ranges[-1])
    return a == absolute_start and b <= end and total == SIZE and body_bytes <= b - a + 1

def chain(job):
    i, start, end, prefix = job['index'], job['start'], job['end'], job['prefix_bytes']
    assert live_size(Path(job['path'])) == prefix, 'Immutable prefix modified'
    assert prefix <= end - start + 1
    pieces = [Path(job['path'])] if prefix else []
    position = prefix
    candidates = []
    for body in NATIVE.glob(f'{i:04}.*.body'):
        offset = int(body.name.split('.')[1])
        length = live_size(body)
        if valid_header(body.with_suffix('.headers'), start + offset, end, length): candidates.append((offset, length, body))
    if i == 99 and 'high_noise' in asset['name']:
        probe = CACHE.parent / 'probes/wan14b-high-curl-32MiB.part'
        header = CACHE.parent / 'probes/wan14b-high-curl.headers'
        length = live_size(probe)
        if valid_header(header, start, end, length): candidates.append((0, length, probe))
    while position < end - start + 1:
        possible = [x for x in candidates if x[0] == position]
        if not possible: break
        _, length, path = max(possible, key=lambda x: x[1])
        pieces.append(path)
        position += length
    return position, pieces

for job in jobs: PROGRESS[job['index']] = chain(job)[0]
preserved = sum(PROGRESS.values())

def write_progress():
    with LOCK:
        counts = dict(PROGRESS)
        active = dict(INFLIGHT)
    for i, item in active.items():
        length = live_size(item['body'])
        if valid_header(item['header'], item['absolute_start'], item['end'], length):
            counts[i] = max(counts[i], item['offset'] + length)
    received = min(SIZE, sum(counts.values()))
    report = {'model': asset['name'], 'received_bytes': received, 'expected_bytes': SIZE, 'preserved_bytes_at_migration': preserved, 'status': STAGE[0], 'workers': workers, 'timestamp': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
    for path in (CACHE / 'native-progress.json', WORK / (asset['name'] + '.native-progress.json')):
        temp = path.with_suffix(path.suffix + '.tmp')
        temp.write_text(json.dumps(report, indent=2), encoding='utf-8')
        temp.replace(path)

def reporter():
    while not STOP.is_set():
        try: write_progress()
        except OSError: pass
        STOP.wait(3)

thread = threading.Thread(target=reporter, daemon=True)
thread.start()

def download(job):
    i, start, end = job['index'], job['start'], job['end']
    expected = end - start + 1
    failures = 0
    while True:
        offset, _ = chain(job)
        with LOCK: PROGRESS[i] = offset
        if offset == expected: return
        stem = f'{i:04}.{offset:012}.{uuid.uuid4().hex}'
        body = NATIVE / (stem + '.body')
        header = NATIVE / (stem + '.headers')
        request_start = start + offset
        with LOCK: INFLIGHT[i] = {'offset': offset, 'body': body, 'header': header, 'absolute_start': request_start, 'end': end}
        cmd = ['curl.exe', '--location', '--fail', '--silent', '--show-error', '--connect-timeout', '30', '--max-time', '600', '--speed-time', '60', '--speed-limit', '16384', '--max-filesize', str(expected - offset), '--range', f'{request_start}-{end}', '--dump-header', str(header), '--output', str(body), '--write-out', '%{http_code} %{size_download} %{speed_download} %{time_total}', asset['url']]
        result = subprocess.run(cmd, capture_output=True, text=True, creationflags=NO_WINDOW)
        (NATIVE / (stem + '.transfer.json')).write_text(json.dumps({'returncode': result.returncode, 'statistics': result.stdout, 'error': result.stderr, 'absolute_start': request_start, 'end': end}, indent=2), encoding='utf-8')
        next_offset, _ = chain(job)
        with LOCK:
            PROGRESS[i] = next_offset
            INFLIGHT.pop(i, None)
        if next_offset > offset:
            failures = 0
            print(f'PART {i} received {next_offset}/{expected}; curl {result.stdout.strip()}', flush=True)
        else:
            failures += 1
            print(f'RETRY part {i}: {result.returncode} {result.stderr.strip()[:300]}', flush=True)
            if failures >= 10: raise RuntimeError(f'No progress on part {i}')
            time.sleep(min(30, 2 ** failures))

print('NATIVE START', asset['name'], 'preserved', preserved, 'expected', SIZE, 'workers', workers, flush=True)
try:
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for future in as_completed([pool.submit(download, job) for job in jobs]): future.result()
    STAGE[0] = 'assembling'
    print('ASSEMBLING', flush=True)
    assembled = CACHE / 'native-model.assembled'
    with assembled.open('wb') as out:
        for job in jobs:
            received, pieces = chain(job)
            assert received == job['end'] - job['start'] + 1
            for piece in pieces:
                with piece.open('rb') as source:
                    while data := source.read(16 * 1024 * 1024): out.write(data)
    assert live_size(assembled) == SIZE
    STAGE[0] = 'hashing'
    print('HASHING NATIVE', flush=True)
    assert digest(assembled) == asset['sha256'], 'Full SHA256 mismatch; all source pieces retained'
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    assembled.rename(TARGET)
    record_verified()
    STAGE[0] = 'downloaded_verified'
    STOP.set()
    thread.join()
    write_progress()
    for job in jobs:
        path = Path(job['path'])
        if path.exists(): path.unlink()
    for path in NATIVE.iterdir():
        if path.is_file(): path.unlink()
finally:
    STOP.set()
    thread.join()
