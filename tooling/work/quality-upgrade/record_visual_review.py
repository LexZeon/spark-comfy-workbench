"""Record a completed manual review of saved image/video outputs, bound to file hashes."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
from datetime import datetime, timezone
import argparse
import hashlib
import json

HERE = Path(__file__).resolve().parent
OUTPUT = Path(str(_spark_root / 'ComfyUI/output'))
parser = argparse.ArgumentParser()
parser.add_argument("result", type=Path)
parser.add_argument("--method", required=True)
parser.add_argument("--notes", required=True)
args = parser.parse_args()
result = json.loads(args.result.read_text(encoding="utf-8-sig"))
if result.get("status", {}).get("status_str") != "success":
    raise RuntimeError("Only a successful generation can receive a visual review record")

def outputs(value):
    if isinstance(value, dict):
        if "filename" in value and value.get("type") == "output":
            yield value
        for child in value.values():
            yield from outputs(child)
    elif isinstance(value, list):
        for child in value:
            yield from outputs(child)

path = HERE / "Quality-visual-review.json"
existing = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"entries": []}
entries = {entry["path"].casefold(): entry for entry in existing["entries"]}
count = 0
for output in outputs(result.get("outputs", {})):
    media = (OUTPUT / output.get("subfolder", "") / output["filename"]).resolve()
    if not media.is_relative_to(OUTPUT.resolve()):
        raise RuntimeError("Unexpected output location")
    if media.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".webm", ".gif"}:
        continue
    entries[str(media).casefold()] = {"path": str(media), "sha256": hashlib.sha256(media.read_bytes()).hexdigest(),
        "prompt_id": result["prompt"][1], "review_passed": True, "method": args.method,
        "observations": args.notes, "recorded_at_utc": datetime.now(timezone.utc).isoformat()}
    count += 1
if not count:
    raise RuntimeError("No saved visual output was found")
path.write_text(json.dumps({"scope": "Manual image inspection and representative video-frame inspection; audio is separately decoded", "entries": list(entries.values())}, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"review_records_added": count, "total": len(entries)}, ensure_ascii=False))
