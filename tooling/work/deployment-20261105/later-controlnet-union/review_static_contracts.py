"""Read-only code/header audit; writes only this owned staging folder.

No import of Comfy/Torch/addon, model download, active install or GPU execution.
"""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

import ast
import copy
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
COMFY=Path(str(_spark_root / 'ComfyUI'))
def read(path): return json.loads(Path(path).read_text(encoding="utf-8"))
def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value): path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

def main():
    source=HERE/"JLC"; snapshot=read(HERE/"JLC-source-snapshot-manifest.json")
    assert snapshot["revision"]=="3de82c9acb8b10ae58451e129845fbc673ecbf52"
    for row in snapshot["files"]:
        path=source/row["path"]
        assert path.is_file() and path.stat().st_size==row["size"] and sha(path)==row["sha256"],row["path"]
    trees={}; suspicious=[]; imports=set()
    for path in source.rglob("*.py"):
        tree=ast.parse(path.read_text(encoding="utf-8")); trees[path.relative_to(source).as_posix()]=tree
        for item in ast.walk(tree):
            if isinstance(item,ast.Import): imports.update(n.name.split(".")[0] for n in item.names)
            if isinstance(item,ast.ImportFrom) and item.level==0 and item.module: imports.add(item.module.split(".")[0])
            if isinstance(item,ast.Call):
                call=ast.unparse(item.func)
                if call.startswith(("urllib.","httpx.","requests.get","requests.post","subprocess.","os.system","socket.")) or any(v in call for v in ("hf_hub_download","snapshot_download")):
                    suspicious.append({"path":path.relative_to(source).as_posix(),"line":item.lineno,"call":call})
    node=next(n for n in trees["nodes/jlc_flux2_controlnet_orchestrator_node.py"].body if isinstance(n,ast.ClassDef) and n.name=="JLCFlux2ControlNetOrchestrator")
    method=next(n for n in node.body if isinstance(n,ast.FunctionDef) and n.name=="INPUT_TYPES")
    returned=next(n for n in method.body if isinstance(n,ast.Return))
    class Names(ast.NodeTransformer):
        def visit_Name(self,item):
            assert item.id=="MAX_CONTROL_SLOTS",item.id
            return ast.copy_location(ast.Constant(4),item)
    schema=ast.literal_eval(Names().visit(copy.deepcopy(returned.value)))
    base=HERE.parent/"flux2/24-FLUX2Dev.api.json"; api=read(base)
    api["14"]={"class_type":"JLCFlux2ControlNetLoader","inputs":{"controlnet_name":"FLUX.2-dev-Fun-Controlnet-Union-2602.safetensors"}}
    api["15"]={"class_type":"LoadImage","inputs":{"image":"CONTROL_MAPS_REQUIRED/pose-two-people.png"}}
    api["16"]={"class_type":"LoadImage","inputs":{"image":"CONTROL_MAPS_REQUIRED/depth-two-people.png"}}
    api["17"]={"class_type":"JLCFlux2ControlNetOrchestrator","inputs":{"controlnet":["14",0],"conditioning":["4",0],"vae":["11",0],"control_image_1":["15",0],"control_image_2":["16",0],"slot_count":2,"strength_1":0.5,"start_percent_1":0.,"end_percent_1":1.,"strength_2":0.5,"start_percent_2":0.,"end_percent_2":1.,"diagnostics":True}}
    api["5"]["inputs"]["conditioning"]=["17",0]
    api["13"]["inputs"]["filename_prefix"]="SparkAI/FLUX2Union/PLANNED_Pose_Depth"
    inputs=api["17"]["inputs"]
    assert set(schema["required"]).issubset(inputs) and set(inputs).issubset(set(schema["required"])|set(schema["optional"]))
    for item in api.values():
        for value in item["inputs"].values():
            if isinstance(value,list) and len(value)==2 and isinstance(value[1],int): assert str(value[0]) in api
    planned=HERE/"FLUX2-Union-Pose-Depth.api.planned.json";save(planned,api)
    text=lambda relative:(COMFY/relative).read_text(encoding="utf-8")
    checks={
        "CoreModelPatcher_dynamic_startup_alias":"comfy.model_patcher.CoreModelPatcher = comfy.model_patcher.ModelPatcherDynamic" in text("main.py"),
        "safe_file_metadata_signature":"def load_torch_file(ckpt, safe_load=False, device=None, return_metadata=False)" in text("comfy/utils.py"),
        "Flux_diffusion_wrapper":"WrappersMP.DIFFUSION_MODEL" in text("comfy/ldm/flux/model.py"),
        "Flux_double_block_patch_seam":'("double_block", i)' in text("comfy/ldm/flux/model.py"),
        "CoreModelPatcher_symbol":"CoreModelPatcher = ModelPatcher" in text("comfy/model_patcher.py"),
        "additional_model_discovery":"control_models += m.get_models()" in text("comfy/sampler_helpers.py"),
        "TransformerOptionsHook":"class TransformerOptionsHook" in text("comfy/hooks.py"),
        "copy_nested_dicts":"def copy_nested_dicts" in text("comfy/patcher_extension.py"),
        "add_wrapper_with_key":"def add_wrapper_with_key" in text("comfy/patcher_extension.py"),
        "archive_model_dtypes":"def archive_model_dtypes" in text("comfy/model_management.py"),
        "Flux_attention_mask_signature":"def attention(q: Tensor, k: Tensor, v: Tensor, pe: Tensor, mask=None" in text("comfy/ldm/flux/math.py"),
    }
    assert all(checks.values()),checks
    packages={name:importlib.metadata.version(name) for name in ("torch","numpy","pillow","einops","safetensors","aiohttp")}
    report={
        "status":"staged_static_source_contract_review_only","created_utc":datetime.now(timezone.utc).isoformat(),
        "repo":"Damkohler/JLC-Flux2-ControlNet","revision":snapshot["revision"],
        "snapshot_files":len(snapshot["files"]),"snapshot_bytes":snapshot["total_bytes"],"python_AST_parsed":len(trees),
        "static_native_core_API_checks":checks,"packages_present":packages,"additional_declared_pip_dependencies":[],
        "network_or_process_calls_found_by_AST":suspicious,
        "import_side_effects":["Print node version/status", "Construct empty bounded CPU-cache objects", "Register local static web route using existing PromptServer.instance; import inside Comfy server lifecycle"],
        "ARM64":"Pure Python addon uses existing Torch/einops/Pillow/NumPy. No addon DLL, custom CUDA, Triton, xFormers or ONNX dependency found. Live import/GPU runtime untested.",
        "precision":{"source_header":"76 BF16 tensors, 8,232,497,152 tensor bytes", "dense_loader":"Native unet_dtype/manual_cast chooses BF16/F16/F32; disable_fast_fp8=True; source dense header has no quant descriptors", "expected":"BF16 is first supported type unless an explicit global override applies; verify runtime inference_dtype later", "intermediates":"No claim of all-BF16 operations: native RoPE and diagnostic norms use FP32"},
        "lifecycle":{
            "load":"Lazy thread-locked shared handle; safe CPU/mmap file loading; dense meta+assign; checks all missing/unexpected/meta tensors; native CoreModelPatcher owns model",
            "dynamic":"Comfy startup aliases CoreModelPatcher to ModelPatcherDynamic; addon follows alias. Control branch constructor keeps fast_disk default False",
            "sampling":"get_models discovery materializes before load_models_gpu and pre_run",
            "two_branches":"Copy configurations share one lazy handle/CoreModelPatcher; get_models identity-deduplicates; previous_controlnet cleared on children",
            "composition":"Each branch runs once in flat loop per forward, synchronize between CUDA children; weighted residuals inject once at blocks0/2/4/6 and release after each block",
            "cleanup":"Children reset hints/timing/diagnostics; model stays under Comfy ownership. Default hint CPU cache bounded to32 entries/256MiB unless overridden",
            "attention":"Comfy native Flux attention helper; no addon attention binary", "global_monkey_patch_found":False,
        },
        "limitations":[
            "No real Comfy import, 8GB materialization or GPU render performed",
            "Extra activation memory estimate is zero in current control implementation; real dual-control residuals and KV activations need measurement with headroom",
            "BF16 base about60GiB plus side7.67GiB exceeds64GiB GPU; offload required",
            "OpenPose/Depth preprocessors not included; planned LoadImage maps do not yet exist",
            "Orchestrator must be sole control; no chained Apply controls. FluxGuidance metadata survives clean conditioning insertion",
            "Some model/composition docstrings retain old parity/reference-skip claims; review followed current hooks/execute_side_branch code",
            "Local frontend static mount only; complete small snapshot includes required6973B icon",
        ],
        "graph":{"path":str(planned),"sha256":sha(planned),"source24_api":str(base),"source24_sha256":sha(base),"API_node_count":len(api),"JLC_required_input_keys_match":True,"link_nodes_exist":True,"queued":False,"runnable_now":False,"blocked_by":["User deferred until24/25 QA", "Extension not installed", "Weight not downloaded", "Control maps not provided"]},
        "model_bytes_downloaded":0,"gpu_submissions":0,"active_core_custom_nodes_packages_modified":False,
    }
    save(HERE/"JLC-compatibility-review.json",report)
    print(json.dumps({k:report[k] for k in ("status","snapshot_files","snapshot_bytes","python_AST_parsed","static_native_core_API_checks","packages_present","network_or_process_calls_found_by_AST","graph")},ensure_ascii=False,indent=2))

if __name__=="__main__": main()
