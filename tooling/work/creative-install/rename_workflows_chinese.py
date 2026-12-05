"""Rename the nine requested ComfyUI presets without changing their contents."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
from datetime import datetime
from urllib.parse import quote
import hashlib
import json
import shutil
import requests

ROOT = Path(str(_spark_root))
FLOWS = ROOT / "ComfyUI/user/default/workflows/SparkAI"
WB = ROOT / "Creative-Workbench"
NAMES = [
    ("01-FLUX2-Klein4B-NVFP4", "01-文字生图（FLUX）"),
    ("02-StableDiffusion-SDXL1-Base", "02-文字生图（SDXL）"),
    ("03-Wan2.2-5B-Preview", "03-无声视频草稿（Wan）"),
    ("04-ACE-Step1.5-Instrumental", "04-纯音乐与配乐（ACE）"),
    ("05-MiniMax-H3-T2V", "05-文字生成有声视频（H3）"),
    ("06-MiniMax-H3-Preview", "06-有声视频草稿（H3）"),
    ("07-ACE-Step1.5-Chinese-Song", "07-歌词生成中文歌曲（ACE）"),
    ("08-Wan2.2-5B-Official-720p", "08-无声视频720p（Wan）"),
    ("09-MiniMax-H3-Image-to-Video", "09-图片变有声视频（H3）"),
]

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

for old, new in NAMES:
    source, target = FLOWS / (old + ".json"), FLOWS / (new + ".json")
    assert source.resolve().parent == FLOWS.resolve()
    assert target.resolve().parent == FLOWS.resolve()
    assert source.is_file(), source
    assert not target.exists(), target
    json.loads(source.read_text(encoding="utf-8-sig"))

backup = WB / "backups" / ("workflow-names-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
backup.mkdir(parents=True)
records = []
for old, new in NAMES:
    source = FLOWS / (old + ".json")
    shutil.copy2(source, backup / source.name)
    records.append({"old_name": old + ".json", "new_name": new + ".json", "sha256": digest(source)})
(backup / "rename-map.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")

for record in records:
    old_relative = "workflows/SparkAI/" + record["old_name"]
    new_relative = "workflows/SparkAI/" + record["new_name"]
    url = "http://127.0.0.1:8188/userdata/" + quote(old_relative, safe="") + "/move/" + quote(new_relative, safe="")
    response = requests.post(url, params={"overwrite": "false", "full_info": "true"}, timeout=15)
    response.raise_for_status()
    target = FLOWS / record["new_name"]
    assert target.is_file() and digest(target) == record["sha256"], target
    assert not (FLOWS / record["old_name"]).exists()
    print(record["new_name"], flush=True)

readme = WB / "README.txt"
text = readme.read_text(encoding="utf-8-sig")
for old, new in NAMES:
    text = text.replace(old, new)
readme.write_text(text, encoding="utf-8-sig")
(WB / "Workflow-names.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"renamed": len(records), "contents_unchanged": True, "backup": str(backup)}, ensure_ascii=False))
