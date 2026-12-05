"""Versioned dynamic26 installer/publisher; old f53 module/artifacts stay intact.

No import I/O. Default plan never downloads/installs/publishes. A new reviewed
adapter is additive; all31 upstream JLC files, weights and graph quality settings
retain their pinned original bytes. No service/GPU operations are performed here.
"""
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import shutil
import types
import uuid

HERE=Path(__file__).resolve().parent
BASE_SHA='f53fcbfb6fb3923c0761da4efbcbf787598a8a2ebe067df433db2fb79f7a02a6'
NODE_SHA='4cba097c4934fb4013a0c6f712757e35aa25376187b94ecd4bfc77e2c241664d'
CONTRACT_SHA='c0786646b30c3424204bbbe9e1ff6fe8cbe88b641c7a53f8a9f32671fd5ca929'
PREVIOUS_UI_SHA='a001f76ddc6deb4fd4d0a14097a615123426c33af4897277430c06ce2a42c27e'
NODE_CLASS='SparkAIJLCFlux2DynamicAdapter'
def need(value,message):
 if not value:raise ValueError(message)
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def ref(path,expected=None):
 path=Path(path).resolve();digest=sha(path);need(expected is None or digest==expected,'Reviewed artifact changed: '+str(path));return {'path':str(path),'sha256':digest}
def load_base(work):
 path=Path(work)/'deploy_union26.py';ref(path,BASE_SHA);m=types.ModuleType('pinned_union26_f53');m.__file__=str(path);exec(compile(path.read_text(encoding='utf-8'),str(path),'exec'),m.__dict__);return m

class Union26DeployV2:
 def __init__(self,backend=None,*,comfy_root,work_dir=HERE,snapshot_dir=None,cache_dir=None,comfy_url='http://127.0.0.1:8188',withdrawal_receipt=None):
  self.module=load_base(work_dir);self.base=self.module.Union26Deploy(backend,comfy_root=comfy_root,work_dir=work_dir,snapshot_dir=snapshot_dir,cache_dir=cache_dir,comfy_url=comfy_url)
  self.contract_path=self.base.work/'dynamic-adapter-v1/26-contract-manifest.v2.json';self.node_source=self.base.work/'dynamic-adapter-v1/SparkAI_JLCFlux2DynamicAdapter/__init__.py';self.review=self.base.work/'dynamic-adapter-v1/adapter-source-review.json'
  self.withdrawal=Path(withdrawal_receipt) if withdrawal_receipt else self.base.work.parent/'later-system-orchestration/review/failed26-ui-withdrawal.json'
  self.receipt=self.base.work/'deployment-receipt.v2.json'
 def __getattr__(self,name):return getattr(self.base,name)
 def contract(self):
  doc=read(ref(self.contract_path,CONTRACT_SHA)['path']);ref(doc['api'],doc['api_sha256']);ref(doc['ui'],doc['ui_sha256']);ref(self.node_source,NODE_SHA)
  need(doc.get('schema_version')==2 and doc['dynamic_adapter']['class_type']==NODE_CLASS and doc['dynamic_adapter']['node_id']=='19','Dynamic26 contract mismatch');return doc
 def plan(self):return {**self.base.plan(),'profile':'union26_dynamic_adapter_v1','dynamic_adapter':{'source':str(self.node_source),'sha256':NODE_SHA,'installation':'not_performed_by_plan'},'contract':str(self.contract_path),'contract_sha256':CONTRACT_SHA,'runtime':'unknown_until_real_new26_success'}
 def adapter_installed(self):
  target=self.comfy/'custom_nodes/SparkAI_JLCFlux2DynamicAdapter';path=target/'__init__.py'
  need(target.is_dir() and not target.is_symlink() and path.is_file() and not path.is_symlink(),'Reviewed dynamic adapter has not been installed')
  ref(path,NODE_SHA);extra=[p for p in target.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p!=path and p.suffix in {'.py','.js','.pyd','.dll','.so','.toml'}];need(not extra,'Unreviewed extra executable adapter code')
  return {'status':'installed_verified','installed_root':str(target),'path':str(path),'sha256':NODE_SHA,'source_review':ref(self.review),'upstream_JLC_changed':False,'runtime':'unknown_until_real_new26_success'}
 def install_dynamic_adapter(self,quiescent=False):
  self.base.queue_idle(quiescent);self.contract();review=read(self.review);need(review.get('status')=='reviewed_staged_CPU_not_runtime' and review.get('node',{}).get('sha256')==NODE_SHA,'Reviewed adapter CPU/static evidence missing')
  target=self.comfy/'custom_nodes/SparkAI_JLCFlux2DynamicAdapter'
  if target.exists():return self.adapter_installed()
  target.parent.mkdir(parents=True,exist_ok=True);stage=target.with_name('.SparkAI_JLCFlux2DynamicAdapter.'+uuid.uuid4().hex+'.staging');stage.mkdir()
  with self.node_source.open('rb') as incoming,(stage/'__init__.py').open('xb') as outgoing:shutil.copyfileobj(incoming,outgoing);outgoing.flush();os.fsync(outgoing.fileno())
  ref(stage/'__init__.py',NODE_SHA);os.rename(stage,target);return self.adapter_installed()
 def install_extension(self,quiescent=False):
  result=self.base.install_extension(quiescent=quiescent);adapter=self.install_dynamic_adapter(quiescent=quiescent)
  return {**result,'dynamic_adapter':adapter}
 def schemas(self):
  info=self.base.schemas();need(NODE_CLASS in info,'Fresh backend has not loaded the reviewed dynamic adapter')
  node=info[NODE_CLASS];need(tuple(node.get('output',()))==('MODEL','CONDITIONING'),'Loaded adapter output schema differs');inputs=node['input']['required'];need(inputs.get('model',[None])[0]=='MODEL' and inputs.get('conditioning',[None])[0]=='CONDITIONING','Loaded adapter input schema differs');self.adapter_installed();return info
 def withdrawal_proof(self,target):
  doc=read(self.withdrawal);need(doc.get('status')=='unverified_failed26_UI_withdrawn_pending_memory_fix' and doc.get('original_sha256')==PREVIOUS_UI_SHA and doc.get('API_source_and_failed_history_preserved') is True,'Actual failed26 withdrawal receipt required')
  need(Path(doc['original_live_path']).resolve()==target.resolve(),'Withdrawal refers to a different workflow');backup=Path(doc['backup']);need(backup.is_file() and not backup.is_symlink(),'Failed26 backup missing');ref(backup,PREVIOUS_UI_SHA)
  return {'receipt':ref(self.withdrawal),'backup':ref(backup,PREVIOUS_UI_SHA)}
 def publish_ui(self,source,target,expected):
  source,target=Path(source),Path(target);ref(source,expected)
  if target.exists() and not target.is_symlink() and self.sha(target)==expected:return {'path':str(target),'sha256':expected,'status':'verified_existing'}
  previous=self.withdrawal_proof(target)
  if not target.exists():status=self.base.publish_file(source,target,expected)
  else:
   need(target.is_file() and not target.is_symlink() and self.sha(target)==PREVIOUS_UI_SHA,'Existing user26 differs from both reviewed versions; preserve it')
   before=target.stat();stage=target.with_name('.'+target.name+'.'+uuid.uuid4().hex+'.new')
   with source.open('rb') as incoming,stage.open('xb') as outgoing:shutil.copyfileobj(incoming,outgoing);outgoing.flush();os.fsync(outgoing.fileno())
   ref(stage,expected);current=target.stat();need((before.st_ino,before.st_size,before.st_mtime_ns)==(current.st_ino,current.st_size,current.st_mtime_ns) and self.sha(target)==PREVIOUS_UI_SHA,'User26 changed before atomic replacement')
   os.replace(stage,target);ref(target,expected);status='replaced_exact_failed_UI_with_backup'
  return {'path':str(target),'sha256':expected,'status':status,'previous_failed_UI':previous}
 def publish(self,quiescent=False):
  self.base.queue_idle(quiescent);self.schemas();self.base.validate_base(full=True);self.module.inspect_header(self.model);need(self.sha(self.model)==self.module.ASSET['sha256'],'Union changed before new26 publication')
  self.base.install_extension(quiescent=quiescent);self.adapter_installed();contract=self.contract()
  target_ui=self.comfy/'user/default/workflows/SparkAI'/Path(contract['ui']).name
  if target_ui.exists():need(not target_ui.is_symlink() and self.sha(target_ui) in {PREVIOUS_UI_SHA,contract['ui_sha256']},'User26 has edits; no overwrite')
  else:self.withdrawal_proof(target_ui)
  destinations=[(Path(r['path']),self.comfy/'input'/r['filename'],r['sha256']) for r in contract['maps']]
  destinations.append((Path(contract['api']),self.work/'published/v2/26-FLUX2Union-PoseDepth-Dynamic.api.json',contract['api_sha256']))
  for source,target,digest in destinations:
   ref(source,digest)
   if target.exists():need(not target.is_symlink() and self.sha(target)==digest,'Existing dynamic26 input/API differs; preserve it')
  self.base.queue_idle(quiescent)
  records=[{'path':str(target),'sha256':digest,'status':self.base.publish_file(source,target,digest)} for source,target,digest in destinations]
  ui=self.publish_ui(contract['ui'],target_ui,contract['ui_sha256'])
  return {'status':'published_not_generated','api':records[-1]['path'],'api_sha256':contract['api_sha256'],'ui':ui['path'],'ui_sha256':contract['ui_sha256'],'maps':records[:2],'source_contract_manifest':str(self.contract_path),'source_contract_sha256':CONTRACT_SHA,'artifacts':records+[ui],'static_node_schemas_verified':True,'profile':'union26_dynamic_adapter_v1','runtime':'unknown_not_executed'}
 def run(self,*,execute=False,publish=False,quiescent=False):
  if not execute:return self.plan()
  lock=self.base.host('exclusive_lock') or self.module.local_lock
  with lock(self.work/'union26-deploy-v2.lock'):
   self.base.queue_idle(quiescent);self.base.validate_base(full=True);model=self.base.acquire_model();extension=self.install_extension(quiescent=quiescent);adapter=self.adapter_installed()
   result={'task':'union26','status':'installed_not_generated','profile':'union26_dynamic_adapter_v1','planned_only':False,'file_installation_verified':True,'model':model,'extension':extension,'dynamic_adapter':adapter,'runtime':'unknown_not_executed','GPU_submissions':0,'base24_preserved':True,'services_controlled':False,'previous_installation_receipt':ref(self.work/'deployment-receipt.json')}
   if publish:result['workflow']=self.publish(quiescent=quiescent)
   self.module.atomic_json(self.receipt,result);return result
