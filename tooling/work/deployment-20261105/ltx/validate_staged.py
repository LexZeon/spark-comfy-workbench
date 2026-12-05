"""Static native-node schema and UI/API consistency; no torch, CUDA or queue access."""
from pathlib import Path
import hashlib
import importlib.util
import json

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("ltx_workflows", HERE / "prepare_workflows.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
info = module.OBJECTS
reports = []


def expand(fields, inputs, prefix=""):
    expanded = {}
    for group in ("required", "optional"):
        for key, schema in fields.get(group, {}).items():
            name = prefix + key
            kind, opts = schema[0], schema[1] if len(schema) > 1 else {}
            if kind == "COMFY_AUTOGROW_V3":
                for entry in inputs:
                    if entry.startswith(name + "."):
                        expanded[entry] = ("FLOAT,INT,BOOLEAN", group)
                if group == "required":
                    assert any(entry.startswith(name + ".") for entry in inputs), name
            else:
                expanded[name] = (kind, group)
                if kind == "COMFY_DYNAMICCOMBO_V3" and name in inputs:
                    choice = inputs[name]
                    option = next(x for x in opts["options"] if x["key"] == choice)
                    expanded.update(expand(option["inputs"], inputs, name + "."))
    return expanded


for filename in ("ltx23-i2v-api.json", "ltx23-i2v-smoke-api.json"):
    path = HERE / filename
    api = json.loads(path.read_text(encoding="utf-8"))
    errors = []
    graph = {}
    for ident, node in api.items():
        typ, inputs = node["class_type"], node["inputs"]
        fields = expand(info[typ]["input"], inputs)
        graph[ident] = []
        for name, (kind, group) in fields.items():
            if group == "required" and name not in inputs:
                errors.append([ident, "missing input", name])
        for name, value in inputs.items():
            if name not in fields:
                errors.append([ident, "unknown input", name])
                continue
            kind = fields[name][0]
            if isinstance(value, list) and len(value) == 2 and value[0] in api:
                source, slot = value
                graph[ident].append(source)
                outputs = info[api[source]["class_type"]]["output"]
                if slot >= len(outputs):
                    errors.append([ident, "missing output", value])
                elif kind != "*" and outputs[slot] not in kind.split(","):
                    errors.append([ident, "type mismatch", name, kind, outputs[slot]])
    seen, active = set(), set()
    def visit(ident):
        assert ident not in active, "cycle"
        if ident in seen: return
        active.add(ident)
        for source in graph[ident]: visit(source)
        active.remove(ident); seen.add(ident)
    for ident in graph: visit(ident)
    reports.append({"path":str(path.resolve()),"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"nodes":len(api),"all_native_nodes":True,"acyclic":True,"errors":errors,"status":"passed" if not errors else "failed"})

api = json.loads((HERE / "ltx23-i2v-api.json").read_text(encoding="utf-8"))
ui = json.loads((HERE / (module.TITLE + ".json")).read_text(encoding="utf-8"))
ui_nodes = {str(n["id"]): n for n in ui["nodes"] if n["type"] != "MarkdownNote"}
edges = {(str(link[3]), ui_nodes[str(link[3])]["inputs"][link[4]]["name"]):(str(link[1]),link[2]) for link in ui["links"]}
api_edges = {(ident,k):(v[0],v[1]) for ident,n in api.items() for k,v in n["inputs"].items() if isinstance(v,list) and len(v)==2 and v[0] in api}
assert edges == api_edges
assert all(ui_nodes[i]["type"] == n["class_type"] for i,n in api.items())
assert "widgets_values_named" not in json.dumps(ui)
assert all("fp8" not in str(n["inputs"]) and "fp4" not in str(n["inputs"]) for n in api.values())
for ident, prompt_node in api.items():
    node = ui_nodes[ident]
    typ, values = node["type"], prompt_node["inputs"]
    if typ == "SaveVideo":
        assert node["widgets_values"] == [values["filename_prefix"],values["format"],values["format.codec"],values["format.codec.encoding"]]
        continue
    index = 0
    for name, opts in module.widget_fields(typ):
        actual = node["widgets_values"][index]; index += 1
        if name in values and not isinstance(values[name],list):
            assert actual == values[name], (ident,name,actual,values[name])
        if opts.get("control_after_generate"):
            assert node["widgets_values"][index] == "fixed"; index += 1
native_modules = {n["class_type"]:info[n["class_type"]].get("python_module") for n in api.values()}
assert all(v == "nodes" or v.startswith("comfy_extras.") for v in native_modules.values())
report = {"verification":"static object_info validation; no queue/GPU access or generation", "reports":reports,"ui_api_edges_equal":True,"ui_api_literal_widgets_equal":True,"link_count":len(edges),"native_python_modules":native_modules,"quantized_model_references":False,"widgets_values_named_present":False,"gpu_submissions":0}
(HERE / "static-validation.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
print(json.dumps(report,indent=2))
assert all(r["status"] == "passed" for r in reports)
