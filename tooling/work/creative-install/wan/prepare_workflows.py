from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import copy
import json

ROOT = Path(str(_spark_root / 'ComfyUI'))
WORK = Path(__file__).parent
DEST = ROOT / "user" / "default" / "workflows" / "SparkAI"
DEST.mkdir(parents=True, exist_ok=True)
official = json.loads((WORK / "official_video_wan2_2_5B_ti2v.json").read_text(encoding="utf-8-sig"))

def save(name, content):
    raw = json.dumps(content, indent=2, ensure_ascii=False)
    (WORK / name).write_text(raw, encoding="utf-8")
    installed_name = {"Wan2.2-5B-Preview-T2V-I2V.json": "03-Wan2.2-5B-Preview.json", "Wan2.2-5B-Official-720p-T2V-I2V.json": "08-Wan2.2-5B-Official-720p.json"}[name]
    (DEST / installed_name).write_text(raw, encoding="utf-8")

save("Wan2.2-5B-Official-720p-T2V-I2V.json", official)
preview = copy.deepcopy(official)
byid = {n["id"]: n for n in preview["nodes"]}
byid[55]["widgets_values"] = [768, 448, 49, 1]
byid[55]["title"] = "Video Size: 768 x 448, 49 frames (about 2 seconds)"
byid[3]["widgets_values"] = [20261022, "randomize", 20, 5, "uni_pc", "simple", 1]
byid[58]["widgets_values"] = ["video/Wan22_5B", "auto", "auto"]
byid[6]["widgets_values"] = ["A cinematic close-up of a small red panda in a lush bamboo forest, gently turning its head, sunlight filtering through green leaves, soft natural lighting, smooth subtle camera movement, detailed fur."]
byid[59]["widgets_values"][0] += "\n\n## Ready-to-use preset\n768 x 448, 49 frames, 24 fps, 20 steps. About 2 seconds. This is a lower resolution preview. For full native quality load SparkAI/08-Wan2.2-5B-Official-720p.json. For image-to-video enable Load Image with Ctrl+B and select your image. The Wan model produces silent video; add ACE-Step music during editing.\n"
save("Wan2.2-5B-Preview-T2V-I2V.json", preview)

api = {
    "37": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.2_ti2v_5B_fp16.safetensors", "weight_dtype": "default"}},
    "38": {"class_type": "CLIPLoader", "inputs": {"clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "wan", "device": "default"}},
    "39": {"class_type": "VAELoader", "inputs": {"vae_name": "wan2.2_vae.safetensors"}},
    "48": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["37", 0], "shift": 8.0}},
    "6": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["38", 0], "text": byid[6]["widgets_values"][0]}},
    "7": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["38", 0], "text": "blurry, poor quality, static, watermark, subtitles, distorted, overexposed"}},
    "55": {"class_type": "Wan22ImageToVideoLatent", "inputs": {"vae": ["39", 0], "width": 320, "height": 192, "length": 9, "batch_size": 1}},
    "3": {"class_type": "KSampler", "inputs": {"model": ["48", 0], "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["55", 0], "seed": 20261022, "steps": 4, "cfg": 5.0, "sampler_name": "uni_pc", "scheduler": "simple", "denoise": 1.0}},
    "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["39", 0]}},
    "57": {"class_type": "CreateVideo", "inputs": {"images": ["8", 0], "fps": 24.0}},
    "58": {"class_type": "SaveVideo", "inputs": {"video": ["57", 0], "filename_prefix": "installation-tests/Wan22_5B_smoke", "format": "auto", "format.codec": "auto"}},
}
(WORK / "wan22_5b_smoke_api.json").write_text(json.dumps(api, indent=2, ensure_ascii=False), encoding="utf-8")
print("Created", DEST)
print("API smoke: 320x192, 9 frames, 4 steps; full video path includes native MP4 save.")
