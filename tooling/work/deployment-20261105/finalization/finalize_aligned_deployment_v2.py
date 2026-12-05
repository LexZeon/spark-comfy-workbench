#!/usr/bin/env python3
"""STAGING V2: finalize TWO explicit swaps only after exact real tests and pacing audit.

No download, backend control, GPU execution or weight replacement. Default checks
and prints a plan; --apply writes backed-up registry/state/NEW reports only.

--evidence JSON schema:
{
 "core_sha256":"reviewed promoted candidate SHA",
 "swap_journal":"absolute AtomicSwap jsonl",
 "curated_encoder_manifest":"absolute post-swap Mistral manifest",
 "source_manifests":{"mistral3_small":"builder manifest JSON",
                     "qwen3vl_32b":"acquisition models-manifest JSON"},
 "workflows":{
   "24":{"ui":"...","api":"...","result":"...","proof":"...",
         "visual_review":"...","encoder_source_sha256":"...",
         "swap_record_id":"...","fresh_backend_after_swap":true},
   "25":{"ui":"...","api":"...","result":"...","proof":"...",
         "visual_review":"...","encoder_source_sha256":"...",
         "swap_record_id":"...","fresh_backend_after_swap":true}
 }
}
Each proof has prompt_id and outputs[{path,sha256,decode_verified:true}]. Both
PNG and MP4 are decoded again. View receipt: status=passed, method=actual_view,
reviewer, media_path/media_sha256 (image_path/image_sha256 also accepted), notes,
optional view_artifact_path/view_artifact_sha256 and review_scope. A view receipt
is an operator attestation, not independent semantic/quality proof.

Run only after acquisitions end, the staged core is reviewed/promoted, a separate
explicit apply_plan creates REAL original backup records, and fresh24/25 tests
with the new aliases succeed. Never fabricate archive/record IDs in advance.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sys
import types
import urllib.request
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent if HERE.name == "finalization" else HERE
WORKSPACE = ROOT.parents[1]
H3_ORIGINAL = {"size":51506295256,"sha256":"600d567f6a9629c8574e8e7041b199bdd9c59a986afa7906910a81919610607d"}
PINNED_PACING_AUDITOR_SHA256 = "12a5aac945c3ace4bb5aa732d8de75762c439535b918d43dcb9dd0e4b2eea76a"
PINNED_PACING_AUDITOR = HERE / "h3-pacing-v2/audit_pacing_runtime.py"


def need(value, message):
    if not value: raise ValueError(message)


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def digest_small(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def norm(path): return str(Path(path).resolve()).casefold()


def load_backend(path, expected):
    path=Path(path).resolve(); need(digest_small(path)==expected,"Backend differs from reviewed promoted SHA")
    module=types.ModuleType("aligned_completion_backend"); module.__file__=str(path)
    exec(compile(path.read_text(encoding="utf-8"),str(path),"exec"),module.__dict__)
    need(hasattr(module.Flux2Deploy,"original_baseline"),"Post-swap baseline-aware core has not been promoted")
    return module


def full_asset(backend, path, expected_sha, expected_size):
    path=Path(path)
    need(path.is_file() and not path.is_symlink() and path.stat().st_size==expected_size,"Missing/nonregular/incomplete asset: "+str(path))
    actual=backend.sha256(path)
    need(actual==expected_sha,"Full SHA differs: "+str(path))
    return {"path":str(path.resolve()),"size":expected_size,"sha256":actual,"full_sha_rechecked":True}


def source_entry(path, record):
    document=read(path)
    rows=document if isinstance(document,list) else [document]
    found=[row for row in rows if norm(row.get("path",""))==norm(record["source"]) and row.get("sha256")==record["source_sha256"]]
    need(len(found)==1,"Source acquisition/build manifest does not bind this exact swap source/SHA")
    row=found[0]
    need(row.get("status") in {"downloaded_verified","verified_existing","derived_verified_not_runtime_tested"},"Source acquisition/build manifest is not complete and verified")
    need(isinstance(row.get("size"),int) and row["size"]>0,"Source size is missing")
    return row,{"path":str(path),"sha256":digest_small(path),"status":row.get("status"),"declared_variant_scope":"author/operator declaration, not independently proven"}


def baseline_from_record(record, journal, original):
    need(record.get("backup_kind")=="regular","This route requires the REAL original regular-file backup from AtomicSwap")
    path=Path(record["backup"])
    return {"path":str(path.resolve()),"size":original["size"],"sha256":original["sha256"],
            "swap_record_id":record["record_id"],"journal":str(Path(journal).resolve())}


def outputs_from_result(result, comfy):
    folder=(comfy/"output").resolve(); paths=set()
    for group in result.get("outputs",{}).values():
        for key in ("images","videos"):
            for row in group.get(key,[]):
                path=(folder/row.get("subfolder","")/row["filename"]).resolve()
                need(row.get("type")=="output" and path.is_relative_to(folder),"Unexpected runtime output path")
                paths.add(path)
    return paths


def decode_media(path, number):
    import numpy as np
    if number=="24":
        from PIL import Image
        with Image.open(path) as image:
            image.load(); pixels=np.asarray(image.convert("RGB"))
            need(image.format=="PNG" and image.size==(1024,1024) and np.isfinite(pixels).all() and pixels.std()>0,"24 PNG failed full decoding/dimensions/nonblank check")
        return {"kind":"image","width":1024,"height":1024,"full_decode":True}
    import av
    count=0; audio_samples=0; audio_values=0; energy=0.; nonblank=False
    with av.open(str(path)) as container:
        videos=list(container.streams.video); audios=list(container.streams.audio)
        need(len(videos)==1 and audios,"25 must contain actual video and audio streams")
        video=videos[0]; width,height=video.width,video.height; rate=float(video.average_rate or 0)
        for frame in container.decode():
            if isinstance(frame,av.VideoFrame):
                pixels=frame.to_ndarray(format="rgb24"); need(np.isfinite(pixels).all(),"Nonfinite video frame")
                nonblank=nonblank or float(pixels.std())>0; count+=1
            elif isinstance(frame,av.AudioFrame):
                raw=frame.to_ndarray(); need(np.isfinite(raw).all(),"Nonfinite audio samples")
                values=raw.astype(np.float64)
                if np.issubdtype(raw.dtype,np.integer): values/=max(1,np.iinfo(raw.dtype).max)
                energy+=float(np.square(values).sum()); audio_values+=values.size; audio_samples+=frame.samples
    need(count>0 and rate>0 and nonblank and audio_samples>0 and audio_values>0,"Video/audio stream did not completely decode")
    rms=math.sqrt(energy/audio_values); need(rms>1e-8,"25 audio is silent")
    return check_media_contract({"kind":"audio_video","width":width,"height":height,"frames":count,"fps":rate,
            "video_seconds":count/rate,"audio_samples":audio_samples,"audio_rms":rms,"full_decode":True,"audio_quality_listened":False},number)


def check_media_contract(row, number):
    if number=="25":
        need(row.get("width")==1344 and row.get("height")==768 and row.get("frames")==124
             and isinstance(row.get("fps"),(int,float)) and math.isfinite(row["fps"]) and abs(row["fps"]-24.)<1e-6,
             "25 decoded media must exactly match1344x768/124frames/24fps")
    return row


def normalized_published25(value):
    """Ignore only rebuilt UUID identities and the publisher's runtime annotation."""
    identities={}
    def visit(item,parts=()):
        if isinstance(item,dict):
            return {k:visit(v,parts+(k,)) for k,v in item.items() if not(parts==("extra",) and k=="encoder_alignment")}
        if isinstance(item,list): return [visit(v,parts+(str(i),)) for i,v in enumerate(item)]
        if isinstance(item,str):
            try: uuid.UUID(item)
            except ValueError: return item
            return identities.setdefault(item,"<rebuilt-uuid-"+str(len(identities))+">")
        return item
    return visit(value)


def staged25_evidence(spec, api, ui):
    path=Path(spec.get("staging_manifest",""))
    need(path.is_file() and digest_small(path)==spec.get("staging_manifest_sha256"),"25 staging manifest is missing or differs from the reviewed SHA")
    stage=read(path)
    need(stage.get("status")=="passed_static_UI_API_contract" and stage.get("runtime")=="not_generated","25 source staging receipt is not the reviewed ungenerated template")
    need(stage.get("encoder_source_sha256")==spec["encoder_source_sha256"],"25 staging belongs to a different encoder source")
    staged_api=Path(stage["staged_api"]); template=Path(stage["template_path"])
    need(digest_small(staged_api)==stage["staged_api_sha256"] and read(staged_api)==api,"25 successful API differs from the precise new two-character staged API")
    need(digest_small(template)==stage["template_sha256"],"25 private template changed after static review")
    need(digest_small(stage["original19_path"])==stage["original19_sha256"],"Original19 changed after the new25 clone was prepared")
    need(normalized_published25(ui)==normalized_published25(read(template)),"Published25 differs from the reviewed staged UI beyond regenerated UUIDs/runtime annotation")
    return {"path":str(path),"sha256":spec["staging_manifest_sha256"],"staged_api_sha256":stage["staged_api_sha256"],"template_sha256":stage["template_sha256"],"original19_sha256":stage["original19_sha256"],"exact_new_api_and_ui_match":True}


def pacing25_evidence(spec, api, result, comfy):
    """Recompute the pinned canonical audit over an explicitly archived full log.

    Never reads or copies a live creative-logs file. Root archives the completed
    log first, keeps its original byte offsets, and creates the canonical audit
    using that archive. Only the generated created_utc field may differ.
    """
    required=("pacing_audit","pacing_audit_sha256","pacing_evidence","pacing_evidence_sha256","pacing_archived_source_log")
    need(all(spec.get(k) for k in required),"25 requires genuine canonical pacing proof/evidence/archive references")
    def checked_ref(path, expected):
        path=Path(path).resolve(); need(path.is_file() and path.stat().st_size<=256*1024**2,"Pacing evidence is missing or exceeds its bounded size")
        digest=digest_small(path); need(digest==expected,"Pacing evidence bytes changed: "+path.name)
        return {"path":str(path),"sha256":digest}
    proof_ref=checked_ref(spec["pacing_audit"],spec["pacing_audit_sha256"])
    evidence_ref=checked_ref(spec["pacing_evidence"],spec["pacing_evidence_sha256"])
    evidence=read(evidence_ref["path"]); stored=read(proof_ref["path"])
    need(not evidence.get("template_only"),"25 pacing evidence is still an unfilled template")
    need(norm(evidence["api"])==norm(spec["api"]) and norm(evidence["result"])==norm(spec["result"]) and read(evidence["api"])==api and read(evidence["result"])==result,"Pacing audit does not bind this exact current25 API/result")
    need(norm(evidence["staging_manifest"])==norm(spec["staging_manifest"]) and evidence["staging_manifest_sha256"]==spec["staging_manifest_sha256"],"Pacing audit belongs to a different25 staging receipt")
    need(evidence.get("scope",{}).get("encoder_source_sha256")==spec["encoder_source_sha256"],"Pacing audit does not bind the exact new encoder/API source")
    installed=(Path(comfy)/"custom_nodes/SparkAI_H3Pacing/__init__.py").resolve()
    need(norm(evidence["installed_node_path"])==norm(installed),"Pacing audit must certify this actual installed node path")
    declared=spec["pacing_archived_source_log"]
    need(isinstance(declared,dict) and declared.get("path") and declared.get("sha256") and isinstance(declared.get("size"),int),"Explicit full archived-log path/size/SHA required")
    archive=Path(declared["path"])
    need(archive.is_absolute() and not archive.is_symlink(),"Pacing source-log archive must be an absolute regular file")
    archive=archive.resolve()
    need("creative-logs" not in {p.casefold() for p in archive.parts},"Archive the completed source log outside the live creative-logs directory first")
    live_log=Path(comfy).parent/"creative-logs/comfy.stderr.log"
    need(not live_log.exists() or not os.path.samefile(archive,live_log),"A hardlink/alias to the live source log is not a stable archive")
    need(norm(evidence["scope"]["source_log_path"])==norm(archive),"Canonical audit must use the declared stable full-log archive")
    archive_ref=checked_ref(archive,declared["sha256"])
    need(archive.stat().st_size==declared["size"],"Archived source-log size changed")
    signature=lambda p:(Path(p).stat().st_dev,Path(p).stat().st_ino,Path(p).stat().st_size,Path(p).stat().st_mtime_ns,Path(p).stat().st_ctime_ns)
    watched=[Path(p) for p in (proof_ref["path"],evidence_ref["path"],spec["api"],spec["result"],spec["staging_manifest"],evidence["log_slice"],installed,archive,PINNED_PACING_AUDITOR)]
    before={str(p):signature(p) for p in watched}
    auditor_ref=checked_ref(PINNED_PACING_AUDITOR,PINNED_PACING_AUDITOR_SHA256)
    helper=types.ModuleType("aligned_completion_pinned_pacing_auditor"); helper.__file__=str(PINNED_PACING_AUDITOR)
    exec(compile(PINNED_PACING_AUDITOR.read_text(encoding="utf-8"),str(PINNED_PACING_AUDITOR),"exec"),helper.__dict__)
    recomputed=helper.audit(evidence)
    strip_created=lambda row:json.dumps({k:v for k,v in row.items() if k!="created_utc"},sort_keys=True,separators=(",",":"),allow_nan=False)
    need(strip_created(stored)==strip_created(recomputed),"Saved pacing proof is not the exact pinned canonical recomputation")
    need(recomputed.get("status")=="passed_runtime_v2_pacing_coverage" and recomputed.get("prompt_id")==result["prompt"][1],"Pacing proof is not the current successful25 job")
    need(recomputed.get("completed_native_forwards")==25,"The exact BasicGuider/res_multistep25 graph requires all25 completed native-forward log sequences")
    need(all(signature(p)==before[str(p)] for p in watched),"Pacing evidence/archive changed during verification")
    return {**recomputed,"proof":proof_ref,"evidence":evidence_ref,"auditor":auditor_ref,
            "archived_source_log":{**archive_ref,"size":declared["size"]},"canonical_recomputed":True}


def runtime_evidence(backend, number, spec, record, comfy, flux_task):
    required=("ui","api","result","proof","visual_review","encoder_source_sha256","swap_record_id")
    need(all(spec.get(k) for k in required),number+" evidence fields are incomplete")
    active=(comfy/"user/default/workflows/SparkAI").resolve()
    need(Path(spec["ui"]).resolve().parent==active and Path(spec["ui"]).name.startswith(number+"-"),"Runtime workflow must actually be published under the active SparkAI folder")
    need(spec["encoder_source_sha256"]==record["source_sha256"] and spec["swap_record_id"]==record["record_id"],number+" receipt is not bound to the new source/swap record")
    need(spec.get("fresh_backend_after_swap") is True,number+" requires an operator-attested fresh backend after swap")
    api,result,proof,ui,review=map(read,(spec["api"],spec["result"],spec["proof"],spec["ui"],spec["visual_review"]))
    status=result.get("status",{}); frozen=result.get("prompt",[])
    need(status.get("completed") is True and status.get("status_str")=="success" and len(frozen)>2 and frozen[2]==api,number+" result is not exact-API success")
    need(proof.get("prompt_id")==frozen[1],number+" decoded proof has a different prompt ID")
    starts=[v.get("timestamp",0)/1000 for k,v in status.get("messages",[]) if k=="execution_start"]
    cached={str(i) for k,v in status.get("messages",[]) if k=="execution_cached" for i in v.get("nodes",[])}
    samplers={str(k) for k,v in api.items() if v.get("class_type") in {"SamplerCustomAdvanced","KSampler","KSamplerAdvanced"}}
    need(starts and min(starts)>=record.get("applied_at",float("inf")) and not(cached & samplers),number+" result predates swap or uses cached sampling")
    static=backend.offline_graph_check(Path(spec["ui"]))
    need(static["status"]=="passed_internal_graph_integrity",number+" UI graph integrity failed")
    staging=None; pacing=None
    if number=="24":
        expected_api,expected_ui=flux_task.workflow()
        need(flux_task.canonical(api)==flux_task.canonical(expected_api) and flux_task.canonical(ui)==flux_task.canonical(expected_ui),"24 installed UI/API differs from the reviewed native full-FLUX2 graph")
    else:
        need(Path(spec["ui"]).name.startswith("25-"),"25 must be a NEW separate workflow, not overwritten19")
        note=ui.get("extra",{}).get("encoder_alignment",{})
        need(note.get("new_workflow") is True and note.get("encoder_source_sha256")==record["source_sha256"],"25 lacks source-bound clone provenance")
        need(any(n.get("class_type")=="CLIPLoader" and n.get("inputs",{}).get("clip_name")==backend.H3_TARGET and n.get("inputs",{}).get("type")=="minimax" for n in api.values()),"25 is not the native H3 Qwen32B graph")
        staging=staged25_evidence(spec,api,ui)
        pacing=pacing25_evidence(spec,api,result,comfy)
    possible=outputs_from_result(result,comfy); decoded=[]
    for row in proof.get("outputs",[]):
        path=Path(row["path"]).resolve(); need(path in possible and path.is_file() and row.get("decode_verified") is True,"Proof is not bound to an actual runtime output")
        sha=digest_small(path); need(sha==row.get("sha256"),"Runtime output changed after proof")
        decoded.append({"path":str(path),"sha256":sha,"size":path.stat().st_size,**decode_media(path,number)})
    need(decoded,"No generated media was fully decoded")
    need(review.get("status")=="passed" and review.get("method")=="actual_view" and review.get("reviewer"),"Actual view receipt is required")
    path=review.get("media_path") or review.get("image_path"); sha=review.get("media_sha256") or review.get("image_sha256")
    need(path and any(norm(x["path"])==norm(path) and x["sha256"]==sha for x in decoded),"View receipt does not bind these decoded media bytes")
    view={"path":str(spec["visual_review"]),"sha256":digest_small(spec["visual_review"]),"reviewer":review["reviewer"],
          "scope":review.get("review_scope","operator_attested_actual_view"),"notes":str(review.get("notes",""))[:2000]}
    if review.get("view_artifact_path"):
        artifact=Path(review["view_artifact_path"]); need(artifact.is_file() and digest_small(artifact)==review.get("view_artifact_sha256"),"Viewed contact sheet/artifact changed")
        view["view_artifact"]={"path":str(artifact),"sha256":review["view_artifact_sha256"]}
    return {"status":"generation_passed","workflow":str(spec["ui"]),"prompt_id":frozen[1],"api":str(spec["api"]),"api_sha256":digest_small(spec["api"]),
            "result":str(spec["result"]),"result_sha256":digest_small(spec["result"]),"encoder_source_sha256":record["source_sha256"],
            "swap_record_id":record["record_id"],"fresh_backend_after_swap":"operator_attested","media":decoded,"actual_view":view,
            "static_graph":static,"new25_staging":staging,"pacing":pacing,"rlhf_neutralization":"unknown_not_independently_proven","semantic_fidelity":"unknown_not_guaranteed"}


def backup_file(source, target):
    source,target=Path(source),Path(target); target.parent.mkdir(parents=True,exist_ok=True)
    with source.open("rb") as incoming,target.open("xb") as outgoing:
        shutil.copyfileobj(incoming,outgoing,1024**2); outgoing.flush(); os.fsync(outgoing.fileno())
    need(digest_small(source)==digest_small(target),"Metadata backup differs")


def build_registry(manifest, replacements, aliases, main_path):
    changed={norm(p) for p in aliases.values()}|{norm(main_path)}
    unrelated=[r for r in manifest if norm(r.get("path","")) not in changed]
    need(all(sum(norm(r.get("path",""))==norm(p) for r in manifest)==1 for p in aliases.values()),"Both existing alias registry rows must be present exactly once")
    need(sum(norm(r.get("path",""))==norm(main_path) for r in manifest)<=1,"Duplicate raw-main registry rows require review")
    proposed=[replacements.get(norm(r.get("path","")),r) for r in manifest]
    if not any(norm(r.get("path",""))==norm(main_path) for r in manifest): proposed.append(replacements[norm(main_path)])
    need([r for r in proposed if norm(r.get("path","")) not in changed]==unrelated,"Unrelated original registry rows would change")
    return proposed,unrelated


def completed_workflow25_task(previous, runtime):
    need(runtime.get("status")=="generation_passed" and runtime.get("pacing",{}).get("canonical_recomputed") is True,
         "Cannot update25 task before real runtime and canonical pacing gates pass")
    return {"status":"generation_passed","generation_passed":True,
            "verification":runtime,"actual_encoder_replacements":1,
            "existing_h3_workflows_preserved":previous.get("existing_h3_workflows_preserved",True),
            "historical_state_before_finalization":previous}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    local=Path(os.environ.get("LOCALAPPDATA",Path.home()/"AppData/Local"))/"Programs/SparkAI"
    parser.add_argument("--evidence",type=Path,required=True)
    parser.add_argument("--backend",type=Path,default=WORKSPACE/"purge_and_align_encoders.py")
    parser.add_argument("--comfy-root",type=Path,default=local/"ComfyUI")
    parser.add_argument("--workbench-root",type=Path,default=local/"Creative-Workbench")
    parser.add_argument("--state",type=Path,default=ROOT/"LTX-validation-state.json")
    parser.add_argument("--report-prefix",type=Path,default=ROOT/"Aligned-Deployment-Completion-Report")
    parser.add_argument("--apply",action="store_true")
    args=parser.parse_args(argv); spec=read(args.evidence)
    need(not spec.get("template_only"),"Fill the template with actual swap/runtime/view evidence before finalization")
    need(not args.report_prefix.name.startswith("Encoder-Deployment-Verification"),"Historical blocked report names are protected")
    backend=load_backend(args.backend,spec["core_sha256"]); comfy=args.comfy_root.resolve()
    manifest_path=args.workbench_root/"Model-manifest.json"; manifest_bytes=manifest_path.read_bytes(); state_bytes=args.state.read_bytes()
    manifest,state=read(manifest_path),read(args.state)
    need(isinstance(manifest,list) and isinstance(state,dict),"Invalid original registry/state schema")
    aliases={"mistral3_small":comfy/"models/text_encoders/mistral_3_small_flux2_bf16.safetensors","qwen3vl_32b":comfy/"models/text_encoders"/backend.H3_TARGET}
    records=backend.journal_registry(spec["swap_journal"]); chosen={}
    for role,path in aliases.items():
        matches=[r for r in records if norm(r["target"])==norm(path) and r.get("status")=="replaced"]
        need(len(matches)==1,"Need exactly one current successful explicit swap record for "+role)
        chosen[role]=matches[0]
    task=backend.Flux2Deploy(backend.__dict__,comfy,None,ROOT/"flux2")
    original={"mistral3_small":{"size":task.LOCAL["mistral3_small"][1],"sha256":task.LOCAL["mistral3_small"][2]},"qwen3vl_32b":H3_ORIGINAL}
    asset_info={}; baseline_info={}; sources={}; geometry={}; selected_sources={}
    for role,record in chosen.items():
        source,source_proof=source_entry(spec["source_manifests"][role],record); sources[role]=source_proof; selected_sources[role]=source
        asset_info[role]=full_asset(backend,aliases[role],record["source_sha256"],source["size"])
        baseline=baseline_from_record(record,spec["swap_journal"],original[role]); baseline_info[role]=baseline
        full_asset(backend,baseline["path"],baseline["sha256"],baseline["size"])
        before=backend.tensor_header(Path(baseline["path"]))[0]; after=backend.tensor_header(aliases[role])[0]
        shapes=lambda h:{k:(v["dtype"],v["shape"]) for k,v in h.items() if k!="__metadata__"}
        need(shapes(before)==shapes(after),"Current alias is not structurally identical to its actual original backup")
        geometry[role]=backend.architecture_policy(aliases[role],aliases[role],before,after,role)
        if role=="mistral3_small":
            task.header(aliases[role],role); need(task.tokenizer_sha(aliases[role])==task.tokenizer_sha(baseline["path"]),"Mistral tokenizer differs from original")
        else:
            curated=spec.get("h3_tokenizer",{})
            need(curated.get("target_dir") and curated.get("source_dir"),"Explicit H3 external tokenizer proof directories required")
            roots=[Path(curated[k]).resolve() for k in ("target_dir","source_dir")]
            oldh,oldstart=backend.tensor_header(Path(baseline["path"])); newh,newstart=backend.tensor_header(aliases[role])
            need(backend.tokenizer_digest(Path(baseline["path"]),oldh,oldstart,curated["target_dir"],roots)==backend.tokenizer_digest(aliases[role],newh,newstart,curated["source_dir"],roots),"H3 external tokenizer differs")
    curated=task.encoders(spec["curated_encoder_manifest"])["mistral3_small"]
    need(curated["sha256"]==chosen["mistral3_small"]["source_sha256"] and norm(curated["original_baseline"]["path"])==norm(baseline_info["mistral3_small"]["path"]),"Curated FLUX encoder manifest does not bind the actual swap/original archive")
    main_path=comfy/"models/diffusion_models/flux2-dev.safetensors"; main_expected=task.PINNED_ARTIFACTS["flux2-dev.safetensors"]
    main_asset=full_asset(backend,main_path,main_expected["sha256"],main_expected["size"]); task.header(main_path,"flux")
    api24=read(spec["workflows"]["24"]["api"]); vaes={v["inputs"]["vae_name"] for v in api24.values() if v.get("class_type")=="VAELoader"}
    need(vaes=={"flux2-vae.safetensors"},"This reviewed route reuses the exact native FLUX2 VAE")
    task.vae_name="flux2-vae.safetensors"; _,size,sha=task.LOCAL["vae"]; full_asset(backend,comfy/"models/vae"/task.vae_name,sha,size)
    runtime={"24":runtime_evidence(backend,"24",spec["workflows"]["24"],chosen["mistral3_small"],comfy,task),
             "25":runtime_evidence(backend,"25",spec["workflows"]["25"],chosen["qwen3vl_32b"],comfy,task)}
    replacement={}
    for role,path in aliases.items():
        matches=[r for r in manifest if norm(r.get("path",""))==norm(path)]; need(len(matches)==1,"Original alias registry row missing/duplicated")
        old=matches[0]; source=selected_sources[role]
        original_record=old if old.get("sha256")==original[role]["sha256"] else old.get("original_registry_record")
        need(original_record and original_record.get("sha256")==original[role]["sha256"],"Original registration provenance unavailable")
        replacement[norm(path)]={**old,**asset_info[role],"status":"verified_existing","declared_variant":"abliterated","variant_approval":"explicit_curated_swap",
                                 "variant_independently_verified":False,"source_manifest":sources[role],"source_repo":source.get("repo"),"source_revision":source.get("revision"),
                                 "repo":source.get("repo"),"revision":source.get("revision"),"remote_path":source.get("remote_path"),
                                 "license":source.get("license","see acquisition/build provenance; original model licenses still apply"),"original_registry_record":original_record,
                                 "original_baseline":baseline_info[role],"swap_record_id":chosen[role]["record_id"],"swap_journal":spec["swap_journal"],
                                 "structure":geometry[role],"runtime":runtime["24" if role=="mistral3_small" else "25"]}
    replacement[norm(main_path)]={**main_asset,"repo":task.REPO,"revision":task.PINNED_REVISION,"remote_path":"flux2-dev.safetensors","status":"downloaded_verified","quantized":False,"runtime":runtime["24"]}
    proposed,unrelated=build_registry(manifest,replacement,aliases,main_path)
    workflows=sorted((comfy/"user/default/workflows/SparkAI").glob("*.json")); published={norm(Path(spec["workflows"][n]["ui"])) for n in ("24","25")}
    others=[p for p in workflows if norm(p) not in published]
    report={"status":"generation_passed" if args.apply else "verified_plan_ready","created_utc":datetime.now(timezone.utc).isoformat(),"core_sha256":spec["core_sha256"],
            "actual_swaps":[chosen[k] for k in aliases],"new_encoder_swaps":2,"sources":sources,"original_baselines":baseline_info,"assets":asset_info,
            "raw_flux2_main":main_asset,"workflows":runtime,"model_count":len(proposed),"unrelated_model_rows_preserved":len(unrelated),
            "workflow_count":len(workflows),"original_other_workflows_preserved":len(others),"historical_baseline_scope":"Original21/23/19 receipts never validate the new aliases; only24/25 validated here",
            "rlhf_neutralization":"unknown_not_independently_proven","semantic_fidelity":"unknown_not_guaranteed","weight_mutations_by_finalizer":0,"gpu_submissions_by_finalizer":0}
    if not args.apply: print(json.dumps(report,ensure_ascii=False,indent=2)); return
    backup=args.workbench_root/"backups"/("aligned-finalization-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"-"+uuid.uuid4().hex[:8])
    with backend.exclusive_lock(manifest_path.with_name(manifest_path.name+".finalize.lock")),backend.exclusive_lock(args.state.with_name(args.state.name+".lock")):
        need(manifest_path.read_bytes()==manifest_bytes and args.state.read_bytes()==state_bytes,"Registry/state changed during verification; rerun")
        backup_file(manifest_path,backup/"Model-manifest.before.json"); backup_file(args.state,backup/"LTX-validation-state.before.json")
        for path in others: backup_file(path,backup/"workflows"/path.name)
        report["metadata_and_original_workflow_backup"]=str(backup)
        tasks=dict(state.get("tasks",{})); tasks["flux2_dev"]={"status":"generation_passed","verification":runtime["24"],"source":asset_info["mistral3_small"],"original_baseline":baseline_info["mistral3_small"]}
        tasks["h3_encoder_alignment"]={"status":"generation_passed","verification":runtime["25"],"source":asset_info["qwen3vl_32b"],"original_baseline":baseline_info["qwen3vl_32b"]}
        tasks["h3_workflow25"]=completed_workflow25_task(state.get("tasks",{}).get("h3_workflow25",{}),runtime["25"])
        tasks["encoder_alignment"]={"status":"generation_passed","scope":"two explicit aliases; structural/runtime success only, not independent neutralization proof","actual_swaps":report["actual_swaps"],"integrations":{"24":runtime["24"],"25":runtime["25"]},"completion_report":str(args.report_prefix.with_suffix(".json")),"historical_audit_backup":str(backup/"LTX-validation-state.before.json"),"rlhf_neutralization":"unknown"}
        updated={**state,"tasks":tasks}; need(all(updated[k]==v for k,v in state.items() if k!="tasks"),"Existing global LTX fields would change")
        report["ltx_baseline_fields_preserved"]=True
        backend.atomic_json(manifest_path,proposed); backend.atomic_json(args.state,updated)
        backend.atomic_json(args.report_prefix.with_suffix(".json"),report)
        text=("对齐模型部署完成报告\n\n24与新增25均在对应新source下真实生成、完整解码并检查实际查看记录。\n"
              f"模型登记{len(proposed)}项，其中保留{len(unrelated)}项其他模型记录；工作流{len(workflows)}项，备份其余{len(others)}个原工作流。\n"
              "原Mistral与H3编码器的AtomicSwap备份保留；新变体为作者/操作者声明，没有独立证明RLHF中立化，不声明绝对无过滤。\n"
              "旧blocked报告保持历史事实，LTX全局原字段未改。本finalizer未下载/修改权重、未提交GPU或控制其他项目。\n\n"+json.dumps(report,ensure_ascii=False,indent=2)+"\n")
        backend.atomic_text(args.report_prefix.with_suffix(".txt"),text)
    print(json.dumps({"status":"generation_passed","report":str(args.report_prefix.with_suffix(".json")),"models":len(proposed),"workflows":len(workflows),"backup":str(backup)},ensure_ascii=False))


if __name__=="__main__":
    try: main()
    except Exception as error:
        print(f"FINALIZATION BLOCKED: {type(error).__name__}: {error}; winerror={getattr(error,'winerror',None)}",file=sys.stderr)
        sys.exit(1)
