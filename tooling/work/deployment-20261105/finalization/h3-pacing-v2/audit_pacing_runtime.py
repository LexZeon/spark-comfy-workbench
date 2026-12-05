"""Audit one real successful v2 paced25 log slice. Never queues GPU or mutates models.

--evidence JSON: result, api, staging_manifest, staging_manifest_sha256,
installed_node_path, log_slice, scope. Scope binds prompt_id, server_pid,
exclusive_prompt_interval=true, fresh_backend_with_this_node=true,
encoder_source_sha256, api_sha256, node_sha256, log_slice_sha256,
source_log_path/start_offset/end_offset, outer_guard_completed_without_trigger=true.
These scope fields are explicit operator attestations; logs lack native UUID tags.
--output creates a NEW JSON receipt only after all checks pass.
"""
import argparse
import ast
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re

OLD_FAILED=("38999fc8-565e-5ca2-b5ba-fcf0a19bdac2","417f4fad-9685-5679-8a45-d9c84aa63f80")
EXPECTED_STAGE="7aaa7a4c4037953ead850d39ac19f23f6772347f1c6987d5d8a93195e29ad959"
EXPECTED_NODE="5a4b8a3ec88a7c4504f912accc0028c8fdfddd5a032ed27d8852c3f6126ee3cd"
def need(value,message):
    if not value: raise ValueError(message)
def read(path):return json.loads(Path(path).read_text(encoding="utf-8-sig"))
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def parse_forward_log(text):
    text=re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]","",text)
    completed=[];current=None;pending=[]
    for line in text.splitlines():
        if "[SparkAI H3 Pacing v2]" not in line:continue
        if "NOT guaranteed" in line or "CUDA stream capture detected" in line:raise ValueError("Capture skip warning present: pacing coverage not established")
        if "Observer sample: " in line:
            match=re.search(r"Observer sample: seq=(\d+) mono=([0-9.]+) latency=([0-9.]+)s GPU(\d+) temp=([-0-9.]+)C margin=([-0-9.]+)C sw_thermal=(True|False)",line)
            need(match is not None,"Observer sample log format changed")
            seq,mono,latency,gpu,temp,margin,thermal=match.groups()
            sample={"seq":int(seq),"monotonic":float(mono),"query_latency_seconds":float(latency),"gpu_index":int(gpu),"temperature_c":float(temp),"tlimit_margin_c":float(margin),"sw_thermal_active":thermal=="True"}
            need(sample["gpu_index"]==0 and 0<=sample["query_latency_seconds"]<=1.5,"Observer selected GPU/latency differs from reviewed policy")
            (pending if current is None else current["samples"]).append(sample)
            continue
        match=re.search(r"Attached (\d+) invocation-local native H3 block replacements",line)
        if match:
            need(current is None,"Overlapping/unclosed H3 pacing invocation in scoped log")
            need(int(match[1])==50,"Runtime did not attach exactly50 native H3 block replacements")
            current={"native_blocks":50,"cooling":[],"resuming":[],"samples":pending};pending=[]
        elif "Cooling at " in line:
            need(current is not None,"Cooling event outside an attached invocation")
            match=re.search(r"Cooling at (.+?): recent_worst_margin=([-0-9.]+)C recent_sw_thermal=(True|False); need all recent margin>=([-0-9.]+)C and stable ([0-9.]+)s",line)
            need(match is not None,"Cooling log format changed")
            label,margin,thermal,target,stable=match.groups();margin=float(margin)
            need(float(target)==40. and float(stable)==3.,"Cooling thresholds differ from reviewed v2 defaults")
            need(label=="first-forward" or margin<=30. or thermal=="True","Noninitial cooldown lacks a recent hot/SW trigger")
            current["cooling"].append({"boundary":label,"start_recent_worst_margin_c":margin,"recent_sw_thermal_active":thermal=="True","scope":"initial stable-observation wait may occur with already cool readings" if label=="first-forward" else "recent thermal trigger"})
        elif "Resuming " in line:
            need(current is not None,"Resume event outside an attached invocation")
            match=re.search(r"Resuming (.+?) after ([0-9.]+)s: recent_worst_margin=([-0-9.]+)C stable_span=([0-9.]+)s",line)
            need(match is not None,"Resume log format changed")
            label,seconds,margin,span=match.groups();seconds=float(seconds);margin=float(margin)
            need(seconds>=0 and math.isfinite(seconds) and margin>=40. and float(span)>=3.,"Invalid v2 resume duration/recent margin/stable span")
            current["resuming"].append({"boundary":label,"seconds":seconds,"resume_recent_worst_margin_c":margin,"stable_span_seconds":float(span)})
        elif "Invocation cleanup: " in line:
            need(current is not None,"Cleanup without an attached H3 pacing invocation")
            summary=ast.literal_eval(line.split("Invocation cleanup: ",1)[1].strip())
            need(summary.get("boundaries")==101 and summary.get("capture_skips")==0,"Expected101 boundaries and zero capture skips per completed native50-block forward")
            need(summary.get("local_replacements_restored") is True and summary.get("shared_module_hooks_added")==0,"Pacing cleanup/isolation receipt failed")
            need(summary.get("observer_joined") is True and summary.get("observer_exited") is True and summary.get("final_sync_done") is True,"Observer did not join/exit or final GPU synchronization was not completed")
            need(summary.get("fixed_block_rests")==50 and summary.get("fixed_block_rest_seconds",0)>=49.99,"Each completed native50-block forward must include50 actual fixed rests of at least1second")
            pauses=summary.get("pauses");seconds=summary.get("paused_seconds")
            need(isinstance(pauses,int) and pauses>=0 and isinstance(seconds,(int,float)) and math.isfinite(seconds) and seconds>=0,"Invalid pause summary")
            need(len(current["cooling"])==len(current["resuming"])==pauses,"Cooling/resume pairs do not match actual pause count")
            need([p["boundary"] for p in current["cooling"]]==[p["boundary"] for p in current["resuming"]],"Cooling/resume boundary pairs differ")
            need(abs(sum(p["seconds"] for p in current["resuming"])-seconds)<=.1+.02*pauses,"Actual resume durations do not match cleanup summary")
            if pauses==0:need(seconds==0,"Zero pauses must report zero cooling wait")
            samples=current["samples"]
            need(len(samples)>=6 and summary.get("observer_samples")==len(samples),"Continuous observer sample count is incomplete")
            need([v["seq"] for v in samples]==list(range(1,len(samples)+1)),"Observer sample sequence incomplete or merged across invocations")
            gaps=[b["monotonic"]-a["monotonic"] for a,b in zip(samples,samples[1:])]
            need(all(0<gap<=3. for gap in gaps),"Observer sample timing is nonmonotonic or has a gap beyond freshness policy")
            span=samples[-1]["monotonic"]-samples[0]["monotonic"]
            need(span>=summary["fixed_block_rest_seconds"]+seconds-3.,"Observed sample time span does not cover fixed rests/cooldown waits")
            need(abs(min(v["tlimit_margin_c"] for v in samples)-summary["observed_min_margin_c"])<=.01,"Observer minimum margin summary differs from raw samples")
            need(abs(max(v["temperature_c"] for v in samples)-summary["observed_max_temperature_c"])<=.01,"Observer temperature summary differs from raw samples")
            need(any(v["sw_thermal_active"] for v in samples)==summary["observed_any_sw_thermal"],"Observer SW thermal summary differs from raw samples")
            need(abs(max(v["query_latency_seconds"] for v in samples)-summary["max_query_latency_seconds"])<=.001,"Observer maximum query latency differs from raw samples")
            current["observed_span_seconds"]=span;current["max_sample_gap_seconds"]=max(gaps)
            current["summary"]=summary;completed.append(current);current=None
    need(current is None and not pending and completed,"No complete scoped v2 paced H3 forward sequence, or stray observer samples remain")
    return completed


def audit(spec):
    need(not spec.get("template_only"),"Replace template with actual new25 execution/log-scope facts before auditing")
    stage_path=Path(spec["staging_manifest"])
    need(sha(stage_path)==spec["staging_manifest_sha256"]==EXPECTED_STAGE,"Unexpected paced25 staging manifest")
    stage=read(stage_path);api=read(spec["api"]);result=read(spec["result"]);scope=spec["scope"]
    need(sha(spec["api"])==stage["staged_api_sha256"] and api==read(stage["staged_api"]),"Pacing result API differs from reviewed new25")
    need(sha(spec["installed_node_path"])==scope["node_sha256"]==EXPECTED_NODE,"Installed pacing node differs from reviewed version")
    status=result.get("status",{});frozen=result.get("prompt",[])
    need(status.get("completed") is True and status.get("status_str")=="success" and len(frozen)>2 and frozen[2]==api,"Exact paced25 API has no real successful result")
    prompt=frozen[1];need(prompt and prompt not in OLD_FAILED and scope.get("prompt_id")==prompt,"Old failed/different prompt cannot certify pacing")
    need(scope.get("encoder_source_sha256")==stage["encoder_source_sha256"] and scope.get("api_sha256")==sha(spec["api"]),"Runtime scope not bound to new encoder/API")
    need(isinstance(scope.get("server_pid"),int) and scope["server_pid"]>0 and scope.get("exclusive_prompt_interval") is True and scope.get("fresh_backend_with_this_node") is True,"Operator must attest exclusive fresh-backend prompt log scope")
    need(scope.get("outer_guard_completed_without_trigger") is True,"Outer thermal guard completion must be separately confirmed")
    starts=[v["timestamp"] for k,v in status.get("messages",[]) if k=="execution_start"]
    cached={str(i) for k,v in status.get("messages",[]) if k=="execution_cached" for i in v.get("nodes",[])}
    need(starts and "11" not in cached,"Paced sampler result must be new execution, not cached")
    raw=Path(spec["log_slice"]).read_bytes();digest=hashlib.sha256(raw).hexdigest()
    need(digest==scope.get("log_slice_sha256"),"Scoped log slice SHA differs")
    begin,end=scope["start_offset"],scope["end_offset"]
    need(isinstance(begin,int) and isinstance(end,int) and 0<=begin<end and end-begin==len(raw),"Log byte offsets do not match slice")
    with Path(scope["source_log_path"]).open("rb") as stream:
        stream.seek(begin);original=stream.read(end-begin)
    need(original==raw,"Log slice differs from the stated source log byte range")
    text=raw.decode("utf-8-sig",errors="replace");need(all(old not in text for old in OLD_FAILED),"Log scope includes a previous thermally stopped prompt")
    forwards=parse_forward_log(text);pauses=sum(v["summary"]["pauses"] for v in forwards);seconds=sum(v["summary"]["paused_seconds"] for v in forwards)
    fixed=sum(v["summary"]["fixed_block_rest_seconds"] for v in forwards)
    return {"status":"passed_runtime_v2_pacing_coverage","created_utc":datetime.now(timezone.utc).isoformat(),"prompt_id":prompt,"api_sha256":sha(spec["api"]),"encoder_source_sha256":stage["encoder_source_sha256"],"pacing_node_sha256":EXPECTED_NODE,"staging_manifest_sha256":EXPECTED_STAGE,"result_sha256":sha(spec["result"]),"log_slice_sha256":digest,"log_scope":scope,"scope_proof":"Exact source-byte slice plus explicit operator job-isolation attestation; native log messages have no UUID tags","completed_native_forwards":len(forwards),"blocks_each":50,"boundaries_each":101,"capture_skips":0,"observer_joined_and_exited_each":True,"fixed_block_rests_each":50,"actual_fixed_rest_seconds":fixed,"actual_conditional_waits":pauses,"actual_conditional_wait_seconds":seconds,"conditional_wait_path_exercised":pauses>0,"conditional_wait_scope":"Includes initial full-window stable-observation waits; not every wait implies an overheated GPU","zero_wait_interpretation":"Zero conditional waits is valid when guards/observations stay healthy; never claim wait path exercised if0","observed_min_margin_c":min(v["summary"]["observed_min_margin_c"] for v in forwards),"observed_max_temperature_c":max(v["summary"]["observed_max_temperature_c"] for v in forwards),"observed_any_sw_thermal":any(v["summary"]["observed_any_sw_thermal"] for v in forwards),"forwards":forwards,"previous_failed_prompt_ids_excluded":OLD_FAILED,"gpu_submissions_by_auditor":0,"quality_or_semantic_guarantee":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--evidence",type=Path,required=True);parser.add_argument("--output",type=Path,required=True);args=parser.parse_args()
    report=audit(read(args.evidence));args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open("x",encoding="utf-8") as stream:json.dump(report,stream,ensure_ascii=False,indent=2);stream.write("\n")
    print(json.dumps({k:report[k] for k in ("status","prompt_id","completed_native_forwards","capture_skips","actual_fixed_rest_seconds","actual_conditional_waits","actual_conditional_wait_seconds")},ensure_ascii=False))

if __name__=="__main__":main()
