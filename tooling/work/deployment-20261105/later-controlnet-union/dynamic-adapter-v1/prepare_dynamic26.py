"""Create only NEW staged26 files from the frozen first-attempt source graph."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import uuid

HERE=Path(__file__).resolve().parent
TITLE='26-姿态与深度双控制生图（FLUX.2-Dev）（无损无审）'
NODE_SHA='4cba097c4934fb4013a0c6f712757e35aa25376187b94ecd4bfc77e2c241664d'
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value):
 with path.open('x',encoding='utf-8',newline='\n') as stream:json.dump(value,stream,ensure_ascii=False,indent=2);stream.write('\n')
def main():
 source=HERE.parent;contract=json.loads((source/'26-contract-manifest.json').read_text(encoding='utf-8'))
 assert sha(contract['api'])==contract['api_sha256']=='565632c7d560e8fe48242606e1358bc1387c17977c0231460e7014fcfb773854'
 assert sha(contract['ui'])==contract['ui_sha256']=='a001f76ddc6deb4fd4d0a14097a615123426c33af4897277430c06ce2a42c27e'
 node=HERE/'SparkAI_JLCFlux2DynamicAdapter/__init__.py';assert sha(node)==NODE_SHA
 api=deepcopy(json.loads(Path(contract['api']).read_text(encoding='utf-8')));api['19']={'class_type':'SparkAIJLCFlux2DynamicAdapter','inputs':{'model':['1',0],'conditioning':['18',0]}};api['5']['inputs'].update(model=['19',0],conditioning=['19',1])
 ui=deepcopy(json.loads(Path(contract['ui']).read_text(encoding='utf-8')));ui['id']=str(uuid.uuid4());ui['revision']=0;ui['last_node_id']=19;ui['last_link_id']=19
 for link in ui['links']:
  if link[0] in (3,4):link[3]=19;link[4]=0 if link[0]==3 else 1
 ui['links'] += [[18,19,0,5,0,'MODEL'],[19,19,1,5,1,'CONDITIONING']]
 for n in ui['nodes']:
  if n['id']==5:n['inputs'][0]['link']=18;n['inputs'][1]['link']=19
  if n['type']=='Note':n['widgets_values']=[n['widgets_values'][0]+'\n动态内存兼容适配：只移动原有控制 wrapper，仍为原生非量化权重、50步与双分支；不修改JLC上游代码，不保证所有中间计算均为BF16。']
 ui['nodes'].append({'id':19,'type':'SparkAIJLCFlux2DynamicAdapter','pos':[1400,40],'size':[330,110],'flags':{},'order':18,'mode':0,'inputs':[{'name':'model','type':'MODEL','link':3},{'name':'conditioning','type':'CONDITIONING','link':4}],'outputs':[{'name':'model','type':'MODEL','links':[18]},{'name':'conditioning','type':'CONDITIONING','links':[19]}],'properties':{'Node name for S&R':'SparkAIJLCFlux2DynamicAdapter'},'widgets_values':[]})
 def clean(value):
  if isinstance(value,dict):value.pop('widgets_values_named',None);[clean(v) for v in value.values()]
  elif isinstance(value,list):[clean(v) for v in value]
 clean(ui)
 ui.setdefault('extra',{})['dynamic_memory_adapter']={'class_type':'SparkAIJLCFlux2DynamicAdapter','source_sha256':NODE_SHA,'upstream_JLC_unchanged':True,'runtime':'not_generated'}
 ap=HERE/'26-FLUX2Union-PoseDepth-Dynamic.api.json';up=HERE/(TITLE+'.json');save(ap,api);save(up,ui)
 result={**contract,'schema_version':2,'generator':{'path':str(Path(__file__).resolve()),'sha256':sha(__file__)},'previous_contract':{'path':str(source/'26-contract-manifest.json'),'sha256':sha(source/'26-contract-manifest.json')},'previous_api':{'path':contract['api'],'sha256':contract['api_sha256']},'previous_ui':{'path':contract['ui'],'sha256':contract['ui_sha256']},'first_failed_prompt_id':'81ae5388-f4b4-5588-9bdd-dc7d37570e41','api':str(ap),'api_sha256':sha(ap),'ui':str(up),'ui_sha256':sha(up),'api_nodes':len(api),'ui_nodes':len(ui['nodes']),'links':len(ui['links']),'dynamic_adapter':{'node_id':'19','class_type':'SparkAIJLCFlux2DynamicAdapter','source':{'path':str(node),'sha256':NODE_SHA},'MODEL_input':['1',0],'conditioning_input':['18',0],'guider_node':'5','MODEL_output':['19',0],'conditioning_output':['19',1],'expected_runtime':'unknown_until_real_new26_success','upstream_JLC_files_unchanged':True}}
 save(HERE/'26-contract-manifest.v2.json',result)
 print(json.dumps({k:result[k] for k in ('api_sha256','ui_sha256','api_nodes','ui_nodes','links')}))
if __name__=='__main__':main()
