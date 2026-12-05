"""Remove obsolete alternate widget values from new quality UI presets only."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import hashlib
import json

HERE = Path(__file__).resolve().parent
SPARK = Path(str(_spark_root))
STAGING = SPARK / "Creative-Workbench/quality-staging/music"
PUBLISHED = SPARK / "ComfyUI/user/default/workflows/SparkAI"
state_path = HERE / "workflow_publish_state.json"
states = json.loads(state_path.read_text(encoding="utf-8-sig"))
stems = [Path(item["File"]).stem for item in states]
api_before = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in HERE.glob("*.api.json")}

def strip_named(value):
    count = 0
    if isinstance(value, dict):
        count += int(value.pop("widgets_values_named", None) is not None)
        for child in value.values():
            count += strip_named(child)
    elif isinstance(value, list):
        for child in value:
            count += strip_named(child)
    return count

changes = []
for stem in stems:
    files = [HERE / (stem + ".workflow.json"), PUBLISHED / (stem + ".json")]
    files += list(STAGING.rglob(stem + ".json"))
    for path in files:
        if not path.exists():
            continue
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8-sig"))
        count = strip_named(data)
        if count:
            backup = HERE / "before-widget-shadow-cleanup" / str(len(changes)) / path.name
            backup.parent.mkdir(parents=True, exist_ok=True)
            assert not backup.exists(), str(backup)
            backup.write_bytes(raw)
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        changes.append({"path": str(path), "removed_fields": count,
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})

for item in states:
    item["SHA256"] = hashlib.sha256(Path(item["PublishedPath"]).read_bytes()).hexdigest().upper()
state_path.write_text(json.dumps(states, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
assert api_before == {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in HERE.glob("*.api.json")}
(HERE / "widget-shadow-cleanup.json").write_text(json.dumps({"changes": changes, "api_files_unchanged": True}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({"files_checked": len(changes), "removed_fields": sum(c["removed_fields"] for c in changes), "api_files_unchanged": True}))
