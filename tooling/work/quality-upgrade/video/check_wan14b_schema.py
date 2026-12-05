"""Read-only validation against schemas returned by the running ComfyUI server."""
import json
from pathlib import Path
from urllib.request import urlopen

work = Path(__file__).parent
prompt = json.loads((work / "wan14b-smoke-api.json").read_text(encoding="utf-8-sig"))
schemas = {}
errors = []
pending_files = []
for node in prompt.values():
    name = node["class_type"]
    if name not in schemas:
        with urlopen("http://127.0.0.1:8188/object_info/" + name) as r:
            schemas[name] = json.load(r)[name]

def check_inputs(node_id, section, live, prefix=""):
    for group in ("required", "optional"):
        for key, spec in section.get(group, {}).items():
            dotted = prefix + key
            if dotted not in live:
                if group == "required":
                    errors.append(f"{node_id}: missing {dotted}")
                continue
            value = live[dotted]
            expected = spec[0]
            meta = spec[1] if len(spec) > 1 else {}
            if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str) and value[0] in prompt:
                source = schemas[prompt[value[0]]["class_type"]]
                if not (0 <= value[1] < len(source["output"])) or source["output"][value[1]] != expected:
                    errors.append(f"{node_id}: invalid link on {dotted}")
                continue
            if expected == "COMFY_DYNAMICCOMBO_V3":
                option = next((x for x in meta["options"] if x["key"] == value), None)
                if option is None:
                    errors.append(f"{node_id}: invalid dynamic choice {dotted}={value}")
                else:
                    check_inputs(node_id, option["inputs"], live, dotted + ".")
            elif isinstance(expected, list) and value not in expected:
                if key in ("unet_name", "clip_name", "vae_name"):
                    pending_files.append(value)
                else:
                    errors.append(f"{node_id}: invalid choice {dotted}={value}")
            elif expected == "COMBO" and value not in meta["options"]:
                errors.append(f"{node_id}: invalid combo {dotted}={value}")
            elif expected in ("INT", "FLOAT"):
                if not isinstance(value, (float, int)) or value < meta.get("min", value) or value > meta.get("max", value):
                    errors.append(f"{node_id}: invalid number {dotted}={value}")

for node_id, node in prompt.items():
    check_inputs(node_id, schemas[node["class_type"]]["input"], node["inputs"])

report = {"schema_errors": errors, "pending_model_files": sorted(set(pending_files)), "nodes_checked": len(prompt), "gpu_queue_used": False}
(work / "wan14b-api-schema-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
print(json.dumps(report, indent=2))
raise SystemExit(bool(errors))

