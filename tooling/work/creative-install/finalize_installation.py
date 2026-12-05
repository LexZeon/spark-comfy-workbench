"""Save a concrete installation record only after required GPU runs succeed."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import json
import shutil
import requests

HERE = Path(__file__).resolve().parent
SPARK = Path(str(_spark_root))
WB = SPARK / "Creative-Workbench"
COMFY = SPARK / "ComfyUI"

def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))

models = read(HERE / "flux-sdxl/models-manifest.json") + read(HERE / "wan/model-manifest.json") + read(HERE / "h3/models-manifest.json")
music = read(HERE / "music/model_manifest.json")
assert music["checksum_verified"] and music["actual_sha256"] == music["expected_sha256"]
models.append({"repo": music["model"], "revision": music["model_repository_revision"],
               "path": music["installed_path"], "size": music["expected_bytes"],
               "sha256": music["expected_sha256"], "status": "downloaded_verified"})
assert len(models) == 14, len(models)
for model in models:
    assert model["status"] in {"downloaded_verified", "verified_existing"}, model
    assert Path(model["path"]).stat().st_size == model["size"], model

required_runs = {
    "FLUX": HERE / "flux-sdxl/FLUX2-Klein4B-NVFP4.api.result.json",
    "Stable Diffusion SDXL": HERE / "flux-sdxl/StableDiffusion-SDXL1-Base.api.result.json",
    "Wan2.2": HERE / "wan/wan22_5b_preview_api.result.json",
    "ACE-Step music": HERE / "music/ACE-Step1.5_20s_instrumental.api.result.json",
    "ACE-Step Chinese song": HERE / "music/ACE-Step1.5_30s_Chinese_song.api.result.json",
    "MiniMax H3": HERE / "h3/MiniMax-H3-5s.api.result.json",
}
runs = {}
for name, path in required_runs.items():
    result = read(path)
    assert result["status"]["status_str"] == "success", (name, result.get("status"))
    runs[name] = {"history": str(path), "outputs": result["outputs"], "status": "success"}
outputs = read(WB / "Output-verification.json")
assert all(item["decode_verified"] for item in outputs)

manifest_dir = WB / "manifests"
manifest_dir.mkdir(exist_ok=True)
for source, name in [(HERE / "flux-sdxl/models-manifest.json", "FLUX-SDXL.json"),
                     (HERE / "wan/model-manifest.json", "Wan2.2.json"),
                     (HERE / "h3/models-manifest.json", "MiniMax-H3.json"),
                     (HERE / "music/model_manifest.json", "ACE-Step.json")]:
    shutil.copy2(source, manifest_dir / name)
(WB / "Model-manifest.json").write_text(json.dumps(models, ensure_ascii=False, indent=2), encoding="utf-8")
(WB / "Generation-verification.json").write_text(json.dumps(runs, ensure_ascii=False, indent=2), encoding="utf-8")
verification = WB / "verification"
verification.mkdir(exist_ok=True)
for path in HERE.rglob("*.result.json"):
    shutil.copy2(path, verification / path.name)

stats = requests.get("http://127.0.0.1:8188/system_stats", timeout=15).json()
(WB / "System-verification.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
installed = read(WB / "Installed-software.json")
installed.update(ValidationStatus="Complete: all five model families generated successfully on the GPU; output files decode correctly.",
                 ModelCount=len(models), ModelBytes=sum(m["size"] for m in models),
                 ModelFamilies=["FLUX.2 Klein 4B NVFP4", "Stable Diffusion XL 1.0", "Wan2.2 TI2V-5B", "ACE-Step 1.5 Turbo AIO", "MiniMax H3 FL2VA INT8"],
                 InterfaceLanguage="zh", UserWorkflowCount=9,
                 TrainingEnvironment="Separate and preserved")
(WB / "Installed-software.json").write_text(json.dumps(installed, ensure_ascii=False, indent=2), encoding="utf-8")

readme = WB / "README.txt"
text = readme.read_text(encoding="utf-8-sig")
marker = "安装验证状态（待本次配置完成后更新）"
assert marker in text
text = text.split(marker)[0] + "安装验证状态（2026-10-23）\n五类模型已全部下载并完成官方 SHA-256 校验，共 14 个模型资产。\nFLUX、SDXL 已生成 1024×1024 图片；Wan2.2 已生成 MP4；ACE-Step 已生成伴奏及中文歌曲；H3 已生成带声音的视频。\n样例输出已解码检查，记录见 Generation-verification.json、Output-verification.json。\n模型与来源记录见 Model-manifest.json；版本锁定记录在 environment。\n"
readme.write_text(text, encoding="utf-8-sig")
print(json.dumps({"status": "complete", "models": len(models), "model_GB": round(sum(m["size"] for m in models)/1e9, 2), "workflows": 9, "gpu_runs": list(runs)}, ensure_ascii=False))
