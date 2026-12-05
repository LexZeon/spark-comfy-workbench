"""Disposable publisher/installer and exact staged graph fixtures, no real ops."""
from contextlib import nullcontext
import hashlib
import io
import json
from pathlib import Path
import shutil
import tempfile
import types
import unittest
from datetime import datetime,timezone

HERE=Path(__file__).resolve().parent;SOURCE=HERE.parent/'deploy_union26_v2.py'
m=types.ModuleType('union_v2_cpu_subject');m.__file__=str(SOURCE);exec(compile(SOURCE.read_text(encoding='utf-8'),str(SOURCE),'exec'),m.__dict__)
class CPU(unittest.TestCase):
 def setUp(self):
  self.t=tempfile.TemporaryDirectory();self.root=Path(self.t.name).resolve();self.comfy=self.root/'Comfy';self.work=self.root/'work';self.work.mkdir()
  self.u=m.Union26DeployV2({'sha256':lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest(),'exclusive_lock':lambda p:nullcontext()},comfy_root=self.comfy,work_dir=HERE.parent)
  self.u.base.queue_idle=lambda q:{'synthetic':'idle'}
 def tearDown(self):self.t.cleanup()
 def inputs(self):
  old=self.root/'original.json';shutil.copyfile(HERE.parent/'26-姿态与深度双控制生图（FLUX.2-Dev）（无损无审）.json',old)
  new=self.root/'new.json';shutil.copyfile(HERE/'26-姿态与深度双控制生图（FLUX.2-Dev）（无损无审）.json',new)
  target=self.comfy/'user/default/workflows/SparkAI/26-example.json';target.parent.mkdir(parents=True)
  self.u.withdrawal=self.root/'withdrawal.json';self.u.withdrawal.write_text(json.dumps({'status':'unverified_failed26_UI_withdrawn_pending_memory_fix','original_live_path':str(target),'original_sha256':m.PREVIOUS_UI_SHA,'backup':str(old),'API_source_and_failed_history_preserved':True}),encoding='utf-8')
  return old,new,target,m.sha(new)
 def test_original_graph_unchanged_except_new19_and_guider_links(self):
  contract=self.u.contract();old=json.loads(Path(contract['previous_api']['path']).read_text(encoding='utf-8'));new=json.loads(Path(contract['api']).read_text(encoding='utf-8'));normalized=json.loads(json.dumps(new));normalized.pop('19');normalized['5']['inputs']=old['5']['inputs'];self.assertEqual(normalized,old)
  self.assertEqual(new['19'],{'class_type':'SparkAIJLCFlux2DynamicAdapter','inputs':{'model':['1',0],'conditioning':['18',0]}});self.assertEqual(new['5']['inputs'],{'model':['19',0],'conditioning':['19',1]})
 def test_UI_links_consistent_and_old_UI_frozen(self):
  c=self.u.contract();ui=json.loads(Path(c['ui']).read_text(encoding='utf-8'));nodes={n['id']:n for n in ui['nodes']}
  self.assertEqual((len(nodes),len(ui['links'])),(19,19));self.assertEqual(m.sha(c['previous_ui']['path']),m.PREVIOUS_UI_SHA)
  for lid,origin,slot,target,inputslot,kind in ui['links']:self.assertIn(lid,nodes[origin]['outputs'][slot]['links']);self.assertEqual(nodes[target]['inputs'][inputslot]['link'],lid)
 def test_install_only_new_adapter_into_disposable_root(self):
  result=self.u.install_dynamic_adapter(quiescent=True);self.assertEqual(result['sha256'],m.NODE_SHA);self.assertEqual(m.sha(self.comfy/'custom_nodes/SparkAI_JLCFlux2DynamicAdapter/__init__.py'),m.NODE_SHA);self.assertFalse((self.comfy/'custom_nodes/JLC-Flux2-ControlNet').exists())
  again=self.u.install_dynamic_adapter(quiescent=True);self.assertEqual(again['sha256'],result['sha256'])
 def test_extra_unreviewed_adapter_code_refused(self):
  self.u.install_dynamic_adapter(quiescent=True);(self.comfy/'custom_nodes/SparkAI_JLCFlux2DynamicAdapter/other.py').write_text('# unknown')
  with self.assertRaises(ValueError):self.u.adapter_installed()
 def test_existing_different_adapter_refused(self):
  folder=self.comfy/'custom_nodes/SparkAI_JLCFlux2DynamicAdapter';folder.mkdir(parents=True);(folder/'__init__.py').write_text('# user code')
  with self.assertRaises(ValueError):self.u.install_dynamic_adapter(quiescent=True)
 def test_withdrawn_UI_absent_allowed_only_actual_backup_receipt(self):
  old,new,target,digest=self.inputs();r=self.u.publish_ui(new,target,digest);self.assertEqual(m.sha(target),digest);self.assertEqual(m.sha(old),m.PREVIOUS_UI_SHA);self.assertIn('previous_failed_UI',r)
 def test_exact_old_UI_atomic_replaced_and_backup_preserved(self):
  old,new,target,digest=self.inputs();shutil.copyfile(old,target);r=self.u.publish_ui(new,target,digest);self.assertEqual(r['status'],'replaced_exact_failed_UI_with_backup');self.assertEqual(m.sha(old),m.PREVIOUS_UI_SHA);self.assertEqual(m.sha(target),digest)
 def test_edited_user_UI_not_overwritten(self):
  _,new,target,digest=self.inputs();target.write_text('{"user":true}')
  with self.assertRaises(ValueError):self.u.publish_ui(new,target,digest)
  self.assertEqual(target.read_text(),'{"user":true}')
 def test_missing_or_corrupt_withdrawn_backup_refused(self):
  old,new,target,digest=self.inputs();old.write_text('{}')
  with self.assertRaises(ValueError):self.u.publish_ui(new,target,digest)
  self.assertFalse(target.exists())
 def test_current_new_UI_reuse_does_not_require_oldfile_present(self):
  _,new,target,digest=self.inputs();shutil.copyfile(new,target);self.u.withdrawal=self.root/'missing.json';r=self.u.publish_ui(new,target,digest);self.assertEqual(r['status'],'verified_existing')
 def test_default_plan_does_not_install(self):
  result=self.u.run();self.assertEqual(result['runtime'],'unknown_until_real_new26_success');self.assertFalse(self.comfy.exists())

def main():
 stream=io.StringIO();r=unittest.TextTestRunner(stream=stream,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(CPU));receipt={'status':'passed_CPU' if r.wasSuccessful() else 'failed_CPU','created_utc':datetime.now(timezone.utc).isoformat(),'module':m.ref(SOURCE),'fixture':m.ref(Path(__file__).resolve()),'tests':r.testsRun,'failures':len(r.failures),'errors':len(r.errors),'scope':'Tiny temp roots/JSON/code copies and pinned graph/source reads only. No production asset/service/GPU/download/state operations.','output':stream.getvalue()};(HERE/'union-v2-CPU-verification.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8');print(stream.getvalue());raise SystemExit(0 if r.wasSuccessful() else 1)
if __name__=='__main__':main()
