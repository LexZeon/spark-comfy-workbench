"""CPU fixtures; real pinned JLC wrapper math runs on tiny CPU tensors only."""
import ast
from copy import copy
from datetime import datetime,timezone
import hashlib
import io
import json
import logging
from pathlib import Path
import types
import unittest
from unittest.mock import patch
from typing import Callable

HERE=Path(__file__).resolve().parent
NODE=HERE/'SparkAI_JLCFlux2DynamicAdapter/__init__.py'
COMFY=Path(__file__).resolve().parents[5]/'not-used'
WORKSPACE=HERE.parents[3]
COMFY=Path(json.loads((HERE.parents[1]/'later-system-orchestration/phase2-config.template.json').read_text(encoding='utf-8'))['comfy_root'])
def module(path,name):
 out=types.ModuleType(name);out.__file__=str(path);exec(compile(path.read_text(encoding='utf-8'),str(path),'exec'),out.__dict__);return out
m=module(NODE,'adapter_cpu_subject')
pe=module(COMFY/'comfy/patcher_extension.py','actual_native_patcher_extension_CPU')

class TransformerOptionsHook:
 def __init__(self,options,hook_scope='all'):self.transformers_dict=options;self.hook_scope=hook_scope
 def clone(self):return TransformerOptionsHook(self.transformers_dict,self.hook_scope)
class Group:
 def __init__(self,hooks=()):self.hooks=list(hooks)
 def add(self,h):self.hooks.append(h)
 def clone(self):return Group([h.clone() for h in self.hooks])

HOOK_FILE=HERE.parent/'JLC/jlc_flux2_controlnet/hooks.py'
hook_ns={'__name__':'fixture.jlc_flux2_controlnet.hooks','logging':logging,'Callable':Callable,'CONTROL_LAYERS':(0,2,4,6),'EXPECTED_FLUX2_LATENT_CHANNELS':128,'EXPECTED_FLUX2_PATCH_SIZE':1,'PROJECT_LOG_PREFIX':'[CPU synthetic]','REQUESTS_KEY':'jlc_flux2_controlnet_requests','WRAPPER_KEY':m.WRAPPER_KEY,'comfy':types.SimpleNamespace(patcher_extension=pe,hooks=types.SimpleNamespace(HookGroup=Group,TransformerOptionsHook=TransformerOptionsHook,EnumHookScope=types.SimpleNamespace(AllConditioning='all')))}
tree=ast.parse(HOOK_FILE.read_text(encoding='utf-8'));exec(compile(ast.Module(body=[n for n in tree.body if isinstance(n,ast.FunctionDef)],type_ignores=[]),str(HOOK_FILE),'exec'),hook_ns)

def make_group():return hook_ns['make_injection_hook_group']()
class JLCFlux2Control:
 def __init__(self,owner,value):
  self.lazy_handle=owner;self.value=value;self.control_model=None;self.control_model_wrapped=None;self.extra_hooks=None;self.previous_controlnet=None;self.multigpu_clones={};self.cond_hint_original=object();self.vae=object();self.strength=.5;self.timestep_percent_range=(0.,1.);self.calls=0;self.pre_calls=0;self.runtime_states=set()
 def copy(self):
  c=JLCFlux2Control(self.lazy_handle,self.value)
  for k in ('control_model','control_model_wrapped','cond_hint_original','vae','strength','timestep_percent_range'):setattr(c,k,getattr(self,k))
  return c
 def get_models(self):
  if self.lazy_handle.materialized is None:self.lazy_handle.materialized=object();self.lazy_handle.materializations+=1
  return [self.lazy_handle.materialized]
 def pre_run(self,*args):self.pre_calls+=1
 def cleanup(self):self.pre_calls=0;self.runtime_states.clear()
 def set_previous_controlnet(self,previous):self.previous_controlnet=previous
 def get_control(self,x,t,cond,batch,options):options.setdefault('jlc_flux2_controlnet_requests',[]).append({'control':self,'strength':self.strength})
 def execute_side_branch(self,request,*,img,**kwargs):
  import torch
  self.calls+=1;self.runtime_states.add(self.calls);return [torch.full_like(img,self.value) for _ in range(4)]
 def note_diagnostic_sidebranch(self,*args):pass
JLCFlux2Control.__module__='fixture.jlc_flux2_controlnet.control'
class JLCFlux2ComposedControl:
 def __init__(self,children):self.children=tuple(children);self.extra_hooks=make_group();self.previous_controlnet=None;self.multigpu_clones={};self.wrapper_calls=0;self.injections=[];self._injected_blocks=set()
 def copy(self):
  c=JLCFlux2ComposedControl([x.copy() for x in self.children]);c.extra_hooks=self.extra_hooks.clone();return c
 def get_extra_hooks(self):return [self.extra_hooks] if self.extra_hooks is not None else []
 def get_models(self):return list(dict.fromkeys(x for c in self.children for x in c.get_models()))
 def pre_run(self,*args):
  for c in self.children:c.pre_run(*args)
 def cleanup(self):
  for c in self.children:c.cleanup()
 def note_diagnostic_wrapper(self,*args):self.wrapper_calls+=1
 def note_composition(self,*args):pass
 def note_composed_injection(self,**kwargs):self.injections.append(kwargs['block_index'])
JLCFlux2ComposedControl.__module__='fixture.jlc_flux2_controlnet.composition'
comp_path=HERE.parent/'JLC/jlc_flux2_controlnet/composition.py';comp_tree=ast.parse(comp_path.read_text(encoding='utf-8'));comp_class=next(n for n in comp_tree.body if isinstance(n,ast.ClassDef) and n.name=='JLCFlux2ComposedControl');comp_ns={'REQUESTS_KEY':'jlc_flux2_controlnet_requests','_EMPTY_CONTROL':{'input':[],'middle':[],'output':[]}}
exec(compile(ast.Module(body=[n for n in comp_class.body if isinstance(n,ast.FunctionDef) and n.name in {'get_control','cleanup'}],type_ignores=[]),str(comp_path),'exec'),comp_ns)
JLCFlux2ComposedControl.get_control=comp_ns['get_control'];JLCFlux2ComposedControl.cleanup=comp_ns['cleanup']

cond_tree=ast.parse((COMFY/'comfy/sampler_helpers.py').read_text(encoding='utf-8'));cond_ns={};exec(compile(ast.Module(body=[n for n in cond_tree.body if isinstance(n,ast.FunctionDef) and n.name=='cond_has_hooks'],type_ignores=[]),'actual_sampler_helpers_cond_has_hooks','exec'),cond_ns)
class API:
 TransformerOptionsHook=TransformerOptionsHook
 AllConditioning='all'
 DIFFUSION_MODEL=pe.WrappersMP.DIFFUSION_MODEL
 copy_options=staticmethod(pe.copy_nested_dicts)
 merge=staticmethod(pe.merge_nested_dicts)
 cond_has_hooks=staticmethod(cond_ns['cond_has_hooks'])
 def source_pin(self,obj,sha):
  if callable(obj) and getattr(obj,'__name__','')=='flux2_injection_wrapper':assert hashlib.sha256(Path(obj.__code__.co_filename).read_bytes()).hexdigest()==sha
  else:assert sha in {m.CONTROL_SHA,m.COMPOSITION_SHA} # explicit mocked classes, actual files separately verified

class Base:
 hidden_size=6144;num_heads=48;in_channels=128;patch_size=1;params=types.SimpleNamespace(global_modulation=True);double_blocks=[None]*8
 def forward(self,x,timestep,context,y=None,guidance=None,ref_latents=None,control=None,transformer_options=None,**kwargs):
  img=x
  for i in range(8):
   args={'img':img,'txt':context,'vec':y,'pe':None,'attn_mask':None}
   block=lambda a:{'img':a['img']*1.01,'txt':a['txt']}
   replacement=transformer_options.get('patches_replace',{}).get('dit',{}).get(('double_block',i))
   img=(replacement(args,{'original_block':block}) if replacement else block(args))['img']
  return img
class Model:
 def __init__(self):self.model=types.SimpleNamespace(diffusion_model=Base());self.model_options={};self.is_multigpu_base_clone=False;self.wrappers={};self.clone_calls=0;self.delegate_calls=0
 def is_dynamic(self):return True
 def get_additional_models_with_key(self,key):return []
 def clone(self):self.clone_calls+=1;c=Model();c.model=self.model;c.model_options=pe.copy_nested_dicts(self.model_options);return c
 def get_non_dynamic_delegate(self):self.delegate_calls+=1;return self

class CPU(unittest.TestCase):
 def setUp(self):
  self.api=API();self.model=Model();owner=types.SimpleNamespace(materialized=None,materializations=0);self.control=JLCFlux2ComposedControl([JLCFlux2Control(owner,2.),JLCFlux2Control(owner,3.)]);self.embedding=object();self.conds=[[self.embedding,{'control':self.control,'preserved':'yes'}]]
 def adapt(self):return m.adapt_scoped(self.model,self.conds,self.api)
 def test_import_no_Comfy_or_Torch_import(self):
  source=NODE.read_text(encoding='utf-8');tree=ast.parse(source)
  self.assertFalse(any(isinstance(n,ast.Import) and any(a.name.startswith(('comfy','torch')) for a in n.names) for n in tree.body))
 def test_upstream31_source_files_unchanged(self):
  manifest=json.loads((HERE.parent/'JLC-source-snapshot-manifest.json').read_text(encoding='utf-8'));self.assertEqual(len(manifest['files']),31)
  for row in manifest['files']:self.assertEqual(hashlib.sha256((HERE.parent/'JLC'/row['path']).read_bytes()).hexdigest(),row['sha256'])
 def test_shared_dynamic_base_and_no_delegate(self):
  clone,conds,facts=self.adapt();self.assertIs(clone.model,self.model.model);self.assertIsNot(clone,self.model);self.assertTrue(clone.is_dynamic());self.assertFalse(API.cond_has_hooks(conds));self.assertEqual(self.model.delegate_calls,0);self.assertEqual(facts['injection_wrappers'],1)
 def test_native_CFGGuider_branch_avoids_delegate_only_after_adapter(self):
  # Exact native condition, without importing Comfy CUDA management.
  if self.model.is_dynamic() and API.cond_has_hooks(self.conds):self.model.get_non_dynamic_delegate()
  self.assertEqual(self.model.delegate_calls,1);clone,conds,_=self.adapt()
  if clone.is_dynamic() and API.cond_has_hooks(conds):clone.get_non_dynamic_delegate()
  self.assertEqual(clone.delegate_calls,0)
 def test_copy_isolation_and_no_tensor_or_weight_clone(self):
  clone,conds,_=self.adapt();c=conds[0][1]['control'];self.assertIsNot(c,self.control);self.assertIs(conds[0][0],self.embedding);self.assertIsNot(conds[0][1],self.conds[0][1]);self.assertIsNotNone(self.control.extra_hooks)
  for x,y in zip(self.control.children,c.children):self.assertIsNot(x,y);self.assertIs(x.lazy_handle,y.lazy_handle);self.assertIs(x.cond_hint_original,y.cond_hint_original);self.assertIsNot(x.runtime_states,y.runtime_states)
  clone.model_options['transformer_options']['wrappers']['diffusion_model'][m.WRAPPER_KEY].clear();self.assertEqual(self.model.model_options,{})
 def test_shared_side_get_models_pre_run_cleanup_preserved(self):
  _,conds,_=self.adapt();c=conds[0][1]['control'];self.assertEqual(len(c.get_models()),1);self.assertEqual(c.children[0].lazy_handle.materializations,1);c.pre_run(None,None);self.assertTrue(all(x.pre_calls==1 for x in c.children));c.cleanup();self.assertTrue(all(x.pre_calls==0 for x in c.children));self.assertTrue(all(x.pre_calls==0 for x in self.control.children))
 def test_known_wrapper_same_native_AllConditioning_transfer(self):
  options=self.control.extra_hooks.hooks[0].transformers_dict;native=pe.copy_nested_dicts(self.model.model_options);pe.merge_nested_dicts(native,{'transformer_options':options,'to_load_options':options},copy_dict1=False)
  clone,_,_=self.adapt();self.assertEqual(clone.model_options,native)
 def test_preserve_existing_MODEL_wrapper(self):
  other=lambda executor,*a,**k:executor(*a,**k)
  pe.add_wrapper_with_key('diffusion_model','other',other,self.model.model_options,is_model_options=True)
  clone,_,_=self.adapt();wrappers=pe.get_all_wrappers('diffusion_model',clone.model_options,is_model_options=True);self.assertEqual(wrappers,[other,hook_ns['flux2_injection_wrapper']]);self.assertEqual(len(pe.get_all_wrappers('diffusion_model',self.model.model_options,is_model_options=True)),1)
 def test_unknown_conditioning_hook_refused(self):
  self.conds[0][1]['hooks']=None
  with self.assertRaises(RuntimeError):self.adapt()
 def test_unknown_weight_hook_refused(self):
  self.control.extra_hooks.hooks.append(object())
  with self.assertRaises(RuntimeError):self.adapt()
 def test_unknown_scope_refused(self):
  self.control.extra_hooks.hooks[0].hook_scope='per-conditioning'
  with self.assertRaises(RuntimeError):self.adapt()
 def test_extra_transformer_behavior_refused(self):
  self.control.extra_hooks.hooks[0].transformers_dict={**self.control.extra_hooks.hooks[0].transformers_dict,'callbacks':{}}
  with self.assertRaises(RuntimeError):self.adapt()
 def test_child_hooks_or_chains_refused(self):
  self.control.children[0].extra_hooks=Group()
  with self.assertRaises(RuntimeError):self.adapt()
  self.control.children[0].extra_hooks=None;self.control.previous_controlnet=object()
  with self.assertRaises(RuntimeError):self.adapt()
 def test_multigpu_refused(self):
  self.model.model_options['multigpu_clones']={'cuda:1':object()}
  with self.assertRaises(RuntimeError):self.adapt()
 def test_disabled_branch_refused(self):
  self.control.children[1].strength=0
  with self.assertRaises(RuntimeError):self.adapt()
 def test_duplicate_existing_injection_refused(self):
  pe.add_wrapper_with_key('diffusion_model',m.WRAPPER_KEY,hook_ns['flux2_injection_wrapper'],self.model.model_options,is_model_options=True)
  with self.assertRaises(RuntimeError):self.adapt()
 def test_same_direct_MODEL_wrapper_under_other_key_refused(self):
  self.model.wrappers={'diffusion_model':{'another-key':[hook_ns['flux2_injection_wrapper']]}}
  with self.assertRaises(RuntimeError):self.adapt()
 def test_source_pin_failure_preserves_original(self):
  self.api.source_pin=lambda *a:(_ for _ in ()).throw(RuntimeError('source differs'))
  with self.assertRaises(RuntimeError):self.adapt()
  self.assertIsNotNone(self.control.extra_hooks);self.assertEqual(self.model.clone_calls,0)
 def test_wrong_geometry_or_static_refused(self):
  self.model.model.diffusion_model=types.SimpleNamespace(hidden_size=5120)
  with self.assertRaises(RuntimeError):self.adapt()
 def test_pinned_composite_requests_bind_COPY_and_cleanup_isolated(self):
  _,conds,_=self.adapt();copied=conds[0][1]['control'];options={};copied.get_control(None,None,{},1,options);requests=options['jlc_flux2_controlnet_requests']
  self.assertEqual(len(requests),2);self.assertTrue(all(r['owner'] is copied for r in requests));self.assertEqual([r['control'] for r in requests],list(copied.children));self.assertEqual([r['composition_slot'] for r in requests],[1,2])
  self.control.children[0].runtime_states.add('original');copied.children[0].runtime_states.add('copy');copied.cleanup();self.assertEqual(self.control.children[0].runtime_states,{'original'});self.assertFalse(copied.children[0].runtime_states);self.assertIsNotNone(self.control.extra_hooks);self.assertIsNone(copied.extra_hooks)
  self.model.is_dynamic=lambda:False
  with self.assertRaises(RuntimeError):self.adapt()
 def test_actual_pinned_JLC_CPU_math_equivalence_once_and_RNG_unchanged(self):
  import torch
  self.assertFalse(torch.cuda.is_initialized());hook_ns['torch']=torch;rng=torch.random.get_rng_state().clone()
  clone,adapted,_=self.adapt();self.assertTrue(torch.equal(rng,torch.random.get_rng_state()))
  def evaluate(options,control):
   options=pe.copy_nested_dicts(options);control.get_control(None,None,{},1,options);self.assertTrue(all(r['owner'] is control for r in options['jlc_flux2_controlnet_requests']))
   base=self.model.model.diffusion_model;wrappers=pe.get_all_wrappers('diffusion_model',options)
   with patch.object(torch.cuda,'synchronize',side_effect=AssertionError('No GPU calls')):return pe.WrapperExecutor.new_class_executor(base.forward,base,wrappers).execute(torch.ones((1,2,6144),device='cpu'),torch.zeros(1,device='cpu'),torch.ones((1,1,6144),device='cpu'),torch.zeros((1,6144),device='cpu'),None,None,None,options)
  opts=self.control.extra_hooks.hooks[0].transformers_dict;native={};pe.merge_nested_dicts(native,{'transformer_options':opts,'to_load_options':opts},copy_dict1=False)
  original=evaluate(native['transformer_options'],self.control);migrated_control=adapted[0][1]['control'];migrated=evaluate(clone.model_options['transformer_options'],migrated_control)
  self.assertTrue(torch.equal(original,migrated));self.assertEqual([c.calls for c in self.control.children],[1,1]);self.assertEqual([c.calls for c in migrated_control.children],[1,1]);self.assertEqual(migrated_control.injections,[0,2,4,6]);self.assertEqual(migrated_control.wrapper_calls,1)
  migrated_again=evaluate(clone.model_options['transformer_options'],migrated_control);self.assertTrue(torch.equal(migrated,migrated_again));self.assertEqual([c.calls for c in migrated_control.children],[2,2]);self.assertEqual([c.calls for c in self.control.children],[1,1]);self.assertEqual(migrated_control.injections,[0,2,4,6,0,2,4,6]);self.assertTrue(torch.equal(rng,torch.random.get_rng_state()));self.assertFalse(torch.cuda.is_initialized())

def main():
 stream=io.StringIO();result=unittest.TextTestRunner(stream=stream,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(CPU))
 receipt={'status':'passed_CPU' if result.wasSuccessful() else 'failed_CPU','created_utc':datetime.now(timezone.utc).isoformat(),'node':{'path':str(NODE),'sha256':hashlib.sha256(NODE.read_bytes()).hexdigest()},'fixture':{'path':str(Path(__file__).resolve()),'sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()},'tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'scope':'Mock ModelPatcher/control classes and actual native pure-Python patcher_extension/cond_has_hooks; actual pinned JLC wrapper functions execute on tiny CPU torch tensors, CUDA remains uninitialized. No real weights, GPU, service, install or production state mutations.','output':stream.getvalue()}
 (HERE/'adapter-CPU-verification.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8');print(stream.getvalue());raise SystemExit(0 if result.wasSuccessful() else 1)
if __name__=='__main__':main()
