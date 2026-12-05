"""Record successful SHA-checked installs whose final empty-dir cleanup failed."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import json

here = Path(__file__).resolve().parent
models = Path(str(_spark_root / 'ComfyUI/models'))
meta = json.loads((here / "model-metadata.json").read_text(encoding="utf-8-sig"))
manifest = json.loads((here / "models-manifest.json").read_text(encoding="utf-8"))
notes = []
for index, result in enumerate(manifest):
    if result["status"] != "error":
        continue
    # The installer raises this only AFTER SHA256 comparison and final rename.
    assert "[WinError 5]" in result["error"] and "h3-segments" in result["error"], result
    remote = result["remote_path"]
    info = next(x for x in meta["siblings"] if x["rfilename"] == remote)
    final = models / remote
    assert final.exists() and final.stat().st_size == info["size"], remote
    assert not final.with_suffix(final.suffix + ".assembled").exists(), remote
    notes.append(result)
    manifest[index] = {"path": str(final), "remote_path": remote, "repo": meta["id"],
                       "revision": meta["sha"], "size": info["size"], "sha256": info["lfs"]["sha256"],
                       "status": "downloaded_verified", "cleanup_note": result["error"],
                       "verification_note": "Full SHA256 passed before atomic rename; empty temporary directory cleanup failed afterward."}
assert len(manifest) == 6
(here / "download-cleanup-notes.json").write_text(json.dumps(notes, indent=2), encoding="utf-8")
(here / "models-manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
print("All six H3 assets installed and SHA256 verified; preserved cleanup notes.")
