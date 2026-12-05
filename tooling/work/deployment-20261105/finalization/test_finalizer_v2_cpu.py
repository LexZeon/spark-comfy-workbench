"""Synthetic canonical pacing proofs only; never certifies a real model run."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

HERE=Path(__file__).resolve().parent
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
F=load("CPU_ONLY_finalizer_v2",HERE/"finalize_aligned_deployment_v2.py")
A=load("CPU_ONLY_pinned_pacing",HERE/"h3-pacing-v2/audit_pacing_runtime.py")
L=load("CPU_ONLY_synthetic_log",HERE/"h3-pacing-v2/test_pacing_audit_v2.py")

def put(path,value):
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value),encoding="utf-8");return path

class FinalizerV2CPU(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="finalizer-v2-CPU-");self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.comfy=self.root/"SparkAI/ComfyUI"
        stage_path=HERE/"h3-25/25-staging-manifest.json";stage=F.read(stage_path)
        self.api=F.read(stage["staged_api"])
        self.api_path=self.root/"api.json";self.api_path.write_bytes(Path(stage["staged_api"]).read_bytes())
        self.result={"prompt":[0,str(uuid.uuid4()),self.api],"status":{"completed":True,"status_str":"success","messages":[["execution_start",{"timestamp":1000}]]},"outputs":{}}
        self.result_path=put(self.root/"result.json",self.result)
        self.installed=self.comfy/"custom_nodes/SparkAI_H3Pacing/__init__.py";self.installed.parent.mkdir(parents=True)
        self.installed.write_bytes((HERE/"h3-pacing-v2/SparkAI_H3Pacing/__init__.py").read_bytes())
        self.archive=self.root/"completed-job-archive/full.stderr.log";self.archive.parent.mkdir(parents=True)
        self.slice=self.root/"completed-job.slice.log"
        self.evidence_path=self.root/"pacing-evidence.json";self.proof_path=self.root/"canonical-proof.json"
        self.evidence={"result":str(self.result_path),"api":str(self.api_path),"staging_manifest":str(stage_path),"staging_manifest_sha256":A.EXPECTED_STAGE,
            "installed_node_path":str(self.installed),"log_slice":str(self.slice),"scope":{"prompt_id":self.result["prompt"][1],"server_pid":123,
                "exclusive_prompt_interval":True,"fresh_backend_with_this_node":True,"encoder_source_sha256":stage["encoder_source_sha256"],
                "api_sha256":F.digest_small(self.api_path),"node_sha256":A.EXPECTED_NODE,"source_log_path":str(self.archive),
                "outer_guard_completed_without_trigger":True}}
        self.spec={"api":str(self.api_path),"result":str(self.result_path),"staging_manifest":str(stage_path),"staging_manifest_sha256":A.EXPECTED_STAGE,
                   "encoder_source_sha256":stage["encoder_source_sha256"]}
        self.prepare_logs()

    def prepare_logs(self,forwards=25):
        raw=("\n".join(L.log() for _ in range(forwards))+"\n").encode()
        prefix=b"CPU_SYNTHETIC_NOT_A_REAL_RUNTIME\n"
        self.archive.write_bytes(prefix+raw);self.slice.write_bytes(raw)
        self.evidence["scope"].update(start_offset=len(prefix),end_offset=len(prefix)+len(raw),log_slice_sha256=F.digest_small(self.slice),source_log_path=str(self.archive))
        self.refresh()

    def refresh(self):
        put(self.evidence_path,self.evidence)
        self.canonical=A.audit(self.evidence);put(self.proof_path,self.canonical)
        self.spec.update(pacing_evidence=str(self.evidence_path),pacing_evidence_sha256=F.digest_small(self.evidence_path),
            pacing_audit=str(self.proof_path),pacing_audit_sha256=F.digest_small(self.proof_path),
            pacing_archived_source_log={"path":str(self.archive),"size":self.archive.stat().st_size,"sha256":F.digest_small(self.archive)})

    def gate(self):return F.pacing25_evidence(self.spec,self.api,self.result,self.comfy)

    def test_exact_pinned_canonical_audit_and_refs_pass(self):
        result=self.gate()
        self.assertTrue(result["canonical_recomputed"])
        self.assertEqual(result["completed_native_forwards"],25)
        self.assertEqual(result["proof"]["sha256"],F.digest_small(self.proof_path))
        self.assertEqual(result["auditor"]["sha256"],F.PINNED_PACING_AUDITOR_SHA256)
        self.assertNotIn("creative-logs",result["archived_source_log"]["path"])

    def test_missing_pacing_ref_or_unfilled_template_is_blocked(self):
        for key in ("pacing_audit","pacing_audit_sha256","pacing_evidence","pacing_evidence_sha256","pacing_archived_source_log"):
            with self.subTest(key=key),patch.dict(self.spec,{key:None}),self.assertRaises(ValueError):self.gate()
        self.evidence["template_only"]=True;put(self.evidence_path,self.evidence)
        self.spec["pacing_evidence_sha256"]=F.digest_small(self.evidence_path)
        with self.assertRaises(ValueError):self.gate()

    def test_fake_receipt_rejected_even_with_its_actual_file_sha(self):
        fake=F.read(self.proof_path);fake["actual_conditional_waits"]=999
        put(self.proof_path,fake);self.spec["pacing_audit_sha256"]=F.digest_small(self.proof_path)
        with self.assertRaisesRegex(ValueError,"canonical recomputation"):self.gate()

    def test_only_created_utc_is_ignored_in_canonical_receipt(self):
        saved=F.read(self.proof_path);saved["created_utc"]="2000-01-01T00:00:00+00:00"
        put(self.proof_path,saved);self.spec["pacing_audit_sha256"]=F.digest_small(self.proof_path)
        self.assertTrue(self.gate()["canonical_recomputed"])
        saved["unexpected_extra_field"]=True;put(self.proof_path,saved);self.spec["pacing_audit_sha256"]=F.digest_small(self.proof_path)
        with self.assertRaises(ValueError):self.gate()

    def test_different_current_result_path_or_staging_is_rejected(self):
        other=put(self.root/"other-result.json",self.result)
        self.evidence["result"]=str(other);self.refresh()
        with self.assertRaisesRegex(ValueError,"exact current25"):self.gate()
        self.evidence["result"]=str(self.result_path);self.refresh()
        self.spec["staging_manifest_sha256"]="0"*64
        with self.assertRaisesRegex(ValueError,"different25 staging"):self.gate()

    def test_different_node_or_source_rejected_by_exact_binding(self):
        self.evidence["installed_node_path"]=str(HERE/"h3-pacing-v2/SparkAI_H3Pacing/__init__.py");self.refresh()
        with self.assertRaisesRegex(ValueError,"actual installed node"):self.gate()
        self.evidence["installed_node_path"]=str(self.installed);self.refresh()
        self.evidence["scope"]["encoder_source_sha256"]="0"*64;put(self.evidence_path,self.evidence)
        self.spec["pacing_evidence_sha256"]=F.digest_small(self.evidence_path)
        with self.assertRaisesRegex(ValueError,"new encoder/API"):self.gate()

    def test_archive_must_be_outside_live_directory(self):
        old=self.archive
        self.archive=self.comfy.parent/"creative-logs/comfy.stderr.log";self.archive.parent.mkdir(parents=True);self.archive.write_bytes(old.read_bytes())
        self.evidence["scope"]["source_log_path"]=str(self.archive);self.refresh()
        with self.assertRaisesRegex(ValueError,"outside the live"):self.gate()

    def test_archive_hardlink_and_tampering_rejected(self):
        live=self.comfy.parent/"creative-logs/comfy.stderr.log";live.parent.mkdir(parents=True)
        os.link(self.archive,live)
        with self.assertRaisesRegex(ValueError,"hardlink/alias"):self.gate()
        live.unlink()
        with self.archive.open("ab") as stream:stream.write(b"changed")
        with self.assertRaisesRegex(ValueError,"bytes changed"):self.gate()

    def test_fake_helper_pin_cannot_recompute_a_proof(self):
        with patch.object(F,"PINNED_PACING_AUDITOR_SHA256","0"*64),self.assertRaisesRegex(ValueError,"bytes changed"):self.gate()

    def test_partial_forward_scope_cannot_pass_full25_completion(self):
        self.prepare_logs(forwards=24)
        with self.assertRaisesRegex(ValueError,"all25 completed"):self.gate()

    def test_workflow25_task_preserves_old_blocked_history(self):
        previous={"status":"blocked_missing_actual_source_path","generation_passed":False,"latest_execution_preflight":{"real":"historical"}}
        completed=F.completed_workflow25_task(previous,{"status":"generation_passed","pacing":self.gate()})
        self.assertEqual(completed["status"],"generation_passed")
        self.assertEqual(completed["historical_state_before_finalization"],previous)
        self.assertNotIn("latest_execution_preflight",completed)
        self.assertEqual(previous["status"],"blocked_missing_actual_source_path")
        with self.assertRaises(ValueError):F.completed_workflow25_task(previous,{"status":"generation_passed","pacing":{}})

    def test_full_decode_requires_exact25_dimensions_frames_and_fps(self):
        decoded={"full_decode":True,"width":1344,"height":768,"frames":124,"fps":24.,"audio_samples":100,"audio_rms":.1}
        self.assertEqual(F.check_media_contract(decoded,"25"),decoded)
        for changed in ({"width":1280},{"height":720},{"frames":123},{"fps":23.976},{"fps":float("nan")}):
            with self.subTest(changed=changed),self.assertRaises(ValueError):F.check_media_contract({**decoded,**changed},"25")

    def test_real_frozen_stage_still_accepts_ac733_api_and_private_ui(self):
        stage_path=HERE/"h3-25/25-staging-manifest.json";stage=F.read(stage_path)
        spec={"staging_manifest":str(stage_path),"staging_manifest_sha256":A.EXPECTED_STAGE,"encoder_source_sha256":stage["encoder_source_sha256"]}
        checked=F.staged25_evidence(spec,F.read(stage["staged_api"]),F.read(stage["template_path"]))
        self.assertTrue(checked["exact_new_api_and_ui_match"])
        self.assertEqual(checked["staged_api_sha256"],"ac733ba4a795c843453c38551925aed439e722fb49da78ea7e35096cf3dc6dc3")

    def test_existing_publisher_integration_against_v2_finalizer(self):
        existing=load("CPU_ONLY_reused_publisher_test",HERE/"test_new25_publisher_finalizer_integration.py")
        original_load=existing.load
        def redirected(name,path):
            return F if Path(path).name=="finalize_aligned_deployment_candidate.py" else original_load(name,path)
        with patch.object(existing,"load",side_effect=redirected):
            existing.PublisherFinalizerIntegration("test_real_frozen25_template_publish_then_exact_finalizer_gate").test_real_frozen25_template_publish_then_exact_finalizer_gate()

if __name__=="__main__":unittest.main(verbosity=2)
