"""Read progress from existing download files without changing any downloader."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
from datetime import datetime, timezone
import json
import re

HERE = Path(__file__).resolve().parent
ROOT = Path(str(_spark_root))
MODELS, CACHE = ROOT / "ComfyUI/models", ROOT / "install-cache"

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def length(path):
    try:
        with path.open("rb") as stream:
            return stream.seek(0, 2)
    except (FileNotFoundError, PermissionError):
        return 0

specs = []
for family, meta_name, selected in [
    ("images", "Comfy-Org_Qwen-Image-2.1-metadata.json", {"qwen_image_2.1_vae_bf16.safetensors", "qwen_image_2.1_bf16.safetensors", "qwen3vl_8b_bf16.safetensors", "qwen3.5_9b_qwen_image_2.1_pe_t2i.int8_convrot.safetensors"}),
    ("images", "Comfy-Org_flux2-dev-metadata.json", {"flux2_dev_fp8mixed.safetensors", "mistral_3_small_flux2_bf16.safetensors"}),
    ("h3", "model-metadata.json", {"minimax_h3_fl2va_pruned_bf16.safetensors", "qwen3vl_32b_minimax_h3_bf16.safetensors", "minimax_h3_video_vae_fp16.safetensors", "minimax_h3_ref2va_pruned_bf16.safetensors"}),
]:
    for item in read(HERE / family / meta_name)["siblings"]:
        remote = Path(item["rfilename"])
        if remote.name in selected:
            target = MODELS / remote.parent.name / remote.name
            part = CACHE / "quality-images/files" / (remote.name + ".part") if family == "images" else target.with_suffix(".safetensors.part")
            specs.append((family, remote.name, item["size"], target, [part]))
for script, cache_name in [("download_ace_quality.ps1", "music-quality"), ("download_minimax_music3.ps1", "music3-quality")]:
    text = (HERE / "music" / script).read_text(encoding="utf-8-sig")
    for folder, name, size in re.findall(r"Folder='([^']+)'; Name='([^']+)'; Bytes=\[int64\](\d+)", text):
        specs.append(("music", name, int(size), MODELS / folder / name, [CACHE / cache_name / (name + ".part")]))
for item in read(HERE / "video/wan14b-download-plan.json"):
    parts = list((CACHE / "quality-video" / item["name"]).glob("[0-9][0-9][0-9][0-9].part"))
    specs.append(("video", item["name"], item["size"], Path(item["path"]), parts))
speed_plan = HERE / "video/speed/download-plan.json"
if speed_plan.exists():
    for item in read(speed_plan):
        target = Path(item["path"])
        specs.append(("video", target.name, item["size"], target, []))

families, details = {}, []
for family, name, expected, target, partials in specs:
    received = min(expected, max(length(target), sum(length(p) for p in partials)))
    if family == "video":
        native_report = HERE / "video" / (name + ".native-progress.json")
        try:
            native = read(native_report)
            if native["expected_bytes"] == expected:
                received = min(expected, max(received, native["received_bytes"]))
        except (FileNotFoundError, json.JSONDecodeError):
            pass
    item = families.setdefault(family, {"received_bytes": 0, "expected_bytes": 0})
    item["received_bytes"] += received
    item["expected_bytes"] += expected
    details.append({"family": family, "model": name, "received_bytes": received, "expected_bytes": expected})
for item in families.values():
    item["percent"] = round(100*item["received_bytes"]/item["expected_bytes"], 1)
received = sum(x["received_bytes"] for x in families.values())
expected = sum(x["expected_bytes"] for x in families.values())
snapshot = {"time_utc": datetime.now(timezone.utc).isoformat(), "received_GB": round(received/1e9, 2), "expected_GB": round(expected/1e9, 2), "percent": round(100*received/expected, 1), "families": families, "models": details}
(HERE / "Download-progress.json").write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
print(json.dumps({k:v for k,v in snapshot.items() if k != "models"}, indent=2))
