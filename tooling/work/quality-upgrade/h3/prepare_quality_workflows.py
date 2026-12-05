"""Create separate full-precision H3 quality presets; preserve existing user workflows."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import copy
import json
import uuid

HERE = Path(__file__).resolve().parent
OLD = HERE.parents[1] / "creative-install/h3"
COMFY = Path(str(_spark_root / 'ComfyUI'))
OUT = COMFY.parent / "Creative-Workbench/quality-staging"
OUT.mkdir(parents=True, exist_ok=True)
SWAPS = {
    "minimax_h3_fl2va_pruned_int8_convrot.safetensors": "minimax_h3_fl2va_pruned_bf16.safetensors",
    "minimax_h3_ref2va_pruned_int8_convrot.safetensors": "minimax_h3_ref2va_pruned_bf16.safetensors",
    "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors": "qwen3vl_32b_minimax_h3_bf16.safetensors",
    "minimax_h3_video_vae_int8_convrot.safetensors": "minimax_h3_video_vae_fp16.safetensors",
}
PROMPT = "One continuous cinematic shot of a small handmade ceramic robot painting a watercolor landscape beside a large studio window. The robot makes a few gentle brush strokes and slowly tilts its head. Fine ceramic texture, detailed brush bristles, soft natural morning light, physically plausible materials, stable composition, slow gentle camera push-in. Audio: quiet room ambience, delicate brush-on-paper sounds and gentle piano music. No speech, text, subtitles or logos."
REF_PROMPT = "Use <Picture 1> as the identity, materials and visual-style reference for the small robot. One continuous cinematic shot: the robot makes a few gentle brush strokes on the canvas and slowly tilts its head, maintaining its appearance. Soft natural window light, stable composition, a slow gentle camera push-in. Audio: delicate brush-on-paper sounds, quiet studio ambience and gentle piano music. No speech, text, subtitles or logos."

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def replace(value):
    if isinstance(value, dict):
        return {key: replace(item) for key, item in value.items() if key != "widgets_values_named"}
    if isinstance(value, list):
        return [replace(item) for item in value]
    if isinstance(value, str):
        for old, new in SWAPS.items():
            value = value.replace(old, new)
    return value

def nodes(workflow):
    yield from workflow["nodes"]
    for subgraph in workflow.get("definitions", {}).get("subgraphs", []):
        yield from subgraph["nodes"]

def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")

def assign_identity(name, ui):
    ui["id"] = str(uuid.uuid5(uuid.NAMESPACE_URL, "SparkAI/quality/" + name))
    remap = {sub["id"]: str(uuid.uuid5(uuid.NAMESPACE_URL, "SparkAI/quality/" + name + "/" + sub["id"]))
             for sub in ui.get("definitions", {}).get("subgraphs", [])}
    for node in nodes(ui):
        node["type"] = remap.get(node["type"], node["type"])
    for sub in ui.get("definitions", {}).get("subgraphs", []):
        sub["id"] = remap[sub["id"]]

def save_ui(name, ui):
    assign_identity(name, ui)
    local = HERE / (name + ".workflow.json")
    write(local, ui)
    target = OUT / (name + ".json")
    if target.exists():
        raise RuntimeError(f"Preserving existing workflow: {target}")
    write(target, ui)

for number, image_mode in [(17, False), (18, True)]:
    name = f"{number}-高质量{'图片' if image_mode else '文字'}有声视频（H3）"
    source = OLD / ("MiniMax-H3-Image-to-Video.workflow.json" if image_mode else "MiniMax-H3-T2V.workflow.json")
    ui = replace(read(source))
    prompt = REF_PROMPT.replace("<Picture 1>", "the input image") if image_mode else PROMPT
    width, height, mp, aspect = (768, 768, .56, "1:1 (Square)") if image_mode else (1344, 768, .98, "16:9 (Widescreen)")
    for node in nodes(ui):
        kind, values = node["type"], node.get("widgets_values", [])
        if kind == "ResolutionSelector":
            node["title"] = "实际输出尺寸（质量优先）"
            node["widgets_values"] = [aspect, mp, 32]
        elif kind == "MiniMaxH3ImageToVideo":
            node["widgets_values"] = [prompt, width, height, 124]
        elif kind == "PrimitiveFloat" and "duration" in node.get("title", "").lower():
            node["widgets_values"] = [5.0]
        elif kind == "PrimitiveInt" and node["id"] == (124 if image_mode else 137):
            node["title"] = "正式采样步数"
            node["widgets_values"] = [25, "fixed"]
        elif kind in {"PrimitiveBoolean", "ComfySwitchNode"}:
            node["widgets_values"] = [False]
        elif kind == "LoadImage":
            node["widgets_values"][0] = "SparkAI-quality-demo.png"
            node["title"] = "上传清晰首帧图片"
        elif kind == "SaveVideo":
            node["widgets_values"][0] = "quality/H3-BF16-" + ("I2V" if image_mode else "T2V")
        elif kind == "MarkdownNote":
            node["title"] = "高画质使用说明"
            node["widgets_values"] = ["BF16 主模型与文本编码器，FP16 视频 VAE；默认 5 秒、25 步、Turbo 关闭。实际输出尺寸由外层尺寸节点决定。保持单条生成，先用简洁的单镜头提示词。输出为本地 768p 级别，官方在线 2K 服务未配置。模型来源：https://huggingface.co/Comfy-Org/MiniMax-H3"]
    for node in ui["nodes"]:
        if node["type"] in {sub["id"] for sub in ui.get("definitions", {}).get("subgraphs", [])}:
            values = node["widgets_values"]
            values[0:5] = [prompt, width, height, 5, 20261023]
            values[9] = False
            node["title"] = "H3 高画质生成（默认 25 步）"
    save_ui(name, ui)
    api = replace(read(OLD / "MiniMax-H3-T2V.api.json"))
    api["115"]["inputs"].update(aspect_ratio=aspect, megapixels=mp, multiple=32)
    api["140:133"]["inputs"]["value"] = 5.0
    api["140:137"]["inputs"]["value"] = 25
    api["140:139"]["inputs"]["value"] = False
    api["140:129"]["inputs"]["noise_seed"] = 20261023
    api["140:131"]["inputs"]["prompt"] = prompt
    api["92"]["inputs"]["filename_prefix"] = "quality/H3-BF16-" + ("I2V" if image_mode else "T2V")
    if image_mode:
        api["reference-image"] = {"class_type": "LoadImage", "inputs": {"image": "SparkAI-quality-demo.png"}}
        api["140:131"]["inputs"]["first_frame"] = ["reference-image", 0]
    write(HERE / (name + ".api.json"), api)

name = "19-多素材参考有声视频（H3）"
ui = replace(read(HERE / "official_video_minimax_h3_r2v.json"))
removed = {139, 141, 142, 144, 145, 146}
links = []
for old_link in ui["links"]:
    link = list(old_link)
    if link[1] == 141:
        link[1:3] = [127, 0]
    elif link[1] == 142:
        link[1:3] = [143, 0]
    if link[1] not in removed and link[3] not in removed:
        links.append(link)
ui["links"] = links
ui["nodes"] = [node for node in ui["nodes"] if node["id"] not in removed]
link_ids = {link[0] for link in links}
for node in ui["nodes"]:
    for inp in node.get("inputs", []):
        if inp.get("link") not in link_ids:
            inp["link"] = None
    for index, output in enumerate(node.get("outputs", [])):
        output["links"] = [link[0] for link in links if link[1] == node["id"] and link[2] == index]
    kind = node["type"]
    if kind == "ResolutionSelector":
        node["widgets_values"] = ["16:9 (Widescreen)", .98, 32]
    elif kind == "MiniMaxH3ReferenceToVideo":
        node["widgets_values"] = [REF_PROMPT, 1344, 768, 124, "match"]
    elif kind == "PrimitiveStringMultiline":
        node["widgets_values"] = [REF_PROMPT]
        node["title"] = "描述参考图与目标镜头（Picture 1）"
    elif kind == "PrimitiveInt" and node["id"] == 143:
        node["widgets_values"] = [25, "fixed"]
        node["title"] = "正式采样步数"
    elif kind == "LoadImage":
        node["widgets_values"][0] = "SparkAI-quality-demo.png"
        node["title"] = "第一张参考图（可在参考节点添加更多素材）"
    elif kind == "RandomNoise":
        node["widgets_values"] = [20261023, "randomize"]
    elif kind == "SaveVideo":
        node["widgets_values"][0] = "quality/H3-BF16-Reference"
    elif kind == "MarkdownNote":
        node["widgets_values"] = ["高画质多素材参考：BF16 Ref2VA 与 BF16 文本编码器。默认单张参考图、5 秒、25 步、1344×768。提示词用 <Picture 1> 指代第一张参考图；增加参考图片、视频或音频后使用对应编号。保持 ref_image_size=match 作为稳定起点。没有使用 Turbo LoRA。"]
save_ui(name, ui)

api = {
    "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "minimax_h3_ref2va_pruned_bf16.safetensors", "weight_dtype": "default"}},
    "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3vl_32b_minimax_h3_bf16.safetensors", "type": "minimax", "device": "default"}},
    "3": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_video_vae_fp16.safetensors"}},
    "4": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_audio_vae_fp32.safetensors"}},
    "5": {"class_type": "LoadImage", "inputs": {"image": "SparkAI-quality-demo.png"}},
    "6": {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {"clip": ["2", 0], "prompt": REF_PROMPT, "width": 1344, "height": 768, "length": 124, "ref_image_size": "match", "vae": ["3", 0], "audio_vae": ["4", 0], "ref_images.ref_image_0": ["5", 0]}},
    "7": {"class_type": "RandomNoise", "inputs": {"noise_seed": 20261023}},
    "8": {"class_type": "BasicGuider", "inputs": {"model": ["1", 0], "conditioning": ["6", 0]}},
    "9": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "res_multistep"}},
    "10": {"class_type": "BasicScheduler", "inputs": {"model": ["1", 0], "scheduler": "simple", "steps": 25, "denoise": 1.0}},
    "11": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["7", 0], "guider": ["8", 0], "sampler": ["9", 0], "sigmas": ["10", 0], "latent_image": ["6", 1]}},
    "12": {"class_type": "VAEDecode", "inputs": {"samples": ["11", 0], "vae": ["3", 0]}},
    "13": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["11", 0], "vae": ["4", 0]}},
    "14": {"class_type": "CreateVideo", "inputs": {"images": ["12", 0], "audio": ["13", 0], "fps": 24, "bit_depth": 8, "color_space": "sRGB", "codec": "none"}},
    "15": {"class_type": "SaveVideo", "inputs": {"video": ["14", 0], "filename_prefix": "quality/H3-BF16-Reference", "format": "auto", "format.codec": "auto", "codec": "auto"}},
}
write(HERE / (name + ".api.json"), api)
demo = COMFY / "input/SparkAI-quality-demo.png"
if not demo.exists():
    import shutil
    shutil.copy2(COMFY / "input/SparkAI-demo.png", demo)
print("Prepared separate Chinese quality H3 workflows 17, 18, 19 and matching APIs.")
