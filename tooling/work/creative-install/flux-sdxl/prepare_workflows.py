"""Adapt official Comfy-Org workflows to the installed files; never load a model."""
from pathlib import Path
import copy
import json

HERE = Path(__file__).resolve().parent
FLUX_PROMPT = "A cozy artist studio beside a large window, a small ceramic robot painting a watercolor landscape, warm morning sunlight, natural materials, detailed illustration, beautiful composition"
SDXL_PROMPT = "a cozy artist studio beside a large window, a small ceramic robot painting a watercolor landscape, warm morning sunlight, natural materials, highly detailed illustration, beautiful composition"

def read(name):
    return json.loads((HERE / name).read_text(encoding="utf-8-sig"))

def save(name, data):
    (HERE / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

flux_source = read("image_flux2_klein_text_to_image.official.json")
# Flatten the official distilled subgraph to ordinary core nodes. The base-model
# branch is excluded because only the distilled NVFP4 model was authorized here.
subgraph = next(s for s in flux_source["definitions"]["subgraphs"] if "Distilled" in s["name"])
nodes = copy.deepcopy(subgraph["nodes"])
links = [copy.deepcopy(l) for l in subgraph["links"] if l["origin_id"] >= 0 and l["target_id"] >= 0]
valid_link_ids = {l["id"] for l in links}
for node in nodes:
    node["mode"] = 0
    node["inputs"] = [item for item in node.get("inputs", [])
                      if item.get("link") in valid_link_ids or "widget" not in item]
    for item in node.get("outputs", []):
        item["links"] = [x for x in item.get("links", []) or [] if x in valid_link_ids]
    if node["type"] == "UNETLoader":
        node["widgets_values"][0] = "flux-2-klein-4b-nvfp4.safetensors"
        node["properties"]["models"] = [{
            "name": "flux-2-klein-4b-nvfp4.safetensors", "directory": "diffusion_models",
            "url": "https://huggingface.co/black-forest-labs/FLUX.2-klein-4b-nvfp4/resolve/main/flux-2-klein-4b-nvfp4.safetensors"}]
    elif node["type"] == "CLIPTextEncode":
        node["widgets_values"] = [FLUX_PROMPT]
    elif node["type"] == "RandomNoise":
        node["widgets_values"] = [20261022, "randomize"]

save_node = {
    "id": 90, "type": "SaveImage", "pos": [1330, 250], "size": [440, 470],
    "flags": {}, "order": len(nodes), "mode": 0,
    "inputs": [{"name": "images", "type": "IMAGE", "link": 201}], "outputs": [],
    "properties": {"cnr_id": "comfy-core", "Node name for S&R": "SaveImage"},
    "widgets_values": ["SparkAI/FLUX2-Klein4B"]}
nodes.append(save_node)
next(n for n in nodes if n["id"] == 65)["outputs"][0]["links"].append(201)
links.append({"id": 201, "origin_id": 65, "origin_slot": 0, "target_id": 90, "target_slot": 0, "type": "IMAGE"})
flux = {"last_node_id": 90, "last_link_id": 201, "nodes": nodes,
        "links": [[l["id"], l["origin_id"], l["origin_slot"], l["target_id"], l["target_slot"], l["type"]] for l in links],
        "groups": copy.deepcopy(subgraph.get("groups", [])), "config": {},
        "extra": {"workflowRendererVersion": "LG", "sparkai_source": "https://github.com/Comfy-Org/workflow_templates/blob/main/templates/image_flux2_klein_text_to_image.json", "sparkai_adaptation": "Official distilled subgraph flattened; NVFP4 filename selected; prompt and output prefix set"},
        "version": 0.4}
save("FLUX2-Klein4B-NVFP4.workflow.json", flux)

sdxl = read("image_sdxl_simple.official.json")
for node in sdxl["nodes"]:
    if node["id"] == 10:
        node["widgets_values"] = [SDXL_PROMPT]
        node["widgets_values_named"]["text"] = SDXL_PROMPT
    elif node["id"] == 11:
        node["widgets_values"] = ["blurry, deformed, low quality, watermark"]
        node["widgets_values_named"]["text"] = node["widgets_values"][0]
    elif node["type"] == "SaveImage":
        node["widgets_values"] = ["SparkAI/SDXL"]
        node["widgets_values_named"]["filename_prefix"] = "SparkAI/SDXL"
sdxl.setdefault("extra", {})["sparkai_source"] = "https://github.com/Comfy-Org/workflow_templates/blob/main/templates/image_sdxl_simple.json"
save("StableDiffusion-SDXL1-Base.workflow.json", sdxl)

# Widget names match the core node schemas. Resolve graph edges without altering
# sampler topology; object_info validation is done later by the main installer.
WIDGETS = {
    "SaveImage": ["filename_prefix"], "CLIPTextEncode": ["text"],
    "KSamplerSelect": ["sampler_name"], "Flux2Scheduler": ["steps", "width", "height"],
    "CFGGuider": ["cfg"], "EmptyFlux2LatentImage": ["width", "height", "batch_size"],
    "PrimitiveInt": ["value", None], "RandomNoise": ["noise_seed", None],
    "UNETLoader": ["unet_name", "weight_dtype"], "CLIPLoader": ["clip_name", "type", "device"],
    "VAELoader": ["vae_name"], "CheckpointLoaderSimple": ["ckpt_name"],
    "KSampler": ["seed", None, "steps", "cfg", "sampler_name", "scheduler", "denoise"],
    "EmptyLatentImage": ["width", "height", "batch_size"],
}

def api_from_ui(workflow):
    graph_links = {l[0]: l for l in workflow["links"]}
    api = {}
    for node in workflow["nodes"]:
        if node["type"] == "MarkdownNote":
            continue
        inputs = {}
        for key, value in zip(WIDGETS.get(node["type"], []), node.get("widgets_values", [])):
            if key:
                inputs[key] = value
        for item in node.get("inputs", []):
            link = item.get("link")
            if link is not None:
                edge = graph_links[link]
                inputs[item["name"]] = [str(edge[1]), edge[2]]
        api[str(node["id"])] = {"class_type": node["type"], "inputs": inputs}
    return api

for name, workflow in [("FLUX2-Klein4B-NVFP4", flux), ("StableDiffusion-SDXL1-Base", sdxl)]:
    api = api_from_ui(workflow)
    save(name + ".api.json", api)
    smoke = copy.deepcopy(api)
    for item in smoke.values():
        inputs = item["inputs"]
        if item["class_type"] == "PrimitiveInt":
            inputs["value"] = 512
        elif item["class_type"] == "EmptyLatentImage":
            inputs.update(width=512, height=512)
        elif item["class_type"] == "KSampler":
            inputs.update(seed=20261022, steps=15)
        elif item["class_type"] == "SaveImage":
            inputs["filename_prefix"] += "-SetupTest"
    save(name + ".smoke.api.json", smoke)

save("workflow-provenance.json", {
    "templates": ["https://github.com/Comfy-Org/workflow_templates/blob/main/templates/image_flux2_klein_text_to_image.json", "https://github.com/Comfy-Org/workflow_templates/blob/main/templates/image_sdxl_simple.json"],
    "user_workflows": ["FLUX2-Klein4B-NVFP4.workflow.json", "StableDiffusion-SDXL1-Base.workflow.json"],
    "api_workflows": ["FLUX2-Klein4B-NVFP4.api.json", "StableDiffusion-SDXL1-Base.api.json"],
    "validation": "Prepared from official core-node graphs. Awaiting object_info schema and generation checks on the installed server."})
print("Prepared 2 user workflows, 2 API prompts and 2 small setup-test prompts.")
