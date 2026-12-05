"""Synthetic report metadata only: no real report, weight, GPU or service read."""
from copy import deepcopy
from contextlib import redirect_stdout
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
SPEC=importlib.util.spec_from_file_location("CPU_ONLY_report_renderer",HERE/"render_unified_report.py")
R=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(R)

class RendererCPU(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="renderer-CPU-SYNTHETIC-");self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.report=self.fixture()

    def ref(self,path):
        path=Path(path).resolve();return {"path":str(path),"sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
    def put(self,name,value):
        p=self.root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(value),encoding="utf-8");return self.ref(p)
    def opaque(self,name):return {"path":str(self.root/name),"sha256":"a"*64}
    def weight(self,name,dtype="BF16"):
        return {"path":str(self.root/name),"size":123456,"sha256":"b"*64,"full_sha_rechecked":True,"storage":{"dtype_counts":{dtype:5},"tensor_count":5,"header_sha256":"c"*64,"schema_sha256":"d"*64,"dtype_tensor_bytes":{dtype:123000},"embedding_shapes":{}}}
    def fixture(self):
        assets={};swaps={}
        for role in R.ROLES:
            item=self.weight(role+".safetensors");item.update(repo="CPU/synthetic",revision="f"*40,remote_path="local-derived:fixture",provenance=self.opaque(role+"-manifest.json"),source=self.weight(role+"-source.safetensors"),original_backup=self.weight(role+"-backup.safetensors"))
            assets[role]=item;swaps[role]={"record_id":"CPU_SYNTHETIC_"+role,"transaction_id":"CPU_SYNTHETIC_TRANSACTION","status":"replaced","family":role,"applied_at":1.,"target":item["path"],"source":item["source"]["path"],"backup":item["original_backup"]["path"],"backup_kind":"regular"}
        assets["umt5"]=self.weight("umt5_xxl_fp16.safetensors","F16")
        assets["fluxmain"]=self.weight("flux2-dev.safetensors")
        assets["fluxvae"]=self.weight("flux2-vae.safetensors","F32")
        workflows={}
        for n in sorted(R.WORKFLOWS):
            telemetry=self.put(n+"-telemetry.json",{"prompt_id":"CPU-SYNTHETIC-"+n,"elapsed_seconds":float(n),"guard_interrupted":False,"readings":[{"DO_NOT_PRINT_SAMPLE_ARRAY":True}]})
            view=self.put(n+"-view.json",{"status":"passed","method":"actual_view","reviewer":"CPU_SYNTHETIC_NOT_REAL","notes":"Synthetic review schema test only","media_path":str(self.root/(n+"-output.png")),"media_sha256":"e"*64})
            workflows[n]={"status":"generation_passed","prompt_id":"CPU-SYNTHETIC-"+n,"executed_utc":"2026-10-24T00:00:00+00:00" if n=="21" else "2026-11-06T00:00:00+00:00","runtime_provenance":"reused_exact_api" if n=="21" else "new_after_required_swaps",
                "reuse_explanation":"Historical CPU fixture only" if n=="21" else None,"references":{"telemetry":telemetry,"visual_review":view,"api":self.opaque(n+"-api.json"),"result":self.opaque(n+"-result.json"),"ui":self.put(n+"-ui.json",{"id":"CPU_WORKFLOW_UUID_"+n}),"proof":self.opaque(n+"-proof.json")},
                "asset_ids":["umt5"] if n=="21" else ["fluxmain"],"asset_bindings":{"1.unet_name":"fluxmain"},"media":[{"path":str(self.root/(n+"-output.png")),"sha256":"e"*64,"full_decode":True,"width":1024,"height":1024}],"actual_view_scope":"CPU fixture only","audio_quality_listened":False,"explicit_remote_API_nodes":0,"module_routing":[],"local_custom_module_reviews":{},"fresh_backend":None}
        return {"schema_version":1,"status":"generation_passed","report_scope":"four_creative_interfaces_plus_control26","created_utc":"2026-11-06T01:00:00+00:00","assets":assets,"actual_encoder_swaps":swaps,"new_encoder_swaps":3,
            "umt5_retained":{"asset_id":"umt5","swap_performed":False,"status":"retained_native_pretrained_base"},"workflows":workflows,
            "control26":{"union_asset_id":"CPU_UNION","code_revision":"f"*40,"installed_code_root":str(self.root/"custom_nodes/JLC"),"code_files":[self.opaque("custom_nodes/JLC/file"+str(i)+".py") for i in range(31)],"input_maps":{"pose":self.opaque("pose.png"),"depth":self.opaque("depth.png")},"base24_preserved":True,"dynamic_adapter":{"status":"actual_dynamic_shared_base_adapter_verified","attached_facts":{"shared_base_model":True,"dynamic":True,"injection_wrappers":1,"control_branches":2}}},
            "conditioning_geometry":{"H3_Qwen3VL_embedding_width":5120,"FLUX2_concatenated_width":15360,"encoders_interchangeable":False},"precision_scope":{"all_compute_BF16_claim":False,"observed_native_H3":{"text_encoder_compute":"FP16","diffusion_weight_dtype":"BF16","video_VAE":"FP16"}},
            "offline_scope":{"explicit_remote_API_nodes":0,"OS_airgapped":False,"all_network_egress_proven_absent":False,"token_filter_percentage":"unknown_not_measured"},"neutralization":"author_declared_variants_not_independently_proven","semantic_fidelity":"observed_samples_only_not_guaranteed","native_source_evidence":{},"ltx_baseline":{"global_fields":{"status":"historical_source_not_rewritten"}}}

    def test_complete_sections_and_pinned_metadata_summaries(self):
        text=R.render_report(self.report,source_ref=self.opaque("input-report.json"),rendered_utc="CPU_SYNTHETIC")
        for value in ("Deployment and Verification Report","elapsed seconds: 26.0","original_backup physical path","dtype_counts","retained_native_pretrained_base","15360","5120","31","三次实际编码器替换","old" if False else "author_declared_variants_not_independently_proven"):self.assertIn(value,text)
        self.assertNotIn("DO_NOT_PRINT_SAMPLE_ARRAY",text)
        self.assertIn("workflow UUID: CPU_WORKFLOW_UUID_26",text)

    def test_reject_nonpass_and_missing_or_extra_workflows(self):
        for change in ("status","missing","extra","workflow_status"):
            data=deepcopy(self.report)
            if change=="status":data["status"]="installed_not_generated"
            if change=="missing":data["workflows"].pop("26")
            if change=="extra":data["workflows"]["27"]={"status":"generation_passed"}
            if change=="workflow_status":data["workflows"]["23"]["status"]="pending_view"
            with self.subTest(change=change),self.assertRaises(ValueError):R.render_report(data)

    def test_reject_missing_fourth_duplicate_or_rolledback_swaps(self):
        for change in ("missing","four","duplicate","rollback"):
            data=deepcopy(self.report)
            if change=="missing":data["actual_encoder_swaps"].pop("gemma3")
            if change=="four":data["new_encoder_swaps"]=4
            if change=="duplicate":data["actual_encoder_swaps"]["gemma3"]["record_id"]=data["actual_encoder_swaps"]["mistral3_small"]["record_id"]
            if change=="rollback":data["actual_encoder_swaps"]["gemma3"]["status"]="rolled_back"
            with self.subTest(change=change),self.assertRaises(ValueError):R.render_report(data)

    def test_reject_relative_local_paths_and_unproven_claim_scope(self):
        for change in ("path","airgap","filter","neutralization","precision","dynamic"):
            data=deepcopy(self.report)
            if change=="path":data["assets"]["fluxmain"]["path"]="relative/model.safetensors"
            if change=="airgap":data["offline_scope"]["OS_airgapped"]=True
            if change=="filter":data["offline_scope"]["token_filter_percentage"]=0
            if change=="neutralization":data["neutralization"]="fully_proven"
            if change=="precision":data["precision_scope"]["all_compute_BF16_claim"]=True
            if change=="dynamic":data["control26"]["dynamic_adapter"]={}
            with self.subTest(change=change),self.assertRaises(ValueError):R.render_report(data)

    def test_missing_supplement_does_not_invent_elapsed_or_view(self):
        text=R.render_report(self.report,metadata_reader=lambda ref:(_ for _ in ()).throw(FileNotFoundError("CPU")))
        self.assertIn("elapsed seconds: not embedded",text)
        self.assertIn("查看详情补充引用未读取",text)
        self.assertNotIn("elapsed seconds: 0",text)

    def test_inventory_preserves_refs_without_model_name_alignment_classification(self):
        scan=self.put("scan.json",{"config_label":"FORBIDDEN_CLASSIFIER_BODY_SHOULD_NOT_APPEAR"})
        table_path=self.root/"scan-table.txt";table_path.write_text("CPU_SCAN_METADATA_ONLY")
        state=self.put("state.json",{"phases":{"scan":{"status":"fresh_inventory_saved","json":scan,"table":self.ref(table_path)}}})
        text=R.render_report(self.report,inventory=state)
        self.assertIn(scan["path"],text);self.assertIn(str(table_path),text)
        self.assertIn("alignment为作者声明或未知",text);self.assertNotIn("FORBIDDEN_CLASSIFIER_BODY",text)

    def test_small_metadata_hash_and_new_txt_protection(self):
        pin=self.put("metadata.json",{"elapsed_seconds":5})
        self.assertEqual(R.read_small_ref(pin)[0]["elapsed_seconds"],5)
        with self.assertRaises(ValueError):R.read_small_ref({**pin,"sha256":"0"*64})
        output=self.root/"new.txt";R.write_new_txt(output,"CPU_ONLY\n")
        with self.assertRaises(ValueError):R.write_new_txt(output,"changed")
        self.assertEqual(output.read_text(),"CPU_ONLY\n")

    def test_cli_prints_exact_same_txt_and_never_opens_weights(self):
        pin=self.put("synthetic-report.json",self.report);output=self.root/"complete.txt";console=io.StringIO()
        original=Path.read_bytes
        def safe_read(path):
            if path.suffix==".safetensors":raise AssertionError("Renderer must not read model weights")
            return original(path)
        with patch.object(sys,"argv",["renderer","--report",pin["path"],"--sha256",pin["sha256"],"--output",str(output)]),patch.object(Path,"read_bytes",safe_read),redirect_stdout(console):R.main()
        self.assertEqual(output.read_text(encoding="utf-8"),console.getvalue())

if __name__=="__main__":unittest.main(verbosity=2)
