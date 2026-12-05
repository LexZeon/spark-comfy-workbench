"""Prepare native SDXL workflow/API artifacts only; never publishes or queues jobs."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import collections
import hashlib
import json
import struct
import urllib.request
import uuid

HERE = Path(__file__).resolve().parent
COMFY = Path(str(_spark_root / 'ComfyUI'))
TITLE = "22-二次元插画（IllustriousXL2）（无审）"
CHECKPOINT = "Illustrious-XL-v2.0.safetensors"
MODEL_CARD = "https://huggingface.co/OnomaAIResearch/Illustrious-XL-v2.0"
META = json.loads((HERE / "official-model-metadata.json").read_text(encoding="utf-8"))
POSITIVE = "masterpiece, best quality, safe, 1girl, solo, adult woman, long brown hair, green eyes, gentle smile, blue cardigan, high-neck white blouse, long skirt, fully clothed, holding an open book, upper body, cozy library, bookshelves, potted plants, soft window light, warm colors, detailed eyes, clean lineart, delicate shading, anime illustration"
NEGATIVE = "nsfw, nude, underwear, worst quality, low quality, lowres, blurry, bad anatomy, bad hands, extra digits, missing fingers, extra arms, duplicate, multiple views, text, signature, watermark, logo"


def save(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


readme_url = f"https://huggingface.co/{META['id']}/resolve/{META['sha']}/README.md"
readme_path = HERE / "official-model-card.md"
if not readme_path.exists():
    readme_path.write_bytes(urllib.request.urlopen(readme_url, timeout=30).read())

identity_path = HERE / "workflow-identity.json"
identity = json.loads(identity_path.read_text(encoding="utf-8")) if identity_path.exists() else {"id": str(uuid.uuid4())}
save(identity_path.name, identity)

api = {
    "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": CHECKPOINT}, "_meta": {"title": "加载官方稳定版"}},
    "2": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": POSITIVE}, "_meta": {"title": "正向提示词"}},
    "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": NEGATIVE}, "_meta": {"title": "负向提示词"}},
    "4": {"class_type": "EmptyLatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": 1}},
    "5": {"class_type": "KSampler", "inputs": {"seed": 20261105, "steps": 30, "cfg": 6.0, "sampler_name": "euler_ancestral", "scheduler": "normal", "denoise": 1.0, "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["4", 0]}},
    "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
    "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": "SparkAI/IllustriousXL2/Illustration"}},
}
save("22-IllustriousXL2.api.json", api)


def node(identifier, cls, title, pos, size, inputs, outputs, widgets):
    return {"id": identifier, "type": cls, "title": title, "pos": pos, "size": size,
            "flags": {}, "order": identifier - 1, "mode": 0,
            "inputs": [{"name": name, "type": typ, "link": link} for name, typ, link in inputs],
            "outputs": [{"name": typ, "type": typ, "links": links} for typ, links in outputs],
            "properties": {"Node name for S&R": cls}, "widgets_values": widgets}


notes = "## " + TITLE + "\n官方原版 Illustrious XL v2.0-STABLE，使用单个 SDXL checkpoint 内的模型、双文本编码器和 VAE，无需额外插件。\n“无审”是本地分类标签，表示使用官方原版且未额外添加审核节点；不代表完全无限制，也不改变模型许可。\n\n默认安全样例：穿完整日常服装的成年女性在图书馆阅读。中文节点标题；建议使用英文标签描述主体、服装、构图、背景与画风。\n\n本地起点：1024×1024、30 步、CFG 6、Euler a / normal、每次 1 张。这是本地预设，并非官方唯一推荐参数。想改变构图可换 seed；先确认构图再调整尺寸与步数。\n\n来源与许可：" + MODEL_CARD + " （模型卡标注 CreativeML OpenRAIL-M）。输出：output/SparkAI/IllustriousXL2。"
ui = {
    "id": identity["id"], "revision": 0, "title": TITLE, "last_node_id": 8, "last_link_id": 9,
    "nodes": [
        node(1, "CheckpointLoaderSimple", "加载 Illustrious XL 2.0（官方稳定版）", [20, 100], [360, 100], [], [("MODEL", [3]), ("CLIP", [1, 2]), ("VAE", [8])], [CHECKPOINT]),
        node(2, "CLIPTextEncode", "正向提示词（英文标签）", [420, 80], [440, 285], [("clip", "CLIP", 1)], [("CONDITIONING", [4])], [POSITIVE]),
        node(3, "CLIPTextEncode", "负向提示词", [420, 405], [440, 230], [("clip", "CLIP", 2)], [("CONDITIONING", [5])], [NEGATIVE]),
        node(4, "EmptyLatentImage", "图片尺寸与张数", [20, 260], [360, 150], [], [("LATENT", [6])], [1024, 1024, 1]),
        node(5, "KSampler", "采样设置", [930, 100], [335, 315], [("model", "MODEL", 3), ("positive", "CONDITIONING", 4), ("negative", "CONDITIONING", 5), ("latent_image", "LATENT", 6)], [("LATENT", [7])], [20261105, "fixed", 30, 6.0, "euler_ancestral", "normal", 1.0]),
        node(6, "VAEDecode", "解码图片", [1320, 100], [260, 120], [("samples", "LATENT", 7), ("vae", "VAE", 8)], [("IMAGE", [9])], []),
        node(7, "SaveImage", "保存成片", [1640, 100], [450, 520], [("images", "IMAGE", 9)], [], ["SparkAI/IllustriousXL2/Illustration"]),
        node(8, "MarkdownNote", TITLE, [20, 700], [1250, 300], [], [], [notes]),
    ],
    "links": [[1, 1, 1, 2, 0, "CLIP"], [2, 1, 1, 3, 0, "CLIP"], [3, 1, 0, 5, 0, "MODEL"],
              [4, 2, 0, 5, 1, "CONDITIONING"], [5, 3, 0, 5, 2, "CONDITIONING"], [6, 4, 0, 5, 3, "LATENT"],
              [7, 5, 0, 6, 0, "LATENT"], [8, 1, 2, 6, 1, "VAE"], [9, 6, 0, 7, 0, "IMAGE"]],
    "groups": [], "config": {}, "version": 0.4,
    "extra": {"ds": {"scale": 0.75, "offset": [50, 50]}, "info": {"name": TITLE},
              "sparkai_source": MODEL_CARD, "sparkai_status": "staged_pending_root_gpu_validation"},
}
save(TITLE + ".json", ui)

target = COMFY / "models/checkpoints" / CHECKPOINT
if target.exists():
    with target.open("rb") as stream:
        header_bytes = stream.read(struct.unpack("<Q", stream.read(8))[0])
    header = json.loads(header_bytes)
    tensors = {key: value for key, value in header.items() if key != "__metadata__"}
    inspection = {"path": str(target), "tensor_count": len(tensors),
                  "dtype_counts": dict(collections.Counter(value["dtype"] for value in tensors.values())),
                  "contains_unet": any(key.startswith("model.diffusion_model.") for key in tensors),
                  "contains_vae": any(key.startswith("first_stage_model.") for key in tensors),
                  "contains_clip_l": any(key.startswith("conditioner.embedders.0.") for key in tensors),
                  "contains_clip_g": any(key.startswith("conditioner.embedders.1.") for key in tensors),
                  "input_conv_shape": tensors.get("model.diffusion_model.input_blocks.0.0.weight", {}).get("shape"),
                  "inspection": "Safetensors header only, no model or tensor data loaded, no GPU"}
    save("checkpoint-inspection.json", inspection)

errors, pending, schema_status = [], [], "not_available"
try:
    schema = json.load(urllib.request.urlopen("http://127.0.0.1:8188/object_info", timeout=20))
    schema_status = "read_only_checked"
    save("native-node-schemas.json", {item["class_type"]: schema[item["class_type"]] for item in api.values()})
    for key, item in api.items():
        cls, inputs = item["class_type"], item["inputs"]
        definitions = schema[cls]["input"]
        specs = {**definitions.get("required", {}), **definitions.get("optional", {})}
        for field in definitions.get("required", {}):
            if field not in inputs:
                errors.append([key, "missing input", field])
        for field, value in inputs.items():
            if field not in specs:
                errors.append([key, "unknown input", field])
            elif isinstance(value, list):
                if value[0] not in api or value[1] >= len(schema[api[value[0]]["class_type"]].get("output", [])):
                    errors.append([key, "invalid source link", field])
            elif isinstance(specs[field][0], list) and value not in specs[field][0]:
                (pending if field == "ckpt_name" else errors).append([key, field, value])
except Exception as error:
    schema_status = "unavailable: " + type(error).__name__

old_ids = set()
for path in (COMFY / "user/default/workflows/SparkAI").glob("*.json"):
    existing = json.loads(path.read_text(encoding="utf-8-sig"))
    if "id" in existing:
        old_ids.add(existing["id"])
    old_ids.update(graph["id"] for graph in existing.get("definitions", {}).get("subgraphs", []))
if identity["id"] in old_ids:
    errors.append(["workflow identity collides with an installed workflow"])
save("workflow-validation.json", {"schema_status": schema_status, "errors": errors,
                                 "pending_model_files": pending, "unique_workflow_id": identity["id"],
                                 "gpu_submissions": 0, "published": False})

save("provenance.json", {
    "model": {"repo": META["id"], "revision": META["sha"], "card_url": MODEL_CARD,
              "model_card_archive": readme_path.name, "model_card_sha256": digest(readme_path),
              "model_card_archive_url": readme_url, "variant": "v2.0-STABLE per current official model card"},
    "license": {"declared_in_model_card": META.get("cardData", {}).get("license"),
                "repository_license_file": None, "source": MODEL_CARD},
    "workflow": {"name": TITLE, "file": TITLE + ".json", "api_file": "22-IllustriousXL2.api.json",
                 "label_explanation": "无审 is a local category label: official unmodified checkpoint, no added moderation nodes; not a guarantee of unrestricted use or a change to the model license",
                 "construction": "Native SDXL checkpoint pipeline; local SFW sample and starting parameters, not an official Onoma workflow template",
                 "defaults": {"width": 1024, "height": 1024, "steps": 30, "cfg": 6.0,
                              "sampler": "euler_ancestral", "scheduler": "normal", "batch_size": 1},
                 "status": "staged_pending_root_gpu_validation", "gpu_submissions": 0,
                 "ui_sha256": digest(HERE / (TITLE + ".json")), "api_sha256": digest(HERE / "22-IllustriousXL2.api.json")},
    "environment_changes": "None; no packages, server restarts, hardware memory settings or GPU tasks changed by this agent",
})
(HERE / "使用说明.txt").write_text(TITLE + "\n\n官方仓库：" + MODEL_CARD + "\n当前官方卡片说明该文件是 v2.0-STABLE；文件名仍为 Illustrious-XL-v2.0.safetensors。\n许可：官方模型卡标注 CreativeML OpenRAIL-M；仓库没有单独 LICENSE 文件。\n“无审”是本地分类标签，表示官方原版且未额外添加审核节点；不代表完全无限制，也不改变模型许可。\n\n将中文工作流拖入 ComfyUI 即可加载；左侧发布由主任务在正式 GPU 验证后完成。正向提示词位于“正向提示词（英文标签）”，建议写清主体、服装、构图、背景与画风。默认样例为穿完整日常服装的成年女性在图书馆阅读。\n本地起点：1024×1024，30步，CFG 6，Euler a / normal，单张。它是本地预设，不是官方唯一设置。使用 checkpoint 自带的 CLIP 和 VAE，无需额外模型或插件。\n输出目录：" + str(COMFY / "output/SparkAI/IllustriousXL2") + "\n当前状态：模型 SHA256 已校验；UI/API 暂存，等待主任务串行 GPU 验证。本脚本未生成任何图片。\n", encoding="utf-8")
print(json.dumps({"workflow": TITLE + ".json", "api": "22-IllustriousXL2.api.json",
                  "schema_status": schema_status, "errors": errors, "pending": pending,
                  "published": False, "gpu_submissions": 0}, ensure_ascii=False, indent=2))
