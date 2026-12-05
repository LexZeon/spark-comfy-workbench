"""Remove stale frontend widget shadows from only new image presets, preserving API data."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import hashlib
import json

HERE = Path(__file__).resolve().parent
DEST = Path(str(_spark_root / 'ComfyUI/user/default/workflows/SparkAI'))

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def strip(value):
    count = 0
    if isinstance(value, dict):
        if "widgets_values_named" in value:
            del value["widgets_values_named"]
            count += 1
        count += sum(strip(v) for v in value.values())
    elif isinstance(value, list):
        count += sum(strip(v) for v in value)
    return count

api_before = {p.name: digest(p) for p in HERE.glob("*.api.json")}
paths = sorted(HERE.glob("*.workflow.json")) + [p for p in sorted(DEST.glob("*.json")) if p.name[:2] in {"10", "11", "12"}]
audit = []
for path in paths:
    before = digest(path)
    graph = json.loads(path.read_text(encoding="utf-8-sig"))
    removed = strip(graph)
    if removed:
        path.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
    audit.append({"path": str(path), "removed_named_fields": removed, "before_sha256": before, "sha256": digest(path)})
assert api_before == {p.name: digest(p) for p in HERE.glob("*.api.json")}
(HERE / "named-widget-cleanup.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
provenance = json.loads((HERE / "workflow-provenance.json").read_text(encoding="utf-8"))
provenance["widgets_values_named"] = "Recursively removed from derived UI graphs. Pristine official archives are retained for provenance only; API files unchanged."
provenance["artifacts"] = [{"path": str(p), "sha256": digest(p)} for p in paths]
(HERE / "workflow-provenance.json").write_text(json.dumps(provenance, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(audit, ensure_ascii=False, indent=2))
