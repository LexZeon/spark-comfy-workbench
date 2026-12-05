"""Read-only schema, filename, and graph checks; never submits a GPU prompt."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import json
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = Path(str(_spark_root / 'ComfyUI'))
schema = json.load(urllib.request.urlopen("http://127.0.0.1:8188/object_info", timeout=60))
errors, pending, counts = [], [], {}


def specs_for(definition, values, prefix=""):
    result = {}
    for group in ("required", "optional"):
        for field, spec in definition.get(group, {}).items():
            name = prefix + field
            typ, options = spec[0], spec[1] if len(spec) > 1 else {}
            result[name] = (group == "required", typ, options)
            if typ == "COMFY_DYNAMICCOMBO_V3":
                selected = next((x for x in options.get("options", []) if x["key"] == values.get(name)), None)
                if selected:
                    result.update(specs_for(selected.get("inputs", {}), values, name + "."))
            elif typ == "COMFY_AUTOGROW_V3":
                template = options.get("template", {})
                result[name] = (template.get("min", 0) > 0, typ, options)
                child = next(iter(template.get("input", {}).get("required", {}).values()), ["IMAGE", {}])
                for child_name in template.get("names", []):
                    result[name + "." + child_name] = (False, child[0], child[1] if len(child) > 1 else {})
    return result


for path in sorted(HERE.glob("*.api.json")):
    if ".official." in path.name:
        continue
    graph = json.loads(path.read_text(encoding="utf-8"))
    counts[path.name] = len(graph)
    for key, node in graph.items():
        cls, inputs = node["class_type"], node.get("inputs", {})
        where = [path.name, key, cls]
        if cls not in schema:
            errors.append(where + ["unknown node class"])
            continue
        specs = specs_for(schema[cls]["input"], inputs)
        for name, (required, typ, options) in specs.items():
            if required and name not in inputs:
                errors.append(where + ["missing required input", name])
        for name, value in inputs.items():
            if name not in specs:
                errors.append(where + ["unknown input", name])
                continue
            _, typ, options = specs[name]
            if isinstance(value, list):
                if len(value) != 2 or value[0] not in graph:
                    errors.append(where + ["invalid source link", name, value])
                    continue
                source = graph[value[0]]["class_type"]
                if source not in schema or not isinstance(value[1], int) or value[1] < 0 or value[1] >= len(schema[source].get("output", [])):
                    errors.append(where + ["invalid source slot", name, value])
                continue
            choices = typ if isinstance(typ, list) else options.get("options") if typ == "COMBO" else None
            if typ == "COMFY_DYNAMICCOMBO_V3":
                choices = [x["key"] for x in options.get("options", [])]
            if choices is not None and value not in choices:
                if name in ("unet_name", "clip_name", "vae_name", "ckpt_name"):
                    pending.append([path.name, key, name, value])
                else:
                    errors.append(where + ["invalid enum", name, value])
            if typ in ("INT", "FLOAT") and isinstance(value, (int, float)):
                if value < options.get("min", float("-inf")) or value > options.get("max", float("inf")):
                    errors.append(where + ["outside range", name, value])
            if cls == "LoadImage" and name == "image" and not (ROOT / "input" / value).is_file():
                pending.append([path.name, key, name, value])

identities = []

def has_named_shadow(value):
    if isinstance(value, dict):
        return "widgets_values_named" in value or any(has_named_shadow(x) for x in value.values())
    return isinstance(value, list) and any(has_named_shadow(x) for x in value)

for path in sorted(HERE.glob("*.workflow.json")):
    ui = json.loads(path.read_text(encoding="utf-8"))
    if has_named_shadow(ui):
        errors.append([path.name, "stale named widget shadow exists"])
    identities.append(ui["id"])
    graphs = [ui] + ui.get("definitions", {}).get("subgraphs", [])
    for graph in graphs:
        if graph is not ui:
            identities.append(graph["id"])
        nodes = {x["id"]: x for x in graph.get("nodes", [])}
        for link in graph.get("links", []):
            # Current official nested graphs use link objects; flat core graphs use arrays.
            if isinstance(link, dict):
                link_id, source, source_slot, target, target_slot = (link[x] for x in ("id", "origin_id", "origin_slot", "target_id", "target_slot"))
            else:
                link_id, source, source_slot, target, target_slot = link[:5]
            # Official subgraph boundary sentinel nodes may not be included in nodes[].
            if target in nodes:
                ins = nodes[target].get("inputs", [])
                if target_slot >= len(ins) or ins[target_slot].get("link") != link_id:
                    errors.append([path.name, "UI target link mismatch", link_id])
            if source in nodes and source_slot >= len(nodes[source].get("outputs", [])):
                errors.append([path.name, "UI source slot mismatch", link_id])
if len(identities) != len(set(identities)):
    errors.append(["new workflow identities are not unique"])
for path in (ROOT / "user/default/workflows/SparkAI").glob("*.json"):
    if path.name[:2] in {"10", "11", "12"} and has_named_shadow(json.loads(path.read_text(encoding="utf-8-sig"))):
        errors.append([str(path), "published workflow has a named widget shadow"])

result = {"api_node_counts": counts, "schema_errors": errors, "pending_model_files": pending,
          "new_workflow_identities": identities, "no_gpu_queue": True}
(HERE / "workflow-validation.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(result, ensure_ascii=False, indent=2))
raise SystemExit(bool(errors))
