"""Reconcile the registry and active workflows after the authorized A1-A3 removal."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

import hashlib
import importlib.util
import json
import os
from pathlib import Path
from datetime import datetime, timezone

HERE = Path(__file__).resolve().parent
COMFY = Path(str(_spark_root / 'ComfyUI'))
BENCH = COMFY.parent / 'Creative-Workbench'
receipt = json.loads((HERE / 'model-retirement-files.json').read_text(encoding='utf-8-sig'))
assert receipt['status'] == 'selected_models_deleted_workflows_archived'
assert len(receipt['deleted']) == 7 and len(receipt['archivedWorkflows']) == 4
backup = Path(receipt['backupDirectory'])
deleted = {str(Path(row['path']).resolve()).casefold() for row in receipt['deleted']}
assert all(not Path(row['path']).exists() for row in receipt['deleted'])

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def json_read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for child in value:
            yield from strings(child)
    elif isinstance(value, dict):
        for child in value.values():
            yield from strings(child)

def atomic_bytes(path, data):
    temp = path.with_name(path.name + '.retirement.tmp')
    with temp.open('xb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)

available = set()
for directory, subdirs, files in os.walk(COMFY / 'models', followlinks=False):
    subdirs[:] = [name for name in subdirs if not Path(directory, name).is_symlink()]
    available.update(name.casefold() for name in files)
workflow_dir = COMFY / 'user/default/workflows/SparkAI'
workflow_checks = []
missing = []
for path in sorted(workflow_dir.glob('*.json')):
    document = json_read(path)
    dependencies = set()
    for text in strings(document):
        if '\n' in text or len(text) > 300 or text.startswith(('http://', 'https://')):
            continue
        if text.casefold().endswith(('.safetensors', '.gguf', '.pth', '.ckpt', '.pt')):
            dependencies.add(Path(text.replace('\\', '/')).name)
    absent = sorted(name for name in dependencies if name.casefold() not in available)
    if absent:
        missing.append({'workflow': str(path), 'missing': absent})
    workflow_checks.append({'path': str(path), 'sha256': sha(path), 'model_names': sorted(dependencies), 'missing': absent})
assert not missing, f'Surviving workflows have missing models: {missing}'
assert len(workflow_checks) == 22
for item in receipt['musicWorkflows']:
    assert sha(Path(item['path'])) == item['sha256'], 'Protected music workflow changed'
for item in receipt['protectedModels']:
    path = Path(item['path'])
    assert path.is_file() and path.stat().st_size == item['length']

core_path = HERE.parent / 'deployment-20261105/later-system-orchestration/resources/purge_core_12e6e461c9f36751f9e0e05252621325659cef212faa9ed68316a7d3c35234fd.py'
assert sha(core_path) == '12e6e461c9f36751f9e0e05252621325659cef212faa9ed68316a7d3c35234fd'
spec = importlib.util.spec_from_file_location('retirement_registry_helpers', core_path)
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
manifest_path = BENCH / 'Model-manifest.json'
with core.exclusive_lock(manifest_path.with_name('Model-manifest.json.lock')):
    before = manifest_path.read_bytes()
    old_rows = json.loads(before.decode('utf-8-sig'))
    removed = [row for row in old_rows if str(Path(row['path']).resolve()).casefold() in deleted]
    remaining = [row for row in old_rows if str(Path(row['path']).resolve()).casefold() not in deleted]
    assert len(removed) == 4 and len(remaining) == 41
    assert all(Path(row['path']).is_file() and Path(row['path']).stat().st_size == row['size'] for row in remaining)
    (backup / 'Model-manifest.pre-registry-update.json').write_bytes(before)
    (backup / 'retired-model-registry-records.json').write_text(json.dumps(removed, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    assert manifest_path.read_bytes() == before, 'Registry changed concurrently'
    core.atomic_json(manifest_path, remaining)

readme_path = BENCH / 'README.txt'
readme_before = readme_path.read_bytes()
readme = readme_before.decode('utf-8-sig')
replacements = {
    '05-文字生成有声视频（H3）：文字生成带声音的视频，可同时描述镜头、动作、对白和环境声。': '05、06、09旧H3量化入口已归档。文字有声视频使用17，图片有声视频使用18或25。',
    '06-有声视频草稿（H3）：H3 小尺寸预览，适合先验证提示词，再增加尺寸和时长。': '',
    '09-图片变有声视频（H3）：上传图片生成带声音的视频，已预选本次生成的机器人示例。': '',
    '视频优先试 03 或 06，再尝试较大的工作流。': '视频草稿可以使用03，H3有声视频使用17、18或25。',
    '当前登记共45个资产': '新增LoRA后的该阶段曾登记45个资产'
}
for old, new in replacements.items():
    readme = readme.replace(old, new)
notice = ('模型精简配置（2026-11-10）\n'
          '当前登记41个模型资产，保留22个工作流。旧05、06、09、11入口已归档。\n'
          '中文歌词歌曲使用07或13，纯音乐使用04或14。ACE歌曲、配乐模型及这些工作流均已保留。\n'
          '写实生图使用24，姿态与深度双控制使用26，H3有声视频使用17、18、19或25。\n\n')
readme = readme.replace('AI 创作工作台\n\n', 'AI 创作工作台\n\n' + notice, 1)
(backup / 'README.before-retirement.txt').write_bytes(readme_before)
atomic_bytes(readme_path, readme.encode('utf-8'))

guide_notice = ('2026-11-10精简更新\n'
                '当前保留22个工作流和41个登记模型。05、06、09、11已归档。中文ACE歌词歌曲使用07或13，纯音乐使用04或14。\n'
                '11的写实生图功能请使用24。H3视频使用17、18、19或25。下方历史验收参数按各自原验收批次阅读。\n\n')
changed_guides = []
for name in ('Unified-Creative-Models-guide.txt', '质量模型使用指南.txt'):
    path = BENCH / name
    if path.is_file():
        data = path.read_bytes()
        (backup / (name + '.before')).write_bytes(data)
        atomic_bytes(path, (guide_notice + data.decode('utf-8-sig')).encode('utf-8'))
        changed_guides.append(str(path))

result = {'status': 'configured_after_authorized_model_retirement', 'utc': datetime.now(timezone.utc).isoformat(),
          'deleted_model_and_backup_files': 7, 'removed_registry_entries': len(removed), 'registered_models': len(remaining),
          'active_workflows': len(workflow_checks), 'all_surviving_model_references_present': True,
          'music_workflow_bytes_preserved': receipt['musicWorkflows'], 'protected_model_presence_checked': len(receipt['protectedModels']),
          'archived_workflows': receipt['archivedWorkflows'], 'archive_directory': str(backup),
          'workflow_checks': workflow_checks, 'manifest_sha256': sha(manifest_path),
          'updated_guides': [str(readme_path), *changed_guides], 'GPU_generation_tests': 'not_run'}
out = HERE / 'model-retirement-configuration.json'
with out.open('x', encoding='utf-8') as stream:
    json.dump(result, stream, ensure_ascii=False, indent=2)
    stream.write('\n')
print(json.dumps({key: result[key] for key in ('status', 'deleted_model_and_backup_files', 'removed_registry_entries', 'registered_models', 'active_workflows', 'all_surviving_model_references_present', 'archive_directory', 'GPU_generation_tests')}, ensure_ascii=True))
