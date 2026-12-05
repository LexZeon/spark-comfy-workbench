from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import copy
import hashlib
import json
import shutil
import sys
import urllib.request
import uuid

HERE = Path(__file__).resolve().parent
COMFY = Path(str(_spark_root / 'ComfyUI'))
DEST = COMFY / "user/default/workflows/SparkAI"
PHOTO_ZH = "一张自然、真实的生活方式人像摄影：一位穿奶油色亚麻衬衫的成年女性坐在安静咖啡馆的窗边，侧身望向窗外，表情放松。柔和的阴天光线从左侧大窗照入，肤色自然，能看见细微皮肤纹理和零星雀斑，头发有自然散落的发丝。她面前的深色木桌上放着一只白色陶瓷咖啡杯和一本合上的旧书。背景是柔和虚化的木质书架和绿色盆栽。半身构图，眼睛与面部清晰，真实的亚麻织物、陶瓷釉面和木纹，克制的暖色调，明暗层次自然。画面没有任何文字、水印或标志。"
PHOTO_EN = "A natural editorial lifestyle photograph of an adult woman wearing a cream linen shirt, seated beside a large window in a quiet cafe. She is turned slightly toward the window with a calm relaxed expression. Soft overcast daylight enters from the left and gently reveals realistic skin texture, a few subtle freckles and loose strands of hair. A white ceramic coffee cup and a closed weathered book rest on the dark wooden table in the lower foreground. Warm wooden bookshelves and a small green houseplant fall softly out of focus behind her. The half-body composition keeps her eyes and face sharply focused while allowing natural depth of field. Linen weave, ceramic glaze, worn wood grain and believable reflections remain visible. The palette is restrained cream, warm brown and muted green, with natural exposure and gentle tonal transitions. No typography, captions, branding or watermark appears in the photograph."
EDIT = "保留 <image1> 中主体的身份、外形、姿势和原本的画面风格，将背景改为明亮的海边露台与远处柔和的海面。让背景光线与主体的受光方向一致，保留主体边缘、衣物或物体材质，以及自然阴影。画面不增加文字或水印。"

def read(name):
    return json.loads((HERE / name).read_text(encoding="utf-8-sig"))

def save(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

identities_path = HERE / "workflow-identities.json"
identities = read("workflow-identities.json") if identities_path.exists() else {}

def unique_identity(graph, key):
    entry = identities.setdefault(key, {"workflow_id": str(uuid.uuid4()), "subgraphs": {}})
    mapping = {}
    for subgraph in graph.get("definitions", {}).get("subgraphs", []):
        old_id = subgraph["id"]
        mapping[old_id] = entry["subgraphs"].setdefault(old_id, str(uuid.uuid4()))
    def remap(value):
        if isinstance(value, str):
            return mapping.get(value, value)
        if isinstance(value, list):
            return [remap(x) for x in value]
        if isinstance(value, dict):
            # Frontend NamedValuesRestore can otherwise restore stale source defaults.
            return {k: remap(v) for k, v in value.items() if k != "widgets_values_named"}
        return value
    graph = remap(graph)
    graph["id"] = entry["workflow_id"]
    graph["revision"] = 0
    save("workflow-identities.json", identities)
    return graph

backup = HERE / "backups/original-nine"
backup.mkdir(parents=True, exist_ok=True)
if not (HERE / "existing-workflows-before.json").exists():
    old = []
    for path in sorted(DEST.glob("*.json")):
        if path.name[:2] in {f"{i:02d}" for i in range(1, 10)}:
            shutil.copy2(path, backup / path.name)
            old.append({"name": path.name, "path": str(path), "sha256": digest(path)})
    save("existing-workflows-before.json", old)

schema = json.load(urllib.request.urlopen("http://127.0.0.1:8188/object_info", timeout=20))
save("quality-node-schemas.json", {key: schema[key] for key in schema if key in {
    "UNETLoader", "CLIPLoader", "VAELoader", "TextEncodeQwenImage21", "QwenImage21Cache",
    "TextGenerate", "SaveImageAdvanced", "FluxGuidance", "Flux2Scheduler", "EmptyFlux2LatentImage"}})

def replace_files(value):
    replacements = {"qwen_image_2.1_int8_convrot.safetensors": "qwen_image_2.1_bf16.safetensors",
                    "qwen3vl_8b_int8_convrot.safetensors": "qwen3vl_8b_bf16.safetensors"}
    if isinstance(value, str):
        for old, new in replacements.items():
            value = value.replace(old, new)
        return value
    if isinstance(value, list):
        return [replace_files(x) for x in value]
    if isinstance(value, dict):
        return {k: replace_files(v) for k, v in value.items()}
    return value

qwen = replace_files(read("image_qwen_image_2_1_t2i.official.json"))
for node in qwen["nodes"]:
    if node["type"] == "ResolutionSelector":
        node["widgets_values"] = ["1:1 (Square)", 4.0, 32]
    elif node["id"] == 459:
        values = node["widgets_values"]
        values[0:4] = [PHOTO_ZH, True, True, 4096]
        values[5:9] = [1, 40, 2048, 2048]
        values[11] = 20261023
    elif node["type"] == "SaveImageAdvanced":
        node["widgets_values"][0] = "SparkAI/Quality/Qwen21"
    elif node["type"] == "MarkdownNote":
        text = node["widgets_values"][0]
        if "## Model Links" in text:
            node["widgets_values"] = ["## 已安装模型\n主模型与图像文本编码器均使用 BF16 完整精度；另配官方提示词扩写模型。文件来源与 SHA256 记录在 quality-upgrade/images/models-manifest.json。"]
        elif "## Prompt Enhancer" in text:
            node["widgets_values"] = ["## 提示词扩写\n已开启 refine_prompt 与 thinking_mode，先用官方扩写模型把简短中文要求补充成完整画面描述。max_length 为 4096。若已经写好完整描述，可关闭 refine_prompt，直接使用原提示词。"]
        elif "## Size" in text:
            node["widgets_values"] = ["## 画质预设\n默认 2048×2048、40 步、CFG 1、Euler/simple，批次为 1，使用非 Turbo 模型。可在 Resolution Selector 选择画面比例。建议先确认 1024 尺寸的构图，再生成 2K 成片。CFG 1 时负面提示词不起作用；不要照搬 SDXL 的 CFG 7。PNG 保留透明通道。"]
for subgraph in qwen["definitions"]["subgraphs"]:
    for node in subgraph["nodes"]:
        if node["type"] == "KSampler":
            node["widgets_values"][0] = 20261023
            node["widgets_values"][2] = 40
        elif node["id"] == 471:
            node["widgets_values"][1] = 4096
        elif node["type"] == "EmptyLatentImage":
            node["widgets_values"] = [2048, 2048, 1]
qwen.setdefault("extra", {})["sparkai_source"] = "https://github.com/Comfy-Org/workflow_templates/blob/main/templates/image_qwen_image_2_1_t2i.json"
qwen = unique_identity(qwen, "10-qwen21-quality")
save("10-Qwen21-Quality.workflow.json", qwen)

api_qwen = replace_files(read("image_qwen_image_2_1_t2i.official.api.json"))
api_qwen["13"]["inputs"].update(megapixels=4.0, multiple=32)
api_qwen["461"]["inputs"]["filename_prefix"] = "SparkAI/Quality/Qwen21"
api_qwen["459:458"]["inputs"].update(seed=20261023, steps=40, cfg=1)
pe = api_qwen["459:471"]["inputs"]
pe.update(prompt=PHOTO_ZH, max_length=4096, thinking=True, use_default_template=True)
pe["sampling_mode.repetition_penalty"] = 1.0
pe["sampling_mode.presence_penalty"] = 1.5
api_qwen["459:474"]["inputs"].update(switch=True, on_false=PHOTO_ZH)
system_node = next(n for n in qwen["definitions"]["subgraphs"][0]["nodes"] if n["id"] == 475)
api_qwen["459:475"]["inputs"]["value"] = system_node["widgets_values"][0]
save("10-Qwen21-Quality.api.json", api_qwen)
enhancer_only = {key: copy.deepcopy(api_qwen[key]) for key in ("459:471", "459:473", "459:475", "459:472")}
enhancer_only["459:472"]["inputs"]["source"] = ["459:471", 0]
save("10-Qwen21-EnhancerOnly.api.json", enhancer_only)

def without_enhancer(graph, prompt):
    graph = copy.deepcopy(graph)
    for node_id in ("459:471", "459:472", "459:473", "459:474", "459:475"):
        graph.pop(node_id, None)
    graph["459:452"]["inputs"]["prompt"] = prompt
    return graph

qwen_direct = without_enhancer(api_qwen, PHOTO_EN)
save("10-Qwen21-Quality-direct.api.json", qwen_direct)
qwen_smoke = copy.deepcopy(qwen_direct)
qwen_smoke["13"]["inputs"]["megapixels"] = 0.25
qwen_smoke["459:458"]["inputs"]["steps"] = 2
qwen_smoke["461"]["inputs"]["filename_prefix"] = "SparkAI/SetupOnly/Qwen21"
save("10-Qwen21.smoke.api.json", qwen_smoke)

api_flux = {
    "60": {"class_type": "ResolutionSelector", "inputs": {"aspect_ratio": "1:1 (Square)", "megapixels": 4.0, "multiple": 16}},
    "12": {"class_type": "UNETLoader", "inputs": {"unet_name": "flux2_dev_fp8mixed.safetensors", "weight_dtype": "default"}},
    "38": {"class_type": "CLIPLoader", "inputs": {"clip_name": "mistral_3_small_flux2_bf16.safetensors", "type": "flux2", "device": "default"}},
    "10": {"class_type": "VAELoader", "inputs": {"vae_name": "flux2-vae.safetensors"}},
    "6": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["38", 0], "text": PHOTO_EN}},
    "26": {"class_type": "FluxGuidance", "inputs": {"conditioning": ["6", 0], "guidance": 4}},
    "22": {"class_type": "BasicGuider", "inputs": {"model": ["12", 0], "conditioning": ["26", 0]}},
    "16": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
    "48": {"class_type": "Flux2Scheduler", "inputs": {"steps": 50, "width": ["60", 0], "height": ["60", 1]}},
    "47": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": ["60", 0], "height": ["60", 1], "batch_size": 1}},
    "25": {"class_type": "RandomNoise", "inputs": {"noise_seed": 20261023}},
    "13": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["25", 0], "guider": ["22", 0], "sampler": ["16", 0], "sigmas": ["48", 0], "latent_image": ["47", 0]}},
    "8": {"class_type": "VAEDecode", "inputs": {"samples": ["13", 0], "vae": ["10", 0]}},
    "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "SparkAI/Quality/FLUX2Dev"}},
}
save("11-FLUX2Dev-Quality.api.json", api_flux)
flux_smoke = copy.deepcopy(api_flux)
flux_smoke["60"]["inputs"]["megapixels"] = 0.25
flux_smoke["48"]["inputs"]["steps"] = 2
flux_smoke["9"]["inputs"]["filename_prefix"] = "SparkAI/SetupOnly/FLUX2Dev"
save("11-FLUX2Dev.smoke.api.json", flux_smoke)

api_edit = without_enhancer(api_qwen, EDIT)
api_edit.pop("13")
api_edit.pop("459:456")
api_edit["470"] = {"class_type": "LoadImage", "inputs": {"image": "SparkAI-quality-demo.png"}}
api_edit["459:452"]["inputs"].update(resolution=2048, vae=["459:454", 0])
api_edit["459:452"]["inputs"]["images.image_1"] = ["470", 0]
api_edit["459:458"]["inputs"]["latent_image"] = ["459:452", 2]
api_edit["461"]["inputs"]["filename_prefix"] = "SparkAI/Quality/Qwen21Edit"
save("12-Qwen21-Edit.api.json", api_edit)

WIDGETS = {
    "UNETLoader": ["unet_name", "weight_dtype"], "CLIPLoader": ["clip_name", "type", "device"],
    "VAELoader": ["vae_name"], "CLIPTextEncode": ["text"], "FluxGuidance": ["guidance"],
    "KSamplerSelect": ["sampler_name"], "Flux2Scheduler": ["steps", "width", "height"],
    "EmptyFlux2LatentImage": ["width", "height", "batch_size"], "RandomNoise": ["noise_seed", None],
    "SaveImage": ["filename_prefix"], "QwenImage21Cache": ["device", "dtype"],
    "TextEncodeQwenImage21": ["prompt", "negative_prompt", "resolution"], "LoadImage": ["image", None],
    "KSampler": ["seed", None, "steps", "cfg", "sampler_name", "scheduler", "denoise"],
    "SaveImageAdvanced": ["filename_prefix", "format", "format.bit_depth", "format.input_color_space"],
    "ResolutionSelector": ["aspect_ratio", "megapixels", "multiple"],
}

def flat_ui(graph, note, source):
    idmap = {key: int(key.split(":")[-1]) for key in graph}
    nodes, links, indexed = [], [], {}
    for order, (key, item) in enumerate(graph.items()):
        cls, values = item["class_type"], item["inputs"]
        info = schema[cls]
        widget_values = []
        for name in WIDGETS.get(cls, []):
            value = values.get(name) if name else "fixed" if cls in ("RandomNoise", "KSampler") else "image"
            widget_values.append(2048 if isinstance(value, list) and name in ("width", "height") else value)
        node = {"id": idmap[key], "type": cls, "pos": [40 + (order % 4) * 430, 40 + (order // 4) * 350],
                "size": [380, 280], "flags": {}, "order": order, "mode": 0, "inputs": [],
                "outputs": [{"name": name, "type": typ, "links": []} for name, typ in zip(info.get("output_name", info["output"]), info["output"])],
                "properties": {"Node name for S&R": cls}, "widgets_values": widget_values}
        if cls in ("CLIPTextEncode", "TextEncodeQwenImage21"):
            node["size"] = [410, 300]
        if cls in ("SaveImage", "SaveImageAdvanced", "LoadImage"):
            node["size"] = [410, 500]
        nodes.append(node)
        indexed[key] = node
    for key, item in graph.items():
        specs = {**schema[item["class_type"]]["input"].get("required", {}), **schema[item["class_type"]]["input"].get("optional", {})}
        for name, value in item["inputs"].items():
            if not isinstance(value, list):
                continue
            typ = specs.get(name, ["IMAGE"])[0]
            if isinstance(typ, list):
                typ = "COMBO"
            link_id = len(links) + 1
            slot = len(indexed[key]["inputs"])
            indexed[key]["inputs"].append({"name": name, "type": typ, "link": link_id})
            indexed[value[0]]["outputs"][value[1]]["links"].append(link_id)
            links.append([link_id, idmap[value[0]], value[1], idmap[key], slot, typ])
            if name in WIDGETS.get(item["class_type"], []):
                indexed[key]["inputs"][-1]["widget"] = {"name": name}
    is_edit = any(item["class_type"] == "LoadImage" for item in graph.values())
    positions = ({"LoadImage": [20, 100], "UNETLoader": [20, 700], "CLIPLoader": [20, 840], "VAELoader": [20, 1000],
                  "TextEncodeQwenImage21": [450, 100], "QwenImage21Cache": [450, 700], "KSampler": [960, 100],
                  "VAEDecode": [1320, 100], "SaveImageAdvanced": [1640, 100]} if is_edit else
                 {"UNETLoader": [20, 100], "CLIPLoader": [20, 260], "VAELoader": [20, 420], "CLIPTextEncode": [440, 100],
                  "FluxGuidance": [1000, 100], "BasicGuider": [1360, 100], "KSamplerSelect": [1000, 300],
                  "Flux2Scheduler": [1000, 440], "ResolutionSelector": [440, 500], "EmptyFlux2LatentImage": [440, 700],
                  "RandomNoise": [1000, 660], "SamplerCustomAdvanced": [1720, 100], "VAEDecode": [2080, 100], "SaveImage": [2380, 100]})
    for node in nodes:
        node["pos"] = positions[node["type"]]
        sizes = {"UNETLoader": [340, 90], "CLIPLoader": [340, 110], "VAELoader": [340, 70],
                 "BasicGuider": [300, 100], "FluxGuidance": [300, 70], "KSamplerSelect": [300, 70],
                 "Flux2Scheduler": [300, 130], "EmptyFlux2LatentImage": [300, 130], "RandomNoise": [300, 90],
                 "QwenImage21Cache": [340, 110], "SamplerCustomAdvanced": [300, 200],
                 "VAEDecode": [250, 100], "ResolutionSelector": [340, 150], "KSampler": [315, 315]}
        if node["type"] in sizes:
            node["size"] = sizes[node["type"]]
    nodes.append({"id": 900, "type": "MarkdownNote", "pos": [40, 1600], "size": [900, 280], "flags": {},
                  "order": len(nodes), "mode": 0, "inputs": [], "outputs": [], "properties": {}, "widgets_values": [note]})
    nodes[-1]["pos"] = [450, 1000] if is_edit else [440, 1000]
    return {"last_node_id": 900, "last_link_id": len(links), "nodes": nodes, "links": links,
            "groups": [], "config": {}, "extra": {"sparkai_source": source}, "version": 0.4}

flux_ui = flat_ui(api_flux, "## 高质量写实图片\n默认 2048×2048、50 步、guidance 4、Euler。使用 FLUX.2 Dev 32B、官方 FP8 mixed 图像权重与 BF16 Mistral 文本编码器，沿用原版 FLUX2 VAE。此预设没有 Turbo/Lightning 加速 LoRA。先写清主体、构图、光线与材质；改变 seed 可获得不同构图。", "https://github.com/Comfy-Org/workflow_templates/blob/main/templates/image_flux2_text_to_image.json")
edit_ui = flat_ui(api_edit, "## 高质量改图\n在 Load Image 中上传自己的图，提示词用 <image1> 指代输入图片。默认 40 步、CFG 1、非 Turbo BF16 模型；resolution 2048 表示约 2048×2048 的总像素预算，保留原图比例。此预设使用明确的编辑指令，直接输入即可；不会额外加载编辑提示扩写模型。请描述要保留的内容、要改变的位置与目标效果。", "https://github.com/Comfy-Org/workflow_templates/blob/main/templates/image_qwen_image_2_1_image_edit.json")
flux_ui = unique_identity(flux_ui, "11-flux2dev-quality")
edit_ui = unique_identity(edit_ui, "12-qwen21-edit")
save("11-FLUX2Dev-Quality.workflow.json", flux_ui)
save("12-Qwen21-Edit.workflow.json", edit_ui)

manifest_path = HERE / "models-manifest.json"
manifest = read("models-manifest.json") if manifest_path.exists() else []
verified = {Path(item["path"]).name for item in manifest
            if item.get("status") in ("verified", "downloaded_verified", "verified_existing")
            and Path(item["path"]).exists() and Path(item["path"]).stat().st_size == item["size"]}
qwen_files = {"qwen_image_2.1_bf16.safetensors", "qwen3vl_8b_bf16.safetensors", "qwen_image_2.1_vae_bf16.safetensors"}
required = {"10": qwen_files | {"qwen3.5_9b_qwen_image_2.1_pe_t2i.int8_convrot.safetensors"},
            "11": {"flux2_dev_fp8mixed.safetensors", "mistral_3_small_flux2_bf16.safetensors"}, "12": qwen_files}
for name, graph in [("10-高质量生图（Qwen2.1）.json", qwen), ("11-高质量写实图片（FLUX2Dev）.json", flux_ui), ("12-高质量改图（Qwen2.1）.json", edit_ui)]:
    if "--publish" not in sys.argv:
        continue
    if not required[name[:2]] <= verified:
        print(f"Still staged; required weights pending: {name}")
        continue
    path = DEST / name
    if path.exists():
        print(f"Existing preset left unchanged: {name}")
        continue
    path.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")

save("workflow-provenance.json", {
    "sources": [{"file": p.name, "sha256": digest(p)} for p in sorted(HERE.glob("*.official*.json"))],
    "qwen_settings": "BF16 main/text/VAE; non-Turbo, native 2048x2048, 40 Euler/simple steps, CFG 1, prompt enhancement + thinking enabled",
    "flux_settings": "Official FLUX2 Dev graph with disabled Turbo branch removed, original VAE reused; 32B FP8mixed + BF16 Mistral, 2048x2048, 50 Euler steps, guidance 4",
    "edit_settings": "Same Qwen image model; core native edit conditioning from image_1, 2048 pixel budget, 40 steps, no prompt-enhancer branch",
    "flux3": "Skipped for this run at user's request: official repo requires HF login and license acceptance; anonymous model request returned HTTP 401",
    "identities": identities,
    "widgets_values_named": "Recursively removed from derived UI graphs; pristine official source archives are retained for provenance only.",
    "artifacts": [{"path": str(p), "sha256": digest(p)} for p in sorted(HERE.glob("*.workflow.json"))] +
                 [{"path": str(p), "sha256": digest(p)} for p in sorted(DEST.glob("*.json")) if p.name[:2] in {"10", "11", "12"}],
    "generation": "Not run by this agent; GPU tests are coordinated by root after downloads and schema checks"})
print("Staged three new Chinese user workflows plus normal/direct/smoke/enhancer API prompts; original nine untouched.")
