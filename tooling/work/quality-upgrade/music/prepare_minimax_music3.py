"""Prepare an official-native MiniMax Music3 preset with full precision weights."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import copy
import json
import uuid

HERE = Path(__file__).resolve().parent
COMFY = Path(str(_spark_root / 'ComfyUI'))
STEM = "20-高质量歌曲（MiniMaxMusic3）"
SEED = 20261023
DIT = "minimax_music3_dit_fp16.safetensors"
TE = "minimax_music3_text_encoder_bf16.safetensors"
VAE = "minimax_music3_dav.safetensors"
BASE = json.loads((HERE / "official_audio_minimax_music_3.json").read_text(encoding="utf-8-sig"))
ACE = json.loads((HERE / "ACE_XL_SFT_60s_quality.api.json").read_text(encoding="utf-8"))
LYRICS = ACE["94"]["inputs"]["lyrics"]
CAPTION = """Global Metadata: Mandarin contemporary acoustic pop, 92 BPM, C major. A gentle night-time verse grows into a hopeful memorable chorus, then resolves calmly. Clear balanced modern studio production, natural acoustic timbres, controlled dynamics and moderate room ambience.

Vocal Details: A warm clear female mezzo-soprano singing intelligible Mandarin. Intimate restrained verse phrasing develops into an expressive sustained chorus, with soft two-part harmonies only on the chorus hook. The lead voice stays centered and forward, with natural breaths and gentle reverberation.

Arrangement: Begin with a short acoustic piano and fingerpicked steel-string guitar introduction. Keep the first verse sparse. Open the first chorus with round electric bass, restrained live drums, fuller guitar voicings, a memorable repeated vocal melody and subtle sustained strings. Let the second verse return to a lighter arrangement, then reprise the same chorus hook with warm vocal harmonies. Leave space between vocal phrases, and end with a short resolving piano outro."""


def write_new(path, data):
    def strip_named(value):
        if isinstance(value, dict):
            value.pop("widgets_values_named", None)
            for child in value.values():
                strip_named(child)
        elif isinstance(value, list):
            for child in value:
                strip_named(child)
    strip_named(data)
    if path.exists():
        raise FileExistsError(f"Preserving existing file: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def prompt(seconds, lyrics, prefix):
    return {
        "6": {"class_type": "UNETLoader", "inputs": {"unet_name": DIT, "weight_dtype": "default"}},
        "3": {"class_type": "CLIPLoader", "inputs": {"clip_name": TE, "type": "minimax", "device": "default"}},
        "7": {"class_type": "VAELoader", "inputs": {"vae_name": VAE}},
        "13": {"class_type": "MiniMaxMusic3TextEncode", "inputs": {"clip": ["3", 0],
            "caption": CAPTION, "lyrics": lyrics, "seed": SEED, "max_duration": seconds,
            "cfg_scale": 1.7, "top_k": 50}},
        "15": {"class_type": "EmptyMiniMaxMusic3LatentAudio", "inputs": {"seconds": ["13", 1], "batch_size": 1}},
        "10": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["13", 0]}},
        "9": {"class_type": "KSampler", "inputs": {"model": ["6", 0], "positive": ["13", 0],
            "negative": ["10", 0], "latent_image": ["15", 0], "seed": SEED, "steps": 30,
            "cfg": 1.7, "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}},
        "12": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["9", 0], "vae": ["7", 0]}},
        "35": {"class_type": "SaveAudioAdvanced", "inputs": {"audio": ["12", 0], "filename_prefix": prefix, "format": "flac"}},
    }


wf = copy.deepcopy(BASE)
wf["id"] = str(uuid.uuid5(uuid.NAMESPACE_URL, "sparkai:quality-music:" + STEM))
for node in wf["nodes"]:
    if node["id"] == 37:
        node["title"] = "中文歌曲：曲风、歌词与时长"
        node["widgets_values"] = [CAPTION, LYRICS, 60.0, SEED, DIT, TE, VAE, False]
    elif node["id"] == 35:
        node["title"] = "保存无损歌曲"
        node["widgets_values"] = ["audio/quality/MiniMaxMusic3_Chinese60s", "flac"]
    elif node["id"] == 39:
        node["title"] = "MiniMax Music3 使用说明"
        node["widgets_values"] = [
            "# 高质量中文歌曲\n\n修改歌曲卡片的 Caption（曲风、声线、编曲）和 Lyrics（中文歌词），"
            "再设置 Max Duration（最长秒数），默认 60 秒。模型可能自然提前结束。\n\n"
            "当前使用 FP16 音频生成模型和完整 BF16 歌曲模型，未使用低位量化。"
            "保留 Tiled Decode 关闭以完整解码音频。输出为无损 FLAC，保存在 output/audio/quality。\n\n"
            "这是与 ACE-XL 不同的歌曲模型，适合使用相同歌词试听比较。"
            "默认 randomize，每次运行产生新版本；满意后可选 fixed 固定种子。\n\n"
            "模型来源：https://huggingface.co/Comfy-Org/MiniMax-Music-3\n"
            "原始模型许可：https://huggingface.co/MiniMaxAI/MiniMax-Music3/blob/main/LICENSE"
        ]
    elif node["id"] == 40:
        node["title"] = "完整精度模型与官方模板"
        node["widgets_values"] = [
            "# 本地模型\n\nDiT：" + DIT + "\n\n歌曲模型：" + TE + "\n\n音频解码：" + VAE +
            "\n\n官方模板：https://github.com/Comfy-Org/workflow_templates/blob/main/templates/audio_minimax_music_3.json"
        ]
for sub in wf["definitions"]["subgraphs"]:
    sub["name"] = "MiniMax Music3 歌曲生成"
    for node in sub["nodes"]:
        if node["id"] == 3:
            node["widgets_values"] = [TE, "minimax", "default"]
            node["properties"]["models"] = [{"name": TE,
                "url": "https://huggingface.co/Comfy-Org/MiniMax-Music-3/resolve/main/text_encoders/" + TE,
                "directory": "text_encoders"}]
        elif node["id"] == 13:
            node["widgets_values"] = ["", "", SEED, "fixed", 60.0, 1.7, 50]
        elif node["id"] == 9:
            node["widgets_values"] = [SEED, "fixed", 30, 1.7, "euler", "simple", 1.0]
        elif node["id"] == 15:
            node["widgets_values"] = [60.0, 1]
        elif node["id"] == 43:
            node["widgets_values"] = [False]
        elif node["id"] == 38:
            node["widgets_values"] = [SEED, "randomize"]

write_new(HERE / (STEM + ".workflow.json"), wf)
write_new(COMFY.parent / "Creative-Workbench/quality-staging/music" / (STEM + ".json"), wf)
write_new(HERE / (STEM + ".api.json"), prompt(60.0, LYRICS, "audio/quality/MiniMaxMusic3_Chinese60s"))
write_new(HERE / "MiniMaxMusic3_60s_quality.api.json", prompt(60.0, LYRICS, "audio/quality/MiniMaxMusic3_Chinese60s"))
write_new(HERE / "MiniMaxMusic3_10s_smoke.api.json", prompt(10.0,
    "[Chorus]\n晨光照窗台\n一起唱起来", "audio/quality/MiniMaxMusic3_10s_smoke"))
print("Prepared staged preset20 and full-precision 10s/60s API maps; no GPU tasks submitted.")
