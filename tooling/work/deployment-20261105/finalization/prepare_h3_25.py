#!/usr/bin/env python3
"""Prepare a private two-character25 clone; no publish, GPU or model changes."""
from __future__ import annotations
import copy
import hashlib
import json
import math
from pathlib import Path
import uuid

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
WORKSPACE=ROOT.parents[1]
FOLDER=HERE/"h3-25"
TITLE="25-多素材参考有声视频（H3 32B）（无损无审）"
SEED=2026110525
PREFIX="quality/H3-32B-Aligned-TwoCharacters"
PACING_SHA="5a4b8a3ec88a7c4504f912accc0028c8fdfddd5a032ed27d8852c3f6126ee3cd"
FAILED_PROMPT="38999fc8-565e-5ca2-b5ba-fcf0a19bdac2"
FAILED_PROMPTS=[FAILED_PROMPT,"417f4fad-9685-5679-8a45-d9c84aa63f80"]
PACING_DEFAULTS={"pause_margin_c":30.,"resume_margin_c":40.,"observe_seconds":1.,"recent_seconds":5.,"stable_seconds":3.,"rest_seconds":1.,"max_cooldown_seconds":900.}
PROMPT=(
    "Use <Picture 1> as the identity, proportions, cream ceramic material, brass joints and "
    "visual-style reference for the painter robot. Two clearly distinct characters in a sunlit "
    "artist's studio: the same cream ceramic robot remains on the LEFT, seated at its easel, "
    "and a much smaller RED WOODEN WIND-UP BIRD with a visible brass winding key is perched "
    "on the RIGHT edge of the easel. Keep the bird visually separate from the robot and the "
    "paintbrush. One continuous stable locked-camera medium-wide shot, with the robot's "
    "entire head and the bird fully inside the frame. The robot makes two gentle brush "
    "strokes on the landscape canvas and slowly tilts its head toward the bird; the little "
    "red bird turns its wooden head and briefly lifts its wings while remaining perched. "
    "Preserve the reference robot's face, eyes, materials, hands and body consistently. "
    "Soft natural window light, calm precise movement, no scene cuts or camera shake. "
    "Audio: quiet brush-on-canvas strokes, delicate robot servo sounds, two soft mechanical "
    "bird chirps, low studio room tone and very gentle sparse piano notes. No speech, "
    "text, subtitles or logos."
)

def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path): return json.loads(Path(path).read_text(encoding="utf-8-sig"))
def write(path,value):
    Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

def uuids(value,found=None):
    found={} if found is None else found
    if isinstance(value,dict):
        for key,item in value.items():
            if key=="id" and isinstance(item,str):
                try: uuid.UUID(item); found[item]=str(uuid.uuid4())
                except ValueError: pass
            uuids(item,found)
    elif isinstance(value,list):
        for item in value: uuids(item,found)
    return found

def clone(value,replacements):
    if isinstance(value,dict): return {replacements.get(k,k):clone(v,replacements) for k,v in value.items() if k!="widgets_values_named"}
    if isinstance(value,list): return [clone(v,replacements) for v in value]
    return replacements.get(value,value) if isinstance(value,str) else value

def contract(ui,api):
    """Validate every effective setting in this reviewed flat19-derived graph."""
    nodes={n["type"]:n for n in ui["nodes"] if n["type"] not in {"MarkdownNote","VAELoader"}}
    expected={"UNETLoader":("1","unet_name"),"CLIPLoader":("2","clip_name"),"LoadImage":("5","image"),"KSamplerSelect":("9","sampler_name")}
    for kind,(key,field) in expected.items():
        assert nodes[kind]["widgets_values"][0]==api[key]["inputs"][field],kind
    assert nodes["CLIPLoader"]["widgets_values"][1]==api["2"]["inputs"]["type"]=="minimax"
    assert sorted(n["widgets_values"][0] for n in ui["nodes"] if n["type"]=="VAELoader")==sorted(api[k]["inputs"]["vae_name"] for k in ("3","4"))
    prompt=nodes["PrimitiveStringMultiline"]["widgets_values"][0]
    assert prompt==nodes["MiniMaxH3ReferenceToVideo"]["widgets_values"][0]==api["6"]["inputs"]["prompt"]==PROMPT
    aspect,mp,multiple=nodes["ResolutionSelector"]["widgets_values"]
    assert aspect=="16:9 (Widescreen)"
    scale=math.sqrt(mp*1024*1024/(16*9))
    width,height=round(16*scale/multiple)*multiple,round(9*scale/multiple)*multiple
    seconds=nodes["PrimitiveFloat"]["widgets_values"][0]; frames=max(5,round(seconds*24)); frames+=(5-frames%17)%17
    assert (width,height,frames)==(1344,768,124)
    assert [width,height,frames]==nodes["MiniMaxH3ReferenceToVideo"]["widgets_values"][1:4]
    assert all(api["6"]["inputs"][k]==v for k,v in zip(("width","height","length"),(width,height,frames)))
    assert nodes["MiniMaxH3ReferenceToVideo"]["widgets_values"][4]==api["6"]["inputs"]["ref_image_size"]=="match"
    assert nodes["BasicScheduler"]["widgets_values"]==["simple",25,1]
    assert nodes["PrimitiveInt"]["widgets_values"]==[25,"fixed"]
    assert api["10"]["inputs"]=={"model":["1",0],"scheduler":"simple","steps":25,"denoise":1.0}
    assert nodes["RandomNoise"]["widgets_values"]==[SEED,"fixed"] and api["7"]["inputs"]["noise_seed"]==SEED
    assert nodes["CreateVideo"]["widgets_values"]==[24,8] and api["14"]["inputs"]["fps"]==24
    assert nodes["SaveVideo"]["widgets_values"]==[PREFIX,"auto","auto"] and api["15"]["inputs"]["filename_prefix"]==PREFIX
    edges={tuple(link[1:5]) for link in ui["links"]}
    assert (138,0,136,9) in edges and (143,0,124,1) in edges and (137,0,136,3) in edges
    assert nodes["SparkAIH3ThermalPacing"]["widgets_values"]==list(PACING_DEFAULTS.values())
    assert api["16"]=={"class_type":"SparkAIH3ThermalPacing","inputs":{"model":["1",0],**PACING_DEFAULTS}}
    assert api["8"]["inputs"]["model"]==["16",0]
    assert (127,0,147,0) in edges and (147,0,126,0) in edges and (127,0,126,0) not in edges
    assert len(ui["nodes"])==24 and len(ui["links"])==26 and len(api)==16
    return {"status":"passed_static_UI_API_contract","width":width,"height":height,"frames":frames,"fps":24,"seconds":frames/24,"steps":25,"seed":SEED,"api_nodes":16,"ui_nodes":24,"ui_links":26,"runtime":"not_generated"}

def main():
    original=WORKSPACE/"work/quality-upgrade/h3/19-多素材参考有声视频（H3）.workflow.json"
    oldapi=original.with_name("19-多素材参考有声视频（H3）.api.json")
    original_hash,oldapi_hash=sha(original),sha(oldapi)
    source=read(ROOT/"encoders/h3/models-manifest.json")[0]
    assert source["status"]=="downloaded_verified" and source["sha256"]=="bbcd92a732e911cfafd86960e0e26aacc6efe949e02f16a9641f201c62984860"
    template=read(original); api=copy.deepcopy(read(oldapi)); mapping=uuids(template); ui=clone(template,mapping)
    assert mapping and not(set(mapping)&set(uuids(ui)))
    for node in ui["nodes"]:
        kind=node["type"]
        if kind in {"PrimitiveStringMultiline","MiniMaxH3ReferenceToVideo"}: node["widgets_values"][0]=PROMPT
        elif kind=="SaveVideo": node["widgets_values"]=[PREFIX,"auto","auto"]
        elif kind=="RandomNoise": node["widgets_values"]=[SEED,"fixed"]
        elif kind=="BasicScheduler": node["widgets_values"]=["simple",25,1]
        elif kind=="MarkdownNote":
            node["widgets_values"]=["新增25：左侧奶油色陶瓷画家机器人轻轻刷画，右侧独立红色木制发条鸟。沿用原19的原生BF16 Ref2VA、1344×768、124帧/24fps、25步；兼容编码器为作者声明变体。主模型使用v2软件节奏：后台每秒观测最近5秒最差温度余量，≤30℃或SW热降速时暂停，近期全≥40℃且稳定3秒后继续；每块额外休息1秒，单次冷却预算900秒。不改精度、步数或硬件保护。新成片必须重新验收，旧19及两次温控停止结果不作成功证据。‘无损无审’为用户标签，不构成语义保真或绝对无过滤保证。"]
    api["6"]["inputs"]["prompt"]=PROMPT; api["7"]["inputs"]["noise_seed"]=SEED; api["15"]["inputs"]["filename_prefix"]=PREFIX
    original_sampler=copy.deepcopy(api["11"])
    api["16"]={"class_type":"SparkAIH3ThermalPacing","inputs":{"model":["1",0],**PACING_DEFAULTS}}
    api["8"]["inputs"]["model"]=["16",0]
    for link in ui["links"]:
        if link[0]==288:
            assert link[1:5]==[127,0,126,0];link[1]=147
    for node in ui["nodes"]:
        if node["id"]==127:
            node["outputs"][0]["links"]=[292 if item==288 else item for item in node["outputs"][0]["links"]]
    ui["links"].append([292,127,0,147,0,"MODEL"])
    ui["nodes"].append({"id":147,"type":"SparkAIH3ThermalPacing","title":"H3 连续观测温控节奏 v2（软件暂停）","pos":[-2050,4500],"size":[390,285],"flags":{},"order":14,"mode":0,"inputs":[{"name":"model","type":"MODEL","link":292}],"outputs":[{"name":"MODEL","type":"MODEL","links":[288],"slot_index":0}],"properties":{"Node name for S&R":"SparkAIH3ThermalPacing"},"widgets_values":list(PACING_DEFAULTS.values())})
    ui["last_node_id"]=max(ui.get("last_node_id",0),147);ui["last_link_id"]=292
    assert api["11"]==original_sampler
    pacing_path=HERE/"h3-pacing-v2/SparkAI_H3Pacing/__init__.py";assert sha(pacing_path)==PACING_SHA
    FOLDER.mkdir(parents=True,exist_ok=True)
    api_path=FOLDER/(TITLE+".api.json"); write(api_path,api)
    ui.setdefault("extra",{}).update(title=TITLE,encoder_alignment={"new_workflow":True,"encoder_source_sha256":source["sha256"],"declared_variant":"abliterated","runtime":"staged_not_generated"},h3_25_staging={"original19_path":str(original),"original19_sha256":original_hash,"original19_api_sha256":oldapi_hash,"staged_api_sha256":sha(api_path),"encoder_source_sha256":source["sha256"],"status":"staged_not_generated","prompt_scope":"two distinct characters; preserve reference robot","prior_thermal_guard_stopped_prompt_ids":FAILED_PROMPTS,"pacing_profile":"v2_async_recent_worst_fixed_rest","pacing_node_sha256":PACING_SHA,"pacing_scope":"software timing only; native tensor/RNG/quality settings preserved; outer thermal guard retained"})
    private=FOLDER/"19-H3-25-two-character.template.json"; preview=FOLDER/(TITLE+".json")
    write(private,ui); write(preview,ui)
    info=contract(ui,api)
    assert sha(original)==original_hash and sha(oldapi)==oldapi_hash
    report={**info,"original19_path":str(original),"original19_sha256":original_hash,"original19_api_path":str(oldapi),"original19_api_sha256":oldapi_hash,"template_path":str(private),"template_sha256":sha(private),"preview_ui":str(preview),"staged_api":str(api_path),"staged_api_sha256":sha(api_path),"encoder_source_sha256":source["sha256"],"new_uuid_count":len(mapping),"published":False,"gpu_submissions":0,"weight_mutations":0,"prior_thermal_guard_stopped_prompt_ids":FAILED_PROMPTS,"pacing_node":{"path":str(pacing_path),"sha256":PACING_SHA,"class_type":"SparkAIH3ThermalPacing","profile":"v2_async_recent_worst_fixed_rest","defaults":PACING_DEFAULTS,"runtime_pacing_verified":False},"sampler11_unchanged":True}
    write(FOLDER/"25-staging-manifest.json",report)
    print(json.dumps(report,ensure_ascii=False,indent=2))

if __name__=="__main__": main()
