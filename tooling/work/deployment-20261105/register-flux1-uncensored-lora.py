"""Register the exact downloaded LoRA without applying it to any workflow."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

import hashlib
import importlib.util
import json
from pathlib import Path
from datetime import datetime, timezone
from urllib.request import build_opener, ProxyHandler

ROOT = Path(__file__).resolve().parent
BENCH = Path(str(_spark_root / 'Creative-Workbench'))
manifest_path = BENCH / 'Model-manifest.json'
result = json.loads((ROOT / 'flux1-uncensored-lora-download-result.json').read_text(encoding='utf-8-sig'))
assert result['status'] == 'downloaded_verified'
target = Path(result['path'])
assert target.stat().st_size == result['size'] == 39763904
assert hashlib.sha256(target.read_bytes()).hexdigest() == result['sha256'] == '02edc4e776a347934f54115ec28f82c7e1f34d5de40a6ede596c5a0969a54b5b'
with build_opener(ProxyHandler({})).open('http://127.0.0.1:8188/models/loras', timeout=15) as stream:
    indexed = json.load(stream)
assert isinstance(indexed, list) and target.name in indexed, 'Live ComfyUI model index did not expose the new LoRA'
core_path = ROOT / 'later-system-orchestration/resources/purge_core_12e6e461c9f36751f9e0e05252621325659cef212faa9ed68316a7d3c35234fd.py'
assert hashlib.sha256(core_path.read_bytes()).hexdigest() == '12e6e461c9f36751f9e0e05252621325659cef212faa9ed68316a7d3c35234fd'
spec = importlib.util.spec_from_file_location('verified_registry_helpers', core_path)
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
with core.exclusive_lock(manifest_path.with_name(manifest_path.name + '.lock')):
    original = manifest_path.read_bytes()
    rows = json.loads(original.decode('utf-8-sig'))
    matches = [r for r in rows if Path(r['path']) == target]
    assert len(matches) <= 1
    if matches:
        assert matches[0]['sha256'] == result['sha256'] and matches[0]['size'] == result['size']
        backup = None
    else:
        backup = ROOT / 'Model-manifest.before-flux1-uncensored-lora.json'
        with backup.open('xb') as stream:
            stream.write(original)
        row = {key: result[key] for key in ('path', 'size', 'sha256', 'repo', 'revision', 'remote_path', 'status', 'base_model', 'tags')}
        row.update(category='loras', format='safetensors', model_family='FLUX.1-dev',
                   declared_variant='uncensored', variant_independently_verified=False,
                   tensor_count=result['header']['tensor_count'], dtype_counts=result['header']['dtype_counts'],
                   GPU_validation='not_run', workflow_bindings=[],
                   FLUX2_workflow_binding='not_compatible_not_bound',
                   comfyui_live_index_verified=True,
                   verification_receipt=str(ROOT / 'flux1-uncensored-lora-download-result.json'))
        updated = rows + [row]
        assert updated[:-1] == rows and manifest_path.read_bytes() == original
        core.atomic_json(manifest_path, updated)
        rows = updated
receipt = {'status': 'downloaded_verified_and_live_indexed', 'created_utc': datetime.now(timezone.utc).isoformat(),
           'path': str(target), 'size': result['size'], 'sha256': result['sha256'],
           'base_model': result['base_model'], 'GPU_validation': 'not_run', 'workflow_bindings': [],
           'live_model_index': 'http://127.0.0.1:8188/models/loras',
           'model_count': len(rows), 'manifest': str(manifest_path),
           'manifest_sha256': hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
           'original_manifest_backup': str(backup) if backup else None,
           'custom_tag_scope': 'Workbench asset registry; native ComfyUI indexes the unchanged safetensors filename',
           'service_changes': 0, 'existing_model_weights_changed': 0}
output = ROOT / 'flux1-uncensored-lora-registration.json'
with output.open('x', encoding='utf-8') as stream:
    json.dump(receipt, stream, ensure_ascii=False, indent=2)
    stream.write('\n')
print(json.dumps(receipt, ensure_ascii=True))
print(f'SUCCESS: {target.name} deployed to models\\loras\\ — {result["size"]:,} bytes')
