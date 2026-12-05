"""Only download pinned public LTX-2.3 assets. No environment or GPU changes."""
from pathlib import Path
import json
import subprocess
import sys

HERE = Path(__file__).resolve().parent
plan = json.loads((HERE / "download-plan.json").read_text(encoding="utf-8"))
children = []
for asset in plan:
    name = asset["name"]
    if len(sys.argv) > 1 and name not in sys.argv[1:]:
        continue
    workers = 4 if "22b-dev" in name else 3 if "gemma" in name else 1
    log = (HERE / (name + ".download.log")).open("ab", buffering=0)
    child = subprocess.Popen([sys.executable, "-u", str(HERE / "download_asset_native.py"), name, str(workers)],
                             stdout=log, stderr=subprocess.STDOUT,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    children.append((child, log, name))
    print(f"Started {name}: PID {child.pid}, {workers} curl connections", flush=True)
(HERE / "download-processes.json").write_text(json.dumps([
    {"pid": child.pid, "name": name} for child, _, name in children], indent=2), encoding="utf-8")
errors = []
for child, log, name in children:
    rc = child.wait()
    log.close()
    print(f"Finished {name}: {rc}", flush=True)
    if rc:
        errors.append({"name": name, "returncode": rc})
if errors:
    raise RuntimeError(errors)
records = [json.loads((HERE / (a["name"] + ".verified.json")).read_text(encoding="utf-8")) for a in plan]
(HERE / "models-manifest.json").write_text(json.dumps(records, indent=2), encoding="utf-8")
print("All LTX-2.3 files installed and SHA256 verified", flush=True)
