"""Serially validate ready models while the remaining public downloads continue."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
from datetime import datetime, timezone
import json
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
BENCH = Path(str(_spark_root / 'Creative-Workbench'))
JOBS = [
    "images/11-FLUX2Dev-Quality.api.json",
    "video/wan14b-quality-api.json",
    "video/wan14b-480p-api.json",
    "h3/17-高质量文字有声视频（H3）.api.json",
    "h3/18-高质量图片有声视频（H3）.api.json",
    "h3/19-多素材参考有声视频（H3）.api.json",
]

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def model_names(value):
    if isinstance(value, dict):
        for child in value.values():
            yield from model_names(child)
    elif isinstance(value, list):
        for child in value:
            yield from model_names(child)
    elif isinstance(value, str) and value.endswith(".safetensors"):
        yield value

def verified_models():
    result = {}
    paths = [BENCH / "Model-manifest.json"] + [HERE / family / "models-manifest.json" for family in ("images", "music", "video", "h3")]
    for path in paths:
        if not path.exists():
            continue
        try:
            for asset in read(path):
                if asset.get("status") in {"verified", "verified_existing", "downloaded_verified"}:
                    file = Path(asset["path"])
                    if file.is_file() and file.stat().st_size == asset["size"]:
                        result[file.name] = asset
        except json.JSONDecodeError:
            pass  # A manifest writer may be replacing its small JSON snapshot.
    return result

def already_passed(api):
    result_path, telemetry_path = api.with_suffix(".result.json"), api.with_suffix(".telemetry.json")
    if not result_path.exists() or not telemetry_path.exists():
        return False
    result, telemetry = read(result_path), read(telemetry_path)
    return (result.get("status", {}).get("status_str") == "success"
            and result["prompt"][2] == read(api)
            and result["prompt"][1] == telemetry.get("prompt_id"))

pending = [HERE / job for job in JOBS if not already_passed(HERE / job)]
last_status = 0
while pending:
    verified = verified_models()
    ready = next((api for api in pending if set(model_names(read(api))).issubset(verified)), None)
    state = {"time_utc": datetime.now(timezone.utc).isoformat(), "pending": [str(p.relative_to(HERE)) for p in pending],
             "running": str(ready.relative_to(HERE)) if ready else None}
    (HERE / "Remaining-validation-state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    if ready:
        print(json.dumps({"starting_quality_validation": state["running"]}, ensure_ascii=False), flush=True)
        timeout = 10800 if ready.parent.name == "video" else 5400
        result = subprocess.run([sys.executable, "-u", str(HERE / "run_quality_prompt.py"), str(ready), "--timeout", str(timeout)])
        if result.returncode:
            print(json.dumps({"validation_failed": state["running"], "exit_code": result.returncode}, ensure_ascii=False), flush=True)
            raise SystemExit(result.returncode)
        pending.remove(ready)
    else:
        if time.monotonic() - last_status > 45:
            print(json.dumps({"waiting_for_verified_weights": {str(p.relative_to(HERE)): sorted(set(model_names(read(p))) - set(verified)) for p in pending}}, ensure_ascii=False), flush=True)
            last_status = time.monotonic()
        time.sleep(5)
(HERE / "Remaining-validation-state.json").write_text(json.dumps({"time_utc": datetime.now(timezone.utc).isoformat(), "pending": [], "running": None, "status": "all_six_quality_validations_passed"}, indent=2), encoding="utf-8")
print("All remaining full quality defaults passed.", flush=True)
