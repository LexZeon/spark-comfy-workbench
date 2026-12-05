"""V3: assemble genuine shared-dynamic26 evidence; never creates a pass/view/runtime.

No import I/O, network, Torch, model hashing/decoding, service control or GPU work.
Required successes and operator views must already exist. This is metadata and
small-artifact assembly, not final verification: unified_completion_v3 performs
fresh native full model SHA and CPU media decode after assembly.
"""
from __future__ import annotations
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import types
import urllib.parse
import uuid

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
REPORT_MODULE_SHA="c6f667a81472ac5e2fd5962045e372d01af2915aa964d3100d82f27d59a255a0"
PROFILE="union26_dynamic_adapter_v1"
ADAPTER_SHA="4cba097c4934fb4013a0c6f712757e35aa25376187b94ecd4bfc77e2c241664d"
ADAPTER_REVIEW_SHA="6a7328f4607627916e76560d31864038e3b4680904cf58f49c3219a822d8816b"
CONTRACT26_SHA="c0786646b30c3424204bbbe9e1ff6fe8cbe88b641c7a53f8a9f32671fd5ca929"
API26_SHA="0b6eadf138743c6129026bd24ded3e16d8c45d160fdb25971a71f4d13248b5a1"
UI26_SHA="f649509926c2e5b8fdb67ae5d1649b4d986ffa28b2870564a01e24c1e5758a9f"
PREVIOUS26_API_SHA="565632c7d560e8fe48242606e1358bc1387c17977c0231460e7014fcfb773854"
PREVIOUS26_UI_SHA="a001f76ddc6deb4fd4d0a14097a615123426c33af4897277430c06ce2a42c27e"
FAILED26_PROMPT="81ae5388-f4b4-5588-9bdd-dc7d37570e41"
P23="cfb1ca35-8fe9-5da1-bfab-02ee79ffb5d1"
RESULT23_SHA="6598b1e95d522c96728a9475cecdc59a20614c09de663e539813af4220a031a7"
LAUNCH23_SHA="26d25c305181f080daeffac7606e57c4ffc6540b5799c964c6695fad38a63496"
PID23=11044
P21="ee3395e9-2063-59e7-9ebc-eef390b43114"
P24="a3b62872-8528-5faa-992c-a51dcec22679"
P25="649df5c8-5fd4-5857-bd37-cd726716dd36"
CORE_SHA="12e6e461c9f36751f9e0e05252621325659cef212faa9ed68316a7d3c35234fd"
SMALL=64*1024**2
MEDIA={"21":{"width":1280,"height":720,"frames":81,"fps":16},"23":{"width":1024,"height":576,"frames":121,"fps":24,"audio_required":True},
       "24":{"width":1024,"height":1024},"25":{"width":1344,"height":768,"frames":124,"fps":24,"audio_required":True},"26":{"width":1024,"height":1024}}
DIRS={"unet_name":["diffusion_models"],"clip_name":["text_encoders","clip"],"text_encoder":["text_encoders"],"ckpt_name":["checkpoints"],
      "vae_name":["vae"],"lora_name":["loras"],"model_name":["latent_upscale_models","upscale_models"],"controlnet_name":["controlnet"]}

class MissingFacts(ValueError):pass
def need(value,message):
    if not value:raise MissingFacts(message)
def sha_value(value):return isinstance(value,str) and re.fullmatch(r"[0-9a-f]{64}",value) is not None
def absolute(value):
    p=Path(value);need(p.is_absolute() and not p.is_symlink(),"Absolute non-symlink path required: "+str(value));return p.resolve()
def norm(value):return str(absolute(value)).casefold()
def file_ref(value):
    expected=value.get("sha256") if isinstance(value,dict) else None
    p=absolute(value["path"] if isinstance(value,dict) else value)
    need(p.is_file() and p.stat().st_size<=SMALL,"Required small artifact missing/oversized: "+p.name)
    before=p.stat();digest=hashlib.sha256(p.read_bytes()).hexdigest();after=p.stat()
    need((before.st_ino,before.st_size,before.st_mtime_ns)==(after.st_ino,after.st_size,after.st_mtime_ns),"Artifact changed during assembly: "+p.name)
    need(expected is None or sha_value(expected) and digest==expected,"Pinned artifact SHA differs: "+p.name)
    return {"path":str(p),"sha256":digest}
def document(value):
    pin=file_ref(value)
    try:return json.loads(Path(pin["path"]).read_text(encoding="utf-8-sig")),pin
    except (ValueError,UnicodeError) as error:raise MissingFacts("Required JSON artifact is invalid: "+Path(pin["path"]).name) from error
def physical(row):
    p=absolute(row["path"]);need(p.is_file() and isinstance(row.get("size"),int) and row["size"]>0 and p.stat().st_size==row["size"] and sha_value(row.get("sha256")),"Missing/incomplete asset or verified SHA metadata: "+p.name)
    return {"path":str(p),"size":row["size"],"sha256":row["sha256"]}
def rows(doc):
    return doc if isinstance(doc,list) else doc.get("assets",[doc])
def utc_start(result):
    starts=[data["timestamp"]/1000 for event,data in result.get("status",{}).get("messages",[]) if event=="execution_start"]
    need(len(starts)==1,"Exactly one real execution_start is required")
    return datetime.fromtimestamp(starts[0],timezone.utc).isoformat()

def verify_preserved23(pid,result_ref,launch_ref,launch_doc):
    need(pid==P23 and result_ref["sha256"]==RESULT23_SHA and launch_ref["sha256"]==LAUNCH23_SHA and launch_doc["actual_backend_pid"]==PID23,
         "Preserve the real successful23 result and original11044 launch; do not rebind it to the new26 backend")

class EvidenceAssembler:
    def __init__(self,config,*,root=ROOT):
        self.config=deepcopy(config);self.root=absolute(root);self.work=self.root/"later-system-orchestration"
        self.comfy=absolute(config["comfy_root"]);self.catalog={};self.assets={};self.roles={};self.selected={};self.references={}

    def get(self,value,label):
        try:return document(value)
        except (OSError,KeyError,TypeError) as error:raise MissingFacts("Missing fact: "+label) from error

    def catalog_manifest(self,path):
        doc,pin=self.get(path,"asset manifest")
        for row in rows(doc):
            if isinstance(row,dict) and row.get("path") and row.get("status") in {"downloaded_verified","verified_existing","derived_verified_not_runtime_tested"}:
                self.catalog[norm(row["path"])]=(deepcopy(row),pin)
        return doc,pin

    def replacement(self,role,record,target,source,backup,source_pin):
        need(record.get("status")=="replaced" and record.get("family")==role and record.get("record_id") and record.get("applied_at") and record.get("backup_kind")=="regular","Actual completed original-backup swap missing: "+role)
        target=physical(target);source_file=physical(source);backup=physical(backup)
        need(norm(record["target"])==norm(target["path"]) and norm(record["source"])==norm(source_file["path"]) and norm(record["backup"])==norm(backup["path"]) and record["source_sha256"]==source_file["sha256"]==target["sha256"],"Swap physical paths/SHA mismatch: "+role)
        doc,pin=self.get(source_pin,role+" source manifest")
        candidates=[r for r in rows(doc) if isinstance(r,dict) and r.get("path") and norm(r["path"])==norm(source_file["path"]) and r.get("sha256")==source_file["sha256"]]
        need(len(candidates)==1,"Actual source manifest does not identify replacement: "+role)
        provenance=candidates[0]
        self.catalog[norm(target["path"])]=({**provenance,**target,"status":"verified_existing","source":source_file,"original_backup":backup},pin)
        self.roles[norm(target["path"])]=role
        return {"record_id":record["record_id"],"asset_id":role}

    def source_record(self,phase1,role,record):
        source_doc,pin=self.get(phase1["sources"][role],role+" phase1 source")
        match=[r for r in rows(source_doc) if isinstance(r,dict) and r.get("path") and norm(r["path"])==norm(record["source"]) and r.get("sha256")==record["source_sha256"]]
        need(len(match)==1,"Phase1 source row missing: "+role);return match[0],pin

    def asset(self,path):
        key=norm(path);need(key in self.catalog,"Selected model lacks an actual verified manifest row: "+Path(path).name)
        row,pin=self.catalog[key];fact=physical(row)
        need(row.get("repo") and row.get("revision"),"Selected asset provenance lacks repo/revision: "+Path(path).name)
        remote=row.get("remote_path")
        if not remote and row.get("url"):
            parsed=urllib.parse.urlparse(row["url"]);prefix="/"+row["repo"]+"/resolve/"+row["revision"]+"/"
            need(parsed.hostname=="huggingface.co" and parsed.path.startswith(prefix),"Asset URL does not bind its recorded repo/revision")
            remote=urllib.parse.unquote(parsed.path[len(prefix):])
        if not remote and row.get("source"):
            remote="local-derived:"+Path(row["source"]["path"]).name
        need(remote,"Selected asset remote path/provenance is absent: "+Path(path).name)
        aid=self.roles.get(key) or ("umt5" if Path(path).name=="umt5_xxl_fp16.safetensors" else "union2602" if "Fun-Controlnet-Union-2602" in Path(path).name else "asset_"+hashlib.sha256(key.encode()).hexdigest()[:16])
        spec={**fact,"repo":row["repo"],"revision":row["revision"],"remote_path":remote,"safetensors":Path(path).suffix.lower()==".safetensors","provenance":pin,
              "assembler_model_full_sha_rechecked":False}
        for kind in ("source","original_backup"):
            if kind in row:spec[kind]=physical(row[kind])
        if aid in self.assets:need(self.assets[aid]==spec,"Asset ID collision")
        self.assets[aid]=spec;return aid

    def bindings(self,api):
        bindings={}
        for nid,node in api.items():
            for field,folders in DIRS.items():
                selected=node.get("inputs",{}).get(field)
                if not isinstance(selected,str):continue
                candidates=[row["path"] for row,_ in self.catalog.values() if Path(row["path"]).name==Path(selected).name and any(absolute(row["path"]).is_relative_to(self.comfy/"models"/folder) for folder in folders)]
                need(len(candidates)==1,"Model selection is missing/ambiguous: "+str(nid)+"."+field+" = "+Path(selected).name)
                bindings[str(nid)+"."+field]=self.asset(candidates[0])
        need(bindings,"API has no bound model selections")
        return bindings

    def checked_runtime(self,number,values,catalog,*,launch=None,adapter=None):
        refs={};docs={}
        for name in ("ui","api","result","telemetry","proof","visual_review"):
            need(values.get(name),"Missing actual "+number+" "+name)
            docs[name],refs[name]=self.get(values[name],number+" "+name)
        api,result,tele,proof,view=(docs[k] for k in ("api","result","telemetry","proof","visual_review"))
        status=result.get("status",{});frozen=result.get("prompt",[])
        need(status.get("completed") is True and status.get("status_str")=="success" and len(frozen)>2 and frozen[2]==api,"No exact successful runtime: "+number)
        pid=frozen[1];uuid.UUID(pid)
        need(pid==proof.get("prompt_id")==tele.get("prompt_id") and tele.get("guard_interrupted") is False and not tele.get("timed_out") and not tele.get("guard_reasons"),"Guard/prompt proof mismatch: "+number)
        need(not any(k in {"execution_interrupted","execution_error"} for k,_ in status.get("messages",[])),"Interrupted runtime cannot be assembled")
        cached={str(i) for k,v in status.get("messages",[]) if k=="execution_cached" for i in v.get("nodes",[])}
        samplers={str(k) for k,v in api.items() if v.get("class_type") in {"SamplerCustomAdvanced","KSampler","KSamplerAdvanced"}}
        need(samplers and not cached&samplers,"Sampling did not execute freshly: "+number)
        for k in ("api","result","telemetry"):need(proof.get(k+"_sha256")==refs[k]["sha256"],"Decode proof does not bind "+number+" "+k)
        need(absolute(refs["ui"]["path"]).parent==self.comfy/"user/default/workflows/SparkAI" and Path(refs["ui"]["path"]).name.startswith(number+"-"),"Actual live UI required: "+number)
        media=proof.get("outputs",[]);need(media and all(r.get("decode_verified") is True and r.get("full_decode") is True for r in media),"Actual fully decoded outputs required: "+number)
        actual_media=[file_ref({"path":r["path"],"sha256":r["sha256"]}) for r in media]
        possible=set();output_root=self.comfy/"output"
        for group in result.get("outputs",{}).values():
            for kind in ("images","videos"):
                for row in group.get(kind,[]):
                    path=(output_root/row.get("subfolder","")/row["filename"]).resolve()
                    need(row.get("type")=="output" and path.is_relative_to(output_root),"Result output leaves Comfy/output")
                    possible.add(norm(path))
        need(possible=={norm(r["path"]) for r in actual_media},"All and only saved result media must have decode evidence: "+number)
        for row in media:
            need(all(isinstance(row.get(k),(int,float)) and abs(row[k]-v)<1e-6 for k,v in MEDIA[number].items() if k!="audio_required"),"Decoded dimensions/frame/fps facts differ: "+number)
            if MEDIA[number].get("audio_required"):need(row.get("audio_streams",0)>0 and row.get("audio_samples",0)>0 and row.get("audio_rms",0)>1e-8,"Decoded nonzero audio facts missing: "+number)
        need(view.get("status")=="passed" and view.get("method")=="actual_view" and view.get("reviewer"),"Actual operator view receipt absent: "+number)
        viewed=view.get("media_path") or view.get("image_path");digest=view.get("media_sha256") or view.get("image_sha256")
        need(viewed and any(norm(r["path"])==norm(viewed) and r["sha256"]==digest for r in actual_media),"Actual view belongs to different output: "+number)
        if view.get("view_artifact_path"):file_ref({"path":view["view_artifact_path"],"sha256":view["view_artifact_sha256"]})
        if adapter:
            need(adapter.get("generation_resubmitted") is False and adapter.get("actual_view_created") is False,"Adapter must preserve historical generation/view provenance")
            need(adapter["telemetry"]==refs["telemetry"] and adapter["proof"]==refs["proof"],"Adapted references differ from the recorded adapter output")
            original=adapter["original_refs"]
            for k in ("api","result"):need(file_ref(original[k])==refs[k],"Adapter changed original "+k)
            need(proof.get("raw_telemetry")==original["telemetry"] and proof.get("original_decode_proof")==original["proof"] and tele.get("raw_telemetry")==original["telemetry"],"Derived proof/telemetry lacks immutable raw provenance")
            raw,_=self.get(original["telemetry"],"raw original telemetry");self.get(original["proof"],"raw original proof")
            need(raw.get("prompt_id")==pid and not raw.get("guard_interrupted") and not raw.get("timed_out") and not raw.get("guard_reasons"),"Raw telemetry was guarded/failed")
        bindings=self.bindings(api);reviews={}
        for node in api.values():
            cls=node["class_type"];need(cls in catalog and catalog[cls].get("python_module"),"Fresh object_info class/module missing: "+cls)
            module=catalog[cls]["python_module"]
            need(not module.startswith("comfy_api_nodes"),"Explicit remote API node cannot be assembled")
            if module!="nodes" and not module.startswith("comfy_extras."):
                provided=self.config.get("local_custom_module_reviews",{}).get(module)
                need(provided,"Actual custom module review reference required: "+module)
                reviews[module]=file_ref(provided)
        record={**refs,"expected_prompt_id":pid,"asset_bindings":bindings,"asset_ids":sorted(set(bindings.values())),"expected_media":MEDIA[number],
                "runtime_provenance":"new_after_required_swaps","required_swaps":({"23":["gemma3"],"24":["mistral3_small"],"25":["qwen3vl_32b"],"26":["mistral3_small"]}.get(number,[])),"local_custom_module_reviews":reviews}
        if number=="21":
            need(pid==P21 and utc_start(result).startswith("2026-10-24"),"21 reuse is limited to the actual Oct24 f45 runtime")
            record.update(runtime_provenance="reused_exact_api",asset_identity_unchanged=True,reuse_explanation="Reused exact Oct24 f45 API/result and unchanged selected weight identities; current CPU decode/view evidence does not represent a new generation or new historical input-byte validation")
            if proof.get("media_sha256_recorded_historically") is False:
                record["reuse_explanation"]+=". The legacy media record had no original-run media SHA; the current file SHA is newly measured, and exact historical media-byte identity is not independently proven"
        else:
            need(launch,"Actual fresh launch receipt required: "+number);launch_doc,launch_ref=self.get(launch,number+" fresh launch")
            need(launch_doc.get("actual_backend_pid")==proof.get("fresh_backend_actual_pid"),"Proof does not bind actual launched backend PID: "+number)
            creation=datetime.fromisoformat(str(launch_doc["actual_created_utc"]).replace("Z","+00:00"))
            need(creation.tzinfo is not None and creation.timestamp()<=datetime.fromisoformat(utc_start(result)).timestamp(),"Fresh launch chronology is invalid: "+number)
            env=launch_doc.get("child_environment_requested",{})
            need(all(env.get(k)=="1" for k in ("HF_HUB_OFFLINE","TRANSFORMERS_OFFLINE","HF_DATASETS_OFFLINE","HF_HUB_DISABLE_TELEMETRY")) and all(env.get(k)=="http://127.0.0.1:9" for k in ("HTTP_PROXY","HTTPS_PROXY","ALL_PROXY")) and env.get("NO_PROXY")=="127.0.0.1,localhost,::1","Actual requested child offline/proxy flags are incomplete: "+number)
            record["fresh_backend_launch"]=launch_ref
            if number=="23":
                verify_preserved23(pid,refs["result"],launch_ref,launch_doc)
        self.selected[number]={("docs"):docs,"references":refs}
        return record

    def adapted(self,state,number,base):
        row=state.get("adapted_evidence",{}).get(number) or self.config.get("adapted_evidence",{}).get(number)
        need(row,"Missing real telemetry/proof compatibility adapter receipt: "+number)
        if isinstance(row,(str,Path)) or isinstance(row,dict) and "path" in row:row,_=self.get(row,number+" adapter receipt")
        need(row.get("status")=="derived_compatibility_evidence_only" and row.get("number")==number,"Invalid adapter receipt: "+number)
        return {**base,"telemetry":row["telemetry"],"proof":row["proof"]},row

    def assemble(self):
        need(not self.config.get("template_only"),"Review and complete the actual assembly configuration first")
        phase1,p1ref=self.get(self.config["phase1_completion"],"real phase1 completion")
        need(phase1.get("status")=="generation_passed" and phase1.get("new_encoder_swaps")==2 and phase1.get("ltx_baseline_fields_preserved") is True,"Real completed phase1 is required before assembly")
        need(phase1.get("core_sha256")==CORE_SHA and phase1.get("workflows",{}).get("24",{}).get("prompt_id")==P24,"Retain the real reviewed core539 and existing24 successful runtime")
        need(phase1.get("workflows",{}).get("25",{}).get("prompt_id")==P25,"Phase1 must bind the actual current62a success")
        state,state_ref=self.get(self.config.get("phase2_state",str(self.work/"phase2-state.json")),"actual phase2 state")
        need(state.get("phases",{}).get("review",{}).get("status")=="actual_view_receipts_bound","Real new23/26 review phase is incomplete")
        gemma,gref=self.get(self.config.get("gemma_integration_state",str(self.root/"later-encoder-expansion/gemma-integration-state.json")),"actual Gemma integration state")
        need(gemma.get("status")=="generation_passed" and gemma.get("runtime_verified") is True,"Real new Gemma23 verification is required")
        union_input=self.config.get("union_deployment") or state.get("phases",{}).get("start",{}).get("union_deployment")
        need(union_input,"Explicit actual dynamic26 deployment receipt reference is required")
        union,uref=self.get(union_input,"actual dynamic26 installed receipt")
        need(union.get("status")=="installed_not_generated" and union.get("file_installation_verified") is True and union.get("planned_only") is False and union.get("workflow",{}).get("status")=="published_not_generated","Actual installed and published26 receipts required")
        need(union.get("profile")==PROFILE and union.get("workflow",{}).get("profile")==PROFILE,"Old/static26 deployment cannot certify the new shared-dynamic graph")
        evidence,_=self.get(self.config.get("phase1_evidence",str(self.root/"finalization/completion-evidence.actual.json")),"actual phase1 input evidence")
        catalog,object_ref=self.get(state["phases"]["start"]["object_info"],"fresh installed object_info")
        need(state["phases"]["start"].get("profile")==PROFILE,"Fresh dynamic26 backend/catalog phase is required")
        adapter_schema=catalog.get("SparkAIJLCFlux2DynamicAdapter",{})
        need(tuple(adapter_schema.get("output",[]))==("MODEL","CONDITIONING") and adapter_schema.get("python_module"),"Fresh object_info does not contain the installed adapter19")
        self.catalog_manifest(self.config.get("model_manifest",str(self.comfy.parent/"Creative-Workbench/Model-manifest.json")))
        for manifest in self.config.get("additional_model_manifests",[]):self.catalog_manifest(manifest)
        actual_records,records_ref=self.get(self.config.get("phase1_records",str(self.root/"finalization/actual-copy-swap-records.json")),"actual two phase1 swap records")
        actual_records=actual_records if isinstance(actual_records,list) else actual_records.get("records",[])
        swaps={}
        for role in ("mistral3_small","qwen3vl_32b"):
            chosen=[r for r in phase1["actual_swaps"] if r.get("family")==role];need(len(chosen)==1,"Missing actual phase1 swap role: "+role);record=chosen[0]
            need(any(r==record for r in actual_records),"Phase1 record does not match actual saved records")
            source,pin=self.source_record(phase1,role,record)
            swaps[role]={**self.replacement(role,record,phase1["assets"][role],source,phase1["original_baselines"][role],pin),"records":records_ref}
        ledger,ledger_ref=self.get(gemma["refs"]["swap_ledger"],"actual Gemma ledger")
        grecords,grecords_ref=self.get(gemma["refs"]["swap_records"],"actual Gemma swap list")
        need(len(grecords)==1 and grecords==ledger["actual_swaps"]==gemma["actual_swaps"],"Gemma records/ledger/runtime state differ")
        swaps["gemma3"]={**self.replacement("gemma3",grecords[0],gemma["target"],gemma["source"],gemma["backup"],gemma["source"]["manifest"]),"records":grecords_ref}
        model=union["model"];self.catalog[norm(model["path"])]=(model,uref)
        workflows={}
        history=self.config.get("historical21",{})
        api21=history.get("api",str(self.root/"wan/21-Wan22-LightX2V.api.json"));result21=history.get("result",str(self.root/"wan/reused-20261024/21-Wan22-LightX2V.api.result.json"))
        old_result=history.get("original_result",str(self.root.parent/"quality-upgrade/video/speed/21-快速图片变视频（Wan14B）.api.result.json"))
        need(file_ref(result21)["sha256"]==file_ref(old_result)["sha256"],"21 reuse result must be an exact original byte copy")
        base={"ui":history.get("ui") or self.find_ui("21"),"api":api21,"result":result21,"visual_review":history.get("visual_review") or str(self.work/"reviews/21-reused-actual-view.json")}
        base,adapter=self.adapted(state,"21",base);workflows["21"]=self.checked_runtime("21",base,catalog,adapter=adapter)
        manifests=history.get("asset_manifests",[str(self.root.parent/"quality-upgrade/video/models-manifest.json"),str(self.root.parent/"quality-upgrade/video/speed/models-manifest.json")])
        old_rows=[];old_refs=[]
        for manifest in manifests:
            doc,pin=self.get(manifest,"historical21 exact weight manifest");old_rows.extend(rows(doc));old_refs.append(pin)
        for aid in workflows["21"]["asset_ids"]:
            asset=self.assets[aid];need(any(r.get("path") and norm(r["path"])==norm(asset["path"]) and r.get("size")==asset["size"] and r.get("sha256")==asset["sha256"] for r in old_rows),"21 current selected asset differs from its historical receipt")
        workflows["21"]["reused_asset_manifests"]=old_refs
        for number in ("24","25"):
            prior=phase1["workflows"][number];spec=evidence["workflows"][number]
            need(file_ref(spec["api"])["sha256"]==prior["api_sha256"] and file_ref(spec["result"])["sha256"]==prior["result_sha256"],"Phase1 actual evidence/API/result mismatch: "+number)
            base={"ui":spec["ui"],"api":spec["api"],"result":spec["result"],"visual_review":spec["visual_review"]}
            base,adapter=self.adapted(state,number,base)
            launch=self.config.get("phase1_fresh_launches",{}).get(number) or str(self.root/("finalization/24-fresh-backend-launch.json" if number=="24" else "finalization/h3-pacing-v2/attempt3-fresh-backend-launch.json"))
            workflows[number]=self.checked_runtime(number,base,catalog,launch=launch,adapter=adapter)
            need(workflows[number]["expected_prompt_id"]==prior["prompt_id"],"Phase1 prompt ID differs from current pinned result")
        for number in ("23","26"):
            run=state.get("runs",{}).get(number,{});need(run.get("status")=="generated_decoded_pending_view" and run.get("visual_review"),"Actual generated, decoded and viewed phase2 run absent: "+number)
            base={k:run.get(k) for k in ("api","result","telemetry","proof","visual_review")};base["ui"]=self.find_ui(number)
            workflows[number]=self.checked_runtime(number,base,catalog,launch=run["fresh_launch"])
        need(file_ref(state["phases"]["start"]["launch"])==workflows["26"]["fresh_backend_launch"],"New26 proof does not bind the current fresh dynamic backend/catalog phase")
        for key in ("api","result","telemetry","proof","visual_review"):
            need(workflows["23"][key]==gemma["runtime"][key],"Gemma state and current23 evidence differ: "+key)
        pacing=phase1["workflows"]["25"].get("pacing",{})
        need(pacing.get("canonical_recomputed") is True,"Phase1 canonical pacing proof missing")
        archive=file_ref(pacing["archived_source_log"])
        need(Path(archive["path"]).stat().st_size==pacing["archived_source_log"]["size"] and "creative-logs" not in {p.casefold() for p in Path(archive["path"]).parts},"Stable full H3 log archive changed or points to a live log directory")
        workflows["25"].update(staging_manifest=phase1["workflows"]["25"]["new25_staging"],pacing_audit_helper=pacing["auditor"],pacing_audit_input=pacing["evidence"],pacing_audit=pacing["proof"])
        module_path=self.root/"finalization/unified-evidence/unified_completion_v3.py";pin=file_ref({"path":str(module_path),"sha256":REPORT_MODULE_SHA})
        module=types.ModuleType("factual_assembler_pinned_report");module.__file__=str(module_path);exec(compile(module_path.read_text(encoding="utf-8"),str(module_path),"exec"),module.__dict__)
        self.report_module=module
        module.verify_canonical_pacing(workflows["25"],{"references":{k:workflows["25"][k] for k in ("api","result","telemetry")}})
        control=self.control(union,uref,state,workflows)
        native=self.config.get("native_source_evidence",{"flux2_text_encoder":str(self.comfy/"comfy/text_encoders/flux.py"),"h3_text_encoder":str(self.comfy/"comfy/text_encoders/minimax.py"),"h3_model":str(self.comfy/"comfy/ldm/minimax/model.py")})
        pacing_input,_=self.get(pacing["evidence"],"actual canonical pacing input")
        baseline=self.config.get("ltx_state_baseline") or str(Path(phase1["metadata_and_original_workflow_backup"])/"LTX-validation-state.before.json")
        need("umt5" in self.assets,"Academic base UMT5 must remain selected")
        return {"schema_version":1,"template_only":False,"phase1_completion_report":p1ref,"comfy_root":str(self.comfy),"object_info":object_ref,"assets":self.assets,
                "encoder_swaps":swaps,"umt5_retained":{"asset_id":"umt5","swap_performed":False,"status":"retained_native_pretrained_base"},"workflows":workflows,
                "gemma_integration_state":gref,"native_source_evidence":{k:file_ref(v) for k,v in native.items()},"ltx_state_baseline":file_ref(baseline),
                "h3_precision_log":file_ref(self.config.get("h3_precision_log") or pacing_input["log_slice"]),"control26":control,
                "assembly_provenance":{"assembler":file_ref(Path(__file__).resolve()),"report_module":pin,"phase2_state":state_ref,"gemma_ledger":ledger_ref,
                    "phase1_pacing_archived_source_log":archive,
                    "status":"facts_assembled_final_full_SHA_and_decode_still_required","new_views_created":0,"GPU_jobs":0,"model_full_hashes":0}}

    def find_ui(self,number):
        files=sorted((self.comfy/"user/default/workflows/SparkAI").glob(number+"-*.json"))
        need(len(files)==1,"Actual separate live UI missing/ambiguous: "+number);return str(files[0])

    def control(self,union,uref,state,workflows):
        ext=union["extension"];manifest,pin=self.get({"path":ext["source_manifest"],"sha256":ext["source_manifest_sha256"]},"installed JLC source manifest")
        installed=absolute(ext["installed_root"]);need(len(manifest["files"])==31,"Exact31-file JLC snapshot required")
        files=[file_ref({"path":str(installed/row["path"]),"sha256":row["sha256"]}) for row in manifest["files"]]
        wf=union["workflow"];contract_input=self.config.get("union_contract") or {"path":wf["source_contract_manifest"],"sha256":wf["source_contract_sha256"]}
        contract,cpin=self.get(contract_input,"actual dynamic26 source contract")
        need(cpin["sha256"]==wf["source_contract_sha256"]==CONTRACT26_SHA and norm(cpin["path"])==norm(wf["source_contract_manifest"]),"Actual deployment/explicit contract must bind the reviewed new26 v2 receipt")
        maps={}
        for branch in contract["branches"]:
            semantic=branch["semantic"];need(semantic in {"pose","depth"} and semantic not in maps,"26 semantic map contract ambiguous")
            maps[semantic]=file_ref({"path":str(self.comfy/"input"/branch["filename"]),"sha256":branch["map_sha256"]})
        need(set(maps)=={"pose","depth"},"Both actual26 control maps required")
        runtime=state["runs"]["26"].get("control_runtime",{})
        need(runtime.get("status")=="actual_dual_branch_diagnostics_verified" and runtime.get("prompt_id")==workflows["26"]["expected_prompt_id"] and runtime.get("api_sha256")==workflows["26"]["api"]["sha256"],"Real26 dual-control diagnostics missing or unrelated")
        need(all(runtime.get(k) is True for k in ("dense_checkpoint","BF16_side_materialized","two_active_branches","two_branch_injection")),"26 actual dense BF16 dual-branch facts incomplete")
        for k in ("fresh_launch","scope","log"):file_ref(runtime[k])
        need(runtime["fresh_launch"]==workflows["26"]["fresh_backend_launch"],"26 control diagnostic belongs to a different backend launch")
        need(contract["source24"]["api_sha256"]==workflows["24"]["api"]["sha256"] and contract["source24"]["ui_sha256"]==workflows["24"]["ui"]["sha256"],"Plain24 was changed relative to26 base contract")
        control={"deployment_receipt":uref,"union_asset_id":"union2602","code_snapshot":{"revision":ext["revision"],"installed_root":str(installed),"manifest":pin,"files":files},
                 "input_maps":maps,"base24_api_sha256":workflows["24"]["api"]["sha256"],"base24_ui_sha256":workflows["24"]["ui"]["sha256"],"source_contract":cpin,"runtime_control":runtime}
        control.update(self.dynamic_control(union,uref,contract,cpin,control,workflows))
        return control

    def dynamic_control(self,union,uref,contract,cpin,control,workflows):
        need(union.get("profile")==PROFILE and union.get("workflow",{}).get("profile")==PROFILE,"Actual new26 deployment profile required")
        wf=union["workflow"];adapter=union.get("dynamic_adapter",{})
        need(adapter.get("status")=="installed_verified" and adapter.get("upstream_JLC_changed") is False,"Actual reviewed additive adapter installation required")
        expected=self.comfy/"custom_nodes/SparkAI_JLCFlux2DynamicAdapter/__init__.py"
        installed=file_ref({"path":adapter["path"],"sha256":adapter["sha256"]})
        need(installed["sha256"]==ADAPTER_SHA and norm(installed["path"])==norm(expected) and norm(adapter["installed_root"])==norm(expected.parent),"Installed adapter19 path/SHA differs")
        extras=[p for p in expected.parent.rglob("*") if p.is_file() and "__pycache__" not in p.parts and p!=expected and p.suffix.lower() in {".py",".js",".pyd",".dll",".so",".toml"}]
        need(not extras,"Unreviewed extra executable adapter files are outside this profile")
        review,rref=self.get(adapter["source_review"],"actual adapter source/code review")
        need(rref["sha256"]==ADAPTER_REVIEW_SHA and review.get("status")=="reviewed_staged_CPU_not_runtime" and review.get("node",{}).get("sha256")==ADAPTER_SHA,"Adapter source review is not the pinned real code review")
        file_ref(review["node"]);file_ref(review["CPU"])
        need(cpin["sha256"]==CONTRACT26_SHA and contract.get("schema_version")==2 and contract.get("dynamic_adapter",{}).get("node_id")=="19","New actual contract v2 required")
        need(wf.get("api_sha256")==workflows["26"]["api"]["sha256"]==API26_SHA and wf.get("ui_sha256")==workflows["26"]["ui"]["sha256"]==UI26_SHA,"Actual new26 API/UI does not match the reviewed dynamic graph")
        new_launch,lref=self.get(workflows["26"]["fresh_backend_launch"],"actual new26 fresh launch")
        need(new_launch.get("actual_backend_pid")!=PID23 and lref["sha256"]!=LAUNCH23_SHA,"New adapter26 requires a fresh backend after installation; keep23 on its original launch")
        runtime=control["runtime_control"]
        need(runtime.get("prompt_id")!=FAILED26_PROMPT,"The first failed26 is historical, not new successful adapter evidence")
        facade={"prompt_id":workflows["26"]["expected_prompt_id"],"references":{k:workflows["26"][k] for k in ("api","ui","result","telemetry")},"fresh_backend":{**lref,"actual_backend_pid":new_launch["actual_backend_pid"]}}
        need(hasattr(self,"report_module"),"Pinned v3 report verifier must be loaded before dynamic26 validation")
        verified=self.report_module.verify_control_dynamic_adapter(control,facade,self.comfy)
        history=self.failed26_history(union,contract)
        return {"adapter_installation":{"installed_node":installed,"source_review":rref,"upstream_JLC_changed":False},"dynamic_runtime_verification":verified,"previous_failed26":history}

    def failed26_history(self,union,contract):
        previous,pref=self.get(union["previous_installation_receipt"],"preserved original26 installation receipt")
        need(previous.get("status")=="installed_not_generated" and previous.get("workflow",{}).get("api_sha256")==PREVIOUS26_API_SHA,"Original26 installation receipt must remain honest and preserved")
        old_api=file_ref(contract["previous_api"]);old_ui=file_ref(contract["previous_ui"]);old_contract=file_ref(contract["previous_contract"])
        need(old_api["sha256"]==PREVIOUS26_API_SHA and old_ui["sha256"]==PREVIOUS26_UI_SHA and contract.get("first_failed_prompt_id")==FAILED26_PROMPT,"Original26 source graph or failed ID changed")
        withdrawal,wref=self.get(self.config.get("control26_withdrawal_receipt") or str(self.work/"review/failed26-ui-withdrawal.json"),"actual first26 UI withdrawal receipt")
        need(withdrawal.get("status")=="unverified_failed26_UI_withdrawn_pending_memory_fix" and withdrawal.get("original_sha256")==PREVIOUS26_UI_SHA and withdrawal.get("API_source_and_failed_history_preserved") is True,"Actual first26 withdrawal/backup facts missing")
        backup=file_ref({"path":withdrawal["backup"],"sha256":PREVIOUS26_UI_SHA})
        archive,aref=self.get(self.config.get("previous26_failure_archive") or str(self.work/"runs/26-1b7754db0f5e4f9ca5ad94796511f146/failure-archive/failure-archive-receipt.json"),"actual first26 failure archive")
        need(archive.get("status")=="failed26_full_history_and_log_archived" and archive.get("prompt_id")==FAILED26_PROMPT and archive.get("source_api",{}).get("sha256")==PREVIOUS26_API_SHA,"Historical first26 failure archive differs")
        file_ref(archive["source_api"]);source_log=file_ref(archive["source_log_archive"])
        return {"prompt_id":FAILED26_PROMPT,"status":"historical_failed_not_promoted_to_success","original_deployment":pref,"original_api":old_api,"original_ui":old_ui,"original_contract":old_contract,"withdrawal":wref,"withdrawn_UI_backup":backup,"failure_archive":aref,"archived_failure_log":source_log,"new_success_not_assigned_to_old_attempt":True}

def assemble(config,*,root=ROOT):
    try:return EvidenceAssembler(config,root=root).assemble()
    except (KeyError,TypeError,IndexError) as error:raise MissingFacts("Required factual field is absent or invalid: "+str(error)) from error

def write_new(bundle,path):
    need(bundle.get("schema_version")==1 and bundle.get("template_only") is False and bundle.get("assembly_provenance",{}).get("status")=="facts_assembled_final_full_SHA_and_decode_still_required","Incomplete facts cannot be published as a bundle")
    need(set(bundle.get("workflows",{}))==set(MEDIA) and bundle.get("assets") and set(bundle.get("encoder_swaps",{}))=={"gemma3","mistral3_small","qwen3vl_32b"} and bundle.get("phase1_completion_report"),"Required factual bundle sections are incomplete")
    path=absolute(path);need(path.suffix==".json" and not path.exists(),"A NEW JSON bundle destination is required")
    path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_name("."+path.name+"."+uuid.uuid4().hex+".tmp")
    try:
        with temp.open("x",encoding="utf-8",newline="\n") as stream:json.dump(bundle,stream,ensure_ascii=False,indent=2,allow_nan=False);stream.write("\n");stream.flush();os.fsync(stream.fileno())
        os.link(temp,path)
    finally:
        if temp.exists():temp.unlink()
    return file_ref(path)

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--config",type=Path,required=True);parser.add_argument("--root",type=Path,default=ROOT);parser.add_argument("--output",type=Path);args=parser.parse_args()
    try:
        config,_=document(args.config);bundle=assemble(config,root=args.root)
        output=write_new(bundle,args.output) if args.output else None
        print(json.dumps({"status":"facts_assembled_not_finally_verified","output":output,"assets":len(bundle["assets"]),"workflows":list(bundle["workflows"]),"gpu_jobs":0}))
    except (MissingFacts,OSError) as error:
        print(json.dumps({"status":"blocked_missing_facts","missing":[str(error)],"bundle_written":False,"gpu_jobs":0},ensure_ascii=False));raise SystemExit(2)

if __name__=="__main__":main()
