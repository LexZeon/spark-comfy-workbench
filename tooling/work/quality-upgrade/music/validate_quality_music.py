"""Read-only compare API maps against the running ComfyUI node schemas."""
from pathlib import Path
import json
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
with urlopen("http://127.0.0.1:8188/object_info", timeout=20) as response:
    schemas = json.load(response)
report = []
for path in sorted(HERE.glob("*.api.json")):
    prompt = json.loads(path.read_text(encoding="utf-8-sig"))
    pending = []
    for node_id, node in prompt.items():
        schema = schemas[node["class_type"]]
        for name, spec in schema["input"]["required"].items():
            assert name in node["inputs"], (path.name, node_id, "missing", name)
            value = node["inputs"][name]
            if isinstance(value, list):
                upstream_id, slot = value
                actual = schemas[prompt[upstream_id]["class_type"]]["output"][slot]
                assert actual == spec[0], (path.name, node_id, name, actual, spec[0])
                continue
            if isinstance(spec[0], list):
                if value not in spec[0]:
                    if name in {"unet_name", "clip_name", "clip_name1", "clip_name2", "vae_name"}:
                        pending.append(value)
                    else:
                        raise AssertionError((path.name, node_id, name, value, "invalid combo"))
            elif spec[0] == "COMBO":
                assert value in spec[1]["options"], (path.name, name, value)
            elif spec[0] == "COMFY_DYNAMICCOMBO_V3":
                assert value in [option["key"] for option in spec[1]["options"]]
            elif spec[0] in {"INT", "FLOAT"} and len(spec) > 1:
                if "min" in spec[1]:
                    assert value >= spec[1]["min"], (path.name, name, value, "below minimum")
                if "max" in spec[1]:
                    assert value <= spec[1]["max"], (path.name, name, value, "above maximum")
    report.append({"file": path.name, "nodes": len(prompt), "schema_and_connections_valid": True,
                   "pending_model_choices": sorted(set(pending)), "gpu_submitted": False})
(HERE / "api_schema_validation.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
for item in report:
    print(item["file"], "valid; pending models:", len(item["pending_model_choices"]))
