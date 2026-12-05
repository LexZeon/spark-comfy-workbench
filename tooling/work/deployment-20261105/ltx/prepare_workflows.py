"""Prepare staged native LTX-2.3 UI/API workflows; never overwrite user workflows."""
from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
from copy import deepcopy
import json
import uuid

HERE = Path(__file__).resolve().parent
SPARK = Path(str(_spark_root))
TITLE = "23-图片生成有声视频（LTX2.3）（无审）"
OBJECTS = json.loads((HERE / "object_info.json").read_text(encoding="utf-8-sig"))
PLAN = json.loads((HERE / "download-plan.json").read_text(encoding="utf-8"))
CKPT, LORA, TE, UPSCALER = [a["name"] for a in PLAN]
PROMPT = (
    "A small cream-colored ceramic painter robot with brass joints sits beside a wooden easel in a warm sunlit art studio, matching the reference image. "
    "The robot makes a few small careful brushstrokes on the landscape painting while holding its paint palette steady. "
    "It slowly turns its head a little toward the painting. The camera makes a very gentle slow push-in, keeping the robot's entire head fully inside the frame throughout. "
    "Preserve the robot's ceramic face, brass joints, the easel and the painting. Smooth restrained motion and consistent warm daylight. "
    "Audio: quiet indoor room tone, soft brush bristles against the painted canvas and faint mechanical servo sounds synchronized with the small painting movements. "
    "No speech and no music."
)


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def build(width=1024, height=576, frames=121, fps=24, smoke=False):
    p = {}
    def n(i, typ, **values):
        assert typ in OBJECTS, typ
        p[str(i)] = {"class_type": typ, "inputs": values}
    def ref(i, slot=0):
        return [str(i), slot]

    n(1, "LoadImage", image="SparkAI-quality-demo.png")
    n(2, "CheckpointLoaderSimple", ckpt_name=CKPT)
    n(3, "LTXAVTextEncoderLoader", text_encoder=TE, ckpt_name=CKPT, device="default")
    n(4, "LoraLoaderModelOnly", model=ref(2), lora_name=LORA, strength_model=0.5)
    n(5, "LTXVAudioVAELoader", ckpt_name=CKPT)
    n(6, "CLIPTextEncode", clip=ref(3), text=PROMPT)
    n(7, "CLIPTextEncode", clip=ref(3), text="blurry, low quality, distorted hands, inconsistent character, abrupt camera movement, subtitles, watermark")
    n(8, "LTXVConditioning", positive=ref(6), negative=ref(7), frame_rate=ref(38))
    n(9, "EmptyLTXVLatentVideo", width=ref(39, 1), height=ref(40, 1), length=ref(37), batch_size=1)
    n(10, "ImageScale", image=ref(1), upscale_method="lanczos", width=ref(35), height=ref(36), crop="center")
    n(11, "LTXVPreprocess", image=ref(10), img_compression=18)
    n(12, "LTXVImgToVideoInplace", vae=ref(2, 2), image=ref(11), latent=ref(9), strength=0.7, bypass=False)
    n(13, "LTXVEmptyLatentAudio", frames_number=ref(37), frame_rate=ref(38), batch_size=1, audio_vae=ref(5))
    n(14, "LTXVConcatAVLatent", video_latent=ref(12), audio_latent=ref(13))
    n(15, "RandomNoise", noise_seed=20261105)
    n(16, "CFGGuider", model=ref(4), positive=ref(8), negative=ref(8, 1), cfg=1.0)
    n(17, "KSamplerSelect", sampler_name="euler")
    n(18, "ManualSigmas", sigmas="1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0")
    n(19, "SamplerCustomAdvanced", noise=ref(15), guider=ref(16), sampler=ref(17), sigmas=ref(18), latent_image=ref(14))
    n(20, "LTXVSeparateAVLatent", av_latent=ref(19))
    n(21, "LTXVCropGuides", positive=ref(8), negative=ref(8, 1), latent=ref(20))
    n(22, "LatentUpscaleModelLoader", model_name=UPSCALER)
    n(23, "LTXVLatentUpsampler", samples=ref(20), upscale_model=ref(22), vae=ref(2, 2))
    n(24, "LTXVImgToVideoInplace", vae=ref(2, 2), image=ref(11), latent=ref(23), strength=1.0, bypass=False)
    n(25, "LTXVConcatAVLatent", video_latent=ref(24), audio_latent=ref(20, 1))
    n(26, "RandomNoise", noise_seed=42)
    n(27, "CFGGuider", model=ref(4), positive=ref(21), negative=ref(21, 1), cfg=1.0)
    n(28, "ManualSigmas", sigmas="0.85, 0.7250, 0.4219, 0.0")
    n(29, "SamplerCustomAdvanced", noise=ref(26), guider=ref(27), sampler=ref(17), sigmas=ref(28), latent_image=ref(25))
    n(30, "LTXVSeparateAVLatent", av_latent=ref(29))
    n(31, "VAEDecodeTiled", samples=ref(30), vae=ref(2, 2), tile_size=768, overlap=64, temporal_size=32, temporal_overlap=8)
    n(32, "LTXVAudioVAEDecode", samples=ref(30, 1), audio_vae=ref(5))
    n(33, "CreateVideo", images=ref(31), audio=ref(32), fps=ref(38), bit_depth=8, color_space="sRGB", codec="none")
    n(34, "SaveVideo", video=ref(33), filename_prefix="ltx23/LTX23_I2V_smoke" if smoke else "ltx23/LTX23_I2V", format="mp4", **{"format.codec": "h264", "format.codec.encoding": "auto"})
    n(35, "PrimitiveInt", value=width)
    n(36, "PrimitiveInt", value=height)
    n(37, "PrimitiveInt", value=frames)
    n(38, "PrimitiveFloat", value=float(fps))
    n(39, "ComfyMathExpression", **{"values.a":ref(35), "expression":"a / 2"})
    n(40, "ComfyMathExpression", **{"values.a":ref(36), "expression":"a / 2"})
    return p


def widget_fields(typ):
    fields = []
    for group in ("required", "optional"):
        for name, schema in OBJECTS[typ]["input"].get(group, {}).items():
            kind = schema[0]
            options = schema[1] if len(schema) > 1 else {}
            if isinstance(kind, list) or kind in ("INT", "FLOAT", "STRING", "BOOLEAN", "COMBO") or options.get("widgetType"):
                fields.append((name, options))
    return fields


def ui_from_api(api):
    nodes, links = [], []
    byid = {}
    positions = {
        1:(40,80),6:(400,80),7:(400,430),35:(40,600),36:(40,740),37:(400,650),38:(720,650),
        2:(40,1040),3:(40,1240),4:(520,1040),5:(520,1240),22:(520,1440),
        10:(1040,80),11:(1040,360),8:(1040,570),39:(1040,760),40:(1040,960),
        9:(1480,80),12:(1480,350),13:(1480,620),14:(1480,900),
        15:(1920,80),16:(1920,270),17:(1920,500),18:(1920,670),19:(2360,270),20:(2360,610),
        21:(2800,80),23:(2800,350),24:(2800,590),25:(2800,850),
        26:(3240,80),27:(3240,270),28:(3240,510),29:(3680,270),30:(3680,610),
        31:(4120,80),32:(4120,450),33:(4560,80),34:(4560,420),
    }
    titles = {1:"上传参考图片",6:"动作、镜头和声音（推荐英文）",7:"负面提示词",35:"成片宽度（64的倍数）",36:"成片高度（64的倍数）",37:"视频帧数（8n+1；121约5秒）",38:"帧率（默认24）",2:"LTX-2.3 官方原始BF16主模型",3:"Gemma 12B 官方非量化文本编码器",4:"2.3 distilled 1.1 LoRA",5:"模型内置音频VAE",22:"2.3 x2潜空间放大",15:"第一阶段随机种子",18:"第一阶段：官方8步",28:"第二阶段：官方3步",31:"分块视频解码（节省内存）",34:"保存有声MP4"}
    for ident, prompt_node in api.items():
        i = int(ident); typ = prompt_node["class_type"]; values = prompt_node["inputs"]; info = OBJECTS[typ]
        widgets = []
        for name, opts in widget_fields(typ):
            value = values.get(name, opts.get("default"))
            if isinstance(value, list) and len(value) == 2:
                value = opts.get("default", 0)
            widgets.append(value)
            if opts.get("control_after_generate"):
                widgets.append("fixed")
        if typ == "LoadImage": widgets = [values["image"], "image"]
        if typ == "SaveVideo": widgets = [values["filename_prefix"], "mp4", "h264", "auto"]
        node = {"id":i,"type":typ,"pos":list(positions[i]),"size":[390,170],"flags":{},"order":i-1,"mode":0,"inputs":[],"outputs":[],"title":titles.get(i,info.get("display_name",typ)),"properties":{"cnr_id":"comfy-core","ver":"0.42.0","Node name for S&R":typ},"widgets_values":widgets}
        if typ == "CLIPTextEncode": node["size"]=[550,300] if i==6 else [550,160]
        if typ.startswith("Primitive"): node["size"]=[280,100]
        if typ == "LoadImage": node["size"]=[310,450]
        if typ == "SaveVideo": node["size"]=[640,600]
        for slot,outtype in enumerate(info["output"]):
            node["outputs"].append({"name":info.get("output_name",info["output"])[slot],"type":outtype,"links":[],"slot_index":slot})
        for name,value in values.items():
            if isinstance(value,list) and len(value)==2 and value[0] in api:
                schema = info["input"].get("required",{}).get(name) or info["input"].get("optional",{}).get(name)
                if schema is None:
                    assert typ == "ComfyMathExpression" and name == "values.a"
                    datatype = "FLOAT,INT,BOOLEAN"
                else: datatype = schema[0]
                if datatype == "FLOAT,INT": datatype = "FLOAT,INT"
                inp={"name":name,"type":datatype,"link":len(links)+1}
                if any(x[0]==name for x in widget_fields(typ)):
                    inp["widget"]={"name":name}
                targetslot=len(node["inputs"]);node["inputs"].append(inp)
                sourceid,sourceslot=value
                links.append([len(links)+1,int(sourceid),sourceslot,i,targetslot,datatype])
        nodes.append(node); byid[i]=node
    for link in links:
        byid[link[1]]["outputs"][link[2]]["links"].append(link[0])
    note = {"id":41,"type":"MarkdownNote","pos":[40,1650],"size":[950,500],"flags":{},"order":40,"mode":0,"inputs":[],"outputs":[],"title":TITLE,"properties":{},"widgets_values":["# "+TITLE+"\n\n上传参考图片 → 修改动作、镜头和声音提示词 → 点击运行。默认1024×576，121帧，24fps，约5.04秒，同时生成音频。\n\n宽和高请保持64的倍数；帧数保持8n+1，例如49、73、97、121。第一阶段8步、第二阶段3步，CFG=1，建议保留。\n\n全部权重为非量化版本；蒸馏LoRA不是量化。所有节点均为ComfyUI内置原生，无需登录、API密钥或自定义节点。采用官方2.3 dev原始BF16 + distilled1.1 BF16 LoRA和Gemma非量化文本编码器，未安装内容修改LoRA。\n\n“（无审）”是用户指定的本地入口标签，表示没有添加额外审核节点，不保证官方模型对所有内容都能生成。\n\n输出：ComfyUI/output/ltx23。首次加载较慢，请保持模型加载期间其他大模型任务串行。"]}
    nodes.append(note)
    return {"id":str(uuid.uuid5(uuid.NAMESPACE_URL,"sparkai/workflows/"+TITLE)),"revision":0,"last_node_id":41,"last_link_id":len(links),"nodes":nodes,"links":links,"groups":[{"title":"1 上传图片、动作声音与成片参数","bounding":[10,20,1000,910],"color":"#3f789e","font_size":26,"flags":{}},{"title":"2 非量化模型（已配置）","bounding":[10,1000,980,660],"color":"#496f99","font_size":26,"flags":{}},{"title":"3 参考图处理与音视频潜空间","bounding":[1010,20,880,1160],"color":"#56736c","font_size":26,"flags":{}},{"title":"4 第一阶段：8步","bounding":[1900,20,890,1000],"color":"#6b655c","font_size":26,"flags":{}},{"title":"5 放大与第二阶段：3步","bounding":[2800,20,1300,1090],"color":"#6b655c","font_size":26,"flags":{}},{"title":"6 解码与保存有声MP4","bounding":[4110,20,1120,1100],"color":"#5f6b56","font_size":26,"flags":{}}],"config":{},"extra":{"ds":{"scale":0.45,"offset":[50,70]},"title":TITLE,"SparkAI":{"source_workflow":"Comfy-Org/workflow_templates:video_ltx2_3_i2v.json","source_revision":(HERE/"workflow_templates.revision.txt").read_text(encoding="utf-8-sig").strip(),"adaptations":["Original BF16 checkpoint and unquantized Gemma; no FP8/FP4/GGUF","omit optional prompt enhancement and its abliterated LoRA","aligned 1024x576/121frames/24fps","tiled temporal decode32"],"local_additional_moderation_nodes":False}},"version":0.4}


def main():
    quality = build()
    smoke = build(width=512,height=320,frames=9,smoke=True)
    save(HERE / "ltx23-i2v-api.json",quality)
    save(HERE / "ltx23-i2v-smoke-api.json",smoke)
    ui = ui_from_api(quality)
    save(HERE / (TITLE + ".json"), ui)
    save(SPARK / "Creative-Workbench/quality-staging" / (TITLE + ".json"), ui)
    print("Staged", TITLE, "API nodes", len(quality), "UI links",len(ui["links"]))


if __name__ == "__main__": main()
