"""Publish the upgrade's provenance and results only after its full checks pass."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
from datetime import datetime, timezone
import json
import hashlib
import shutil
import tempfile

HERE = Path(__file__).resolve().parent
SPARK = Path(str(_spark_root))
BENCH = SPARK / "Creative-Workbench"
BACKUP = BENCH / "backups/quality-upgrade"
BACKUP.mkdir(parents=True, exist_ok=True)
EXPECTED = {
    "qwen_image_2.1_vae_bf16.safetensors", "qwen_image_2.1_bf16.safetensors",
    "qwen3vl_8b_bf16.safetensors", "qwen3.5_9b_qwen_image_2.1_pe_t2i.int8_convrot.safetensors",
    "flux2_dev_fp8mixed.safetensors", "mistral_3_small_flux2_bf16.safetensors",
    "wan2.2_i2v_high_noise_14B_fp16.safetensors", "wan2.2_i2v_low_noise_14B_fp16.safetensors",
    "umt5_xxl_fp16.safetensors", "wan_2.1_vae.safetensors",
    "acestep_v1.5_xl_sft_bf16.safetensors", "qwen_0.6b_ace15.safetensors",
    "qwen_4b_ace15.safetensors", "ace_1.5_vae.safetensors",
    "minimax_music3_dav.safetensors", "minimax_music3_dit_fp16.safetensors",
    "minimax_music3_text_encoder_bf16.safetensors",
    "minimax_h3_fl2va_pruned_bf16.safetensors", "qwen3vl_32b_minimax_h3_bf16.safetensors",
    "minimax_h3_video_vae_fp16.safetensors", "minimax_h3_ref2va_pruned_bf16.safetensors",
    "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
    "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
}
REQUIRED_TESTS = [
    "images/10-Qwen21-Quality.api.json", "images/11-FLUX2Dev-Quality.api.json",
    "images/12-Qwen21-Edit.api.json", "music/13-高质量中文歌曲（ACE-XL）.api.json",
    "music/14-高质量纯音乐（ACE-XL）.api.json", "music/20-高质量歌曲（MiniMaxMusic3）.api.json",
    "video/wan14b-quality-api.json", "video/wan14b-480p-api.json",
    "h3/17-高质量文字有声视频（H3）.api.json", "h3/18-高质量图片有声视频（H3）.api.json",
    "h3/19-多素材参考有声视频（H3）.api.json",
    "video/speed/21-快速图片变视频（Wan14B）.api.json",
]

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")

def returned_files(value):
    if isinstance(value, dict):
        if "filename" in value and value.get("type") == "output":
            yield value
        for child in value.values():
            yield from returned_files(child)
    elif isinstance(value, list):
        for child in value:
            yield from returned_files(child)

quality = {}
for family in ("images", "music", "video", "h3", "video/speed"):
    for asset in read(HERE / family / "models-manifest.json"):
        if asset.get("status") not in {"verified", "downloaded_verified", "verified_existing"}:
            raise RuntimeError(f"Unverified model entry: {asset}")
        path = Path(asset["path"])
        if not path.is_file() or path.stat().st_size != asset["size"]:
            raise RuntimeError(f"Missing or changed model file: {path}")
        quality[str(path).casefold()] = asset
missing = EXPECTED - {Path(asset["path"]).name for asset in quality.values()}
if missing:
    raise RuntimeError(f"Upgrade files still missing: {sorted(missing)}")

generations = []
for relative in REQUIRED_TESTS:
    api = HERE / relative
    result_path, telemetry_path = api.with_suffix(".result.json"), api.with_suffix(".telemetry.json")
    result, telemetry = read(result_path), read(telemetry_path)
    if result.get("status", {}).get("status_str") != "success" or telemetry.get("guard_interrupted"):
        raise RuntimeError(f"Quality generation did not pass: {api}")
    graph = read(api)
    graph = graph.get("prompt", graph)
    if result["prompt"][1] != telemetry["prompt_id"] or result["prompt"][2] != graph:
        raise RuntimeError(f"Quality result does not match the current API and telemetry: {api}")
    files = list(returned_files(result["outputs"]))
    if not files:
        raise RuntimeError(f"Quality generation did not return a saved media file: {api}")
    generations.append({"api": relative, "prompt_id": telemetry["prompt_id"],
                        "status": "success", "outputs": result["outputs"],
                        "files": [str((SPARK / "ComfyUI/output" / item.get("subfolder", "") / item["filename"]).resolve()) for item in files],
                        "telemetry": {k: v for k, v in telemetry.items() if k != "readings"}})
decoded = read(HERE / "Quality-output-verification.json")
decoded_files = {(item["prompt_id"], item["path"].casefold()) for item in decoded if item.get("decode_verified")}
for generation in generations:
    if not all((generation["prompt_id"], path.casefold()) in decoded_files for path in generation["files"]):
        raise RuntimeError(f"A required output lacks decoded media verification: {generation['api']}")
visual_reviews = read(HERE / "Quality-visual-review.json")
review_map = {entry["path"].casefold(): entry for entry in visual_reviews["entries"] if entry.get("review_passed")}
for generation in generations:
    for filename in generation["files"]:
        path = Path(filename)
        if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".webm", ".gif"}:
            review = review_map.get(str(path).casefold())
            if not review or review["prompt_id"] != generation["prompt_id"] or review["sha256"] != hashlib.sha256(path.read_bytes()).hexdigest():
                raise RuntimeError(f"A required saved visual output still needs review: {path}")

for name in ("Installed-software.json", "Model-manifest.json", "README.txt"):
    old, backup = BENCH / name, BACKUP / ("Before-quality-" + name)
    if old.exists() and not backup.exists():
        shutil.copy2(old, backup)
baseline = read(BACKUP / "Before-quality-Model-manifest.json")
merged = {asset["path"].casefold(): asset for asset in baseline}
merged.update(quality)
assets = sorted(merged.values(), key=lambda asset: asset["path"].casefold())
quality_assets = sorted(quality.values(), key=lambda asset: asset["path"].casefold())
for asset in assets:
    path = Path(asset["path"])
    if not path.is_file() or path.stat().st_size != asset["size"]:
        raise RuntimeError(f"Model inventory no longer matches the files on disk: {path}")
write(BENCH / "Model-manifest.json", assets)
write(BENCH / "Quality-model-manifest.json", quality_assets)
write(BENCH / "Quality-generation-verification.json", generations)
shutil.copy2(HERE / "Quality-output-verification.json", BENCH / "Quality-output-verification.json")
shutil.copy2(HERE / "Quality-visual-review.json", BENCH / "Quality-visual-review.json")
shutil.copy2(HERE / "质量模型使用指南.txt", BENCH / "质量模型使用指南.txt")

destination = BENCH / "verification/quality-upgrade"
destination.mkdir(parents=True, exist_ok=True)
for family in ("images", "music", "video", "h3", "video/speed"):
    target = destination / family
    target.mkdir(parents=True, exist_ok=True)
    for source in (HERE / family).iterdir():
        if source.suffix.lower() in {".json", ".txt"}:
            shutil.copy2(source, target / source.name)
api_dir = BENCH / "api-prompts/quality-upgrade"
api_dir.mkdir(parents=True, exist_ok=True)
for relative in REQUIRED_TESTS:
    source = HERE / relative
    shutil.copy2(source, api_dir / source.name)
for source in HERE.glob("*.py"):
    shutil.copy2(source, destination / source.name)
for name in ("Input-reference-provenance.json", "Download-progress.json"):
    if (HERE / name).exists():
        shutil.copy2(HERE / name, destination / name)
shutil.copytree(HERE / "verification", destination / "previews", dirs_exist_ok=True)

report = {
    "completed_at_utc": datetime.now(timezone.utc).isoformat(), "status": "complete",
    "scope": "Public downloadable creative models; no account or paid API required",
    "skipped_by_user_choice": ["FLUX 3", "LTX-2.5"],
    "new_asset_count": len(EXPECTED),
    "new_asset_bytes": sum(a["size"] for a in quality_assets if Path(a["path"]).name in EXPECTED),
    "total_unique_model_assets": len(assets), "total_model_bytes": sum(a["size"] for a in assets),
    "quality_default_generations_passed": len(generations),
    "max_observed_temperature_C": max(g["telemetry"]["max_temperature_C"] for g in generations),
    "min_observed_available_RAM_GiB": min(g["telemetry"]["minimum_available_ram_GiB"] for g in generations),
    "launcher_memory_headroom_GiB": 8, "hardware_settings_changed": False,
    "unused_model_unloading": "aggressive (--disable-smart-memory)",
    "dynamic_VRAM_and_mmap": "retained",
    "queue_aware_idle_sleep_guard": "Enabled only while Comfy has running or pending work; permits display sleep",
    "guide": str(BENCH / "质量模型使用指南.txt"),
    "generations": generations,
}
inventory = read(BENCH / "Installed-software.json")
inventory.update(ModelCount=len(assets), ModelBytes=sum(a["size"] for a in assets),
                 ValidationStatus="Complete: original installation retained; 12 new creative defaults generated and decoded successfully.",
                 QualityUpgradeReport=str(BENCH / "Quality-installation-report.json"),
                 QualityGuide=str(BENCH / "质量模型使用指南.txt"),
                 UserWorkflowCount=len(list((SPARK / "ComfyUI/user/default/workflows/SparkAI").glob("*.json"))),
                 MemoryHeadroomGiB=8)
inventory["ReleaseUnusedModelsAfterEachStage"] = True
inventory["QueueAwareIdleSleepGuard"] = True
inventory["QualityUpgradeCompletedAtUTC"] = report["completed_at_utc"]
for family in ("Qwen-Image-2.1 BF16", "FLUX.2 Dev FP8 mixed", "Wan2.2 I2V-A14B FP16",
               "ACE-Step 1.5 XL SFT BF16", "MiniMax Music 3 FP16", "MiniMax H3 BF16 FL2VA and Ref2VA"):
    if family not in inventory["ModelFamilies"]:
        inventory["ModelFamilies"].append(family)
write(BENCH / "Installed-software.json", inventory)
readme_path = BENCH / "README.txt"
readme = readme_path.read_text(encoding="utf-8-sig")
marker = "本次高质量升级（10—21）"
if marker not in readme:
    readme_path.write_text(readme + "\n\n" + marker + "\n已新增12个创作预设，包含高质量与快速试镜头选项；完整用法、默认参数和保存位置见《质量模型使用指南.txt》。\n安装、文件校验与GPU生成实测见 Quality-installation-report.json。\n", encoding="utf-8")
# Publish completion only after every preceding artifact has been saved successfully.
staged_report_path = None
try:
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=BENCH,
                                     prefix="Quality-installation-report.", suffix=".tmp", delete=False) as staged_report:
        staged_report_path = Path(staged_report.name)
        json.dump(report, staged_report, ensure_ascii=False, indent=2)
    staged_report_path.replace(BENCH / "Quality-installation-report.json")
finally:
    if staged_report_path is not None:
        staged_report_path.unlink(missing_ok=True)
print(json.dumps({k: v for k, v in report.items() if k != "generations"}, ensure_ascii=False, indent=2))
