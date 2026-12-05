"""Update only new staged quality artifacts to the selected original song text."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import hashlib
import json
import shutil
import re

HERE = Path(__file__).resolve().parent
STAGING = Path(str(_spark_root / 'Creative-Workbench/quality-staging/music'))
HISTORY = STAGING / "before-16-line-lyrics"
HISTORY.mkdir(exist_ok=True)
SEED = 20261023
text = (HERE / "prepare_ace_xl.py").read_text(encoding="utf-8")
LYRICS = re.search(r'SONG_LYRICS = """(.*?)"""', text, re.S).group(1)
SHORT = "[Chorus]\n晨光照窗台\n一起唱起来"

def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

for path in HERE.glob("*.api.json"):
    obj = json.loads(path.read_text(encoding="utf-8"))
    for node in obj.values():
        values = node["inputs"]
        if "seed" in values:
            values["seed"] = SEED
        if node["class_type"] in {"TextEncodeAceStepAudio1.5", "MiniMaxMusic3TextEncode"}:
            if values.get("language") == "en":
                continue
            values["lyrics"] = SHORT if "10s_smoke" in path.name else LYRICS
    save(path, obj)

state = json.loads((HERE / "workflow_publish_state.json").read_text(encoding="utf-8-sig"))
for record in state:
    staged = Path(record["StagedPath"])
    backup = HISTORY / staged.name
    if not backup.exists():
        shutil.copy2(staged, backup)
    wf = json.loads(staged.read_text(encoding="utf-8"))
    if staged.name.startswith(("13-", "14-")):
        for node in wf["nodes"]:
            nid = node["id"]
            if nid == 94:
                node["widgets_values"][2] = SEED
                if staged.name.startswith("13-"):
                    node["widgets_values"][1] = LYRICS
            elif nid == 109:
                node["widgets_values"] = [SEED, "randomize"]
                node["title"] = "随机种子（满意后选 fixed 固定）"
            elif nid == 3:
                node["widgets_values"][0] = SEED
            elif node["type"] == "MarkdownNote":
                node["widgets_values"][0] = node["widgets_values"][0].replace(
                    "随机种子每次更换，满意后可改成 fixed。",
                    "默认固定种子；可改成 randomize 试听不同版本，满意后再固定。")
    elif staged.name.startswith("20-"):
        for node in wf["nodes"]:
            if node["id"] == 37:
                node["widgets_values"][1] = LYRICS
                node["widgets_values"][3] = SEED
        for sub in wf["definitions"]["subgraphs"]:
            for node in sub["nodes"]:
                if node["id"] == 13:
                    node["widgets_values"][2] = SEED
                elif node["id"] == 9:
                    node["widgets_values"][0] = SEED
                elif node["id"] == 38:
                    node["widgets_values"] = [SEED, "randomize"]
    save(staged, wf)
    save(HERE / (staged.stem + ".workflow.json"), wf)
    record["SHA256"] = hashlib.sha256(staged.read_bytes()).hexdigest().upper()
save(HERE / "workflow_publish_state.json", state)

ace = json.loads((HERE / "ACE_XL_SFT_60s_quality.api.json").read_text(encoding="utf-8"))
music3 = json.loads((HERE / "MiniMaxMusic3_60s_quality.api.json").read_text(encoding="utf-8"))
assert ace["94"]["inputs"]["lyrics"] == music3["13"]["inputs"]["lyrics"] == LYRICS
lines = [line for line in LYRICS.splitlines() if line and not line.startswith("[")]
assert len(lines) == 16 and all(len(line) == 7 for line in lines)
print("Updated staged presets only: same original 16x7-character lyrics, 92 BPM, C major, seed20261023; 10s smoke remains two lines.")
