"""Create an additional native four-step I2V preset without changing15/16."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import copy
import hashlib
import json
import uuid

HERE = Path(__file__).resolve().parent
WAN = HERE.parent
COMFY = Path(str(_spark_root / 'ComfyUI'))
STAGING = COMFY.parent / "Creative-Workbench/quality-staging/video-speed"
STEM = "21-快速图片变视频（Wan14B）"
PREFIX = "quality-video/Wan22_A14B_LightX2V4step"
REVISION = "ee6f4a40737a995bf5818954cfce6d59443b0f04"
HIGH = "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors"
LOW = "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors"
BASE_WORKFLOW = WAN / "15-高质量图片变视频（Wan14B）.json"
BASE_API = WAN / "wan14b-quality-api.json"
baseline_hashes = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in (BASE_WORKFLOW, BASE_API)}
ui = json.loads(BASE_WORKFLOW.read_text(encoding="utf-8-sig"))
api = json.loads(BASE_API.read_text(encoding="utf-8-sig"))
official = json.loads((HERE / "official_comfy_wan_i2v.json").read_text(encoding="utf-8-sig"))
templates = {n["id"]: n for g in [official] + official.get("definitions", {}).get("subgraphs", []) for n in g["nodes"]}

api["101"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["95", 0], "lora_name": HIGH, "strength_model": 1.0}}
api["102"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["96", 0], "lora_name": LOW, "strength_model": 1.0}}
api["104"]["inputs"].update(model=["101", 0], shift=5.0)
api["103"]["inputs"].update(model=["102", 0], shift=5.0)
api["86"]["inputs"].update(steps=4, cfg=1.0, start_at_step=0, end_at_step=2, noise_seed=20261023)
api["85"]["inputs"].update(steps=4, cfg=1.0, start_at_step=2, end_at_step=4, noise_seed=20261023)
api["108"]["inputs"]["filename_prefix"] = PREFIX
assert api["98"]["inputs"]["width"] == 1280 and api["98"]["inputs"]["height"] == 720
assert api["98"]["inputs"]["length"] == 81 and api["94"]["inputs"]["fps"] == 16
assert api["97"]["inputs"]["image"] == "SparkAI-quality-demo.png"

ui["id"] = str(uuid.uuid5(uuid.NAMESPACE_URL, "SparkAI/quality/" + STEM))
ui["revision"] = 0
nodes = {str(n["id"]): n for n in ui["nodes"]}
for key, filename, position, title in [
    ("101", HIGH, [420, -370], "高噪提速 LoRA（I2V V1）"),
    ("102", LOW, [820, -370], "低噪提速 LoRA（I2V V1）"),
]:
    assert key not in nodes
    node = copy.deepcopy(templates[int(key)])
    node.update(pos=position, title=title, mode=0, widgets_values=[filename, 1.0])
    node["inputs"] = [i for i in node.get("inputs", []) if "widget" not in i]
    node["properties"]["models"] = [{"name": filename, "directory": "loras", "url": "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/" + REVISION + "/split_files/loras/" + filename}]
    ui["nodes"].append(node)
    nodes[key] = node

nodes["86"]["widgets_values"] = ["enable", 20261023, "randomize", 4, 1.0, "euler", "simple", 0, 2, "enable"]
nodes["85"]["widgets_values"] = ["disable", 20261023, "fixed", 4, 1.0, "euler", "simple", 2, 4, "disable"]
nodes["104"]["widgets_values"] = [5.0]
nodes["103"]["widgets_values"] = [5.0]
nodes["108"]["widgets_values"] = [PREFIX, "auto", "auto"]
nodes["1000"]["widgets_values"] = [
    "快速试镜头：Wan2.2 I2V-A14B FP16 + 官方 LightX2V I2V V1 双 LoRA。\n\n"
    "1280×720，81帧，16fps（约5秒）；总4步，高噪0→2、低噪2→4。"
    "CFG1，shift5，Euler/simple，两个LoRA强度均为1。复用完整FP16专家与UMT5、Wan2.1 VAE。\n\n"
    "上传清晰首帧，描述一个动作和一种镜头运动。本项适合快速尝试；正式细节与复杂动作可使用15完整40步版本对比。"
    "不承诺固定提速倍数；模型加载、解码和实际画面都会影响耗时。Wan不生成声音。\n\n"
    "原生官方模板：https://github.com/Comfy-Org/workflow_templates/blob/main/templates/video_wan2_2_14B_i2v.json\n"
    "LoRA原作者：https://huggingface.co/lightx2v/Wan2.2-Lightning\n"
]

for node in ui["nodes"]:
    for inp in node.get("inputs", []):
        inp["link"] = None
    for out in node.get("outputs", []):
        out["links"] = []
links = []
for target, value in api.items():
    for name, link in value["inputs"].items():
        if not isinstance(link, list):
            continue
        origin, slot = link
        inp = next(i for i in nodes[target]["inputs"] if i["name"] == name)
        link_id = len(links) + 1
        inp["link"] = link_id
        nodes[origin]["outputs"][slot]["links"].append(link_id)
        links.append([link_id, int(origin), slot, int(target), nodes[target]["inputs"].index(inp), inp["type"]])
ui["links"] = links
ui["last_link_id"] = len(links)
ui["last_node_id"] = max(n["id"] for n in ui["nodes"])
for order, node in enumerate(ui["nodes"]):
    node["order"] = order

def remove_named(value):
    if isinstance(value, dict):
        value.pop("widgets_values_named", None)
        for child in value.values():
            remove_named(child)
    elif isinstance(value, list):
        for child in value:
            remove_named(child)

remove_named(ui)
STAGING.mkdir(parents=True, exist_ok=True)
for path, data in [(HERE / (STEM + ".json"), ui), (STAGING / (STEM + ".json"), ui), (HERE / (STEM + ".api.json"), api)]:
    if path.exists():
        raise FileExistsError("Preserving existing file: " + str(path))
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
assert baseline_hashes == {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in (BASE_WORKFLOW, BASE_API)}
state = {"file": STEM + ".json", "id": ui["id"], "staged_path": str(STAGING / (STEM + ".json")),
         "source_path": str(HERE / (STEM + ".json")), "api_path": str(HERE / (STEM + ".api.json")),
         "ui_sha256": hashlib.sha256((HERE / (STEM + ".json")).read_bytes()).hexdigest(),
         "api_sha256": hashlib.sha256((HERE / (STEM + ".api.json")).read_bytes()).hexdigest(),
         "published": False, "original15_files_unchanged": baseline_hashes}
(HERE / "workflow-publish-state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps(state, ensure_ascii=False))
