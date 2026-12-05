#!/usr/bin/env python3
"""Workspace-bound phase2 entrypoint candidate; default is a read-only plan.

Uses SHA-pinned local modules/resources, not a portable or dependency-free bundle.
No acquisition, swap, service/GPU action, state or registry write occurs on import.
Execution is deferred until the real phase1 completion and pacing evidence pass.
Runs save actual proofs, then stop for genuine operator view receipts; this code
never invents a reviewer, source identity, model result or completed runtime.
"""
from __future__ import annotations
import argparse
import ctypes
from contextlib import ExitStack
from datetime import datetime,timezone
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import time
import types
import urllib.error
import urllib.request
import uuid

HERE=Path(__file__).resolve().parent
WORKSPACE=HERE.parents[2]
CORE_SHA='12e6e461c9f36751f9e0e05252621325659cef212faa9ed68316a7d3c35234fd'
PINS={
 'core':('later-system-orchestration/resources/purge_core_'+CORE_SHA+'.py',CORE_SHA),
 'gemma':('later-encoder-expansion/gemma_integration_candidate_v2.py','d8cb6482ba7b2b34ac96122df5394b0ae41c4ee9f3ec32d9de90e6fc8dff279b'),
 'converter':('later-encoder-expansion/create_gemma_encoder.pending.py','fa5706d489ff0504e923fea0e36d83c506fba5a753e461189b999cd120bcd611'),
 'union':('later-controlnet-union/deploy_union26_v2.py','d4899941aa7fc77f93bd84d6caedfcc97a0d4aabd6fb329dc27302bdd33b0e7e'),
 'report':('finalization/unified-evidence/unified_completion_v3.py','c6f667a81472ac5e2fd5962045e372d01af2915aa964d3100d82f27d59a255a0'),
 'runner':('run_prompt.py','f45b7f52055b81a32e64d422d93ef2919a093bdf71f1ece5110e689bfb2ae116'),
 'pacing':('finalization/h3-pacing-v2/audit_pacing_runtime.py','12a5aac945c3ace4bb5aa732d8de75762c439535b918d43dcb9dd0e4b2eea76a'),
 'assembler':('later-system-orchestration/assemble_unified_evidence_v3.py','e2fd91d041a3b4274332805c5466db32fa2094d0bbf27b634c7777067e3bfdac'),
}
OFFLINE={**{k:'1' for k in ('HF_HUB_OFFLINE','TRANSFORMERS_OFFLINE','HF_DATASETS_OFFLINE','HF_HUB_DISABLE_TELEMETRY')},**{k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')},'NO_PROXY':'127.0.0.1,localhost,::1'}
UTF8_CHILD_ENV={'PYTHONUTF8':'1','PYTHONIOENCODING':'utf-8'}
STARTUP_MUTEX_NAME=r'Local\SparkAI-ComfyUI-8188-Startup-v1'
PROFILE='union26_dynamic_adapter_v1'
ADAPTER_SHA='4cba097c4934fb4013a0c6f712757e35aa25376187b94ecd4bfc77e2c241664d'
CONTRACT26='later-controlnet-union/dynamic-adapter-v1/26-contract-manifest.v2.json'
CONTRACT26_SHA='c0786646b30c3424204bbbe9e1ff6fe8cbe88b641c7a53f8a9f32671fd5ca929'

class StartupMutex:
 """Shared Windows startup lease, never a process-killing or queue lock."""
 def __init__(self,timeout_ms=300000,kernel=None):self.timeout_ms=timeout_ms;self.kernel=kernel;self.handle=None;self.owned=False;self.record={'name':STARTUP_MUTEX_NAME}
 def __enter__(self):
  k=self.kernel or ctypes.WinDLL('kernel32',use_last_error=True);self.kernel=k
  k.CreateMutexW.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_wchar_p];k.CreateMutexW.restype=ctypes.c_void_p
  k.WaitForSingleObject.argtypes=[ctypes.c_void_p,ctypes.c_uint32];k.WaitForSingleObject.restype=ctypes.c_uint32
  k.ReleaseMutex.argtypes=[ctypes.c_void_p];k.ReleaseMutex.restype=ctypes.c_int;k.CloseHandle.argtypes=[ctypes.c_void_p];k.CloseHandle.restype=ctypes.c_int
  self.handle=k.CreateMutexW(None,False,STARTUP_MUTEX_NAME)
  if not self.handle:raise ctypes.WinError(ctypes.get_last_error())
  result=k.WaitForSingleObject(self.handle,self.timeout_ms)
  if result not in (0,0x80):
   k.CloseHandle(self.handle);self.handle=None
   if result==0x102:raise TimeoutError('Owned Comfy startup mutex stayed busy; no service touched')
   raise OSError('WaitForSingleObject failed: '+str(result))
  self.owned=True;self.record.update(wait_result=result,abandoned_owner_recovered=result==0x80,acquired_utc=utc());return self
 def __exit__(self,kind,value,traceback):
  released=True
  try:
   if self.owned:released=bool(self.kernel.ReleaseMutex(self.handle));self.owned=False
  finally:
   if self.handle:self.kernel.CloseHandle(self.handle);self.handle=None
  if not released:
   if kind is None:raise OSError('ReleaseMutex failed for '+STARTUP_MUTEX_NAME)
   logging_message='Startup mutex release failed while preserving original exception'
   print(logging_message,file=sys.stderr)

def need(value,message):
 if not value:raise ValueError(message)
def utc():return datetime.now(timezone.utc).isoformat()
def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def ref(path,expected=None):
 path=Path(path).resolve();value=digest(path);need(expected is None or value==expected,'Reviewed file changed: '+str(path));return {'path':str(path),'sha256':value}
def timestamp(value):return datetime.fromisoformat(value.replace('Z','+00:00')).timestamp()
def norm(value):return str(Path(value).resolve()).casefold()
def load_module(path,expected,name):
 ref(path,expected);module=types.ModuleType(name);module.__file__=str(Path(path).resolve())
 exec(compile(Path(path).read_text(encoding='utf-8'),module.__file__,'exec'),module.__dict__);return module
def atomic_bytes(path,data):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.tmp')
 with temp.open('xb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
 os.replace(temp,path)
def create_json(path,value):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 with path.open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2);stream.write('\n');stream.flush();os.fsync(stream.fileno())
 return ref(path)
def fixed_json(path,value):
 if Path(path).exists():need(read(path)==value,'Existing evidence differs; preserve it for review');return ref(path)
 return create_json(path,value)

def normalized_telemetry(api,result,raw,raw_reference):
 """Preserve raw telemetry; derive only an absent false guard flag from success."""
 status=result.get('status',{});frozen=result.get('prompt',[])
 need(status.get('completed') is True and status.get('status_str')=='success' and len(frozen)>2 and frozen[2]==api,'Cannot normalize telemetry without exact-API complete success')
 ref(raw_reference['path'],raw_reference['sha256']);need(read(raw_reference['path'])==raw,'Raw telemetry object differs from its pinned source file')
 need(raw.get('prompt_id')==frozen[1] and not raw.get('guard_interrupted') and not raw.get('guard_reasons'),'Never clear a true/ambiguous guard or timeout')
 need('timed_out' not in raw or raw['timed_out'] is False,'Existing timeout value must be exactly false')
 need(not any(event in {'execution_error','execution_interrupted'} for event,_ in status.get('messages',[])),'Interrupted/error result cannot derive clean telemetry')
 need('guard_interrupted' not in raw or raw['guard_interrupted'] is False,'Existing guard value must be exactly false')
 return {**raw,'guard_interrupted':False,'raw_telemetry':raw_reference,'normalization_basis':'Exact success for the same API/prompt; no execution error/interruption/timeout/guard reasons. Missing guard flag is derived, raw bytes preserved.','derived_fields':['guard_interrupted'] if 'guard_interrupted' not in raw else []}

def control_runtime_facts(text):
 """Actual scoped diagnostics, not proof of individual control adherence."""
 checks={'dense_checkpoint':'Detected dense ControlNet checkpoint representation.' in text,
 'BF16_side_materialized':bool(re.search(r'Lazily materialized compact side model: [^\n]*dtype=torch\.bfloat16\.',text)),
 'two_active_branches':'Explicit non-recursive composition prepared: 2 configured branches, 2 active,' in text,
 'two_branch_injection':bool(re.search(r'Non-recursive composed residual injection confirmed at double blocks [^\n]*from 2 branches[^\n]*combined dtype=torch\.bfloat16',text))}
 need(all(checks.values()),'Actual26 scoped dense/BF16/two-branch diagnostics incomplete: '+json.dumps(checks))
 events=[]
 for line in text.splitlines():
  line=re.sub(r'\x1b\[[0-9;]*m','',line)
  if '[SparkAI JLC DynamicAdapter] ' in line:events.append(json.loads(line.split('[SparkAI JLC DynamicAdapter] ',1)[1].strip()))
 need(len(events)==1,'Actual26 must contain exactly one dynamic adapter attachment')
 event=events[0];need(event.get('event')=='attached' and event.get('adapter_version')==1 and event.get('node_source_sha256')==ADAPTER_SHA and event.get('wrapper_source_sha256')=='7b37558ba5ace662dc633e21a792024b6a1f281eb93ed2e2eee32851e583ccbe','Dynamic adapter source/version binding differs')
 need(all(event.get(k) is True for k in ('shared_base_model','dynamic','original_control_unchanged','copied_control_hook_migrated','stateless_wrapper')) and event.get('cond_has_hooks') is False,'Dynamic adapter did not retain the reviewed shared, isolated dynamic route')
 need(type(event.get('known_hooks_removed')) is int and event['known_hooks_removed']==1 and type(event.get('control_branches')) is int and event['control_branches']==2 and type(event.get('injection_wrappers')) is int and event['injection_wrappers']==1,'Dynamic adapter hook/branch/wrapper counts differ')
 return {**checks,'status':'actual_dual_branch_diagnostics_verified','dynamic_adapter':{**event,'status':'actual_dynamic_shared_base_adapter_verified'},'individual_pose_depth_adherence':'not_independently_measured','every_intermediate_BF16_claim':False}

def file_end(path):
 with Path(path).open('rb') as stream:return stream.seek(0,2)

def metadata_documents(manifest,state,bundle,report,report_reference,gemma_state,union_receipt,comfy):
 """Pure proposal: one Gemma row +one Union row; preserve all unrelated data."""
 need(report.get('status')=='generation_passed' and report.get('new_encoder_swaps')==3,'Only actual unified verification can update metadata')
 comfy=Path(comfy);gemma_path=comfy/'models/text_encoders/gemma_3_12B_it.safetensors';union_path=comfy/'models/controlnet/FLUX.2-dev-Fun-Controlnet-Union-2602.safetensors'
 gids=[i for i,row in enumerate(manifest) if norm(row['path'])==norm(gemma_path)];uids=[i for i,row in enumerate(manifest) if norm(row['path'])==norm(union_path)]
 need(len(gids)==1 and len(uids)<=1,'Gemma/Union registry identity missing or duplicate')
 aid=bundle['encoder_swaps']['gemma3']['asset_id'];asset=report['assets'][aid];original=manifest[gids[0]];record=report['actual_encoder_swaps']['gemma3']
 need(norm(asset['path'])==norm(gemma_path) and norm(union_receipt['model']['path'])==norm(union_path),'Validated report targets different canonical assets')
 source=bundle['assets'][aid];base=original if original.get('sha256')==asset['original_backup']['sha256'] else original.get('original_registry_record')
 need(base and base.get('sha256')==asset['original_backup']['sha256'],'Original Gemma registration provenance missing')
 replacement={**original,'path':str(gemma_path),'size':asset['size'],'sha256':asset['sha256'],'status':'verified_existing','repo':source['repo'],'revision':source['revision'],'remote_path':source['remote_path'],'declared_variant':'abliterated','variant_independently_verified':False,'original_registry_record':base,'original_baseline':asset['original_backup'],'source_manifest':gemma_state['source']['manifest'],'swap_record_id':record['record_id'],'runtime':report['workflows']['23'],'unified_report':report_reference}
 rows=list(manifest);rows[gids[0]]=replacement;control={**union_receipt['model'],'path':str(union_path),'runtime':report['workflows']['26'],'unified_report':report_reference}
 if uids:rows[uids[0]]=control
 else:rows.append(control)
 changed={norm(gemma_path),norm(union_path)};before=[r for r in manifest if norm(r['path']) not in changed];after=[r for r in rows if norm(r['path']) not in changed];need(before==after,'Unrelated model records would change')
 tasks=dict(state.get('tasks',{}));tasks.update(gemma3_ltx=gemma_state,control26={'status':'generation_passed','deployment':report['control26'],'runtime':report['workflows']['26'],'report':report_reference},creative_unified={'status':'generation_passed','report':report_reference},encoder_alignment={'status':'generation_passed','actual_swaps':list(report['actual_encoder_swaps'].values()),'records_by_role':report['actual_encoder_swaps'],'new_encoder_swaps':3,'academic_UMT5_swap_performed':False,'neutralization':'author declarations; not independently proven','report':report_reference},wan_umt5_retained={'status':'retained_native_pretrained_base','actual_swaps':[],'physical_swap_performed':False})
 return rows,{**state,'tasks':tasks},{'model_count':len(rows),'unrelated_model_rows_preserved':len(before),'allowed_task_keys':['gemma3_ltx','control26','creative_unified','encoder_alignment','wan_umt5_retained']}

class SystemOps:
 """Actual operations are isolated for CPU fixtures; never kill by process name."""
 def now(self):return time.time()
 def sleep(self,seconds):time.sleep(seconds)
 def listener(self):
  import psutil
  rows=[c.pid for c in psutil.net_connections(kind='tcp') if c.status=='LISTEN' and c.laddr.port==8188 and c.laddr.ip in {'127.0.0.1','::1'}]
  need(len(set(rows))<=1,'Ambiguous8188 listeners');return rows[0] if rows else None
 def process(self,pid):
  import psutil
  p=psutil.Process(pid);return {'pid':pid,'create_time':p.create_time(),'exe':p.exe(),'cwd':p.cwd(),'argv':p.cmdline()}
 def terminate(self,pid,created):
  import psutil
  p=psutil.Process(pid);need(abs(p.create_time()-created)<.01,'PID identity changed before termination');p.terminate();p.wait(timeout=15)
 def descendant(self,pid,parent):
  import psutil
  return pid==parent or parent in [p.pid for p in psutil.Process(pid).parents()]
 def popen(self,command,**kwargs):return subprocess.Popen(command,**kwargs)
 def startup_mutex(self):return StartupMutex()
 def request(self,path,payload=None,timeout=15):
  need(path.startswith('/') and '://' not in path,'Only local API endpoint paths accepted')
  data=None if payload is None else json.dumps(payload).encode('utf-8')
  request=urllib.request.Request('http://127.0.0.1:8188'+path,data=data,headers={'Content-Type':'application/json'})
  with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=timeout) as response:
   need(200<=response.status<300,'Local API returned a non-success HTTP status: '+str(response.status));body=response.read()
   return {} if not body else json.loads(body.decode('utf-8'))

class OwnedService:
 def __init__(self,comfy,python,work,ops=None):self.comfy=Path(comfy).resolve();self.python=Path(python).resolve();self.work=Path(work);self.ops=ops or SystemOps()
 def identity(self,pid=None):
  pid=pid or self.ops.listener();need(pid is not None,'Owned8188 backend is not listening')
  need(self.ops.listener()==pid,'Listener changed');row=self.ops.process(pid);argv=row['argv']
  scripts=[Path(v) if Path(v).is_absolute() else Path(row['cwd'])/v for v in argv[1:] if Path(v).name.casefold()=='main.py']
  need(len(scripts)==1 and norm(scripts[0])==norm(self.comfy/'main.py') and norm(row['cwd'])==norm(self.comfy),'8188 process is not this exact Comfy script/cwd')
  need(argv and norm(argv[0])==norm(self.python),'8188 process was not launched through the reviewed creative Python')
  need(norm(row['exe']) in {norm(self.python),norm(sys.executable),norm(getattr(sys,'_base_executable',sys.executable))},'8188 executable identity is not the reviewed Python/venv base')
  def flag(name,value):return name in argv and argv.index(name)+1<len(argv) and argv[argv.index(name)+1]==value
  need(flag('--port','8188') and flag('--listen','127.0.0.1'),'Owned script uses unexpected listener arguments')
  return {**row,'argv_sha256':hashlib.sha256(json.dumps(argv).encode()).hexdigest()}
 def check_identity(self,expected):
  actual=self.identity(expected['pid']);need(abs(actual['create_time']-expected['create_time'])<.01 and actual['argv_sha256']==expected['argv_sha256'],'Owned backend identity changed');return actual
 def empty_queue(self,wait=3600):
  deadline=self.ops.now()+wait;samples=[]
  while True:
   queue=self.ops.request('/queue');sample={'observed_utc':datetime.fromtimestamp(self.ops.now(),timezone.utc).isoformat(),'running':len(queue.get('queue_running',[])),'pending':len(queue.get('queue_pending',[]))}
   if sample['running']==sample['pending']==0:
    samples.append(sample)
    if len(samples)>=2:return samples[-2:]
   else:samples=[]
   need(self.ops.now()<deadline,'User queue stayed busy; no job/process stopped');self.ops.sleep(1.)
 def stop_owned(self,queue_wait=3600):
  before=self.identity();samples=self.empty_queue(wait=queue_wait);self.check_identity(before)
  final=self.ops.request('/queue');need(not final.get('queue_running') and not final.get('queue_pending'),'New user job appeared; stop refused')
  self.ops.terminate(before['pid'],before['create_time'])
  need(self.ops.listener() is None,'8188 listener still present; no other process will be stopped')
  row={'status':'owned_backend_stopped_after_queue_idle','identity_verified_by_owner':True,'owned_script':str(self.comfy/'main.py'),'owned_pid':before['pid'],'owned_create_time':before['create_time'],'argv_sha256':before['argv_sha256'],'queue_snapshots':samples,'stopped_utc':datetime.fromtimestamp(self.ops.now(),timezone.utc).isoformat(),'other_processes_stopped':False}
  return create_json(self.work/('owner-stop-'+uuid.uuid4().hex+'.json'),row)
 def start_owned(self,stop_reference,swap_record_ids):
  with self.ops.startup_mutex() as guard:return self._start_owned_unlocked(stop_reference,swap_record_ids,startup_mutex=guard.record)
 def _start_owned_unlocked(self,stop_reference,swap_record_ids,startup_mutex=None):
  need(self.ops.listener() is None,'8188 occupied; unrelated listener will not be stopped/reused')
  self.work.mkdir(parents=True,exist_ok=True);run=uuid.uuid4().hex;out=self.work/('backend-'+run+'.stdout.log');err=self.work/('backend-'+run+'.stderr.log')
  argv=[str(self.python),'-u',str(self.comfy/'main.py'),'--listen','127.0.0.1','--port','8188','--disable-auto-launch','--use-pytorch-cross-attention','--vram-headroom','8','--disable-smart-memory']
  environment={**os.environ,**OFFLINE,**UTF8_CHILD_ENV};started=self.ops.now()
  with out.open('xb') as stdout,err.open('xb') as stderr:
   process=self.ops.popen(argv,cwd=str(self.comfy),env=environment,stdout=stdout,stderr=stderr,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0) if os.name=='nt' else 0)
  deadline=self.ops.now()+300
  while self.ops.now()<deadline:
   pid=self.ops.listener()
   if pid is not None:
    need(self.ops.descendant(pid,process.pid),'New listener is not the owned launched process tree')
    identity=self.identity(pid);need(identity['create_time']>=started-1,'Launched backend creation predates launch')
    try:ready=self.ops.request('/system_stats',timeout=2)
    except (OSError,urllib.error.URLError):ready={}
    if ready.get('system'):break
   need(process.poll() is None,'Owned backend exited; inspect its unique preserved logs');self.ops.sleep(1.)
  else:raise TimeoutError('Owned backend readiness timed out; no unrelated process touched')
  queue=self.ops.request('/queue');need(not queue.get('queue_running') and not queue.get('queue_pending'),'User queued a job during startup; wait before validation')
  row={'status':'fresh_owned_backend_started','identity_verified_by_owner':True,'owned_backend':True,'owned_script':str(self.comfy/'main.py'),'pid':pid,'create_time':identity['create_time'],'owner_stop':stop_reference,'queue_before_restart':{'running':0,'pending':0},'other_processes_stopped':False,'actual_backend_pid':pid,'actual_created_utc':datetime.fromtimestamp(identity['create_time'],timezone.utc).isoformat(),'child_environment_requested':{**OFFLINE,**UTF8_CHILD_ENV},'swap_record_ids':swap_record_ids,'argv':argv,'stdout_log':str(out),'stderr_log':str(err),'ownership':{'pid':pid,'create_time':identity['create_time'],'argv_sha256':identity['argv_sha256']}}
  row['startup_mutex']=startup_mutex
  return create_json(self.work/('fresh-launch-'+run+'.json'),row)

class Phase2Base:
 def __init__(self,config,*,workspace=WORKSPACE,ops=None):
  self.workspace=Path(workspace).resolve();self.root=self.workspace/'work/deployment-20261105';self.work=self.root/'later-system-orchestration';self.config=config;self.ops=ops or SystemOps()
  self.comfy=Path(config['comfy_root']).resolve();self.python=Path(config['creative_python']).resolve();self.modules={}
  self.service=OwnedService(self.comfy,self.python,self.work/'services',self.ops)
 def dependency(self,name):
  relative,expected=PINS[name];path=self.root/relative;ref(path,expected)
  if name not in self.modules:self.modules[name]=load_module(path,expected,'creative_phase2_'+name)
  return self.modules[name]
 def core(self):return self.dependency('core')
 def state(self):return read(self.work/'phase2-state.json') if (self.work/'phase2-state.json').is_file() else {'schema_version':1,'phases':{},'runs':{},'history':[]}
 def save(self,state):self.core().atomic_json(self.work/'phase2-state.json',state)
 def mark(self,key,value):
  state=self.state();state['phases'][key]=value;state['updated_utc']=utc();self.save(state);return value
 def gemma(self):
  return self.dependency('gemma').LaterGemmaIntegration(self.core(),comfy_root=self.comfy,work_dir=self.root/'later-encoder-expansion',backend_path=self.root/PINS['core'][0],backend_sha256=CORE_SHA,converter=self.root/PINS['converter'][0])
 def union(self):return self.dependency('union').Union26Deploy(self.core().__dict__,comfy_root=self.comfy,work_dir=self.root/'later-controlnet-union',snapshot_dir=self.root/'later-controlnet-union/JLC')
 def plan(self):
  dependencies={name:{'path':str(self.root/rel),'sha256':sha,'present':(self.root/rel).is_file(),'bytes_match':(self.root/rel).is_file() and digest(self.root/rel)==sha} for name,(rel,sha) in PINS.items()}
  return {'status':'plan_only_deferred','dependencies':dependencies,'phase1_gate_required':True,'physical_encoder_swaps_after_all_phases':3,'UMT5':'retained_native_pretrained_base; no swap','phases':['acquire','install','start','run','review','finalize'],'manual_view_gate':True,'workspace_bound':True,'portable':False,'GPU_submissions':0,'service_actions':0,'state_updates':0}
 def gate(self):
  need(self.config.get('template_only') is False,'Fill actual phase1 evidence before executing phase2')
  p=self.config['phase1_completion'];prior=self.gemma().host('sha256',Path(p['path']));need(prior==p['sha256'],'Phase1 report bytes changed')
  gate=self.dependency('gemma').gemma_completion_gate(p['path'],p['sha256'],self.comfy)
  report=read(p['path']);h3=report['workflows']['25'];pacing_doc=h3.get('pacing',{})
  if pacing_doc:
   need(pacing_doc.get('status')=='passed_runtime_v2_pacing_coverage','Phase1 pacing is incomplete')
   spec={'pacing_audit_helper':pacing_doc['auditor'],'pacing_audit_input':pacing_doc['evidence'],'pacing_audit':pacing_doc['proof']}
  else:spec=self.config['phase1_pacing']
  references={key:{'path':h3[key],'sha256':h3[key+'_sha256']} for key in ('api','result')};references['telemetry']=gate['workflows']['25']['telemetry']
  pacing=self.dependency('report').verify_canonical_pacing(spec,{'references':references})
  # A later service restart must never truncate the canonical proof's source.
  proof=read(spec['pacing_audit_input']['path']);log=Path(proof['scope']['source_log_path']).resolve()
  need(log.is_file() and not log.is_relative_to(self.comfy.parent/'creative-logs'),'Archive immutable phase1 raw-log source before later service lifecycle')
  if pacing_doc:ref(log,pacing_doc['archived_source_log']['sha256']);need(norm(log)==norm(pacing_doc['archived_source_log']['path']),'Phase1 archived-log reference differs')
  return {'status':'actual_phase1_verified','completion':gate,'pacing':pacing,'report':p}
 def scan(self):
  self.gate();core=self.core();hf=Path(os.environ.get('HF_HUB_CACHE',os.environ.get('HUGGINGFACE_HUB_CACHE',str(Path(os.environ.get('HF_HOME',Path.home()/'.cache/huggingface'))/'hub'))))
  defaults=[self.comfy/'models/text_encoders',self.comfy/'models/llm',self.comfy/'user/default/workflows',hf,self.python.parent.parent/'Lib/site-packages']
  roots=list(dict.fromkeys(Path(p).resolve() for p in self.config.get('scan_roots',defaults) if Path(p).is_dir()));need(roots,'No actual scan roots')
  rows,errors=core.inventory(roots,min(8,max(1,int(self.config.get('scan_workers',8)))))
  report={'status':'fresh_inventory_no_mutations','observed_utc':utc(),'roots':list(map(str,roots)),'assets':rows,'errors':errors,'alignment_inference':'unknown unless explicit source provenance; filenames/config hints do not prove censorship','workflow_refs_are_active_use':False,'all_mmap_users_detected':False,'new_swaps':0}
  name='inventory-'+uuid.uuid4().hex;reference=create_json(self.work/'scans'/(name+'.json'),report)
  lines=['GiB  Architecture  Storage dtypes  Workflow refs  Alignment  Path']
  for row in rows:lines.append(f"{row.get('size',0)/1024**3:.2f}  {row.get('architecture','unknown')}  {row.get('dtype_counts',{})}  {len(row.get('workflow_references',[]))}  unknown  {row['path']}")
  print('\n'.join(lines),flush=True);text=self.work/'scans'/(name+'.txt');atomic_bytes(text,('\n'.join(lines)+'\n').encode('utf-8'))
  return self.mark('scan',{'status':'fresh_inventory_saved','json':reference,'table':ref(text),'new_swaps':0})
 def acquired_source(self):
  manifest=self.root/'later-encoder-expansion/gemma-build/build-manifest.json';source=self.gemma().derived_source(manifest)
  need(self.core().sha256(Path(source['path']))==source['sha256'],'Derived Gemma full SHA differs; never redownload over an unverified existing source');return source
 def acquire(self):
  gate=self.gate();manifest=self.root/'later-encoder-expansion/gemma-build/build-manifest.json';gemma=self.gemma()
  if manifest.exists():source=self.acquired_source();status='verified_existing_source_reused'
  else:
   need(not gemma.pool.exists(),'Existing unverified isolated Gemma source requires inspection, not overwrite')
   gemma.acquire(self.config['phase1_completion']['path'],self.config['phase1_completion']['sha256'],execute=True);source=self.acquired_source();status='source_acquired_verified'
  union=self.union().acquire_model()
  return self.mark('acquire',{'status':status,'source':source,'union':union,'phase1':gate,'frozen_backend':ref(self.root/PINS['core'][0],CORE_SHA),'active_core_replaced':False})
 def copied_ledger(self):
  path=self.root/'later-encoder-expansion/gemma-swap-ledger.json';ledger=read(path)
  need(ledger.get('status')=='copied_verified_pending_runtime' and len(ledger.get('actual_swaps',[]))==1,'Existing Gemma ledger is not a verified completed copy')
  records=self.core().journal_registry(ledger['journal']['path']);record=ledger['actual_swaps'][0]
  need(any(r.get('record_id')==record['record_id'] and r.get('status')=='replaced' and r.get('source_sha256')==record['source_sha256'] for r in records),'Gemma swap was rolled back/changed; do not replay it')
  for role in ('source','target','backup'):
   row=ledger[role];need(self.core().sha256(Path(row['path']))==row['sha256'],'Actual Gemma '+role+' SHA changed')
  return ledger
 def install(self):
  self.gate();self.scan();source=self.acquired_source();union=self.union();need(union.model.is_file(),'Run acquisition before stopping the owned backend')
  path=self.root/'later-encoder-expansion/gemma-swap-ledger.json'
  if path.exists():ledger=self.copied_ledger();stop=ledger['owner_stop']
  else:
   if self.ops.listener() is None:
    launch=self.service.start_owned(None,[r['record_id'] for r in read(self.config['phase1_completion']['path'])['actual_swaps']]);self.mark('temporary_owner_start',launch)
   stop=self.service.stop_owned()
   ledger=self.gemma().apply_copy(self.config['phase1_completion']['path'],self.config['phase1_completion']['sha256'],source['manifest']['path'],stop['path'],execute=True)
  if self.ops.listener() is not None:stop=self.service.stop_owned()
  extension=union.install_extension(quiescent=True)
  return self.mark('install',{'status':'copied_and_extension_installed_pending_restart','gemma_ledger':ref(path),'owner_stop':stop,'extension':extension,'runtime_verified':False})
 def start(self):
  self.gate();ledger=self.copied_ledger();state=self.state();install=state['phases'].get('install');need(install,'Install phase receipt missing')
  launch=None
  if self.ops.listener() is not None:
   existing=state['phases'].get('start')
   need(existing,'Existing listener has no phase2 launch receipt; do not reuse it silently')
   launch=existing['launch'];self.service.check_identity(read(launch['path'])['ownership'])
   if existing.get('status')=='fresh_backend_and26_published_pending_generation':return existing
  ids=[r['record_id'] for r in read(self.config['phase1_completion']['path'])['actual_swaps']]+[ledger['actual_swaps'][0]['record_id']]
  if launch is None:launch=self.service.start_owned(ledger['owner_stop'],ids)
  need(read(launch['path'])['create_time']>ledger['actual_swaps'][0]['applied_at'],'Fresh launch predates actual Gemma swap')
  self.mark('start',{'status':'fresh_backend_ready_pending26_publication','launch':launch,'runtime_verified':False})
  union=self.union().run(execute=True,publish=True,quiescent=True)
  contract=self.gemma().runtime_api_contract(write=True)
  object_info=self.ops.request('/object_info');catalog=create_json(self.work/('object-info-'+uuid.uuid4().hex+'.json'),object_info)
  return self.mark('start',{'status':'fresh_backend_and26_published_pending_generation','launch':launch,'union_deployment':ref(self.root/'later-controlnet-union/deployment-receipt.v2.json'),'object_info':catalog,'api23':contract['staged_api'],'runtime_verified':False})
 def wait_resources(self,identity,timeout=14400):
  checker=self.core().Flux2Deploy(self.core().__dict__,self.comfy,None,self.work/'resource-probe');deadline=time.monotonic()+timeout
  while True:
   self.service.check_identity(identity)
   try:return checker.idle_gpu()
   except Exception as error:
    need(time.monotonic()<deadline,'Resources stayed busy; no validation job queued')
    print(json.dumps({'status':'waiting_resources','reason':str(error),'GPU_job_submitted':False}),flush=True);time.sleep(30)
 def output_paths(self,result):
  base=(self.comfy/'output').resolve();found=[]
  for group in result.get('outputs',{}).values():
   for kind in ('images','videos'):
    for row in group.get(kind,[]):
     path=(base/row.get('subfolder','')/row['filename']).resolve();need(row.get('type')=='output' and path.is_relative_to(base),'Unexpected generated output path');found.append(path)
  need(found,'No actual saved media');return list(dict.fromkeys(found))
 def decode_proof(self,number,api_path,result_path,telemetry_path,launch_ref,run_dir):
  api,result,telemetry=read(api_path),read(result_path),read(telemetry_path);launch=read(launch_ref['path'])
  prompt,_=self.dependency('gemma').gemma_result_gate(api,result,telemetry,after=launch['create_time'],encoder_class='LTXAVTextEncoderLoader' if number=='23' else 'CLIPLoader')
  outputs=[]
  for path in self.output_paths(result):
   decoded=self.dependency('report').decode_media(path);expected={'width':1024,'height':576,'frames':121,'fps':24} if number=='23' else {'width':1024,'height':1024}
   need(all(abs(decoded.get(key,-1)-value)<1e-6 for key,value in expected.items()),'Generated media differs from reviewed default')
   if number=='23':need(decoded.get('audio_samples',0)>0 and decoded.get('audio_rms',0)>1e-8,'23 audio missing/silent')
   outputs.append({**ref(path),'size':path.stat().st_size,'decode_verified':True,**decoded})
  proof={'prompt_id':prompt,'api_sha256':digest(api_path),'result_sha256':digest(result_path),'telemetry_sha256':digest(telemetry_path),'fresh_backend_actual_pid':launch['pid'],'outputs':outputs,'actual_view':'required_not_performed_by_code','audio_quality_listened':False}
  reference=fixed_json(run_dir/'full-decode-proof.json',proof);return reference,proof
 def cancel_owned_prompt(self,prompt_id,identity):
  if not prompt_id:return
  self.service.check_identity(identity);queue=self.ops.request('/queue')
  if any(len(job)>1 and job[1]==prompt_id for job in queue.get('queue_running',[])):self.ops.request('/interrupt',{'prompt_id':prompt_id})
  self.ops.request('/queue',{'delete':[prompt_id]})
 def ticket_from_log(self,path):
  prompt=None
  if Path(path).is_file():
   for line in Path(path).read_text(encoding='utf-8',errors='replace').splitlines():
    try:
     row=json.loads(line)
     if isinstance(row,dict):prompt=row.get('prompt_id') or prompt
    except ValueError:pass
  return prompt
 def finish_run_proof(self,number,api_path,launch_ref,folder):
  result_path=api_path.with_suffix('.result.json');raw_telemetry=api_path.with_suffix('.telemetry.json');result=read(result_path);raw=read(raw_telemetry)
  normalized=normalized_telemetry(read(api_path),result,raw,ref(raw_telemetry));telemetry=fixed_json(folder/'telemetry.normalized.json',normalized)
  proof_ref,proof=self.decode_proof(number,api_path,result_path,Path(telemetry['path']),launch_ref,folder)
  row={'status':'generated_decoded_pending_view','number':number,'prompt_id':proof['prompt_id'],'api':ref(api_path),'result':ref(result_path),'raw_telemetry':ref(raw_telemetry),'telemetry':telemetry,'proof':proof_ref,'fresh_launch':launch_ref,'media':proof['outputs'],'directory':str(folder),'view_receipt':'required_external_actual_view','runtime_source':'new_after_required_swaps'}
  if number=='26':
   scope=read(folder/'backend-log-scope.json');source=Path(scope['source_log']);need(norm(source)==norm(read(launch_ref['path'])['stderr_log']),'26 log is not its actual owned backend log')
   snapshot=folder/'control26-runtime.log'
   if not snapshot.exists():
    with source.open('rb') as stream:
     end=stream.seek(0,2);need(scope['start_offset']<=end and end-scope['start_offset']<=64*1024**2,'Invalid/oversized26 log scope');stream.seek(scope['start_offset']);data=stream.read(end-scope['start_offset'])
    atomic_bytes(snapshot,data)
   facts=control_runtime_facts(snapshot.read_text(encoding='utf-8',errors='replace'));row['control_runtime']={**facts,'prompt_id':proof['prompt_id'],'api_sha256':row['api']['sha256'],'fresh_launch':launch_ref,'scope':ref(folder/'backend-log-scope.json'),'log':ref(snapshot)}
  return row
 def run_one(self,number,*,new_attempt=False):
  self.gate();state=self.state();start=state['phases'].get('start');need(start,'Fresh phase2 backend missing');launch_ref=start['launch'];launch=read(launch_ref['path']);identity=launch['ownership']
  source=Path(start['api23']['path']) if number=='23' else Path(read(self.root/'later-controlnet-union/deployment-receipt.v2.json')['workflow']['api'])
  expected=self.dependency('gemma').GEMMA_API23_SHA if number=='23' else read(self.root/CONTRACT26)['api_sha256'];ref(source,expected)
  previous=state['runs'].get(number)
  if previous and not new_attempt:
   need(previous.get('status')=='generated_decoded_pending_view','Prior failed/incomplete run needs explicit new-attempt; no automatic GPU retry')
   for key in ('api','result','telemetry','proof'):ref(previous[key]['path'],previous[key]['sha256'])
   need(previous['api']['sha256']==expected,'Prior run used a different API');return previous
  self.service.check_identity(identity)
  self.wait_resources(identity);self.service.empty_queue();self.service.check_identity(identity)
  folder=self.work/'runs'/(number+'-'+uuid.uuid4().hex);folder.mkdir(parents=True);api_path=folder/(number+'.api.json');atomic_bytes(api_path,source.read_bytes());ref(api_path,expected)
  if number=='26':create_json(folder/'backend-log-scope.initial.json',{'source_log':launch['stderr_log'],'start_offset':file_end(launch['stderr_log']),'created_utc':utc(),'actual_backend_pid':launch['pid'],'fresh_launch':launch_ref})
  runner=self.root/PINS['runner'][0];ref(runner,PINS['runner'][1]);raw_out=folder/'runner.stdout.log';raw_err=folder/'runner.stderr.log';prompt_id=None
  command=[str(self.python),'-u',str(runner),str(api_path),'--enqueue','--timeout',str(self.config.get('runtime_timeout_seconds',5400)),'--max-temp','88','--min-thermal-margin','7']
  process=None;queue_observations=[]
  try:
   with raw_out.open('xb') as out,raw_err.open('xb') as err:process=self.ops.popen(command,stdout=out,stderr=err,cwd=str(self.root),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0) if os.name=='nt' else 0)
   while process.poll() is None:
    self.service.check_identity(identity)
    prompt_id=self.ticket_from_log(raw_out) or prompt_id
    if number=='26' and prompt_id:
     queue=self.ops.request('/queue');running=[job[1] for job in queue.get('queue_running',[])];need(all(job==prompt_id for job in running),'Another prompt ran in the intended exclusive26 interval');queue_observations.append({'observed_utc':utc(),'running_prompt_ids':running})
    time.sleep(2)
   prompt_id=self.ticket_from_log(raw_out) or prompt_id
   need(process.returncode==0,'Owned guarded runtime failed; preserve artifacts and inspect before explicit retry')
   if number=='26':create_json(folder/'queue-observations.json',queue_observations);self.capture26_scope(api_path,launch_ref,folder)
   row=self.finish_run_proof(number,api_path,launch_ref,folder)
   state=self.state();state['runs'][number]=row;state['history'].append(row);self.save(state);return row
  except BaseException as error:
   prompt_id=self.ticket_from_log(raw_out) or prompt_id
   cleanup_errors=[]
   if prompt_id:
    try:self.cancel_owned_prompt(prompt_id,identity)
    except Exception as cleanup:cleanup_errors.append(type(cleanup).__name__+': '+str(cleanup))
   if process is not None and process.poll() is None:
    try:process.terminate();process.wait(timeout=10)
    except Exception as cleanup:cleanup_errors.append(type(cleanup).__name__+': '+str(cleanup))
   failed={'status':'failed_not_retried','number':number,'api':ref(api_path),'directory':str(folder),'observed_prompt_id':prompt_id,'fresh_launch':launch_ref,'CPU_proof_resume_allowed':True,'automatic_GPU_retry':False,'error_type':type(error).__name__,'error':str(error),'cleanup_errors':cleanup_errors};state=self.state();state['runs'][number]=failed;state['history'].append(failed);self.save(state);raise
 def prove(self,number):
  self.gate();state=self.state();run=state['runs'].get(number);need(run,'No existing actual run to prove')
  api=Path(run['api']['path']);ref(api,run['api']['sha256']);row=self.finish_run_proof(number,api,run['fresh_launch'],Path(run['directory']))
  state['runs'][number]=row;state['history'].append(row);self.save(state);return {'status':'CPU_proof_resumed_no_GPU','run':row}
 def run(self,new_attempt=False):
  return {'status':'awaiting_actual_view','23':self.run_one('23',new_attempt=new_attempt),'26':self.run_one('26',new_attempt=new_attempt),'automatically_created_passed_view_receipts':0}
 def adapt_evidence(self,specification):
  self.gate();spec=read(specification);number=str(spec['number']);need(number in {'21','24','25'},'Only historical21/current phase1 24/25 use this compatibility adapter')
  references={key:ref(spec[key]['path'],spec[key]['sha256']) for key in ('api','result','telemetry','proof')};api,result,raw,oldproof=(read(references[key]['path']) for key in ('api','result','telemetry','proof'))
  normalized=normalized_telemetry(api,result,raw,references['telemetry'])
  if isinstance(oldproof,list):
   need(number=='21' and spec.get('legacy_media_record'),'Only explicitly selected historical21 list receipts are supported')
   selected=spec['legacy_media_record'];media=Path(selected['path']);pin=ref(media,selected['sha256'])
   matches=[row for row in oldproof if row.get('path') and norm(row['path'])==norm(media) and row.get('history') and norm(row['history'])==norm(references['result']['path']) and row.get('prompt_id')==result['prompt'][1]]
   need(len(matches)==1 and matches[0].get('decode_verified') is True and matches[0].get('bytes')==media.stat().st_size,'Explicit historical media row does not match result/prompt/path/size')
   oldproof={'prompt_id':result['prompt'][1],'outputs':[{**pin,'decode_verified':True}], 'legacy_media_record':{'document':references['proof'],'selected_row':matches[0],'media_sha256_recorded_historically':False,'current_media_sha256':pin['sha256'],'scope':'Legacy list recorded runtime/path/size/decode, not media SHA. Current bytes are freshly SHA-bound and fully decoded; historical byte identity is not independently proven.'}}
  need(isinstance(oldproof,dict) and oldproof.get('prompt_id')==result['prompt'][1],'Old proof belongs to different runtime')
  folder=self.work/'derived-evidence'/(number+'-'+uuid.uuid4().hex);telemetry=create_json(folder/'telemetry.normalized.json',normalized);outputs=[]
  old={norm(row['path']):row for row in oldproof.get('outputs',[])}
  for path in self.output_paths(result):
   need(norm(path) in old and old[norm(path)].get('decode_verified') is True,'Historical proof does not cover actual output')
   artifact=ref(path,old[norm(path)]['sha256']);decoded=self.dependency('report').decode_media(path);outputs.append({**artifact,'size':path.stat().st_size,'decode_verified':True,**decoded})
  proof={**oldproof,'api_sha256':references['api']['sha256'],'result_sha256':references['result']['sha256'],'telemetry_sha256':telemetry['sha256'],'outputs':outputs,'raw_telemetry':references['telemetry'],'original_decode_proof':references['proof'],'derivation_scope':'CPU re-decode and telemetry compatibility normalization; original runtime time/source unchanged'}
  if spec.get('fresh_backend_launch'):
   launch_ref=ref(spec['fresh_backend_launch']['path'],spec['fresh_backend_launch']['sha256']);launch=read(launch_ref['path']);actual=launch['actual_backend_pid']
   need('fresh_backend_actual_pid' not in proof or proof['fresh_backend_actual_pid']==actual,'Historical proof PID conflicts with original launch');proof['fresh_backend_actual_pid']=actual;proof['original_fresh_launch']=launch_ref
  reference=create_json(folder/'proof.derived.json',proof)
  row={'status':'derived_compatibility_evidence_only','number':number,'telemetry':telemetry,'proof':reference,'original_refs':references,'generation_resubmitted':False,'actual_view_created':False}
  state=self.state();state.setdefault('adapted_evidence',{})[number]=row;self.save(state);return row
 def review(self,review23,review26):
  self.gate();state=self.state();need(all(state['runs'].get(n,{}).get('status')=='generated_decoded_pending_view' for n in ('23','26')),'Both actual generated/decoded runs required')
  for number,path in (('23',review23),('26',review26)):
   run=state['runs'][number];view=read(path);need(view.get('status')=='passed' and view.get('method')=='actual_view' and view.get('reviewer'),'Genuine actual-view receipt required')
   media=view.get('media_path') or view.get('image_path');sha=view.get('media_sha256') or view.get('image_sha256');need(any(norm(row['path'])==norm(media) and row['sha256']==sha for row in run['media']),'Review targets different media bytes');run['visual_review']=ref(path)
  run=state['runs']['23'];ledger=self.root/'later-encoder-expansion/gemma-swap-ledger.json';evidence={'ledger':ref(ledger),**{key:run[key] for key in ('api','result','telemetry','proof','visual_review','fresh_launch')}}
  if self.config.get('gemma_owner_stop_chain'):evidence['owner_stop_chain']=self.config['gemma_owner_stop_chain']
  spec=create_json(self.work/('new23-review-evidence-'+uuid.uuid4().hex+'.json'),evidence)
  gemma=self.gemma().verify23(spec['path'],execute=True)
  state['phases']['review']={'status':'actual_view_receipts_bound','gemma23_state':ref(self.root/'later-encoder-expansion/gemma-integration-state.json'),'23':run['visual_review'],'26':state['runs']['26']['visual_review']};self.save(state);return state['phases']['review']
 def finalize(self,evidence_bundle):
  self.gate();state=self.state();need(state['phases'].get('review',{}).get('status')=='actual_view_receipts_bound','Actual review phase required; code cannot fake viewing')
  control=state['runs']['26']['control_runtime'];need(control.get('status')=='actual_dual_branch_diagnostics_verified' and control['prompt_id']==state['runs']['26']['prompt_id'],'Actual26 dual-branch runtime evidence missing');ref(control['log']['path'],control['log']['sha256']);control_runtime_facts(Path(control['log']['path']).read_text(encoding='utf-8',errors='replace'))
  report_module=self.dependency('report');bundle=read(evidence_bundle)
  phase1=self.config['phase1_completion'];prior=bundle['phase1_completion_report'];need(ref(prior['path'],prior['sha256'])==ref(phase1['path'],phase1['sha256']),'Bundle targets different actual phase1 completion')
  for number in ('23','26'):
   run=state['runs'][number];need(run.get('status')=='generated_decoded_pending_view' and run.get('visual_review'),'Current actual run has not been viewed')
   for key in ('api','result','telemetry','proof','visual_review'):need(bundle['workflows'][number][key]==run[key],'Bundle does not bind current phase2 '+number+' '+key)
   need(bundle['workflows'][number]['fresh_backend_launch']==run['fresh_launch'],'Bundle refers to a different phase2 launch')
  report=report_module.build_report(bundle,native_sha256=self.core().sha256)
  path=self.work/'reports'/('Unified-Creative-Interfaces-Control26-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:8]+'.json');report_module.write_new_report(path,report)
  report_reference=ref(path);metadata=self.commit_metadata(bundle,report,report_reference)
  return self.mark('finalize',{'status':'generation_passed','report':report_reference,'evidence_bundle':ref(evidence_bundle),'metadata':metadata,'registry_state_updated':True,'actual_encoder_swaps':3,'academic_UMT5_swap_performed':False})
 def assemble(self,specification,output=None):
  self.gate();extra=read(specification);need(extra.get('template_only') is False,'Fill the actual assembler config; template cannot execute')
  config={**self.config,**extra};phase1=self.config['phase1_completion'];prior=config['phase1_completion'];need(ref(prior['path'],prior['sha256'])==ref(phase1['path'],phase1['sha256']),'Assembler cannot change the required phase1 completion')
  need(norm(config['comfy_root'])==norm(self.comfy),'Assembler targets different Comfy root')
  module=self.dependency('assembler');bundle=module.assemble(config,root=self.root)
  path=Path(output) if output else self.work/'evidence-bundles'/('complete-facts-'+uuid.uuid4().hex+'.json');reference=module.write_new(bundle,path.resolve())
  return self.mark('assemble',{'status':'facts_assembled_final_verification_pending','bundle':reference,'config':ref(specification),'GPU_submissions':0,'actual_views_created':0})
 def commit_metadata(self,bundle,report,report_reference):
  manifest_path=Path(self.config.get('model_manifest',self.comfy.parent/'Creative-Workbench/Model-manifest.json'));state_path=Path(self.config.get('ltx_state',self.root/'LTX-validation-state.json'));core=self.core();report_module=self.dependency('report')
  with ExitStack() as stack:
   for target in sorted((manifest_path,state_path),key=lambda p:str(p).casefold()):stack.enter_context(core.exclusive_lock(target.with_name(target.name+'.lock')))
   old={p:p.read_bytes() for p in (manifest_path,state_path)};manifest=read(manifest_path);before=read(state_path)
   gemma_state=read(self.root/'later-encoder-expansion/gemma-integration-state.json');union=read(self.root/'later-controlnet-union/deployment-receipt.v2.json')
   need(gemma_state.get('status')=='generation_passed','Actual Gemma view/runtime completion missing')
   rows,after,facts=metadata_documents(manifest,before,bundle,report,report_reference,gemma_state,union,self.comfy)
   report_module.assert_state_preserved(before,after,facts['allowed_task_keys']);backup=self.work/'metadata-backups'/uuid.uuid4().hex;backup.mkdir(parents=True)
   for p,data in old.items():atomic_bytes(backup/(p.name+'.before'),data)
   written={}
   try:
    for p,data in ((manifest_path,rows),(state_path,after)):
     need(p.read_bytes()==old[p],'Metadata changed during preflight');core.atomic_json(p,data);written[p]=digest(p)
   except BaseException:
    for p in reversed(tuple(written)):
     need(digest(p)==written[p],'Metadata changed after our write; refuse unsafe rollback');atomic_bytes(p,old[p])
    raise
   return {**facts,'backup_directory':str(backup),'manifest':ref(manifest_path),'state':ref(state_path),'global_LTX_fields_preserved':True,'historical_reports_overwritten':False,'multi_file_atomic':False}
 def continue_to_view(self,new_attempt=False):
  self.gate();state=self.state()
  if not new_attempt and all(state['runs'].get(n,{}).get('status')=='generated_decoded_pending_view' for n in ('23','26')):return self.run()
  if 'acquire' not in state['phases']:self.acquire()
  if 'install' not in self.state()['phases']:self.install()
  self.start();return self.run(new_attempt=new_attempt)

class Phase2(Phase2Base):
 """Post-copy dynamic26 migration; original23 receipts remain independent."""
 def plan(self):return {**super().plan(),'profile':PROFILE,'post_copy_migration':True,'Gemma_copy_replayed':False,'retain_existing23':True,'startup_mutex':STARTUP_MUTEX_NAME,'large_SHA_before_service_stop':True,'phases':['scan','prepare-dynamic','restart','run --workflow26 --new-attempt','adopt --workflow26','review','assemble','finalize']}
 def union(self):return self.dependency('union').Union26DeployV2(self.core().__dict__,comfy_root=self.comfy,work_dir=self.root/'later-controlnet-union',snapshot_dir=self.root/'later-controlnet-union/JLC',withdrawal_receipt=self.config.get('control26_withdrawal_receipt'))
 def weight_signature(self,path):
  path=Path(path);need(path.is_file() and not path.is_symlink(),'Preflight weight must be a regular file: '+str(path));s=path.stat();return [s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns]
 def prepare_dynamic(self):
  self.gate();ledger=self.copied_ledger();union=self.union();union.contract();union.base.validate_base(full=True);union.module.inspect_header(union.model)
  assets=[ledger[k] for k in ('source','target','backup')]+[{'path':str(self.comfy/'models'/relative),'size':size,'sha256':sha} for relative,(size,sha) in union.module.BASE_ASSETS.items()]+[{**union.module.ASSET,'path':str(union.model)}]
  checked=[]
  for row in assets:
   path=Path(row['path']);before=self.weight_signature(path);need(path.stat().st_size==row['size'] and self.core().sha256(path)==row['sha256'],'Full preflight SHA mismatch: '+str(path));after=self.weight_signature(path);need(before==after,'Weight changed during full preflight');checked.append({'path':str(path),'size':row['size'],'sha256':row['sha256'],'stat_signature':after})
  if self.ops.listener() is not None:self.service.empty_queue()
  extension=union.install_extension(quiescent=True)
  record={'status':'full_SHA_preflight_and_source_ready','profile':PROFILE,'checked_utc':utc(),'weights':checked,'ledger':ref(self.root/'later-encoder-expansion/gemma-swap-ledger.json'),'contract':ref(self.root/CONTRACT26,CONTRACT26_SHA),'adapter':union.adapter_installed(),'extension':extension,'all_full_SHA_before_service_stop':True,'services_changed':False,'runtime_verified':False}
  receipt=create_json(self.work/('preflight-dynamic-'+uuid.uuid4().hex+'.json'),record)
  return self.mark('prepare_dynamic',{'status':'prepared_pending_mutex_restart','profile':PROFILE,'receipt':receipt})
 def checked_preflight(self):
  stage=self.state()['phases'].get('prepare_dynamic',{});need(stage.get('profile')==PROFILE and stage.get('status')=='prepared_pending_mutex_restart','Run prepare-dynamic before restart')
  pin=stage['receipt'];ref(pin['path'],pin['sha256']);doc=read(pin['path']);need(doc.get('status')=='full_SHA_preflight_and_source_ready' and doc.get('all_full_SHA_before_service_stop') is True,'Actual full preflight receipt required')
  for row in doc['weights']:need(self.weight_signature(row['path'])==row['stat_signature'],'Weight changed since full SHA preflight; re-run prepare-dynamic')
  ref(doc['ledger']['path'],doc['ledger']['sha256']);ref(self.root/CONTRACT26,CONTRACT26_SHA);union=self.union();union.adapter_installed();snapshot=union.base.verified_snapshot();installed=self.comfy/'custom_nodes/JLC-Flux2-ControlNet'
  for row in snapshot['files']:
   path=installed/row['path'];need(path.is_file() and not path.is_symlink() and digest(path)==row['sha256'],'Installed upstream JLC source changed after preflight')
  return doc,pin
 def install(self):return self.prepare_dynamic()
 def publish_ready(self,launch):
  need(self.ops.listener() is not None,'Publish full gates require a healthy listening backend')
  self.service.check_identity(read(launch['path'])['ownership']);self.union().run(execute=True,publish=True,quiescent=True)
  api=self.gemma().runtime_api_contract(write=True);catalog=create_json(self.work/('object-info-'+uuid.uuid4().hex+'.json'),self.ops.request('/object_info'))
  return self.mark('start',{'status':'fresh_backend_and26_published_pending_generation','profile':PROFILE,'launch':launch,'union_deployment':ref(self.root/'later-controlnet-union/deployment-receipt.v2.json'),'object_info':catalog,'api23':api['staged_api'],'runtime_verified':False})
 def restart(self):
  self.gate()
  if self.state()['phases'].get('prepare_dynamic',{}).get('profile')!=PROFILE:self.prepare_dynamic()
  preflight,pin=self.checked_preflight() # full SHA already completed while port was live
  if self.ops.listener() is not None:self.service.empty_queue() # never hold startup mutex through a long user job
  ledger=read(preflight['ledger']['path']);ids=[r['record_id'] for r in read(self.config['phase1_completion']['path'])['actual_swaps']]+[ledger['actual_swaps'][0]['record_id']]
  with self.ops.startup_mutex() as guard:
   self.checked_preflight() # stat/small-source checks only, no model hashing
   stop=self.service.stop_owned(queue_wait=2) if self.ops.listener() is not None else ledger['owner_stop']
   launch=self.service._start_owned_unlocked(stop,ids,startup_mutex=guard.record) # immediate Popen, no large SHA in the gap
   self.mark('start',{'status':'fresh_backend_ready_pending26_publication','profile':PROFILE,'launch':launch,'preflight':pin,'runtime_verified':False})
  return self.publish_ready(launch) # all full publisher gates run only after listener readiness
 def start(self):
  self.gate();existing=self.state()['phases'].get('start',{})
  if existing.get('profile')!=PROFILE or self.ops.listener() is None:return self.restart()
  launch=existing['launch'];self.service.check_identity(read(launch['path'])['ownership'])
  if existing.get('status')=='fresh_backend_and26_published_pending_generation':return existing
  return self.publish_ready(launch)
 def capture26_scope(self,api_path,launch_ref,folder):
  result=read(api_path.with_suffix('.result.json'));raw_path=api_path.with_suffix('.telemetry.json');normalized_telemetry(read(api_path),result,read(raw_path),ref(raw_path));prompt=result['prompt'][1]
  initial=read(folder/'backend-log-scope.initial.json');launch=read(launch_ref['path']);source=Path(initial['source_log']);need(norm(source)==norm(launch['stderr_log']) and initial['actual_backend_pid']==launch['pid'],'26 scope belongs to another backend')
  observations=read(folder/'queue-observations.json');need(observations and any(prompt in row['running_prompt_ids'] for row in observations) and all(all(pid==prompt for pid in row['running_prompt_ids']) for row in observations),'Missing exclusive owned26 queue observations')
  snapshot=folder/'control26-runtime.log'
  if snapshot.exists():data=snapshot.read_bytes();end=initial['start_offset']+len(data)
  else:
   with source.open('rb') as stream:end=stream.seek(0,2);need(0<=initial['start_offset']<=end and end-initial['start_offset']<=64*1024**2,'Invalid26 log interval');stream.seek(initial['start_offset']);data=stream.read(end-initial['start_offset'])
   atomic_bytes(snapshot,data)
  with source.open('rb') as stream:stream.seek(initial['start_offset']);need(stream.read(len(data))==data,'Actual source log interval differs from snapshot')
  text=data.decode('utf-8',errors='strict');clean=re.sub(r'\x1b\[[0-9;]*m','',text);need(len(re.findall(r'(?m)got prompt\s*$',clean))==1 and clean.count('Prompt executed in ')==1,'26 log interval contains missing or additional prompt executions')
  facts=control_runtime_facts(text)
  scope={**initial,'end_offset':end,'prompt_id':prompt,'api_sha256':digest(api_path),'log_slice_sha256':digest(snapshot),'fresh_launch':launch_ref,'exclusive_prompt_interval':True,'queue_observations':ref(folder/'queue-observations.json'),'scope_basis':'Empty queue before own submission, no other running prompt in recorded polls, exact-API complete success, one received/completed prompt marker in the bound actual source-byte interval; native log entries do not carry UUID tags.','status':'scope_captured_after_exact_API_success_pending_full_decode'}
  fixed_json(folder/'backend-log-scope.json',scope);return facts
 def finish_run_proof(self,number,api_path,launch_ref,folder):
  if number=='26' and not(folder/'backend-log-scope.json').exists():self.capture26_scope(api_path,launch_ref,folder)
  return super().finish_run_proof(number,api_path,launch_ref,folder)
 def adopt26(self,specification):
  """Import only a genuine externally guarded26 run; never submit another job."""
  self.gate();spec=read(specification);pins={k:ref(spec[k]['path'],spec[k]['sha256']) for k in ('api','result','telemetry','fresh_launch','object_info','scope','log')}
  contract=read(ref(self.root/CONTRACT26,CONTRACT26_SHA)['path']);need(pins['api']['sha256']==contract['api_sha256'],'External26 API differs from reviewed dynamic graph')
  api,result,raw,launch,scope=(read(pins[k]['path']) for k in ('api','result','telemetry','fresh_launch','scope'))
  normalized_telemetry(api,result,raw,pins['telemetry']);prompt=result['prompt'][1];need(prompt!='81ae5388-f4b4-5588-9bdd-dc7d37570e41','First failed26 cannot be adopted as new success')
  need(scope.get('exclusive_prompt_interval') is True and scope.get('prompt_id')==prompt and scope.get('api_sha256')==pins['api']['sha256'] and scope.get('actual_backend_pid')==launch['actual_backend_pid'],'External26 scope/prompt/source binding differs')
  need(norm(scope['source_log'])==norm(launch['stderr_log']) and scope['start_offset']>=0 and scope['end_offset']>scope['start_offset'],'External26 source log does not belong to its actual launch')
  data=Path(pins['log']['path']).read_bytes();need(len(data)==scope['end_offset']-scope['start_offset'] and hashlib.sha256(data).hexdigest()==scope['log_slice_sha256'],'External26 log extent/SHA differs')
  with Path(scope['source_log']).open('rb') as stream:stream.seek(scope['start_offset']);need(stream.read(len(data))==data,'External26 source-byte interval differs from snapshot')
  observations=read(ref(scope['queue_observations']['path'],scope['queue_observations']['sha256'])['path']);need(observations and any(prompt in r['running_prompt_ids'] for r in observations) and all(all(pid==prompt for pid in r['running_prompt_ids']) for r in observations),'External26 lacks actual exclusive queue observations')
  control_runtime_facts(data.decode('utf-8'));need(all(launch.get('child_environment_requested',{}).get(k)==v for k,v in {**OFFLINE,**UTF8_CHILD_ENV}.items()),'External backend child environment differs')
  folder=self.work/'runs'/('26-adopt-'+uuid.uuid4().hex);folder.mkdir(parents=True);api_path=folder/'26.api.json'
  for key,target in (('api',api_path),('result',api_path.with_suffix('.result.json')),('telemetry',api_path.with_suffix('.telemetry.json')),('scope',folder/'backend-log-scope.json'),('log',folder/'control26-runtime.log')):atomic_bytes(target,Path(pins[key]['path']).read_bytes());ref(target,pins[key]['sha256'])
  row=super().finish_run_proof('26',api_path,pins['fresh_launch'],folder);row['adopted_external_run']={'specification':ref(specification),'original_refs':pins,'GPU_resubmitted':False}
  state=self.state();old23=state['runs'].get('23');old_start=state['phases'].get('start',{});state['history'].append({'event':'start_before_external26_adoption','value':old_start})
  staged_api=self.gemma().runtime_api_contract(write=False)['staged_api'];start={'status':'fresh_backend_ready_pending26_publication','profile':PROFILE,'launch':pins['fresh_launch'],'object_info':pins['object_info'],'api23':staged_api,'runtime_verified':False}
  if spec.get('union_deployment'):
   deployment=ref(spec['union_deployment']['path'],spec['union_deployment']['sha256']);doc=read(deployment['path']);need(doc.get('profile')==PROFILE and doc.get('workflow',{}).get('api_sha256')==contract['api_sha256'],'External deployment does not bind the reviewed new26');start.update(status='fresh_backend_and26_published_pending_generation',union_deployment=deployment)
  state['phases']['start']=start;state['runs']['26']=row;state['history'].append(row);state['phases']['adopt26']={'status':'actual_generation_evidence_adopted_no_GPU','specification':ref(specification),'prompt_id':prompt};state['phases'].pop('review',None);state['phases'].pop('finalize',None);need(state['runs'].get('23')==old23,'Original23 receipt must remain unchanged');self.save(state);return row
 def continue_to_view(self,new_attempt=False):
  self.start();return self.run(new_attempt=new_attempt)

def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--config',type=Path,default=HERE/'phase2-config.template.json');parser.add_argument('--phase',choices=('plan','scan','acquire','install','prepare-dynamic','restart','start','run','prove','adapt','adopt','review','assemble','finalize','continue'),default='plan');parser.add_argument('--execute',action='store_true');parser.add_argument('--new-attempt',action='store_true');parser.add_argument('--workflow',choices=('23','26'));parser.add_argument('--review23',type=Path);parser.add_argument('--review26',type=Path);parser.add_argument('--evidence',type=Path);parser.add_argument('--output',type=Path);args=parser.parse_args()
 config=read(args.config);task=Phase2(config)
 if args.phase=='plan':result=task.plan()
 else:
  need(args.execute,'Explicit --execute required; default remains plan-only');task.work.mkdir(parents=True,exist_ok=True)
  with task.core().exclusive_lock(task.work/'phase2-entry.lock'):
   if args.phase=='continue':result=task.continue_to_view(args.new_attempt)
   elif args.phase=='run':result=task.run_one(args.workflow,new_attempt=args.new_attempt) if args.workflow else task.run(args.new_attempt)
   elif args.phase=='prove':need(args.workflow,'Specify the existing actual workflow23/26');result=task.prove(args.workflow)
   elif args.phase=='adapt':need(args.evidence,'Provide original pinned API/result/raw telemetry/decode proof');result=task.adapt_evidence(args.evidence)
   elif args.phase=='adopt':need(args.workflow=='26' and args.evidence,'Only actual external26 adoption is supported');result=task.adopt26(args.evidence)
   elif args.phase=='assemble':need(args.evidence,'Provide filled actual assembler config');result=task.assemble(args.evidence,args.output)
   elif args.phase=='review':need(args.review23 and args.review26,'Provide actual-view receipts');result=task.review(args.review23,args.review26)
   elif args.phase=='finalize':need(args.evidence,'Provide fully populated evidence bundle');result=task.finalize(args.evidence)
   else:result=getattr(task,args.phase.replace('-','_'))()
 print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':
 try:main()
 except Exception as error:print('PHASE2 BLOCKED: '+str(error),file=sys.stderr);raise SystemExit(1)
