#!/usr/bin/env python3
"""Deferred26 deployment candidate. Import and default CLI are audit/plan only.

No GPU/service control. Explicit future execute downloads the pinned public
BF16 asset and copies reviewed source; publishing separately requires live node
schemas after the operator restarts its own backend. No package/core changes.
"""
from __future__ import annotations
import argparse
import ast
from contextlib import contextmanager
import copy
import errno
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import time
import urllib.error
import urllib.request
import uuid

HERE=Path(__file__).resolve().parent
TITLE="26-姿态与深度双控制生图（FLUX.2-Dev）（无损无审）"
REPO="alibaba-pai/FLUX.2-dev-Fun-Controlnet-Union"
REVISION="b3dcd7836a0e926248dac3ccba8fc0853495764b"
NAME="FLUX.2-dev-Fun-Controlnet-Union-2602.safetensors"
ASSET={"repo":REPO,"revision":REVISION,"remote_path":NAME,"size":8232506680,"sha256":"516532a885d12ae84bb3c6b24ef4816ac05ffa1c9c7b93476f74652eb0a7a794","header_length":9520,"header_sha256":"99d8e4b2efacd0715d98c59b0c15fe528cab28bafdc05531d569a8d3413165ed","tensor_count":76}
JLC_REVISION="3de82c9acb8b10ae58451e129845fbc673ecbf52"
JLC_MANIFEST_SHA="46137fa71d57e68ef868657cec74a9561ffccc28621a24ca950bbcb6dae13dff"
BASE_UI_SHA="3206a6da6ba5f5aa0eb7a5b6adea30e0e72d78bc138825106da6b1ef8fe4ed03"
BASE_API_SHA="810658617a2d65c8246b7585d4a3d0063eb1e96a5f9c55780fc3fdd2d28dd855"
MAPS=("SparkAI-Union26-demo-pose.png","SparkAI-Union26-demo-depth.png")
BASE_ASSETS={
    "diffusion_models/flux2-dev.safetensors":(64446596128,"6159a3f19f829c8e84ba6e9996b7afaf7c0a5f3428677f5b37445778a320d275"),
    "text_encoders/mistral_3_small_flux2_bf16.safetensors":(35584897743,"1a6271ba5e23269e7020b265d546504ef68f09cdc321b1ad07480bfc43c3a493"),
    "vae/flux2-vae.safetensors":(336213556,"d64f3a68e1cc4f9f4e29b6e0da38a0204fe9a49f2d4053f0ec1fa1ca02f9c4b5"),
}

def need(value,message):
    if not value:raise ValueError(message)
def read(path):return json.loads(Path(path).read_text(encoding="utf-8-sig"))
def small_sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def signature(path):
    s=Path(path).stat();return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
def atomic_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);stage=path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.tmp')
    with stage.open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2);stream.write('\n');stream.flush();os.fsync(stream.fileno())
    os.replace(stage,path)
def file_bytes(path):
    with Path(path).open('rb') as stream:return stream.seek(0,2)
@contextmanager
def local_lock(path):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='ascii') as stream:stream.write(str(os.getpid()));stream.flush();os.fsync(stream.fileno())
    identity=signature(path)
    try:yield
    finally:
        if path.exists() and signature(path)==identity:path.unlink()

def inspect_header(path,expected=ASSET):
    path=Path(path);need(path.is_file() and not path.is_symlink() and path.stat().st_size==expected['size'],'Missing/nonregular/incomplete BF16 Union asset: '+str(path))
    with path.open('rb') as stream:
        raw=stream.read(8);need(len(raw)==8,'Incomplete safetensors prefix');length=struct.unpack('<Q',raw)[0]
        need(length==expected['header_length'] and length<2**20,'Unexpected Union safetensors header length');raw=stream.read(length)
    need(hashlib.sha256(raw).hexdigest()==expected['header_sha256'],'Union header differs from official pinned BF16 source')
    header=json.loads(raw);tensors={k:v for k,v in header.items() if k!='__metadata__'}
    need(len(tensors)==expected['tensor_count'] and all(v['dtype']=='BF16' for v in tensors.values()),'Union requires original all-BF16 tensor storage; no quantized substitute')
    need(max(v['data_offsets'][1] for v in tensors.values())+8+length==expected['size'],'Safetensors payload length differs')
    return {'tensor_count':len(tensors),'dtype_counts':{'BF16':len(tensors)},'header_sha256':expected['header_sha256'],'quantized':False,'runtime_dtype':'unknown_not_executed'}

def create_demo_maps(folder):
    """Technical COCO18 drawing + nonmetric hand-drawn depth, never ML estimates."""
    from PIL import Image,ImageDraw,PngImagePlugin
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True);size=1024
    # COCO18: nose,neck,Rshoulder,Relbow,Rwrist,Lshoulder,Lelbow,Lwrist,
    # Rhip,Rknee,Rankle,Lhip,Lknee,Lankle,Reye,Leye,Rear,Lear.
    def person(cx,mirror=1):
        rel=[(0,-.28),(0,-.19),(-.075,-.18),(-.105,-.07),(-.045,.015),(.075,-.18),(.105,-.06),(.045,.02),(-.055,.10),(-.12,.20),(-.10,.36),(.055,.10),(.12,.20),(.10,.36),(-.018,-.295),(.018,-.295),(-.045,-.28),(.045,-.28)]
        return [(round((cx+mirror*x)*size),round((.50+y)*size)) for x,y in rel]
    people=[person(.29),person(.71,-1)]
    limbs=[(1,2),(1,5),(2,3),(3,4),(5,6),(6,7),(1,8),(8,9),(9,10),(1,11),(11,12),(12,13),(1,0),(0,14),(14,16),(0,15),(15,17),(2,16),(5,17)]
    colors=[(255,0,0),(255,85,0),(255,170,0),(255,255,0),(170,255,0),(85,255,0),(0,255,0),(0,255,85),(0,255,170),(0,255,255),(0,170,255),(0,85,255),(0,0,255),(85,0,255),(170,0,255),(255,0,255),(255,0,170),(255,0,85)]
    pose=Image.new('RGB',(size,size),'black');draw=ImageDraw.Draw(pose)
    for points in people:
        for index,(a,b) in enumerate(limbs):draw.line([points[a],points[b]],fill=colors[index%18],width=7)
        for index,(x,y) in enumerate(points):draw.ellipse((x-7,y-7,x+7,y+7),fill=colors[index])
    depth=Image.new('L',(size,size));draw=ImageDraw.Draw(depth)
    for y in range(size):draw.line((0,y,size,y),fill=35+round(55*y/size))
    draw.rectangle((70,65,435,390),fill=50);draw.rectangle((80,75,425,380),outline=72,width=10)
    for points,value in zip(people,(178,165)):
        for a,b in limbs[:12]:draw.line([points[a],points[b]],fill=value,width=58)
        x,y=points[0];draw.ellipse((x-44,y-54,x+44,y+54),fill=value+12)
        shoulder=points[1];hipy=points[8][1];draw.rounded_rectangle((shoulder[0]-62,shoulder[1]-15,shoulder[0]+62,hipy+18),radius=28,fill=value)
    draw.polygon([(310,555),(700,555),(795,650),(225,650)],fill=205)
    draw.line((310,650,285,930),fill=190,width=26);draw.line((710,650,735,930),fill=190,width=26)
    rows=[]
    for image,name,kind in ((pose,MAPS[0],'COCO18 colored pose coordinates'),(depth.convert('RGB'),MAPS[1],'nonmetric grayscale depth drawing')):
        info=PngImagePlugin.PngInfo();info.add_text('Description','SYNTHETIC TECHNICAL DEMO: '+kind+'; not ML-extracted, not metric scene depth')
        path=folder/name;image.save(path,pnginfo=info,compress_level=6)
        rows.append({'path':str(path.resolve()),'filename':name,'size':path.stat().st_size,'sha256':small_sha(path),'width':size,'height':size,'channels':'RGB','synthetic':True,'not_ML_preprocessed':True,'purpose':kind})
    return rows

class Union26Deploy:
    def __init__(self,backend=None,*,comfy_root,work_dir,snapshot_dir=None,cache_dir=None,comfy_url='http://127.0.0.1:8188'):
        self.backend=backend;self.comfy=Path(comfy_root).absolute();self.work=Path(work_dir).absolute();self.snapshot=Path(snapshot_dir or HERE/'JLC').absolute()
        self.cache=Path(cache_dir or self.comfy.parent/'install-cache/union26').absolute();self.url=comfy_url.rstrip('/')
        self.source_manifest=HERE/'JLC-source-snapshot-manifest.json';self.model=self.comfy/'models/controlnet'/NAME
        self._hash_cache={}
    def host(self,name):return self.backend.get(name) if isinstance(self.backend,dict) else getattr(self.backend,name,None) if self.backend else None
    def sha(self,path):
        path=Path(path);before=signature(path);key=str(path.absolute()).casefold();cached=self._hash_cache.get(key)
        if cached and cached[0]==before:return cached[1]
        helper=self.host('sha256')
        if helper:digest=helper(path)
        else:
            h=hashlib.sha256()
            with path.open('rb') as stream:
                for block in iter(lambda:stream.read(8*1024**2),b''):h.update(block)
            digest=h.hexdigest()
        need(signature(path)==before,'File changed while hashing: '+str(path));need(len(digest)==64 and all(c in '0123456789abcdef' for c in digest),'Invalid full SHA256 backend result');self._hash_cache[key]=(before,digest);return digest
    def verified_snapshot(self):
        need(small_sha(self.source_manifest)==JLC_MANIFEST_SHA,'Reviewed JLC source manifest changed')
        doc=read(self.source_manifest);need(doc['revision']==JLC_REVISION and len(doc['files'])==31,'Unexpected JLC source revision/count')
        for row in doc['files']:
            path=self.snapshot/row['path'];need(path.resolve().is_relative_to(self.snapshot.resolve()) and path.is_file() and not path.is_symlink(),'Unsafe/missing JLC source file')
            raw=path.read_bytes();need(len(raw)==row['size'] and hashlib.sha256(raw).hexdigest()==row['sha256'],'JLC source SHA differs: '+row['path'])
            need(hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()==row['git_blob_sha1'],'JLC Git blob differs')
            if path.suffix=='.py':ast.parse(raw.decode('utf-8'))
        return doc
    def plan(self):
        return {'task':'union26','status':'planned_not_generated','model':{**ASSET,'path':str(self.model),'public_anonymous':True,'url':f'https://huggingface.co/{REPO}/resolve/{REVISION}/{NAME}'},'JLC':{'revision':JLC_REVISION,'source_manifest_sha256':JLC_MANIFEST_SHA,'snapshot_present':self.source_manifest.is_file(),'install_path':str(self.comfy/'custom_nodes/JLC-Flux2-ControlNet')},'workflow_title':TITLE,'base24_preserved':True,'runtime':'unknown_not_executed','download_bytes_by_this_invocation':0,'services_controlled':False,'GPU_submissions':0}
    def prepare(self):
        snapshot=self.verified_snapshot();base=self.work.parent/'flux2';ui_path=base/'24-顶级写实生图（FLUX.2-Dev）（无损无审）.json';api_path=base/'24-FLUX2Dev.api.json'
        need(small_sha(ui_path)==BASE_UI_SHA and small_sha(api_path)==BASE_API_SHA,'Reviewed working24 source changed; re-review instead of silently cloning')
        ui,api=copy.deepcopy(read(ui_path)),copy.deepcopy(read(api_path));ui['id']=str(uuid.uuid4());ui['title']=TITLE;ui.setdefault('extra',{})['title']=TITLE
        api['15']={'class_type':'JLCFlux2ControlNetLoader','inputs':{'controlnet_name':NAME}};api['16']={'class_type':'LoadImage','inputs':{'image':MAPS[0]}};api['17']={'class_type':'LoadImage','inputs':{'image':MAPS[1]}}
        inputs={'controlnet':['15',0],'conditioning':['4',0],'vae':['11',0],'control_image_1':['16',0],'slot_count':2,'strength_1':.5,'start_percent_1':0.,'end_percent_1':1.,'diagnostics':True,'control_image_2':['17',0],'strength_2':.5,'start_percent_2':0.,'end_percent_2':1.,'strength_3':.5,'start_percent_3':0.,'end_percent_3':1.,'strength_4':.5,'start_percent_4':0.,'end_percent_4':1.}
        api['18']={'class_type':'JLCFlux2ControlNetOrchestrator','inputs':inputs};api['5']['inputs']['conditioning']=['18',0];api['13']['inputs']['filename_prefix']='SparkAI/FLUX2Union26/PoseDepth'
        nodes={n['id']:n for n in ui['nodes']};nodes[4]['outputs'][0]['links']=[14]
        nodes[11]['outputs'][0]['links'].append(15);nodes[13]['widgets_values']=[api['13']['inputs']['filename_prefix']]
        for link in ui['links']:
            if link[0]==4:link[1]=18;link[2]=0
        positions={5:(1800,40),10:(2180,40),12:(2650,40),13:(3020,40),14:(1320,900)}
        for key,pos in positions.items():nodes[key]['pos']=list(pos)
        nodes[14]['size']=[1250,330];nodes[14]['widgets_values']=['26：完整FLUX.2-dev BF16 + 同一Mistral/FLUX2 VAE；一个Union共享两分支，同时输入彩色OpenPose与灰度深度。默认图是手工绘制的合成技术示例，非真人识别或真实/公制深度。请换成同一场景、同尺寸的对齐控制图；强度0.5/0.5、50步、guidance4只是初始参数。JLC第三方扩展源码与模型来源见部署清单。当前暂存尚未真实运行；用户标签不表示绝对无过滤或语义保真保证。']
        def node(i,kind,pos,size,ins,outs,widgets,title=None):
            return {'id':i,'type':kind,'title':title or kind,'pos':list(pos),'size':list(size),'flags':{},'order':i,'mode':0,'inputs':ins,'outputs':outs,'properties':{'Node name for S&R':kind},'widgets_values':widgets}
        ui['nodes'].extend([
            node(15,'JLCFlux2ControlNetLoader',(20,820),(350,90),[],[{'name':'controlnet','type':'JLC_FLUX2_CONTROLNET','links':[13]}],[NAME],'共享Union控制模型（原始BF16）'),
            node(16,'LoadImage',(420,820),(350,420),[],[{'name':'IMAGE','type':'IMAGE','links':[16]},{'name':'MASK','type':'MASK','links':[]}],[MAPS[0],'image'],'姿态示例（手工合成COCO18）'),
            node(17,'LoadImage',(820,820),(350,420),[],[{'name':'IMAGE','type':'IMAGE','links':[17]},{'name':'MASK','type':'MASK','links':[]}],[MAPS[1],'image'],'深度示例（手工合成非公制）'),
            node(18,'JLCFlux2ControlNetOrchestrator',(1320,300),(420,400),[{'name':'controlnet','type':'JLC_FLUX2_CONTROLNET','link':13},{'name':'conditioning','type':'CONDITIONING','link':14},{'name':'vae','type':'VAE','link':15},{'name':'control_image_1','type':'IMAGE','link':16},{'name':'control_image_2','type':'IMAGE','link':17,'shape':7}],[{'name':'conditioning','type':'CONDITIONING','links':[4]},{'name':'vae','type':'VAE','links':[]},{'name':'control_image_1','type':'IMAGE','links':[]},{'name':'control_image_2','type':'IMAGE','links':[]}],[2,.5,0.,1.,True,.5,0.,1.,.5,0.,1.,.5,0.,1.],'姿态＋深度（两分支，共享权重）'),
        ])
        ui['links'].extend([[13,15,0,18,0,'JLC_FLUX2_CONTROLNET'],[14,4,0,18,1,'CONDITIONING'],[15,11,0,18,2,'VAE'],[16,16,0,18,3,'IMAGE'],[17,17,0,18,4,'IMAGE']]);ui['last_node_id']=18;ui['last_link_id']=17
        ui['extra']['union26']={'new_workflow':True,'source24_ui_sha256':BASE_UI_SHA,'source24_api_sha256':BASE_API_SHA,'official_model_sha256':ASSET['sha256'],'JLC_revision':JLC_REVISION,'controls':'two simultaneous independent branches; shared side-model weights','runtime':'planned_not_generated','synthetic_demo_inputs':True}
        def clean(value):
            if isinstance(value,dict):return {k:clean(v) for k,v in value.items() if k!='widgets_values_named'}
            if isinstance(value,list):return [clean(v) for v in value]
            return value
        ui=clean(ui);self.work.mkdir(parents=True,exist_ok=True);maps=create_demo_maps(self.work/'demo-inputs')
        output_ui=self.work/(TITLE+'.json');output_api=self.work/'26-FLUX2Union-PoseDepth.api.json';atomic_json(output_ui,ui);atomic_json(output_api,api)
        branches=[{'semantic':'pose','LoadImage_node':'16','image_input':'image','filename':MAPS[0],'map_sha256':maps[0]['sha256'],'orchestrator_node':'18','control_input':'control_image_1','strength_key':'strength_1','start_key':'start_percent_1','end_key':'end_percent_1'},{'semantic':'depth','LoadImage_node':'17','image_input':'image','filename':MAPS[1],'map_sha256':maps[1]['sha256'],'orchestrator_node':'18','control_input':'control_image_2','strength_key':'strength_2','start_key':'start_percent_2','end_key':'end_percent_2'}]
        report={'status':'prepared_not_generated','task':'union26','planned_only':True,'generator':{'path':str(Path(__file__).resolve()),'sha256':small_sha(Path(__file__))},'source24':{'ui':str(ui_path),'ui_sha256':BASE_UI_SHA,'api':str(api_path),'api_sha256':BASE_API_SHA,'preserved':small_sha(ui_path)==BASE_UI_SHA and small_sha(api_path)==BASE_API_SHA},'model':ASSET,'JLC':{'revision':JLC_REVISION,'manifest':str(self.source_manifest),'manifest_sha256':JLC_MANIFEST_SHA,'files':len(snapshot['files']),'bytes':snapshot['total_bytes']},'ui':str(output_ui),'ui_sha256':small_sha(output_ui),'api':str(output_api),'api_sha256':small_sha(output_api),'maps':maps,'branches':branches,'slot_count':2,'shared_ControlNet_loader_node':'15','api_nodes':len(api),'ui_nodes':len(ui['nodes']),'links':len(ui['links']),'same_Mistral_VAE_full_FLUX2_as24':True,'runtime_dtype':'unknown_not_executed','GPU_submissions':0,'active_publish_performed':False}
        atomic_json(self.work/'26-contract-manifest.json',report);return report
    def validate_base(self,full=False):
        result=[]
        for relative,(size,digest) in BASE_ASSETS.items():
            path=self.comfy/'models'/relative;need(path.is_file() and not path.is_symlink() and path.stat().st_size==size,'Phase1 verified base24 asset missing/changed: '+str(path))
            if full:need(self.sha(path)==digest,'Base24 full SHA differs: '+str(path))
            result.append({'path':str(path),'size':size,'sha256':digest,'full_sha_checked_now':full})
        return result
    def acquire_model(self,timeout=1900):
        if self.model.exists():
            header=inspect_header(self.model);need(self.sha(self.model)==ASSET['sha256'],'Existing Union full SHA differs; refusing overwrite')
            atomic_json(self.work/'download-progress.json',{'status':'verified_existing','received_bytes':ASSET['size'],'expected_bytes':ASSET['size'],'sha256_verified':True})
            return {**ASSET,'path':str(self.model),'status':'verified_existing','header':header}
        self.cache.mkdir(parents=True,exist_ok=True);part=self.cache/(NAME+'.part')
        if part.exists():need(not part.is_symlink() and part.stat().st_nlink==1 and file_bytes(part)<=ASSET['size'],'Unsafe/oversize/multi-linked partial; preserving for review')
        if not part.exists() or file_bytes(part)<ASSET['size']:
            curl=shutil.which('curl.exe') or shutil.which('curl');need(curl,'Native curl is required for resumable Union acquisition')
            command=[curl,'--location','--fail','--silent','--show-error','--retry','5','--retry-delay','2','--connect-timeout','20','--continue-at','-','--output',str(part),f'https://huggingface.co/{REPO}/resolve/{REVISION}/{NAME}']
            started=time.monotonic();process=subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0) if os.name=='nt' else 0)
            try:
                while process.poll() is None:
                    atomic_json(self.work/'download-progress.json',{'status':'downloading','owned_curl_pid':process.pid,'received_bytes':file_bytes(part) if part.exists() else 0,'expected_bytes':ASSET['size']})
                    if time.monotonic()-started>timeout:raise TimeoutError('Owned Union curl timed out; all partial bytes retained')
                    time.sleep(1.)
                stdout,stderr=process.communicate(timeout=10);need(process.returncode==0,'Official Union download failed; partial retained: '+stderr[-1500:])
            except BaseException:
                if process.poll() is None:process.terminate();process.communicate(timeout=10)
                raise
        header=inspect_header(part);need(self.sha(part)==ASSET['sha256'],'Union full SHA mismatch; partial retained')
        with part.open('rb+') as stream:stream.flush();os.fsync(stream.fileno())
        self.publish_file(part,self.model,ASSET['sha256']);atomic_json(self.work/'download-progress.json',{'status':'downloaded_verified','received_bytes':ASSET['size'],'expected_bytes':ASSET['size'],'sha256_verified':True})
        return {**ASSET,'path':str(self.model),'status':'downloaded_verified','header':header}
    def publish_file(self,source,target,digest):
        source,target=Path(source),Path(target);target.parent.mkdir(parents=True,exist_ok=True)
        if target.exists():need(target.is_file() and not target.is_symlink() and self.sha(target)==digest,'Existing target differs; no overwrite: '+str(target));return 'verified_existing'
        need(not source.is_symlink() and self.sha(source)==digest,'Replacement source SHA differs')
        try:os.link(source,target)
        except FileExistsError:need(self.sha(target)==digest,'Concurrent target differs');return 'verified_existing'
        except OSError:
            stage=target.with_name('.'+target.name+'.'+uuid.uuid4().hex+'.new')
            with source.open('rb') as incoming,stage.open('xb') as outgoing:shutil.copyfileobj(incoming,outgoing,8*1024**2);outgoing.flush();os.fsync(outgoing.fileno())
            need(self.sha(stage)==digest,'Staged copy SHA differs');os.link(stage,target);stage.unlink()
        need(self.sha(target)==digest,'Published target full SHA differs: '+str(target));return 'created_new'
    def queue_idle(self,quiescent):
        need(quiescent,'Explicit operator quiescence is required; this tool never stops processes')
        try:
            with urllib.request.urlopen(self.url+'/queue',timeout=3) as response:queue=json.load(response)
        except urllib.error.HTTPError as error:raise ValueError('Comfy queue HTTP error is not evidence of quiescence: '+str(error)) from error
        except urllib.error.URLError as error:
            reason=error.reason
            need(isinstance(reason,ConnectionRefusedError) or getattr(reason,'errno',None) in {errno.ECONNREFUSED,10061},'Comfy queue check failed ambiguously; explicit quiescence does not turn timeouts/auth errors into idle evidence')
            return {'API':'connection_refused','quiescence':'operator_attested'}
        need(not queue.get('queue_running') and not queue.get('queue_pending'),'Comfy queue busy; no active install/publish');return {'API':'empty_queue','quiescence':'operator_attested'}
    def install_extension(self,quiescent=False):
        self.queue_idle(quiescent);doc=self.verified_snapshot();target=self.comfy/'custom_nodes/JLC-Flux2-ControlNet'
        if target.exists():
            need(target.is_dir() and not target.is_symlink(),'Unexpected extension target type')
            for row in doc['files']:need((target/row['path']).is_file() and not(target/row['path']).is_symlink() and small_sha(target/row['path'])==row['sha256'],'Installed extension differs; no overwrite')
            allowed={row['path'] for row in doc['files']}
            extra=[path for path in target.rglob('*') if path.is_file() and '__pycache__' not in path.parts and path.suffix in {'.py','.js','.pyd','.dll','.so','.toml'} and path.relative_to(target).as_posix() not in allowed]
            need(not extra,'Installed extension has unreviewed executable/code files; no overwrite')
            return {'status':'verified_existing','path':str(target),'installed_root':str(target),'revision':JLC_REVISION,'files':31,'source_manifest':str(self.source_manifest),'source_manifest_sha256':JLC_MANIFEST_SHA}
        target.parent.mkdir(parents=True,exist_ok=True);stage=target.with_name('.JLC-Flux2-ControlNet.'+uuid.uuid4().hex+'.staging');stage.mkdir()
        for row in doc['files']:
            destination=stage/row['path'];destination.parent.mkdir(parents=True,exist_ok=True)
            with (self.snapshot/row['path']).open('rb') as incoming,destination.open('xb') as outgoing:shutil.copyfileobj(incoming,outgoing);outgoing.flush();os.fsync(outgoing.fileno())
            need(small_sha(destination)==row['sha256'],'Staged extension copy SHA differs')
        os.rename(stage,target)
        return {'status':'installed_requires_owned_backend_restart','path':str(target),'installed_root':str(target),'revision':JLC_REVISION,'files':31,'source_manifest':str(self.source_manifest),'source_manifest_sha256':JLC_MANIFEST_SHA,'packages_changed':False}
    def schemas(self):
        with urllib.request.urlopen(self.url+'/object_info',timeout=10) as response:info=json.load(response)
        need('JLCFlux2ControlNetLoader' in info and 'JLCFlux2ControlNetOrchestrator' in info,'Restart owned backend and verify custom nodes before publishing26')
        options=info['JLCFlux2ControlNetLoader']['input']['required']['controlnet_name'][0];need(NAME in options,'Verified BF16 Union not recognized by loaded extension')
        inputs=info['JLCFlux2ControlNetOrchestrator']['input'];need('control_image_2' in inputs.get('optional',{}) and 'slot_count' in inputs['required'],'Loaded Orchestrator lacks simultaneous dual-control contract');return info
    def publish(self,quiescent=False):
        self.queue_idle(quiescent);self.schemas();self.validate_base(full=True);inspect_header(self.model);need(self.sha(self.model)==ASSET['sha256'],'Union model changed before publishing26')
        self.install_extension(quiescent=quiescent);contract=read(self.work/'26-contract-manifest.json');need(contract['status']=='prepared_not_generated','Reviewed26 staging contract missing')
        for key in ('api','ui'):need(small_sha(contract[key])==contract[key+'_sha256'],'Reviewed26 graph changed')
        destinations=[(Path(row['path']),self.comfy/'input'/row['filename'],row['sha256']) for row in contract['maps']]
        destinations.extend([(Path(contract['api']),self.work/'published'/'26-FLUX2Union-PoseDepth.api.json',contract['api_sha256']),(Path(contract['ui']),self.comfy/'user/default/workflows/SparkAI'/(TITLE+'.json'),contract['ui_sha256'])])
        for source,target,digest in destinations:
            need(small_sha(source)==digest,'Staged26 input/graph changed')
            if target.exists():need(not target.is_symlink() and self.sha(target)==digest,'Existing26 user artifact differs; no overwrite')
        records=[{'path':str(target),'sha256':digest,'status':self.publish_file(source,target,digest)} for source,target,digest in destinations]
        return {'status':'published_not_generated','api':records[-2]['path'],'api_sha256':contract['api_sha256'],'ui':records[-1]['path'],'ui_sha256':contract['ui_sha256'],'maps':records[:2],'source_contract_manifest':str(self.work/'26-contract-manifest.json'),'source_contract_sha256':small_sha(self.work/'26-contract-manifest.json'),'artifacts':records,'static_node_schemas_verified':True,'runtime':'unknown_not_executed'}
    def run(self,*,execute=False,publish=False,quiescent=False):
        if not execute:return self.plan()
        self.work.mkdir(parents=True,exist_ok=True);lock=self.host('exclusive_lock') or local_lock
        with lock(self.work/'union26-deploy.lock'):
            self.queue_idle(quiescent);self.validate_base(full=True)
            model=self.acquire_model();extension=self.install_extension(quiescent=quiescent)
            result={'task':'union26','status':'installed_not_generated','planned_only':False,'file_installation_verified':True,'model':model,'extension':extension,'runtime':'unknown_not_executed','GPU_submissions':0,'base24_preserved':True,'services_controlled':False}
            if publish:result['workflow']=self.publish(quiescent=quiescent)
            atomic_json(self.work/'deployment-receipt.json',result);return result

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--comfy-root',type=Path,default=Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local'))/'Programs/SparkAI/ComfyUI');parser.add_argument('--work-dir',type=Path,default=HERE);parser.add_argument('--cache-dir',type=Path);parser.add_argument('--prepare',action='store_true');parser.add_argument('--execute',action='store_true');parser.add_argument('--publish',action='store_true');parser.add_argument('--quiescent',action='store_true');args=parser.parse_args()
    task=Union26Deploy(comfy_root=args.comfy_root,work_dir=args.work_dir,cache_dir=args.cache_dir)
    result=task.prepare() if args.prepare and not args.execute else task.run(execute=args.execute,publish=args.publish,quiescent=args.quiescent)
    print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
