from pathlib import Path
import json
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
schema = json.load(urllib.request.urlopen("http://127.0.0.1:8188/object_info", timeout=15))
errors = []
pending = []
files = list(HERE.glob("*.api.json")) + list((ROOT / "h3").glob("*.api.json"))

def expand_specs(specs, inputs, prefix=""):
    result = {}
    for name, spec in specs.items():
        full_name = prefix + name
        result[full_name] = spec
        if spec[0] == "COMFY_DYNAMICCOMBO_V3" and full_name in inputs:
            options = spec[1].get("options", [])
            option = next((o for o in options if o["key"] == inputs[full_name]), None)
            if option:
                for kind in ("required", "optional"):
                    result.update(expand_specs(option.get("inputs", {}).get(kind, {}), inputs, full_name + "."))
    return result

for path in files:
    graph = json.loads(path.read_text(encoding="utf-8"))
    file_errors = []
    for node_id, node in graph.items():
        cls = node["class_type"]
        if cls not in schema:
            file_errors.append(f"{node_id}: unavailable type {cls}")
            continue
        all_specs = {}
        inputs = node["inputs"]
        for kind in ("required", "optional"):
            all_specs.update(expand_specs(schema[cls]["input"].get(kind, {}), inputs))
        for name, spec in schema[cls]["input"].get("required", {}).items():
            if name not in inputs:
                if spec[0] == "COMFY_AUTOGROW_V3" and any(k.startswith(name + ".") for k in inputs):
                    continue
                file_errors.append(f"{node_id} {cls}: missing required {name}")
        for name, value in inputs.items():
            if isinstance(value, list):
                if len(value) != 2 or str(value[0]) not in graph:
                    file_errors.append(f"{node_id}.{name}: broken graph reference {value}")
                else:
                    origin = graph[str(value[0])]["class_type"]
                    if origin in schema and not 0 <= value[1] < len(schema[origin]["output"]):
                        file_errors.append(f"{node_id}.{name}: invalid output index {value}")
                continue
            spec = all_specs.get(name)
            if spec is None:
                if not any(name.startswith(key + ".") and item[0] == "COMFY_AUTOGROW_V3" for key, item in all_specs.items()):
                    file_errors.append(f"{node_id} {cls}: unknown input {name}")
                continue
            kind = spec[0]
            config = spec[1] if len(spec) > 1 else {}
            options = kind if isinstance(kind, list) else config.get("options") if kind == "COMBO" else None
            if options is not None and value not in options:
                if name in ("ckpt_name", "unet_name", "clip_name", "vae_name", "lora_name"):
                    pending.append({"workflow": path.name, "node": node_id, "input": name, "file": value})
                else:
                    file_errors.append(f"{node_id}.{name}: invalid enum {value}")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if "min" in config and value < config["min"] or "max" in config and value > config["max"]:
                    file_errors.append(f"{node_id}.{name}: value out of range {value}")
    errors.extend({"workflow": path.name, "error": error} for error in file_errors)

report = {"server": "http://127.0.0.1:8188", "workflows_checked": [str(p) for p in files],
          "schema_errors": errors, "models_not_listed_yet": pending,
          "note": "Read-only object_info validation; no prompt was queued and no GPU model loaded."}
(HERE / "workflow-schema-validation.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"workflows_checked": len(files), "schema_errors": errors, "pending_model_references": len(pending)}, indent=2))
raise SystemExit(bool(errors))
