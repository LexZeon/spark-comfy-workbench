"""Create separate ComfyUI quality presets from the official XL SFT template."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import copy
import json
import uuid

HERE = Path(__file__).resolve().parent
COMFY = Path(str(_spark_root / 'ComfyUI'))
DEST = COMFY.parent / "Creative-Workbench/quality-staging/music"
BASE = json.loads((HERE / "official_audio_ace_step1_5_xl_sft.json").read_text(encoding="utf-8-sig"))
SEED = 20261023

SONG_TAGS = (
    "Mandarin acoustic pop, warm clear female mezzo-soprano, intimate and expressive phrasing, "
    "intelligible Mandarin lyrics. Acoustic piano and fingerpicked steel-string guitar introduce "
    "a lyrical verse; round electric bass and restrained live drums build into an uplifting, "
    "memorable chorus. Subtle string harmonies enter only in the chorus. Balanced modern studio "
    "mix, natural dynamics, moderate room reverb, 92 BPM, C major, gentle piano outro."
)
SONG_LYRICS = """[Verse]
晨光照窗台
[Chorus]
一起唱起来
"""
INSTRUMENTAL_TAGS = (
    "Instrumental cinematic chamber pop, a clear lyrical grand piano carries a recurring melodic "
    "motif above a warm string quartet, round acoustic bass and soft brushed drums. Begin with "
    "solo piano, introduce strings gradually, develop the motif into a gentle emotional peak, "
    "then resolve to a quiet piano ending. Spacious balanced stereo, natural acoustic timbres, "
    "clean studio recording, moderate dynamics, no vocals, 92 BPM, C major."
)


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
    content = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if path.exists():
        raise FileExistsError(f"Preserving existing file: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def api_prompt(tags, lyrics, seconds, language, prefix):
    return {
        "104": {"class_type": "UNETLoader", "inputs": {"unet_name": "acestep_v1.5_xl_sft_bf16.safetensors", "weight_dtype": "default"}},
        "105": {"class_type": "DualCLIPLoader", "inputs": {"clip_name1": "qwen_0.6b_ace15.safetensors", "clip_name2": "qwen_4b_ace15.safetensors", "type": "ace", "device": "default"}},
        "106": {"class_type": "VAELoader", "inputs": {"vae_name": "ace_1.5_vae.safetensors"}},
        "94": {"class_type": "TextEncodeAceStepAudio1.5", "inputs": {
            "clip": ["105", 0], "tags": tags, "lyrics": lyrics, "seed": SEED, "bpm": 92,
            "duration": seconds, "timesignature": "4", "language": language, "keyscale": "C major",
            "generate_audio_codes": True, "cfg_scale": 2.0, "temperature": 0.85, "top_p": 1.0,
            "top_k": 0, "min_p": 0.0}},
        "78": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["104", 0], "shift": 3.0}},
        "98": {"class_type": "EmptyAceStep1.5LatentAudio", "inputs": {"seconds": seconds, "batch_size": 1}},
        "47": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["94", 0]}},
        "3": {"class_type": "KSampler", "inputs": {"model": ["78", 0], "positive": ["94", 0],
            "negative": ["47", 0], "latent_image": ["98", 0], "seed": SEED, "steps": 50,
            "cfg": 7.0, "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}},
        "18": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["3", 0], "vae": ["106", 0]}},
        "110": {"class_type": "SaveAudioAdvanced", "inputs": {"audio": ["18", 0], "filename_prefix": prefix, "format": "flac"}},
    }


def make(stem, tags, lyrics, language, prefix):
    wf = copy.deepcopy(BASE)
    wf["id"] = str(uuid.uuid5(uuid.NAMESPACE_URL, "sparkai:quality-music:" + stem))
    titles = {
        104: "XL SFT 质量模型", 105: "4B 音乐规划模型", 106: "音频解码模型",
        94: "音乐描述与中文歌词" if language == "zh" else "音乐描述与纯音乐结构",
        99: "时长（秒，自动同步规划和音频）", 98: "单条音频时长（已同步）",
        109: "随机种子（满意后选 fixed 固定）", 3: "质量采样（XL SFT：50 步）",
        18: "解码音频", 110: "保存无损音乐", 78: "官方采样配置", 47: "负向条件",
    }
    for node in wf["nodes"]:
        nid = node["id"]
        if nid in titles:
            node["title"] = titles[nid]
        if nid == 94:
            node["widgets_values"] = [tags, lyrics, SEED, "fixed", 92, 60.0, "4", language,
                "C major", True, 2.0, 0.85, 1.0, 0, 0.0]
        elif nid == 99:
            node["widgets_values"] = [60.0, "fixed"]
        elif nid == 98:
            node["widgets_values"] = [60.0, 1]
        elif nid == 109:
            node["widgets_values"] = [SEED, "randomize"]
        elif nid == 3:
            node["widgets_values"] = [SEED, "fixed", 50, 7.0, "euler", "simple", 1.0]
        elif nid == 110:
            node["widgets_values"] = [prefix, "flac"]
    note_id = max(n["id"] for n in wf["nodes"]) + 1
    note = {
        "id": note_id, "type": "MarkdownNote", "pos": [-900, -200], "size": [610, 360],
        "flags": {}, "order": len(wf["nodes"]), "mode": 0, "inputs": [], "outputs": [],
        "title": "高质量音乐使用说明", "properties": {}, "widgets_values": [
            "# ACE-Step XL 高质量音乐\n\n修改“音乐描述与中文歌词”中的曲风和歌词，再运行。"
            "只修改“时长”节点即可同步两处时长，默认 60 秒。\n\n"
            "本工作流使用 XL SFT + 4B 规划模型，50 步、采样 CFG 7，已开启音乐规划。"
            "歌词用 [Verse]、[Chorus] 等分段；纯音乐保留 [Instrumental]。"
            "默认 randomize，每次运行产生新版本；满意后可选 fixed 固定种子。输出保存在 output/audio/quality。\n\n"
            "官方模板：https://github.com/Comfy-Org/workflow_templates/blob/main/templates/audio_ace_step1_5_xl_sft.json\n"
            "模型来源：https://huggingface.co/Comfy-Org/ACE-Step-1.5"
        ],
    }
    wf["nodes"].append(note)
    wf["last_node_id"] = note_id
    for group in wf.get("groups", []):
        title = group.get("title", "")
        if "Load" in title:
            group["title"] = "模型与音频解码"
        elif "Duration" in title:
            group["title"] = "音频时长"
        elif "Prompt" in title:
            group["title"] = "曲风与歌词"
    write_new(HERE / (stem + ".workflow.json"), wf)
    write_new(DEST / (stem + ".json"), wf)
    write_new(HERE / (stem + ".api.json"), api_prompt(tags, lyrics, 60.0, language, prefix))


make("13-高质量中文歌曲（ACE-XL）", SONG_TAGS, SONG_LYRICS, "zh", "audio/quality/ACE_XL_SFT_Chinese60s")
make("14-高质量纯音乐（ACE-XL）", INSTRUMENTAL_TAGS, "[Instrumental]", "en", "audio/quality/ACE_XL_SFT_Instrumental60s")
write_new(HERE / "ACE_XL_SFT_10s_smoke.api.json", api_prompt(
    "Mandarin acoustic pop, warm clear female vocal, acoustic piano, gentle guitar, 92 BPM, C major",
    "[Chorus]\n晨光照窗台\n一起唱起来", 10.0, "zh", "audio/quality/ACE_XL_SFT_10s_smoke"))
write_new(HERE / "ACE_XL_SFT_60s_quality.api.json", api_prompt(SONG_TAGS, SONG_LYRICS, 60.0, "zh", "audio/quality/ACE_XL_SFT_Chinese60s"))
print("Prepared staged 13/14 workflows, 60s quality APIs and 10s smoke API; no GPU tasks submitted.")
