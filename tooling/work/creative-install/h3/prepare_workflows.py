from pathlib import Path
import copy
import json

HERE = Path(__file__).resolve().parent
PROMPT = "A small ceramic robot sits at a wooden piano in a sunlit artist studio. One continuous medium shot with a slow gentle camera push in. The robot plays a simple warm piano melody, subtle mechanical clicks, soft room ambience. Natural morning light, handmade textures, cinematic detail. No text or subtitles."

def read(name):
    return json.loads((HERE / name).read_text(encoding="utf-8-sig"))

def save(name, data):
    (HERE / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

source = read("official_video_minimax_h3_t2v.json")
normal = copy.deepcopy(source)
for node in normal["nodes"]:
    if node["type"] == "SaveVideo":
        node["widgets_values"][0] = "SparkAI/MiniMaxH3"
    elif node["id"] == 140:
        node["widgets_values"][0] = PROMPT
        node["widgets_values"][4] = 20261022
    elif node["type"] == "MarkdownNote" and node["id"] == 116:
        node["widgets_values"][0] = node["widgets_values"][0].replace(
            "Output is up to 2K resolution, 24fps, and up to about 15 seconds.",
            "Local H3-Base output targets a 768px short edge, 24fps, and about 5–15 seconds. The full official 2K regenerate service is separate.")
        node["widgets_values"][0] += "\n\nSparkAI setup: local H3-Base generates native 768p-class video; the full official 2K regenerate service is separate. This starter workflow uses the official 0.4 MP draft size for a practical first render. Set Resolution Selector to 0.98 MP for 1344 x 768."
normal.setdefault("extra", {})["sparkai_source"] = "https://github.com/Comfy-Org/workflow_templates/blob/main/templates/video_minimax_h3_t2v.json"
save("MiniMax-H3-T2V.workflow.json", normal)

preview = copy.deepcopy(normal)
for node in preview["nodes"]:
    if node["type"] == "SaveVideo":
        node["widgets_values"][0] = "SparkAI/MiniMaxH3-Preview"
    elif node["type"] == "ResolutionSelector":
        node["widgets_values"] = ["16:9 (Widescreen)", 0.1, 32]
    elif node["id"] == 140:
        node["widgets_values"][3] = 0.9
        node["widgets_values"][9] = True
        node["widgets_values"][12] = 8
save("MiniMax-H3-Preview.workflow.json", preview)

# The published benchmark is an API export of the same official subgraph.
api = read("benchmark_video_minimax_h3_t2v.json")
api["92"]["inputs"]["filename_prefix"] = "SparkAI/MiniMaxH3"
api["140:131"]["inputs"]["prompt"] = PROMPT
api["140:129"]["inputs"]["noise_seed"] = 20261022
save("MiniMax-H3-T2V.api.json", api)
preview_api = copy.deepcopy(api)
preview_api["92"]["inputs"]["filename_prefix"] = "SparkAI/MiniMaxH3-Preview"
preview_api["115"]["inputs"]["megapixels"] = 0.1
preview_api["140:133"]["inputs"]["value"] = 0.9
preview_api["140:139"]["inputs"]["value"] = True
save("MiniMax-H3-Preview.api.json", preview_api)

smoke = copy.deepcopy(preview_api)
smoke["92"]["inputs"]["filename_prefix"] = "SparkAI/MiniMaxH3-SetupTest"
smoke["140:131"]["inputs"].update(width=320, height=192, length=22)
for node_id in ["115", "140:132", "140:133"]:
    del smoke[node_id]
save("MiniMax-H3.smoke.api.json", smoke)
save("workflow-provenance.json", {
    "source_ui": "https://github.com/Comfy-Org/workflow_templates/blob/main/templates/video_minimax_h3_t2v.json",
    "source_api": "benchmark_video_minimax_h3_t2v.json, provided official benchmark API export",
    "normal": "864x480 approximately, 5 seconds/124 frames, 20 steps, turbo off",
    "preview": "416x256 approximately, 0.9 seconds/22 frames, 8-step turbo LoRA",
    "smoke": "320x192, 22 frames (17*1+5), 8-step turbo LoRA; setup validation only, below trained resolution/duration",
    "validation": "Awaiting installed server object_info validation and root-coordinated GPU generation."})

i2v = read("official_video_minimax_h3_i2v.json")
i2v_prompt = "Start exactly from the reference image, preserving its subject, scene, materials and style. A gentle natural movement brings the scene to life while the camera makes a slow smooth push in. Keep the composition stable and the main subject consistent. Audio: soft room ambience with gentle piano notes and subtle natural movement sounds. No text or subtitles."
for node in i2v["nodes"]:
    if node["type"] == "SaveVideo":
        node["widgets_values"][0] = "SparkAI/MiniMaxH3-I2V"
    elif node["type"] == "LoadImage":
        node["widgets_values"][0] = "SparkAI-demo.png"
    elif node["id"] == 105:
        node["widgets_values"][0] = i2v_prompt
        node["widgets_values"][4] = 20261022
    elif node["type"] == "MarkdownNote" and node["id"] == 116:
        node["widgets_values"][0] = "## 图生视频\n\n在 Load Image 节点选择或拖入自己的图片。修改 prompt，描述动作、镜头和声音，再运行。Resolution Selector 默认方形 0.4 MP；可按原图选择横屏或竖屏比例。\n\n本地 H3-Base 的原生目标为 768p 档画面、24fps、约 5–15 秒；此预设先用较小画面生成 5 秒片段。需要更高分辨率时再逐步提高 megapixels。\n\n默认图片 SparkAI-demo.png 由安装后的 FLUX 演示生成，也可以换成任意自己的图片。"
    elif node["type"] == "MarkdownNote" and node["id"] == 117:
        node["widgets_values"][0] = node["widgets_values"][0].replace(
            "**Input Assets**\n- [transparent_rgb_gaming_mouse.png](https://raw.githubusercontent.com/Comfy-Org/workflow_templates/refs/heads/main/input/transparent_rgb_gaming_mouse.png) — required workflow input (`input/transparent_rgb_gaming_mouse.png`)",
            "**Input image**\nChoose your own image in Load Image, or use the installed SparkAI-demo.png.")
# Two unconnected image-size demonstration nodes are unused by the official
# output graph and omitted from this focused user preset.
i2v["nodes"] = [node for node in i2v["nodes"] if node["id"] not in (119, 120)]
i2v["links"] = [edge for edge in i2v["links"] if edge[0] != 228]
i2v.setdefault("extra", {})["sparkai_source"] = "https://github.com/Comfy-Org/workflow_templates/blob/main/templates/video_minimax_h3_i2v.json"
save("MiniMax-H3-Image-to-Video.workflow.json", i2v)
print("Prepared H3 normal/preview UI+API and 320x192/22-frame/8-step setup test.")
