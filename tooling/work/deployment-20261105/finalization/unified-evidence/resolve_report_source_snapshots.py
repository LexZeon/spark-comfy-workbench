"""Resolve pre-commit provenance references to their exact retained snapshots.

The final verifier checked the live registry before committing its new rows.
This creates a byte-verified historical-path resolution supplement; it changes
no authoritative report, registry, weights, runtime result or validation flag.
"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
state = json.loads((ROOT / 'later-system-orchestration/phase2-state.json').read_text(encoding='utf-8-sig'))
final = state['phases']['finalize']
assert final['status'] == 'generation_passed'
report_path = Path(final['report']['path'])
sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
assert sha(report_path) == final['report']['sha256']
report = json.loads(report_path.read_text(encoding='utf-8'))
backup_root = Path(final['metadata']['backup_directory'])
snapshots = {}
for path in backup_root.glob('*.before'):
    assert path.is_file() and path.stat().st_size <= 64 * 1024**2
    snapshots[sha(path)] = path
refs = {}
def visit(value):
    if isinstance(value, dict):
        if isinstance(value.get('path'), str) and isinstance(value.get('sha256'), str):
            refs[(value['path'], value['sha256'])] = value
        for child in value.values():
            visit(child)
    elif isinstance(value, list):
        for child in value:
            visit(child)
visit(report)
verified = []
resolved = []
large = []
for (name, expected), row in refs.items():
    path = Path(name)
    assert path.is_absolute() and path.is_file(), f'Missing referenced file: {path}'
    if path.stat().st_size > 64 * 1024**2:
        large.append({'path': name, 'sha256': expected, 'scope': 'full SHA already checked by the authoritative final verifier; not repeated by this metadata-only supplement'})
        continue
    observed = sha(path)
    if observed == expected:
        verified.append({'path': name, 'sha256': expected})
        continue
    snapshot = snapshots.get(expected)
    assert snapshot is not None, f'Unexpected changed reference with no exact retained snapshot: {path}'
    assert path.name in {'Model-manifest.json', 'LTX-validation-state.json'}, 'Only actual committed registry references may resolve through the retained before-files'
    assert snapshot.name == path.name + '.before' and sha(snapshot) == expected
    resolved.append({'original_reference_path': name, 'expected_historical_sha256': expected, 'immutable_snapshot': {'path': str(snapshot), 'sha256': expected, 'size': snapshot.stat().st_size}, 'current_registry_sha256': observed, 'reason': 'Registry intentionally updated after successful report validation; the original bytes remain in the commit backup.'})
assert resolved, 'No provenance snapshot mapping is needed'
receipt = {'status': 'exact_historical_provenance_snapshots_resolved', 'created_utc': datetime.now(timezone.utc).isoformat(), 'authoritative_report': final['report'], 'metadata_commit_backup': str(backup_root), 'resolutions': resolved, 'other_small_references_verified': len(verified), 'large_references': large, 'authoritative_report_changed': False, 'weights_or_runtime_results_changed': False, 'new_generation_or_validation_flags': False}
receipt_path = ROOT / 'Unified-source-snapshot-resolution.json'
with receipt_path.open('x', encoding='utf-8') as stream:
    json.dump(receipt, stream, ensure_ascii=False, indent=2)
    stream.write('\n')
section = '\n9. 登记提交后的历史来源快照解析\n权威报告在登记写入前检查来源清单。提交新登记后，该可变清单的当前SHA随实际更新而变化；以下保留快照与报告中所用原字节完全一致。权威报告和所有权重、运行证据均未修改。\n'
for item in resolved:
    section += f"原来源路径：{item['original_reference_path']}\n报告中的历史SHA256：{item['expected_historical_sha256']}\n可重验原始快照：{item['immutable_snapshot']['path']}\n快照SHA256：{item['immutable_snapshot']['sha256']}\n提交后的当前登记SHA256：{item['current_registry_sha256']}\n"
section += f'解析收据：{receipt_path}\n解析收据SHA256：{sha(receipt_path)}\n另有{len(verified)}条小型文件引用已逐一重新校验；大权重使用权威报告中刚完成的完整SHA结果，本补充不声称再次重读它们。\n'
original_txt = report_path.with_suffix('.txt')
final_txt = report_path.with_name(report_path.stem + '-final.txt')
with final_txt.open('x', encoding='utf-8') as stream:
    stream.write(original_txt.read_text(encoding='utf-8'))
    stream.write(section)
print(section)
print(json.dumps({'status': receipt['status'], 'resolution_receipt': {'path': str(receipt_path), 'sha256': sha(receipt_path)}, 'final_text_report': {'path': str(final_txt), 'sha256': sha(final_txt)}, 'other_small_references_verified': len(verified), 'resolved_references': len(resolved)}, ensure_ascii=False))
