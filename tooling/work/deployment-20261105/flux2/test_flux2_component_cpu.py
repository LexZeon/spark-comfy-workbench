"""Six CPU-only fixtures: temporary files only; no network, Comfy POST or weights."""
import importlib.util, tempfile, pathlib, sys, types, json, hashlib, argparse
from datetime import datetime, timezone
ROOT=pathlib.Path(__file__).resolve().parents[3]
def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path); result=importlib.util.module_from_spec(spec); spec.loader.exec_module(result);return result
f=module('flux_component',ROOT/'integrate_flux2_dev.py');b=module('purge_backend',ROOT/'purge_and_align_encoders.py')
checks=[]
with tempfile.TemporaryDirectory(prefix='flux2-cpu-') as tmp:
    root=pathlib.Path(tmp);comfy=root/'ComfyUI';comfy.mkdir();state=root/'state.json';work=root/'work'
    state.write_text(json.dumps({'status':'generation_passed','keep':37,'tasks':{'flux2_dev':{'old':True}}}))
    d=f.Flux2Deploy(b,comfy,state,work,root/'cache')
    api,ui=d.workflow();assert api['8']['class_type']=='EmptyFlux2LatentImage' and api['2']['inputs']['type']=='flux2'
    assert api['7']['inputs']['steps']==50 and len(ui['links'])==sum(isinstance(v,list) for x in api.values() for v in x['inputs'].values())
    assert next(x for x in ui['nodes'] if x['id']==13)['outputs'][0]['type']=='IMAGE';checks.append('native_ui_api_links')
    d.execute=True;d.run_id='fixture';d.event('blocked_authorization',message='fixture');loaded=json.loads(state.read_text());assert loaded['status']=='generation_passed' and loaded['keep']==37 and loaded['tasks']['flux2_dev']['old'];checks.append('state_deep_merge_preserves_generation_passed')
    src=root/'source';src.write_bytes(b'original-bytes');sha=hashlib.sha256(src.read_bytes()).hexdigest();dst=root/'models'/'new.safetensors'
    assert d.install_bytes(src,dst,sha,14)=='installed_verified';assert d.install_bytes(src,dst,sha,14)=='reused_verified'
    try:d.install_bytes(src,dst,'0'*64,14);raise AssertionError('conflict not blocked')
    except f.FluxBlocked as e:assert e.status=='blocked_conflict'
    checks.append('atomic_copy_sha_and_conflict')
    metadata={'sha':d.PINNED_REVISION,'siblings':[dict(rfilename=n,size=r['size'],lfs=r) for n,r in d.PINNED_ARTIFACTS.items()]}
    official=d.official(types.SimpleNamespace(model_info=lambda *a,**k:metadata),d.PINNED_REVISION)
    assert [x['remote_path'] for x in official]==['flux2-dev.safetensors','ae.safetensors'];checks.append('pinned_allowlist_metadata')
    d2=f.Flux2Deploy(b,comfy,None,root/'readonly',root/'cache');d2.encoders=lambda _: {'mistral3_small':{'path':str(root/'encoder'),'source':str(root/'encoder'),'sha256':'0'*64,'size':1}}
    d2.local_receipt=lambda _:None;d2.official=lambda *a:official
    def forbidden(*a,**k):raise AssertionError('download prohibited in audit')
    sys.modules['huggingface_hub']=types.SimpleNamespace(HfApi=lambda **k:object(),get_token=lambda:None,hf_hub_download=forbidden,hf_hub_url=forbidden,get_hf_file_metadata=forbidden)
    result=d2.run();assert result['status']=='blocked_authorization' and result['mutation_performed'] is False and not (root/'readonly').exists();checks.append('audit_no_write_no_download')
    parser=argparse.ArgumentParser();parser.add_argument('--execute',action='store_true');parser.add_argument('--state');f.add_flux2_arguments(parser);assert f.dispatch_flux2(parser.parse_args([]),b) is None;checks.append('cli_import_has_no_execution')
receipt={'status':'passed','time_utc':datetime.now(timezone.utc).isoformat(),'component_path':str(ROOT/'integrate_flux2_dev.py'),'component_sha256':hashlib.sha256((ROOT/'integrate_flux2_dev.py').read_bytes()).hexdigest(),'tests_path':str(pathlib.Path(__file__).resolve()),'tests_sha256':hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest(),'checks':checks,'count':len(checks),'network_calls':0,'gpu_jobs':0,'live_asset_mutations':0,'fixture_cleanup':'TemporaryDirectory removed after checks'}
print(json.dumps({'count': len(checks), 'checks': checks}))
