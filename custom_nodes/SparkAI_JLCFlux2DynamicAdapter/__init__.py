"""Scoped JLC26 adapter for Comfy0.42 dynamic ModelPatcher.

Moves only the pinned JLC AllConditioning transformer-options wrapper to a
shared-base MODEL clone. Unknown hooks/chains/multi-GPU fail closed. Upstream
JLC files, tensor/RNG operations, source dtype and control strengths are unchanged.
Import is standard-library only; Comfy is loaded lazily inside the backend call.
"""
import hashlib
import inspect
import json
import logging
from pathlib import Path

WRAPPER_KEY='jlc_flux2_controlnet.execute_only'
HOOKS_SHA='7b37558ba5ace662dc633e21a792024b6a1f281eb93ed2e2eee32851e583ccbe'
COMPOSITION_SHA='db1af2c6cd0ce1aa919aa9826f244ec9f42a40746c136c9ad73d2131424593af'
CONTROL_SHA='3402fdf355a6a24d18926ff612d5caa76bf79f704164f75aa3319a2ccf2d2bff'
PREFIX='[SparkAI JLC DynamicAdapter] '

def require(value,message):
 if not value:raise RuntimeError('SparkAI JLC dynamic adapter: '+message)

class RuntimeAPI:
 def __init__(self):
  import comfy.hooks
  import comfy.patcher_extension
  import comfy.sampler_helpers
  self.TransformerOptionsHook=comfy.hooks.TransformerOptionsHook
  self.AllConditioning=comfy.hooks.EnumHookScope.AllConditioning
  self.DIFFUSION_MODEL=comfy.patcher_extension.WrappersMP.DIFFUSION_MODEL
  self.copy_options=comfy.patcher_extension.copy_nested_dicts
  self.merge=comfy.patcher_extension.merge_nested_dicts
  self.cond_has_hooks=comfy.sampler_helpers.cond_has_hooks
 def source_pin(self,obj,expected):
  path=Path(inspect.getfile(obj)).resolve()
  require(path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest()==expected,'upstream JLC implementation differs from reviewed source: '+str(path))

def _no_multigpu(value):
 require(not getattr(value,'multigpu_clones',{}),'multi-GPU control clones are outside this reviewed adapter')
 require(getattr(value,'previous_controlnet',None) is None,'chained previous controls are outside this reviewed adapter')

def _known_control(control,api):
 require(type(control).__name__=='JLCFlux2ComposedControl' and type(control).__module__.endswith('.jlc_flux2_controlnet.composition'),'expected the pinned two-branch JLC composite')
 api.source_pin(type(control),COMPOSITION_SHA);_no_multigpu(control)
 children=getattr(control,'children',())
 require(len(children)==2,'exactly two active Pose/Depth branches required')
 for child in children:
  require(type(child).__name__=='JLCFlux2Control' and type(child).__module__.endswith('.jlc_flux2_controlnet.control'),'unknown child control implementation')
  api.source_pin(type(child),CONTROL_SHA);_no_multigpu(child)
  require(child.extra_hooks is None,'child hooks cannot be silently removed')
  require(child.lazy_handle is not None,'expected a shared lazy checkpoint owner')
  require(child.strength>0 and 0<=child.timestep_percent_range[0]<child.timestep_percent_range[1]<=1,'both branches must remain active')
 require(children[0].lazy_handle is children[1].lazy_handle,'branches do not share one side-weight owner')
 groups=control.get_extra_hooks()
 require(len(groups)==1 and groups[0] is control.extra_hooks,'unexpected recursive/extra hook groups')
 group=groups[0];hooks=getattr(group,'hooks',())
 require(len(hooks)==1 and type(hooks[0]) is api.TransformerOptionsHook,'unknown/weight hooks cannot be silently removed')
 hook=hooks[0];require(hook.hook_scope==api.AllConditioning,'only the native AllConditioning JLC wrapper is supported')
 options=hook.transformers_dict
 require(isinstance(options,dict) and set(options)=={'wrappers'},'JLC hook contains additional transformer behavior')
 wrappers=options['wrappers'];require(set(wrappers)=={api.DIFFUSION_MODEL},'JLC hook contains additional wrapper categories')
 keyed=wrappers[api.DIFFUSION_MODEL];require(set(keyed)=={WRAPPER_KEY},'unknown JLC wrapper key')
 functions=keyed[WRAPPER_KEY];require(isinstance(functions,list) and len(functions)==1,'JLC injection must occur exactly once')
 function=functions[0]
 require(getattr(function,'__name__',None)=='flux2_injection_wrapper' and getattr(function,'__module__','').endswith('.jlc_flux2_controlnet.hooks'),'unknown injection wrapper')
 require(getattr(function,'__self__',None) is None and getattr(function,'__closure__',None) is None,'JLC wrapper must be the reviewed stateless global function')
 api.source_pin(function,HOOKS_SHA)
 return options,function

def adapt_scoped(model,conditioning,api=None):
 api=api or RuntimeAPI()
 require(model.is_dynamic(),'a dynamic ModelPatcher is required; no hidden static fallback')
 require(not getattr(model,'is_multigpu_base_clone',False) and not model.model_options.get('multigpu_clones'),'multi-GPU base clones are outside this reviewed adapter')
 require(not getattr(model,'get_additional_models_with_key',lambda key:[])('multigpu'),'multi-GPU additional models are outside this reviewed adapter')
 diffusion=getattr(model.model,'diffusion_model',None)
 require(diffusion is not None and getattr(diffusion,'hidden_size',None)==6144 and getattr(diffusion,'in_channels',None)==128 and getattr(diffusion,'patch_size',None)==1 and getattr(getattr(diffusion,'params',None),'global_modulation',False),'expected native full FLUX2 geometry')
 require(isinstance(conditioning,(list,tuple)) and conditioning,'empty/invalid conditioning')
 controls=[]
 for pair in conditioning:
  require(isinstance(pair,(list,tuple)) and len(pair)==2 and isinstance(pair[1],dict),'invalid native conditioning pair')
  require('hooks' not in pair[1],'explicit conditioning hooks are outside this reviewed adapter')
  control=pair[1].get('control');require(control is not None,'JLC control is missing')
  if not any(control is existing for existing in controls):controls.append(control)
 require(len(controls)==1,'multiple conditioning control owners are outside this reviewed adapter')
 control=controls[0];options,function=_known_control(control,api)
 for key in ('transformer_options','to_load_options'):
  existing=model.model_options.get(key,{}).get('wrappers',{}).get(api.DIFFUSION_MODEL,{})
  require(WRAPPER_KEY not in existing and not any(function in values for values in existing.values()),'JLC wrapper already attached; refusing double injection')
 direct=getattr(model,'wrappers',{}).get(api.DIFFUSION_MODEL,{})
 require(WRAPPER_KEY not in direct and not any(function in values for values in direct.values()),'JLC wrapper already attached directly to MODEL')
 copied=control.copy()
 require(copied is not control and len(copied.children)==2,'control.copy did not produce independent control metadata')
 for before,after in zip(control.children,copied.children):
  require(before is not after and after.lazy_handle is before.lazy_handle and after.control_model is before.control_model and after.control_model_wrapped is before.control_model_wrapped,'control copy duplicated or changed shared side weights')
  require(after.cond_hint_original is before.cond_hint_original and after.vae is before.vae and after.strength==before.strength and after.timestep_percent_range==before.timestep_percent_range,'control copy changed hint/strength/range/VAE')
  _no_multigpu(after);require(after.extra_hooks is None,'copied child unexpectedly acquired hooks')
 copied_options,copied_function=_known_control(copied,api)
 require(copied_function is function,'copied control changed the stateless injection function')
 options,function=copied_options,copied_function
 copied.extra_hooks=None
 require(copied.get_extra_hooks()==[],'copied control still exposes hooks')
 output=[[pair[0],{**pair[1],'control':copied}] for pair in conditioning]
 require(not api.cond_has_hooks(output),'native cond_has_hooks would still force a static delegate')
 clone=model.clone()
 require(clone is not model and clone.model is model.model and clone.is_dynamic(),'MODEL clone did not share the dynamic base')
 clone.model_options=api.copy_options(model.model_options)
 # This is exactly TransformerOptionsHook.add_hook_patches(AllConditioning),
 # without registering a conditioning hook or adding another MODEL wrapper.
 api.merge(clone.model_options,{'transformer_options':api.copy_options(options),'to_load_options':api.copy_options(options)},copy_dict1=False)
 count=len(clone.model_options['transformer_options']['wrappers'][api.DIFFUSION_MODEL][WRAPPER_KEY])
 require(count==1 and clone.model_options['transformer_options']['wrappers'][api.DIFFUSION_MODEL][WRAPPER_KEY][0] is function,'wrapper transfer changed injection identity/count')
 require(control.extra_hooks is not None and len(control.get_extra_hooks())==1,'original control was mutated')
 facts={'event':'attached','adapter_version':1,'shared_base_model':clone.model is model.model,'dynamic':clone.is_dynamic(),'known_hooks_removed':1,'control_branches':len(copied.children),'cond_has_hooks':api.cond_has_hooks(output),'injection_wrappers':count,'original_control_unchanged':True,'copied_control_hook_migrated':True,'stateless_wrapper':True,'node_source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'wrapper_source_sha256':HOOKS_SHA,'precision_policy':'unchanged native runtime; not all intermediates BF16'}
 logging.info(PREFIX+json.dumps(facts,sort_keys=True,separators=(',',':')))
 return clone,output,facts

class SparkAIJLCFlux2DynamicAdapter:
 @classmethod
 def INPUT_TYPES(cls):return {'required':{'model':('MODEL',),'conditioning':('CONDITIONING',)}}
 RETURN_TYPES=('MODEL','CONDITIONING')
 RETURN_NAMES=('model','conditioning')
 FUNCTION='adapt'
 CATEGORY='SparkAI/compatibility'
 DESCRIPTION='Keep pinned two-branch FLUX2 JLC control on a shared dynamic base; no precision/quality change.'
 def adapt(self,model,conditioning):return adapt_scoped(model,conditioning)[:2]

NODE_CLASS_MAPPINGS={'SparkAIJLCFlux2DynamicAdapter':SparkAIJLCFlux2DynamicAdapter}
NODE_DISPLAY_NAME_MAPPINGS={'SparkAIJLCFlux2DynamicAdapter':'FLUX2 双控制动态内存适配'}
