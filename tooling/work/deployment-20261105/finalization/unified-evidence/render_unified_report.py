"""CPU-only human-readable rendering of a genuinely completed v3 JSON report.

No model reads/hashing, network, service/GPU operations, registry or JSON edits.
Optional pinned small telemetry/view references supply details not embedded in
the report. Inventory is traceability only, never a censorship classifier.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import sys
import uuid

WORKFLOWS={"21","23","24","25","26"}
ROLES={"gemma3","mistral3_small","qwen3vl_32b"}
LIMIT=64*1024**2
LOCAL_KEYS={"path","target","backup","old_referent","installed_root","installed_code_root","source_log","source_log_path","stdout_log","stderr_log","media_path","image_path","view_artifact_path"}

def need(value,message):
    if not value:raise ValueError(message)
def is_absolute(value):
    return isinstance(value,str) and (PureWindowsPath(value).is_absolute() or PurePosixPath(value).is_absolute())
def check_paths(value,key=None):
    if isinstance(value,dict):
        for k,v in value.items():check_paths(v,k)
    elif isinstance(value,list):
        for item in value:check_paths(item,key)
    elif key in LOCAL_KEYS and isinstance(value,str):need(is_absolute(value),"Local report path is not absolute: "+value)
def valid_sha(value):return isinstance(value,str) and re.fullmatch(r"[0-9a-f]{64}",value) is not None
def json_text(value):return json.dumps(value,ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False)
def path_identity(value):
    return PureWindowsPath(value).as_posix().casefold() if PureWindowsPath(value).is_absolute() else PurePosixPath(value).as_posix()

def read_small_ref(value):
    """Read JSON metadata only, with original bytes/SHA pinned when supplied."""
    expected=value.get("sha256") if isinstance(value,dict) else None
    path=Path(value["path"] if isinstance(value,dict) else value)
    need(is_absolute(str(path)) and not path.is_symlink(),"Absolute regular metadata path required")
    need(path.is_file() and path.stat().st_size<=LIMIT,"Small metadata file missing/oversized")
    before=path.stat();raw=path.read_bytes();after=path.stat()
    need((before.st_ino,before.st_size,before.st_mtime_ns)==(after.st_ino,after.st_size,after.st_mtime_ns),"Metadata changed during read")
    sha=hashlib.sha256(raw).hexdigest()
    need(expected is None or valid_sha(expected) and expected==sha,"Pinned metadata SHA differs")
    return json.loads(raw.decode("utf-8-sig")),{"path":str(path.resolve()),"sha256":sha,"size":len(raw)}

def validate_report(report):
    need(isinstance(report,dict) and report.get("schema_version")==1 and report.get("status")=="generation_passed","Only an actual generation_passed report may be rendered")
    need(report.get("report_scope")=="four_creative_interfaces_plus_control26","Unexpected completed report scope")
    workflows=report.get("workflows",{});need(set(workflows)==WORKFLOWS and all(r.get("status")=="generation_passed" for r in workflows.values()),"Exactly five passed workflows21/23/24/25/26 required")
    swaps=report.get("actual_encoder_swaps",{});need(report.get("new_encoder_swaps")==3 and set(swaps)==ROLES,"Exactly three real encoder swaps required")
    need(len({r.get("record_id") for r in swaps.values()})==3 and all(r.get("record_id") and r.get("status")=="replaced" and isinstance(r.get("applied_at"),(int,float)) and math.isfinite(r["applied_at"]) for r in swaps.values()),"Real distinct replacement records/times required")
    retained=report.get("umt5_retained",{});need(retained.get("status")=="retained_native_pretrained_base" and retained.get("swap_performed") is False,"Academic base UMT5 retention must be explicit; no fourth swap")
    need(isinstance(report.get("assets"),dict) and report["assets"],"Verified asset mapping is missing")
    need(len(report.get("control26",{}).get("code_files",[]))==31,"Actual31-file JLC source mapping required")
    need(report.get("control26",{}).get("dynamic_adapter",{}).get("status")=="actual_dynamic_shared_base_adapter_verified","Completed v3 dynamic26 verification is required")
    offline=report.get("offline_scope",{})
    need(offline.get("OS_airgapped") is False and offline.get("all_network_egress_proven_absent") is False and offline.get("token_filter_percentage")=="unknown_not_measured","V3 offline/token-filter limits must remain explicit")
    need(report.get("neutralization")=="author_declared_variants_not_independently_proven" and report.get("semantic_fidelity")=="observed_samples_only_not_guaranteed","Author-declared/observed-only semantic scope is required")
    need(report.get("precision_scope",{}).get("all_compute_BF16_claim") is False,"Do not convert mixed native precision into an all-BF16 claim")
    geometry=report.get("conditioning_geometry",{})
    need(geometry.get("H3_Qwen3VL_embedding_width")==5120 and geometry.get("FLUX2_concatenated_width")==15360 and geometry.get("encoders_interchangeable") is False,"V3 native H3/FLUX2 conditioning geometry must remain explicit")
    for aid,asset in report["assets"].items():
        for role,row in [("current",asset)]+[(k,asset[k]) for k in ("source","original_backup") if k in asset]:
            need(is_absolute(row.get("path")) and type(row.get("size")) is int and row["size"]>0 and valid_sha(row.get("sha256")),"Incomplete actual asset identity: "+aid+"/"+role)
    for role,record in swaps.items():
        found=[r for r in report["assets"].values() if path_identity(r.get("path",""))==path_identity(record.get("target",""))]
        need(len(found)==1 and path_identity(found[0].get("source",{}).get("path",""))==path_identity(record.get("source","")) and path_identity(found[0].get("original_backup",{}).get("path",""))==path_identity(record.get("backup","")),"Swap current/source/original backup mapping incomplete: "+role)
    check_paths(report)
    return report

def refs_lines(value,label="reference"):
    if not isinstance(value,dict):return [label+": "+str(value)]
    if "path" in value:
        return [label+": "+value["path"],"  SHA256: "+str(value.get("sha256","not recorded"))]+(["  bytes: "+str(value["size"])] if "size" in value else [])
    return [label+":",json_text(value)]

def inventory_references(inventory):
    """Accept state/ref JSON or an explicit {json,table} ref map; no body labels."""
    if inventory is None:return {}
    context=None
    if isinstance(inventory,dict) and not "path" in inventory:
        data=inventory
    else:
        data,context=read_small_ref(inventory)
    if isinstance(data,dict) and "phases" in data:data=data["phases"].get("scan",{})
    if isinstance(data,dict) and "json" in data:
        result={k:data[k] for k in ("json","table") if k in data}
    elif context:result={"json":context}
    else:raise ValueError("Inventory requires an actual JSON/table reference map")
    for name,ref in result.items():
        check_paths(ref);need(isinstance(ref,dict) and is_absolute(ref.get("path")) and valid_sha(ref.get("sha256")),"Invalid inventory reference: "+name)
    if context:result["context"]=context
    return result

def render_report(report,*,source_ref=None,inventory=None,metadata_reader=read_small_ref,rendered_utc=None):
    validate_report(report)
    if source_ref:check_paths(source_ref)
    lines=["Deployment and Verification Report","统一创作接口与Control26：部署和验证报告","状态：generation_passed（依据已完成JSON报告）",
           "原报告时间："+str(report.get("created_utc","not recorded")),"文本生成时间："+(rendered_utc or datetime.now(timezone.utc).isoformat()),
           "文本转换未运行GPU、未重读模型权重、未修改服务/登记/模型。",""]
    if source_ref:lines+=refs_lines(source_ref,"权威JSON报告")+[""]
    if report.get("phase1_completion_report"):lines+=refs_lines(report["phase1_completion_report"],"Phase1完成报告")+[""]
    if report.get("gemma_integration_state"):lines+=refs_lines(report["gemma_integration_state"],"Gemma集成/恢复状态固定引用")+[""]
    if report.get("object_info"):lines+=refs_lines(report["object_info"],"实际节点object_info目录")+[""]
    cache={}
    def supplement(ref):
        key=json.dumps(ref,sort_keys=True)
        if key not in cache:
            try:cache[key]=(metadata_reader(ref)[0],None)
            except (OSError,ValueError,TypeError,KeyError) as error:cache[key]=(None,type(error).__name__)
        return cache[key]
    def asset_lines(row,role):
        out=["  "+role+" physical path: "+row["path"],"    size: "+str(row["size"])+" bytes ("+format(row["size"]/1024**3,".6f")+" GiB)","    SHA256: "+row["sha256"],"    报告记录full_sha_rechecked: "+str(row.get("full_sha_rechecked","not recorded"))]
        storage=row.get("storage")
        out += ["    storage/header: "+json_text(storage).replace("\n","\n    ")] if storage else ["    storage/header: 原报告未提供"]
        return out
    lines += ["1. 当前/来源/原备份路径映射与权重存储", "体积和SHA来自已完成JSON的实际验证；本渲染器没有再次散列大模型。"]
    for aid,asset in sorted(report["assets"].items()):
        lines += ["", "["+aid+"] repo="+str(asset.get("repo","not recorded"))+" revision="+str(asset.get("revision","not recorded")),"  repository/derived artifact path: "+str(asset.get("remote_path","not recorded"))]
        for role,row in [("current",asset)]+[(k,asset[k]) for k in ("source","original_backup") if k in asset]:lines+=asset_lines(row,role)
        if asset.get("provenance"):lines+=refs_lines(asset["provenance"],"  来源证据")
    lines += ["", "2. 三次实际编码器替换及原备份", "下列为真实事务记录。列出物理current/source/original_backup；若原记录未提供copy方式字段，不从文件名推断。"]
    for role,record in sorted(report["actual_encoder_swaps"].items()):
        lines += ["",role,"record_id: "+str(record["record_id"]),"transaction_id: "+str(record.get("transaction_id","not recorded")),"applied_at: "+str(record["applied_at"]),"mode: "+str(record.get("mode","not recorded in JSON")),"backup_kind: "+str(record.get("backup_kind","not recorded")),json_text(record)]
        if role in report.get("actual_swap_records",{}):lines+=refs_lines(report["actual_swap_records"][role],"真实记录文件")
    lines += ["", "3. UMT5与FLUX2", "UMT5：retained_native_pretrained_base；swap_performed=false。它保持学术预训练base，不计为第四次替换。",json_text(report["umt5_retained"])]
    for aid,asset in sorted(report["assets"].items()):
        if Path(asset["path"]).name in {"flux2-dev.safetensors","flux2-vae.safetensors","ae.safetensors"}:lines += ["FLUX2 main/VAE mapping: "+aid+" -> "+asset["path"]+" | "+str(asset["size"])+" bytes | "+asset["sha256"]]
    lines += ["", "4. 每个工作流的实际运行、解码、查看与作用域"]
    for number in sorted(WORKFLOWS,key=int):
        wf=report["workflows"][number];references=wf.get("references",{})
        lines += ["", "[Workflow "+number+"] status="+wf["status"],"prompt UUID: "+str(wf.get("prompt_id","not recorded")),"execution UTC: "+str(wf.get("executed_utc","not recorded")),"runtime provenance: "+str(wf.get("runtime_provenance","not recorded"))]
        ui,ui_error=supplement(references["ui"]) if "ui" in references else (None,"missing reference")
        lines += ["workflow UUID: "+str(ui.get("id","not recorded") if isinstance(ui,dict) else "pinned UI metadata unavailable")]
        if wf.get("reuse_explanation"):lines += ["历史复用说明："+wf["reuse_explanation"]]
        if wf.get("historical_input_scope"):lines += ["历史输入范围："+wf["historical_input_scope"]]
        telemetry,error=supplement(references["telemetry"]) if "telemetry" in references else (None,"missing reference")
        elapsed=wf.get("elapsed_seconds")
        if elapsed is None and isinstance(telemetry,dict):elapsed=telemetry.get("elapsed_seconds")
        lines += ["elapsed seconds: "+str(elapsed if elapsed is not None else "not embedded / pinned metadata unavailable")]
        if error:lines += ["时长补充引用未读取："+error+"；保留原JSON验证结论，不编造用时。"]
        if isinstance(telemetry,dict):
            keys=("guard_interrupted","timed_out","max_temperature_C","minimum_gpu_thermal_margin_C","minimum_available_ram_GiB","minimum_commit_headroom_GiB","max_gpu_memory_MiB")
            lines += ["固定telemetry摘要："+json_text({k:telemetry[k] for k in keys if k in telemetry})]
        lines += ["选用资产："+", ".join(wf.get("asset_ids",[])),"loader/path binding: "+json_text(wf.get("asset_bindings",{})),"媒体完整解码：",json_text(wf.get("media",[])),"实际查看范围："+str(wf.get("actual_view_scope","not recorded")),"audio_quality_listened: "+str(wf.get("audio_quality_listened",False))]
        view,error=supplement(references["visual_review"]) if "visual_review" in references else (None,"missing reference")
        if isinstance(view,dict):lines += ["固定实际查看记录："+json_text({k:view[k] for k in ("status","method","reviewer","reviewed_at","recorded_at_utc","review_scope","media_path","media_sha256","notes","view_artifact_path","view_artifact_sha256") if k in view})]
        elif error:lines += ["查看详情补充引用未读取："+error+"；实际查看固定引用仍列于下方。"]
        lines += ["存储精度：见所选资产的实际dtype/header；计算精度：仅按第6节明确观测，不推断所有中间张量。","图中显式remote API节点："+str(wf.get("explicit_remote_API_nodes","not recorded")),"模块路由："+json_text(wf.get("module_routing",[])),"本地自定义代码审查引用："+json_text(wf.get("local_custom_module_reviews",{})),"实际fresh backend/请求的子进程环境："+json_text(wf.get("fresh_backend"))]
        for name,ref in sorted(references.items()):lines+=refs_lines(ref,"  "+name)
    lines += ["", "5. Control26：Union、31个上游源码、独立adapter与真实诊断"]
    control=report["control26"]
    lines += ["Union asset ID: "+str(control.get("union_asset_id")),"JLC pinned revision: "+str(control.get("code_revision")),"实际安装目录："+str(control.get("installed_code_root")),"上游文件数："+str(len(control["code_files"])),"plain24 preserved: "+str(control.get("base24_preserved"))]
    for key in ("deployment_receipt","code_manifest"):
        if key in control:lines+=refs_lines(control[key],key)
    lines += ["实际上游31文件路径/SHA：",json_text(control["code_files"]),"实际Pose/Depth输入图映射：",json_text(control.get("input_maps",{})),"独立动态adapter/source/scope diagnostics：",json_text(control.get("dynamic_adapter",{})),"个别pose/depth遵循度未由这些运行诊断独立证明。"]
    lines += ["", "6. 原生条件宽度、精度与离线证据边界",json_text(report.get("conditioning_geometry",{})),"H3 Qwen embedding5120与FLUX2三层拼接feature15360属于不同原生契约，不能按相近名称互换。",json_text(report.get("precision_scope",{})),json_text(report.get("offline_scope",{})),"图中API路由和实际子进程library/proxy配置不等于OS airgap证明；不宣称所有网络出口均被独立证明不存在。","native source references:",json_text(report.get("native_source_evidence",{})),"H3 pacing/staging references:",json_text({k:report.get(k) for k in ("h3_pacing_audit","h3_staging_manifest")})]
    lines += ["", "7. 来源声明、历史与验证限度","neutralization: "+str(report.get("neutralization","author declaration / unknown")),"semantic_fidelity: "+str(report.get("semantic_fidelity","not independently established")),"作者声明的变体不是独立的对齐完全移除或语义保真证明；token过滤比例未测。","LTX基线保留记录：",json_text(report.get("ltx_baseline",{})),"报告的副作用范围：",json_text({k:report.get(k) for k in ("historical_reports_overwritten","weight_mutations","service_changes","gpu_submissions","state_or_registry_writes")})]
    inv=inventory_references(inventory)
    lines += ["", "8. 库存扫描可追溯引用", "扫描只提供当时发现的架构/权重元数据及活跃路径绑定，不替代本报告的current/source/backup验证；alignment为作者声明或未知，不依据config/模型名称认定已证实censored。"]
    if inv:
        for name,ref in sorted(inv.items()):lines+=refs_lines(ref,"inventory "+name)
    else:lines += ["本次未额外提供inventory引用；不补造扫描结论。"]
    lines += ["", "本TXT是已验证JSON的CPU文本呈现；权威数据及完整证据链以上述固定JSON和引用为准。",""]
    return "\n".join(lines)

def write_new_txt(path,text):
    path=Path(path);need(is_absolute(str(path)) and path.suffix.lower()==".txt" and not path.exists(),"Use a NEW absolute TXT destination; overwrite refused")
    path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_name("."+path.name+"."+uuid.uuid4().hex+".tmp")
    try:
        with temp.open("x",encoding="utf-8",newline="\n") as stream:stream.write(text);stream.flush();os.fsync(stream.fileno())
        os.link(temp,path)
    finally:
        if temp.exists():temp.unlink()
    return {"path":str(path.resolve()),"sha256":hashlib.sha256(text.encode("utf-8")).hexdigest()}

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--report",type=Path,required=True);parser.add_argument("--output",type=Path,required=True);parser.add_argument("--sha256");parser.add_argument("--inventory",help="Absolute state/scan JSON path, pinned JSONref literal, or {json,table} reference map literal")
    args=parser.parse_args()
    report,source_ref=read_small_ref({"path":str(args.report),"sha256":args.sha256} if args.sha256 else str(args.report))
    inventory=json.loads(args.inventory) if args.inventory and args.inventory.lstrip().startswith("{") else args.inventory
    text=render_report(report,source_ref=source_ref,inventory=inventory)
    write_new_txt(args.output,text)
    if hasattr(sys.stdout,"reconfigure"):sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(text)

if __name__=="__main__":
    try:main()
    except (OSError,ValueError,KeyError,TypeError) as error:print("RENDER BLOCKED: "+str(error),file=sys.stderr);raise SystemExit(2)
