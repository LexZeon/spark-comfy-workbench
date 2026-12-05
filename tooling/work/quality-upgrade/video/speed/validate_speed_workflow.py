"""Read-only local node-schema, graph and UI/API consistency checks; no GPU."""
from pathlib import Path
import hashlib
import json
import urllib.request

HERE = Path(__file__).resolve().parent
read = lambda p: json.loads(p.read_text(encoding="utf-8-sig"))
state = read(HERE / "workflow-publish-state.json")
ui, api = read(Path(state["source_path"])), read(Path(state["api_path"]))
schema = json.load(urllib.request.urlopen("http://127.0.0.1:8188/object_info", timeout=20))
errors = []

def specs_for(specs, values, prefix=""):
    result = {}
    for name, spec in specs.items():
        key = prefix + name
        result[key] = spec
        if spec[0] == "COMFY_DYNAMICCOMBO_V3" and key in values:
            option = next((o for o in spec[1]["options"] if o["key"] == values[key]), None)
            if option:
                for kind in ("required", "optional"):
                    result.update(specs_for(option.get("inputs", {}).get(kind, {}), values, key + "."))
    return result

for node_id, node in api.items():
    definition = schema[node["class_type"]]
    inputs = node["inputs"]
    specs = {}
    for kind in ("required", "optional"):
        specs.update(specs_for(definition["input"].get(kind, {}), inputs))
    for name in definition["input"].get("required", {}):
        if name not in inputs:
            errors.append([node_id, "missing_required", name])
    for name, value in inputs.items():
        if name not in specs:
            errors.append([node_id, "unknown_input", name])
            continue
        spec = specs[name]
        if isinstance(value, list):
            origin, slot = value
            if origin not in api or not 0 <= slot < len(schema[api[origin]["class_type"]]["output"]):
                errors.append([node_id, "invalid_link", name, value])
            elif schema[api[origin]["class_type"]]["output"][slot] != spec[0]:
                errors.append([node_id, "type_mismatch", name, value])
        elif isinstance(spec[0], list) and value not in spec[0]:
            errors.append([node_id, "invalid_enum", name, value])
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            config = spec[1] if len(spec) > 1 else {}
            if value < config.get("min", value) or value > config.get("max", value):
                errors.append([node_id, "numeric_range", name, value])

nodes = {str(n["id"]): n for n in ui["nodes"]}
links = {link[0]: link for link in ui["links"]}
for node_id, node in api.items():
    assert nodes[node_id]["type"] == node["class_type"]
    for name, value in node["inputs"].items():
        if isinstance(value, list):
            inp = next(i for i in nodes[node_id]["inputs"] if i["name"] == name)
            link = links[inp["link"]]
            assert [str(link[1]), link[2]] == value and str(link[3]) == node_id
            assert link[0] in nodes[value[0]]["outputs"][value[1]]["links"]
assert len(ui["nodes"]) == len(api) + 1
assert "widgets_values_named" not in json.dumps(ui)
assert ui["id"] == state["id"]
assert nodes["98"]["widgets_values"] == [1280, 720, 81, 1]
assert nodes["86"]["widgets_values"] == ["enable", 20261023, "randomize", 4, 1.0, "euler", "simple", 0, 2, "enable"]
assert nodes["85"]["widgets_values"] == ["disable", 20261023, "fixed", 4, 1.0, "euler", "simple", 2, 4, "disable"]
for key in ("101", "102"):
    assert nodes[key]["widgets_values"] == [api[key]["inputs"]["lora_name"], 1.0]
for key in ("103", "104"):
    assert nodes[key]["widgets_values"] == [api[key]["inputs"]["shift"]] == [5.0]
for path, digest in state["original15_files_unchanged"].items():
    assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == digest
report = {"schema_errors": errors, "api_nodes": len(api), "ui_nodes": len(ui["nodes"]),
          "ui_links": len(links), "ui_api_checked": True, "original15_unchanged": True,
          "gpu_submitted": False, "id": ui["id"], "ui_sha256": state["ui_sha256"], "api_sha256": state["api_sha256"]}
(HERE / "schema-validation.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps(report, ensure_ascii=True))
assert not errors
