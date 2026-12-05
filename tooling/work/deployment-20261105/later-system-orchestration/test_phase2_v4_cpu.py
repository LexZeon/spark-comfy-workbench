"""Disposable CPU fixtures only: no installed models/services/GPU/source actions."""
from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime,timezone
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
SOURCE=HERE/'creative_phase2_v4.py'
m=types.ModuleType('phase2_v3_cpu_subject');m.__file__=str(SOURCE)
exec(compile(SOURCE.read_text(encoding='utf-8'),str(SOURCE),'exec'),m.__dict__)

HEADLESS_CONTRACT=r'''
import ast,collections,datetime,io,json,pathlib,sys,threading
logger=pathlib.Path(sys.argv[1]);jlc=pathlib.Path(sys.argv[2])
logger_tree=ast.parse(logger.read_text(encoding='utf-8'))
cls=next(node for node in logger_tree.body if isinstance(node,ast.ClassDef) and node.name=='LogInterceptor')
ns={'io':io,'threading':threading,'datetime':datetime.datetime,'logs':collections.deque(maxlen=300)}
exec(compile(ast.Module(body=[cls],type_ignores=[]),str(logger),'exec'),ns)
print(json.dumps({'stdout_encoding':sys.stdout.encoding,'stderr_encoding':sys.stderr.encoding,'utf8_mode':sys.flags.utf8_mode}),flush=True)
original_stdout=sys.stdout;original_stderr=sys.stderr
sys.stdout=ns['LogInterceptor'](original_stdout);sys.stderr=ns['LogInterceptor'](original_stderr)
tree=ast.parse(jlc.read_text(encoding='utf-8'))
selected=[]
for node in tree.body:
 if isinstance(node,ast.Assign) and any(isinstance(n,ast.Name) and n.id in {'JLC_FLUX2_CONTROLNET_ICON','JLC_FLUX2_CONTROLNET_NAME'} for n in node.targets):selected.append(node)
 if isinstance(node,ast.Expr) and isinstance(node.value,ast.Call) and isinstance(node.value.func,ast.Name) and node.value.func.id=='print' and any(isinstance(n,ast.Name) and n.id=='JLC_FLUX2_CONTROLNET_NAME' for n in ast.walk(node)):selected.append(node)
assert len(selected)==4,'Expected exact two assignments and two actual import-time prints'
exec(compile(ast.Module(body=selected,type_ignores=[]),str(jlc),'exec'),{'NODE_CLASS_MAPPINGS':{'SyntheticCPUPlaceholder':object}})
sys.stdout.flush();sys.stderr.flush()
'''

def headless_contract(environment):
 comfy=Path(m.read(HERE/'phase2-config.template.json')['comfy_root']);logger=comfy/'app/logger.py';jlc=comfy/'custom_nodes/JLC-Flux2-ControlNet/__init__.py'
 pinned=HERE.parent/'later-controlnet-union/JLC/__init__.py'
 if not all(p.is_file() for p in (jlc,pinned,logger)):raise unittest.SkipTest('Requires separately installed pinned JLC and ComfyUI')
 if m.digest(jlc)!=m.digest(pinned):raise AssertionError('Installed JLC differs from pinned31-file snapshot')
 command=[getattr(sys,'_base_executable',sys.executable),'-B','-c',HEADLESS_CONTRACT,str(logger),str(jlc)]
 return subprocess.run(command,capture_output=True,env={**os.environ,**environment},timeout=10,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0) if os.name=='nt' else 0)


def adapter_event():
 return {'event':'attached','adapter_version':1,'shared_base_model':True,'dynamic':True,'known_hooks_removed':1,'control_branches':2,'cond_has_hooks':False,'injection_wrappers':1,'original_control_unchanged':True,'copied_control_hook_migrated':True,'stateless_wrapper':True,'node_source_sha256':m.ADAPTER_SHA,'wrapper_source_sha256':'7b37558ba5ace662dc633e21a792024b6a1f281eb93ed2e2eee32851e583ccbe'}
def dynamic_line():return '\n[SparkAI JLC DynamicAdapter] '+json.dumps(adapter_event())+'\n'

class Ops:
 def __init__(self,root):
  self.t=100.;self.pid=123;self.terminated=[];self.queues=[];self.root=root
  self.row={'pid':123,'create_time':90.,'exe':str(root/'python.exe'),'cwd':str(root/'Comfy'),'argv':[str(root/'python.exe'),str(root/'Comfy/main.py'),'--listen','127.0.0.1','--port','8188']}
 def startup_mutex(self):
  class Guard:
   record={'name':m.STARTUP_MUTEX_NAME,'synthetic':True}
   def __enter__(self):return self
   def __exit__(self,*args):pass
  return Guard()
 def now(self):return self.t
 def sleep(self,v):self.t+=v
 def listener(self):return self.pid
 def process(self,pid):return deepcopy(self.row)
 def request(self,path,**kwargs):return self.queues.pop(0) if self.queues else {'queue_running':[],'queue_pending':[]}
 def terminate(self,pid,created):self.terminated.append((pid,created));self.pid=None

class CPU(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name).resolve();self.ops=Ops(self.root)
  self.service=m.OwnedService(self.root/'Comfy',self.root/'python.exe',self.root/'logs',self.ops)
 def tearDown(self):self.tmp.cleanup()
 def json(self,path,value):
  path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value),encoding='utf-8');return m.ref(path)
 def task(self):return m.Phase2({'comfy_root':str(self.root/'Comfy'),'creative_python':str(self.root/'python.exe')},workspace=self.root/'workspace',ops=self.ops)
 def fixture(self):
  comfy=self.root/'Comfy';gemma=comfy/'models/text_encoders/gemma_3_12B_it.safetensors';union=comfy/'models/controlnet/FLUX.2-dev-Fun-Controlnet-Union-2602.safetensors'
  registry=[{'path':str(gemma),'size':10,'sha256':'old','repo':'native'}]+[{'path':str(comfy/f'models/other/{n}.safetensors'),'sha256':str(n)} for n in range(42)]
  state={'status':'generation_passed','prompt_id':'historical-real','tasks':{'unrelated':{'unchanged':True},'h3_workflow25':{'status':'generation_passed'}}}
  bundle={'encoder_swaps':{'gemma3':{'asset_id':'gemma'}},'assets':{'gemma':{'repo':'author/variant','revision':'fixed','remote_path':'source-shards'}}}
  report={'status':'generation_passed','new_encoder_swaps':3,'assets':{'gemma':{'path':str(gemma),'size':11,'sha256':'new','original_backup':{'path':str(self.root/'original'),'sha256':'old'}}},'actual_encoder_swaps':{'gemma3':{'record_id':'actual-id'}},'workflows':{'23':{'status':'generation_passed'},'26':{'status':'generation_passed'}},'control26':{'installed':True}}
  gs={'status':'generation_passed','source':{'manifest':{'path':'actual-manifest','sha256':'sha'}}};u={'model':{'path':str(union),'sha256':'control','size':12}}
  return registry,state,bundle,report,gs,u,comfy
 def test_exact_archived_backend(self):
  path=HERE/m.PINS['core'][0].split('later-system-orchestration/')[1]
  self.assertEqual(m.digest(path),m.CORE_SHA)
 def test_import_has_no_scan_or_process_side_effect(self):
  x=types.ModuleType('again');x.__file__=str(SOURCE)
  with patch('subprocess.Popen',side_effect=AssertionError('No process on import')):exec(compile(SOURCE.read_text(encoding='utf-8'),str(SOURCE),'exec'),x.__dict__)
 def test_owned_stop_only_listener_after_two_empty_snapshots(self):
  with patch.object(m.sys,'executable',str(self.root/'python.exe')):receipt=self.service.stop_owned()
  row=m.read(receipt['path']);self.assertEqual(self.ops.terminated,[(123,90.)]);self.assertEqual(len(row['queue_snapshots']),2)
  self.assertGreaterEqual(m.timestamp(row['queue_snapshots'][1]['observed_utc'])-m.timestamp(row['queue_snapshots'][0]['observed_utc']),1)
  self.assertFalse(row['other_processes_stopped'])
 def test_other_script_never_stopped(self):
  self.ops.row['argv'][1]=str(self.root/'Other/main.py')
  with self.assertRaises(ValueError):self.service.stop_owned()
  self.assertFalse(self.ops.terminated)
 def test_wrong_listener_arguments_refused(self):
  self.ops.row['argv'][-1]='9999'
  with self.assertRaises(ValueError):self.service.identity()
 def test_relative_main_resolves_against_actual_backend_cwd(self):
  self.ops.row['argv'][1]='main.py';row=self.service.identity();self.assertEqual(row['pid'],123)
  self.ops.row['cwd']=str(self.root/'different-project')
  with self.assertRaises(ValueError):self.service.identity()
 def test_busy_queue_resets_empty_window(self):
  self.ops.queues=[{'queue_running':[]},{'queue_running':[[0,'user']]},{'queue_running':[]},{'queue_running':[]}]
  rows=self.service.empty_queue();self.assertEqual(len(rows),2);self.assertEqual(self.ops.t,103.)
 def test_busy_queue_timeout_never_kills(self):
  self.ops.queues=[{'queue_running':[[0,'user']]}]*5
  with self.assertRaises(ValueError):self.service.empty_queue(wait=2)
  self.assertFalse(self.ops.terminated)
 def test_identity_toctou_refused(self):
  before=self.service.identity();self.ops.row['create_time']=91.
  with self.assertRaises(ValueError):self.service.check_identity(before)
 def test_final_queue_race_refuses_stop(self):
  self.ops.queues=[{}, {}, {'queue_pending':[[0,'new-user']]}]
  with self.assertRaises(ValueError):self.service.stop_owned()
  self.assertFalse(self.ops.terminated)
 def test_gate_precedes_source_and_install_actions(self):
  for method in ('acquire','install','start','scan','run_one'):
   task=self.task();task.gate=lambda:(_ for _ in ()).throw(ValueError('blocked actual phase1'))
   with self.subTest(method=method),self.assertRaisesRegex(ValueError,'actual phase1'):getattr(task,method)(*(['23'] if method=='run_one' else []))
 def test_template_config_cannot_execute(self):
  with self.assertRaisesRegex(ValueError,'Fill actual phase1'):self.task().gate()
 def test_existing_derived_source_reused_no_acquire(self):
  task=self.task();manifest=task.root/'later-encoder-expansion/gemma-build/build-manifest.json';self.json(manifest,{})
  task.gate=lambda:{};task.acquired_source=lambda:{'sha256':'actual'};task.gemma=lambda:types.SimpleNamespace(acquire=lambda *a,**k:self.fail('No source download'))
  task.union=lambda:types.SimpleNamespace(acquire_model=lambda:{'status':'verified_existing'});task.mark=lambda key,value:value
  task.root.joinpath(*m.PINS['core'][0].split('/')[:-1]).mkdir(parents=True,exist_ok=True)
  # Mock the small backend reference only; source existence reuse is the subject.
  with patch.object(m,'ref',return_value={'path':'frozen539','sha256':m.CORE_SHA}):result=task.acquire()
  self.assertEqual(result['status'],'verified_existing_source_reused');self.assertFalse(result['active_core_replaced'])
 def test_fresh_scan_uses_all_selected_roots_and_no_alignment_claim(self):
  task=self.task();task.gate=lambda:{};roots=[self.root/n for n in ('te','llm','hf','sitepackages')]
  for p in roots:p.mkdir()
  task.config['scan_roots']=list(map(str,roots));seen=[]
  task.core=lambda:types.SimpleNamespace(inventory=lambda r,w:(seen.append((r,w)) or ([{'path':'fixture','size':1,'architecture':'unknown','workflow_references':['ref']}],[])))
  task.mark=lambda k,v:v
  with patch('sys.stdout',io.StringIO()):result=task.scan()
  doc=m.read(result['json']['path']);self.assertEqual(set(doc['roots']),set(map(str,roots)));self.assertFalse(doc['workflow_refs_are_active_use']);self.assertFalse(doc['all_mmap_users_detected']);self.assertEqual(len(seen),1)
 def test_metadata_preserves_unrelated_models_global_state_and_UMT(self):
  registry,state,bundle,report,gs,u,comfy=self.fixture();before=deepcopy((registry,state))
  rows,after,facts=m.metadata_documents(registry,state,bundle,report,{'path':'new-report','sha256':'actual'},gs,u,comfy)
  self.assertEqual(len(rows),44);self.assertEqual(rows[1:-1],registry[1:]);self.assertEqual((registry,state),before)
  self.assertEqual({k:v for k,v in after.items() if k!='tasks'},{k:v for k,v in state.items() if k!='tasks'});self.assertEqual(after['tasks']['unrelated'],state['tasks']['unrelated']);self.assertEqual(after['tasks']['h3_workflow25'],state['tasks']['h3_workflow25'])
  self.assertFalse(after['tasks']['wan_umt5_retained']['physical_swap_performed']);self.assertEqual(facts['unrelated_model_rows_preserved'],42)
 def test_metadata_resume_does_not_duplicate_union_or_original_archive(self):
  a,s,b,r,g,u,c=self.fixture();one,after,_=m.metadata_documents(a,s,b,r,{},g,u,c);two,_,_=m.metadata_documents(one,after,b,r,{},g,u,c)
  self.assertEqual(len(one),len(two));self.assertEqual(two[0]['original_registry_record'],a[0])
 def test_metadata_rejects_unknown_original_and_incomplete_runtime(self):
  a,s,b,r,g,u,c=self.fixture();a[0]['sha256']='unknown'
  with self.assertRaises(ValueError):m.metadata_documents(a,s,b,r,{},g,u,c)
  a,s,b,r,g,u,c=self.fixture();r['status']='prepared'
  with self.assertRaises(ValueError):m.metadata_documents(a,s,b,r,{},g,u,c)
 def test_metadata_two_file_failure_rolls_back_only_own_write(self):
  task=self.task();a,s,b,r,g,u,c=self.fixture();mp=self.root/'manifest.json';sp=self.root/'state.json';self.json(mp,a);self.json(sp,s);self.json(task.root/'later-encoder-expansion/gemma-integration-state.json',g);self.json(task.root/'later-controlnet-union/deployment-receipt.v2.json',u)
  task.config.update(model_manifest=str(mp),ltx_state=str(sp));writes=[]
  def write(p,v):
   writes.append(p)
   if p==sp:raise OSError('synthetic permission failure')
   m.atomic_bytes(p,json.dumps(v).encode())
  task.core=lambda:types.SimpleNamespace(exclusive_lock=lambda p:nullcontext(),atomic_json=write);task.dependency=lambda n:types.SimpleNamespace(assert_state_preserved=lambda *a:None)
  with self.assertRaises(OSError):task.commit_metadata(b,r,{})
  self.assertEqual(m.read(mp),a);self.assertEqual(m.read(sp),s);self.assertEqual(writes,[mp,sp])
 def test_control_runtime_dense_dual_BF16_diagnostics(self):
  good='Detected dense ControlNet checkpoint representation.\nLazily materialized compact side model: 4B params, 4 blocks, dtype=torch.bfloat16.\nExplicit non-recursive composition prepared: 2 configured branches, 2 active, strengths=[0.5, 0.5]\nNon-recursive composed residual injection confirmed at double blocks (0, 2, 4, 6) from 2 branches with strengths=[0.5, 0.5]; combined dtype=torch.bfloat16, device=cuda:0.'
  good+=dynamic_line();facts=m.control_runtime_facts(good);self.assertFalse(facts['every_intermediate_BF16_claim'])
  for bad in (good.replace('2 active','1 active'),good.replace('torch.bfloat16','torch.float16'),good.replace('Detected dense','Detected mixed'),good.replace('from 2 branches','from 1 branches')):
   with self.assertRaises(ValueError):m.control_runtime_facts(bad)
 def test_file_end_uses_open_file_seek(self):
  path=self.root/'live.log';path.write_bytes(b'abc');self.assertEqual(m.file_end(path),3)
 def test_review_requires_actual_external_view_receipts(self):
  task=self.task();task.gate=lambda:{};task.state=lambda:{'runs':{'23':{'status':'generated_decoded_pending_view'},'26':{'status':'generated_decoded_pending_view'}}}
  receipt=self.json(self.root/'not-view.json',{'status':'passed','method':'schema_check','reviewer':'fixture'})
  with self.assertRaises(ValueError):task.review(receipt['path'],receipt['path'])
 def test_legacy21_adapter_preserves_raw_list_and_historical_SHA_limit(self):
  task=self.task();task.gate=lambda:{};saved=[];task.state=lambda:{'phases':{},'runs':{},'history':[]};task.save=lambda s:saved.append(deepcopy(s))
  media=task.comfy/'output/old.mp4';media.parent.mkdir(parents=True);media.write_bytes(b'synthetic media bytes')
  api={'1':{'class_type':'Fixture','inputs':{}}};pid='historical21-fixture';result={'prompt':[0,pid,api],'status':{'completed':True,'status_str':'success','messages':[]},'outputs':{'1':{'videos':[{'filename':'old.mp4','type':'output'}]}}}
  refs={'api':self.json(self.root/'api.json',api),'result':self.json(self.root/'result.json',result),'telemetry':self.json(self.root/'telemetry.json',{'prompt_id':pid})}
  records=[{'path':str(media),'history':refs['result']['path'],'prompt_id':pid,'bytes':media.stat().st_size,'decode_verified':True}];refs['proof']=self.json(self.root/'legacy-list.json',records);before=Path(refs['proof']['path']).read_bytes()
  spec=self.json(self.root/'adapter.json',{'number':'21',**refs,'legacy_media_record':m.ref(media)})
  task.dependency=lambda name:types.SimpleNamespace(decode_media=lambda path:{'full_decode':True,'frames':81,'width':1280,'height':720,'fps':16})
  out=task.adapt_evidence(spec['path']);proof=m.read(out['proof']['path'])
  self.assertFalse(proof['legacy_media_record']['media_sha256_recorded_historically']);self.assertEqual(Path(refs['proof']['path']).read_bytes(),before);self.assertFalse(out['generation_resubmitted']);self.assertFalse(out['actual_view_created']);self.assertEqual(saved[-1]['adapted_evidence']['21'],out)
 def test_staged_dispatcher_exports_legacy_helpers_without_scan(self):
  path=HERE.parents[2]/'purge_and_align_encoders.py';ns={'__name__':'import_cpu_candidate','__file__':str(path)}
  with patch('subprocess.Popen',side_effect=AssertionError('No process on import')):exec(compile(path.read_text(encoding='utf-8'),str(path),'exec'),ns)
  self.assertTrue(callable(ns['sha256']));self.assertTrue(callable(ns['inventory']));self.assertTrue(callable(ns['apply_plan']));self.assertEqual(ns['SHA256_FULLFILE_NATIVE_BACKEND'],'windows-pwsh-dotnet')
 def test_fresh_launch_records_exact_offline_child_and_owned_identity(self):
  ops=self.ops;ops.pid=None;seen=[]
  def popen(argv,**kwargs):
   seen.append((argv,kwargs));ops.pid=456;ops.row.update(pid=456,create_time=ops.t+.1,argv=argv,cwd=kwargs['cwd'])
   return types.SimpleNamespace(pid=456,poll=lambda:None)
  ops.popen=popen;ops.descendant=lambda pid,parent:pid==parent;ops.request=lambda path,**k:{'system':{'version':'fixture'}} if path=='/system_stats' else {}
  stop={'path':'actual-prior-stop','sha256':'fixture'};record=self.service.start_owned(stop,['actual-swap-id']);row=m.read(record['path'])
  self.assertEqual(row['actual_backend_pid'],456);self.assertEqual(row['swap_record_ids'],['actual-swap-id']);self.assertEqual(row['owner_stop'],stop);self.assertEqual(row['child_environment_requested'],{**m.OFFLINE,**m.UTF8_CHILD_ENV});self.assertFalse(row['other_processes_stopped']);self.assertFalse(ops.terminated)
  self.assertEqual(seen[0][1]['env']['HF_HUB_OFFLINE'],'1');self.assertEqual(seen[0][1]['env']['HTTPS_PROXY'],'http://127.0.0.1:9')
  for key,value in m.UTF8_CHILD_ENV.items():self.assertEqual(seen[0][1]['env'][key],value);self.assertEqual(row['child_environment_requested'][key],value)
 def test_start_refuses_existing_listener_without_launching(self):
  self.ops.popen=lambda *a,**k:self.fail('Must not launch second service')
  with self.assertRaises(ValueError):self.service.start_owned(None,[])
 def test_old_review_phase_cannot_certify_a_new_unviewed_run(self):
  task=self.task();task.gate=lambda:{};task.config['phase1_completion']=self.json(self.root/'actual-phase1.json',{'status':'synthetic-fixture-only'})
  log=self.root/'control.log';log.write_text('Detected dense ControlNet checkpoint representation.\nLazily materialized compact side model: dtype=torch.bfloat16.\nExplicit non-recursive composition prepared: 2 configured branches, 2 active, strengths=...\nNon-recursive composed residual injection confirmed at double blocks (0, 2, 4, 6) from 2 branches; combined dtype=torch.bfloat16',encoding='utf-8')
  log.write_text(log.read_text(encoding='utf-8')+dynamic_line(),encoding='utf-8')
  state={'phases':{'review':{'status':'actual_view_receipts_bound'}},'runs':{'23':{'status':'generated_decoded_pending_view'},'26':{'prompt_id':'new','control_runtime':{'status':'actual_dual_branch_diagnostics_verified','prompt_id':'new','log':m.ref(log)}}}}
  task.state=lambda:state;task.dependency=lambda name:types.SimpleNamespace(build_report=lambda *a,**k:self.fail('No false verification'))
  bundle=self.json(self.root/'bundle.json',{'phase1_completion_report':task.config['phase1_completion'],'workflows':{}})
  with self.assertRaisesRegex(ValueError,'not been viewed'):task.finalize(bundle['path'])
 def test_assembler_hook_uses_pinned_module_and_create_only_output(self):
  task=self.task();task.gate=lambda:{};p1=self.json(self.root/'p1.json',{'synthetic':True});task.config['phase1_completion']=p1;calls=[]
  spec=self.json(self.root/'aspec.json',{'template_only':False,'phase1_completion':p1,'comfy_root':str(task.comfy)})
  def assemble(config,*,root):calls.append((config,root));return {'synthetic':'CPU facts only, not runtime'}
  task.dependency=lambda name:types.SimpleNamespace(assemble=assemble,write_new=lambda b,p:self.json(p,b));task.mark=lambda k,v:v
  target=self.root/'new-bundle.json';out=task.assemble(spec['path'],target)
  self.assertEqual(out['status'],'facts_assembled_final_verification_pending');self.assertEqual(calls[0][1],task.root);self.assertEqual(out['actual_views_created'],0);self.assertEqual(out['GPU_submissions'],0)
 def test_assembler_template_refused_without_creating_bundle(self):
  task=self.task();task.gate=lambda:{};spec=self.json(self.root/'template.json',{'template_only':True});target=self.root/'must-not-exist.json'
  with self.assertRaises(ValueError):task.assemble(spec['path'],target)
  self.assertFalse(target.exists())
 def test_headless_actual_JLC_print_logger_boundary_reproduces_GBK_failure(self):
  result=headless_contract({'PYTHONUTF8':'0','PYTHONIOENCODING':'gbk'})
  self.assertNotEqual(result.returncode,0);self.assertIn(b'UnicodeEncodeError',result.stderr);self.assertIn(b'gbk',result.stderr);self.assertIn(b'logger.py',result.stderr)
 def test_headless_actual_JLC_print_logger_boundary_passes_explicit_UTF8(self):
  result=headless_contract({'PYTHONUTF8':'0','PYTHONIOENCODING':'gbk',**m.UTF8_CHILD_ENV})
  self.assertEqual(result.returncode,0,result.stderr.decode('utf-8',errors='replace'));text=result.stdout.decode('utf-8');first=json.loads(text.splitlines()[0])
  self.assertEqual(first['utf8_mode'],1);self.assertEqual(first['stdout_encoding'],'utf-8');self.assertEqual(first['stderr_encoding'],'utf-8');self.assertIn('\U0001f578',text);self.assertIn('loaded 1 nodes.',text)
 def test_HTTP_empty200_is_successful_empty_object(self):
  response=types.SimpleNamespace(status=200,read=lambda:b'')
  class Context:
   def __enter__(self):return response
   def __exit__(self,*args):pass
  with patch.object(m.urllib.request,'build_opener',return_value=types.SimpleNamespace(open=lambda *a,**k:Context())):self.assertEqual(m.SystemOps().request('/queue',{'delete':['owned']}),{})
 def test_HTTP_invalid_JSON_and_non2xx_not_silenced(self):
  for status,body in ((200,b'not JSON'),(200,b' '),(500,b'')):
   response=types.SimpleNamespace(status=status,read=lambda:body)
   class Context:
    def __enter__(self):return response
    def __exit__(self,*args):pass
   with self.subTest(status=status,body=body),patch.object(m.urllib.request,'build_opener',return_value=types.SimpleNamespace(open=lambda *a,**k:Context())),self.assertRaises(ValueError):m.SystemOps().request('/queue')
 def kernel(self,result=0,release=1):
  calls=[]
  class Fn:
   def __init__(self,name,value):self.name=name;self.value=value
   def __call__(self,*args):calls.append((self.name,args));return self.value
  high=0x123456789ABCDEF;k=types.SimpleNamespace(CreateMutexW=Fn('create',high),WaitForSingleObject=Fn('wait',result),ReleaseMutex=Fn('release',release),CloseHandle=Fn('close',1))
  return k,calls,high
 def test_mutex64bit_handle_name_and_balanced_release_close(self):
  kernel,calls,high=self.kernel()
  with m.StartupMutex(kernel=kernel) as guard:self.assertFalse(guard.record['abandoned_owner_recovered'])
  self.assertEqual([c[0] for c in calls],['create','wait','release','close']);self.assertEqual(calls[1][1],(high,300000));self.assertEqual(calls[2][1],(high,));self.assertEqual(m.STARTUP_MUTEX_NAME,r'Local\SparkAI-ComfyUI-8188-Startup-v1');self.assertEqual(m.STARTUP_MUTEX_NAME.count('\\'),1)
  self.assertIs(kernel.CreateMutexW.restype,m.ctypes.c_void_p);self.assertIs(kernel.WaitForSingleObject.argtypes[0],m.ctypes.c_void_p)
 def test_mutex_abandoned_is_owned_and_released(self):
  kernel,calls,_=self.kernel(0x80)
  with m.StartupMutex(kernel=kernel) as guard:self.assertTrue(guard.record['abandoned_owner_recovered'])
  self.assertEqual([x[0] for x in calls][-2:],['release','close'])
 def test_mutex_timeout_closes_without_release_or_service_actions(self):
  kernel,calls,_=self.kernel(0x102)
  with self.assertRaises(TimeoutError):
   with m.StartupMutex(kernel=kernel):self.fail('Cannot enter after timeout')
  self.assertEqual([x[0] for x in calls],['create','wait','close'])
 def test_mutex_body_exception_always_releases(self):
  kernel,calls,_=self.kernel()
  with self.assertRaisesRegex(ValueError,'original'):
   with m.StartupMutex(kernel=kernel):raise ValueError('original')
  self.assertEqual([x[0] for x in calls][-2:],['release','close'])
 def test_mutex_release_failure_still_closes(self):
  kernel,calls,_=self.kernel(release=0)
  with self.assertRaises(OSError):
   with m.StartupMutex(kernel=kernel):pass
  self.assertEqual([x[0] for x in calls][-1],'close')
 def test_restart_has_no_large_hash_between_stop_and_listener_ready(self):
  task=self.task();events=[];mutex={'owned':False};task.gate=lambda:{}
  ledger=self.json(self.root/'ledger.json',{'owner_stop':{'path':'old-stop','sha256':'old'},'actual_swaps':[{'record_id':'gemma'}]})
  phase1=self.json(self.root/'phase1.json',{'actual_swaps':[{'record_id':'mistral'},{'record_id':'h3'}]});task.config['phase1_completion']=phase1
  state={'phases':{'prepare_dynamic':{'profile':m.PROFILE}},'runs':{},'history':[]};task.state=lambda:deepcopy(state);task.checked_preflight=lambda:(events.append('stat_preflight') or ({'ledger':ledger},{'path':'preflight','sha256':'pin'}));task.prepare_dynamic=lambda:self.fail('Already prepared')
  class Guard:
   record={'name':m.STARTUP_MUTEX_NAME,'synthetic':True}
   def __enter__(self):events.append('mutex_enter');mutex['owned']=True;return self
   def __exit__(self,*args):events.append('mutex_exit');mutex['owned']=False
  task.ops=types.SimpleNamespace(listener=lambda:123,startup_mutex=lambda:Guard())
  def stop(queue_wait):self.assertTrue(mutex['owned']);self.assertEqual(queue_wait,2);events.append('stop');return {'path':'stop','sha256':'s'}
  def start(stop,ids,startup_mutex):self.assertTrue(mutex['owned']);events.append('launch_ready');return {'path':'launch','sha256':'l'}
  task.service=types.SimpleNamespace(empty_queue=lambda:events.append('idle_outside'),stop_owned=stop,_start_owned_unlocked=start)
  task.mark=lambda k,v:events.append('start_saved') or v
  def publish(launch):self.assertFalse(mutex['owned']);events.append('full_publish_gates_after_ready');return {'status':'synthetic_ready'}
  task.publish_ready=publish;self.assertEqual(task.restart()['status'],'synthetic_ready');self.assertEqual(events,['stat_preflight','idle_outside','mutex_enter','stat_preflight','stop','launch_ready','start_saved','mutex_exit','full_publish_gates_after_ready'])
 def test_changed_weight_signature_blocks_restart_preflight(self):
  task=self.task();path=self.root/'weight.fixture';path.write_bytes(b'old');signature=task.weight_signature(path);doc=self.json(self.root/'preflight.json',{'status':'full_SHA_preflight_and_source_ready','all_full_SHA_before_service_stop':True,'weights':[{'path':str(path),'stat_signature':signature}]})
  task.state=lambda:{'phases':{'prepare_dynamic':{'profile':m.PROFILE,'status':'prepared_pending_mutex_restart','receipt':doc}}};path.write_bytes(b'new-longer')
  with self.assertRaisesRegex(ValueError,'Weight changed'):task.checked_preflight()
 def test_dynamic_event_missing_duplicate_or_unknown_source_refused(self):
  text='Detected dense ControlNet checkpoint representation.\nLazily materialized compact side model: dtype=torch.bfloat16.\nExplicit non-recursive composition prepared: 2 configured branches, 2 active, strengths=...\nNon-recursive composed residual injection confirmed at double blocks (0, 2, 4, 6) from 2 branches; combined dtype=torch.bfloat16'
  for value in (text,text+dynamic_line()+dynamic_line(),text+dynamic_line().replace(m.ADAPTER_SHA,'0'*64),text+dynamic_line().replace('"cond_has_hooks": false','"cond_has_hooks": true')):
   with self.assertRaises(ValueError):m.control_runtime_facts(value)
 def adopted_fixture(self):
  task=self.task();task.gate=lambda:{};task.root.joinpath(Path(m.CONTRACT26).parent).mkdir(parents=True,exist_ok=True)
  original_contract=HERE.parent/m.CONTRACT26;task.root.joinpath(m.CONTRACT26).write_bytes(original_contract.read_bytes());contract=m.read(original_contract)
  api_path=self.root/'actual-private.api.json';api_path.write_bytes((HERE.parents[2]/contract['api']).read_bytes());api=m.read(api_path);prompt='2edf7eb6-f994-5c2a-8248-c14ab5aa85b0'
  output=task.comfy/'output/result.png';output.parent.mkdir(parents=True);output.write_bytes(b'CPU synthetic image bytes; actual decoder deliberately mocked')
  result={'prompt':[0,prompt,api],'status':{'completed':True,'status_str':'success','messages':[['execution_start',{'timestamp':2000000}],['execution_success',{'timestamp':2001000}]]},'outputs':{'13':{'images':[{'filename':'result.png','type':'output'}]}}}
  result_ref=self.json(self.root/'actual-result.json',result);raw_ref=self.json(self.root/'actual-raw.json',{'prompt_id':prompt,'guard_interrupted':False,'readings':[{'own_running':True}]})
  logtext='got prompt\nDetected dense ControlNet checkpoint representation.\nLazily materialized compact side model: dtype=torch.bfloat16.\nExplicit non-recursive composition prepared: 2 configured branches, 2 active, strengths=...\nNon-recursive composed residual injection confirmed at double blocks (0, 2, 4, 6) from 2 branches; combined dtype=torch.bfloat16'+dynamic_line()+'Prompt executed in 1.0 seconds\n'
  source=self.root/'backend.stderr.log';source.write_bytes(logtext.encode('utf-8'));log_ref=m.ref(source);queue=self.json(self.root/'queue-observations.json',[{'observed_utc':'1970-01-01T00:33:20Z','running_prompt_ids':[prompt]}])
  launch=self.json(self.root/'actual-launch.json',{'pid':222,'actual_backend_pid':222,'create_time':1000.,'actual_created_utc':'1970-01-01T00:16:40Z','stderr_log':str(source),'child_environment_requested':{**m.OFFLINE,**m.UTF8_CHILD_ENV},'ownership':{'pid':222,'create_time':1000.}})
  scope=self.json(self.root/'actual-scope.json',{'source_log':str(source),'start_offset':0,'end_offset':source.stat().st_size,'log_slice_sha256':log_ref['sha256'],'prompt_id':prompt,'api_sha256':m.digest(api_path),'actual_backend_pid':222,'exclusive_prompt_interval':True,'scope_basis':'Explicit synthetic CPU fixture, not a real run','queue_observations':queue})
  spec={'api':m.ref(api_path),'result':result_ref,'telemetry':raw_ref,'fresh_launch':launch,'object_info':self.json(self.root/'actual-object-info.json',{}),'scope':scope,'log':log_ref};spec_ref=self.json(self.root/'adopt-spec.json',spec)
  old23={'status':'generated_decoded_pending_view','prompt_id':'OLD23_NOT_REPLACED','fresh_launch':{'path':'original11044','sha256':'original'},'proof':{'path':'original23','sha256':'original'}};state={'phases':{'start':{'launch':old23['fresh_launch']}},'runs':{'23':deepcopy(old23),'26':{'status':'failed_not_retried','observed_prompt_id':'81ae5388-f4b4-5588-9bdd-dc7d37570e41'}},'history':[{'status':'old_failure_preserved'}]};saved=[]
  task.state=lambda:deepcopy(state);task.save=lambda x:saved.append(deepcopy(x));task.gemma=lambda:types.SimpleNamespace(runtime_api_contract=lambda **k:{'staged_api':{'path':'original23API','sha256':'ecb'}})
  task.dependency=lambda name:types.SimpleNamespace(gemma_result_gate=lambda *a,**k:(prompt,1)) if name=='gemma' else types.SimpleNamespace(decode_media=lambda path:{'width':1024,'height':1024,'full_decode':True})
  task.ops=types.SimpleNamespace(popen=lambda *a,**k:self.fail('Adoption cannot submit a process/GPU job'))
  return task,spec_ref,spec,state,saved
 def test_external26_adopt_is_CPU_only_and_preserves23_launch_and_oldfailure(self):
  task,spec_ref,spec,state,saved=self.adopted_fixture();before=deepcopy(state['runs']['23']);row=task.adopt26(spec_ref['path'])
  self.assertEqual(row['status'],'generated_decoded_pending_view');self.assertFalse(row['adopted_external_run']['GPU_resubmitted']);self.assertEqual(saved[-1]['runs']['23'],before);self.assertEqual(saved[-1]['history'][0],state['history'][0]);self.assertEqual(saved[-1]['phases']['start']['profile'],m.PROFILE);self.assertEqual(m.read(row['telemetry']['path'])['raw_telemetry']['sha256'],spec['telemetry']['sha256']);self.assertNotIn('visual_review',row)
 def test_external26_adopt_rejects_trueguard_without_changing_state(self):
  task,spec_ref,spec,state,saved=self.adopted_fixture();raw=m.read(spec['telemetry']['path']);raw['guard_interrupted']=True;spec['telemetry']=self.json(Path(spec['telemetry']['path']),raw);self.json(Path(spec_ref['path']),spec)
  with self.assertRaises(ValueError):task.adopt26(spec_ref['path'])
  self.assertFalse(saved)
 def test_external26_adopt_rejects_modified_source_interval(self):
  task,spec_ref,spec,state,saved=self.adopted_fixture();scope=m.read(spec['scope']['path']);scope['end_offset']+=1;spec['scope']=self.json(Path(spec['scope']['path']),scope);self.json(Path(spec_ref['path']),spec)
  with self.assertRaises(ValueError):task.adopt26(spec_ref['path'])
  self.assertFalse(saved)

def main():
 stream=io.StringIO();result=unittest.TextTestRunner(stream=stream,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(CPU))
 receipt={'status':'passed_CPU' if result.wasSuccessful() else 'failed_CPU','created_utc':datetime.now(timezone.utc).isoformat(),'subject_path':str(SOURCE),'subject_sha256':hashlib.sha256(SOURCE.read_bytes()).hexdigest(),'tests_run':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'scope':'Original28 temporary/mock fixtures plus two headless child encoding tests using read-only exact installed JLC print AST and actual app.logger LogInterceptor AST. No full Comfy/JLC import, CUDA/Torch, service, assets swap, download, production state or GPU actions.','output':stream.getvalue()}
 comfy=Path(m.read(HERE/'phase2-config.template.json')['comfy_root']);receipt['headless_contract_sources']={name:m.ref(path) for name,path in {'installed_JLC':comfy/'custom_nodes/JLC-Flux2-ControlNet/__init__.py','pinned_JLC':HERE.parent/'later-controlnet-union/JLC/__init__.py','actual_logger':comfy/'app/logger.py'}.items()};receipt['fixture']=m.ref(Path(__file__).resolve())
 (HERE/'phase2-v3-CPU-verification.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8');print(stream.getvalue());raise SystemExit(0 if result.wasSuccessful() else 1)
if __name__=='__main__':main()
