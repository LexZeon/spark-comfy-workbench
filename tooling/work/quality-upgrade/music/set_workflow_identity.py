"""Give each new preset a stable identity, leaving original01-09 untouched."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import hashlib
import json
import shutil
import uuid

HERE = Path(__file__).resolve().parent
STAGING = Path(str(_spark_root / 'Creative-Workbench/quality-staging/music'))
BACKUP = HERE / "before-unique-id"
BACKUP.mkdir(exist_ok=True)
state_path = HERE / "workflow_publish_state.json"
state = json.loads(state_path.read_text(encoding="utf-8-sig"))
identities = {}
for record in state:
    stem = Path(record["File"]).stem
    identity = str(uuid.uuid5(uuid.NAMESPACE_URL, "sparkai:quality-music:" + stem))
    identities[stem] = identity
    current = Path(record["StagedPath"])
    paths = [HERE / (stem + ".workflow.json")]
    paths.extend(STAGING.rglob(record["File"]))
    for index, path in enumerate(paths):
        archive = BACKUP / (stem + f".{index}.json")
        if not archive.exists():
            shutil.copy2(path, archive)
        data = json.loads(path.read_text(encoding="utf-8"))
        data["id"] = identity
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    record["SHA256"] = hashlib.sha256(current.read_bytes()).hexdigest().upper()
    record["WorkflowId"] = identity
state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
(HERE / "workflow_identities.json").write_text(json.dumps(identities, ensure_ascii=False, indent=2), encoding="utf-8")
assert len(set(identities.values())) == 3
print(json.dumps(identities, ensure_ascii=True))
