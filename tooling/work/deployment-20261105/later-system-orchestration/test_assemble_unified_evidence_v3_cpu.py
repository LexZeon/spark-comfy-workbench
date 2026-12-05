"""V3 adapter metadata/composition contracts; synthetic runtime logs only."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent;ROOT=HERE.parent
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
M=load("CPU_ONLY_assembler_v3",HERE/"assemble_unified_evidence_v3.py")
OLD=load("CPU_ONLY_prior_assembler_contracts",HERE/"test_assemble_unified_evidence_cpu.py");OLD.M=M
T=load("CPU_ONLY_real_dynamic_fixture",ROOT/"finalization/unified-evidence/test_unified_completion_v3.py")

class DynamicAssemblerV3(unittest.TestCase):
    def setUp(self):
        self.f=T.Dynamic26("test_exact_real_frozen_graph_code_and_synthetic_scoped_facts_pass");self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.actor=M.EvidenceAssembler({"comfy_root":str(self.f.comfy),
            "control26_withdrawal_receipt":str(HERE/"review/failed26-ui-withdrawal.json"),
            "previous26_failure_archive":str(HERE/"runs/26-1b7754db0f5e4f9ca5ad94796511f146/failure-archive/failure-archive-receipt.json")},root=self.f.root)
        self.actor.report_module=T.U
        installed=self.f.installed
        self.union={"status":"installed_not_generated","profile":M.PROFILE,"planned_only":False,"file_installation_verified":True,
            "workflow":{**T.U.load_json(self.f.control["deployment_receipt"]["path"])["workflow"],"profile":M.PROFILE},
            "dynamic_adapter":{"status":"installed_verified","installed_root":str(installed.parent),"path":str(installed),"sha256":M.ADAPTER_SHA,
                "source_review":M.file_ref(ROOT/"later-controlnet-union/dynamic-adapter-v1/adapter-source-review.json"),"upstream_JLC_changed":False},
            "previous_installation_receipt":M.file_ref(ROOT/"later-controlnet-union/deployment-receipt.json")}
        self.uref=self.f.put("new-deployment.v2.json",self.union);self.f.control["deployment_receipt"]=self.uref
        self.workflows={"26":{"expected_prompt_id":self.f.prompt,"fresh_backend_launch":self.f.launch_ref,**self.f.workflow["references"]}}

    def gate(self):
        return self.actor.dynamic_control(self.union,self.uref,self.f.contract,M.file_ref(self.f.contract_path),self.f.control,self.workflows)

    def test_real_pinned_helper_accepts_scoped_dynamic_facts_and_preserves_old_failure(self):
        result=self.gate()
        self.assertEqual(result["dynamic_runtime_verification"]["status"],"actual_dynamic_shared_base_adapter_verified")
        self.assertEqual(result["adapter_installation"]["installed_node"]["sha256"],M.ADAPTER_SHA)
        history=result["previous_failed26"];self.assertEqual(history["prompt_id"],M.FAILED26_PROMPT)
        self.assertEqual(history["status"],"historical_failed_not_promoted_to_success")
        self.assertEqual(history["original_api"]["sha256"],M.PREVIOUS26_API_SHA)

    def test_static_profile_and_uninstalled_adapter_cannot_pass(self):
        for change in ("profile","install","JLC_changed","review"):
            original=deepcopy(self.union)
            if change=="profile":self.union["profile"]="old26"
            if change=="install":self.union["dynamic_adapter"]["status"]="prepared_not_installed"
            if change=="JLC_changed":self.union["dynamic_adapter"]["upstream_JLC_changed"]=True
            if change=="review":self.union["dynamic_adapter"]["source_review"]={"path":self.uref["path"],"sha256":self.uref["sha256"]}
            with self.subTest(change=change),self.assertRaises(ValueError):self.gate()
            self.union=original

    def test_changed_installed_code_and_extra_code_rejected(self):
        source=self.f.installed.read_bytes();self.f.installed.write_bytes(source+b"#unreviewed\n")
        with self.assertRaises(ValueError):self.gate()
        self.f.installed.write_bytes(source);extra=self.f.installed.parent/"extra.py";extra.write_text("#unexpected")
        with self.assertRaisesRegex(ValueError,"extra executable"):self.gate()

    def test_new26_cannot_use_original23_launch_or_old_failed_prompt(self):
        original=self.workflows["26"]["fresh_backend_launch"]
        old=self.f.put("old23-launch.json",{"actual_backend_pid":M.PID23,"stderr_log":str(self.f.source)})
        self.workflows["26"]["fresh_backend_launch"]=old
        with self.assertRaisesRegex(ValueError,"fresh backend after installation"):self.gate()
        self.workflows["26"]["fresh_backend_launch"]=original
        self.f.control["runtime_control"]["prompt_id"]=M.FAILED26_PROMPT
        with self.assertRaisesRegex(ValueError,"historical"):self.gate()

    def test_wrong_current_api_or_single_branch_summary_rejected(self):
        original=self.workflows["26"]["api"]
        self.workflows["26"]["api"]=self.f.contract["previous_api"]
        with self.assertRaises(ValueError):self.gate()
        self.workflows["26"]["api"]=original
        self.f.control["runtime_control"]["dynamic_adapter"]["control_branches"]=1
        with self.assertRaisesRegex(ValueError,"summary"):self.gate()

    def test_raw_dynamic_shared_wrapper_and_four_block_diagnostics_are_mandatory(self):
        original=self.f.lines.copy()
        for kind in ("dynamic","wrapper","BF16","blocks","source"):
            self.f.lines=original.copy()
            if kind=="dynamic":self.f.lines[0]=self.f.lines[0].replace('"dynamic": true','"dynamic": false')
            if kind=="wrapper":self.f.lines.append(self.f.lines[0])
            if kind=="BF16":self.f.lines[2]=self.f.lines[2].replace("bfloat16","float32")
            if kind=="blocks":self.f.lines[4]=self.f.lines[4].replace("(0, 2, 4, 6)","(0, 2)")
            if kind=="source":self.f.lines[0]=self.f.lines[0].replace(M.ADAPTER_SHA,"0"*64)
            self.f.refresh()
            with self.subTest(kind=kind),self.assertRaises(ValueError):self.gate()

    def test_source_byte_scope_and_fresh_pid_are_rechecked(self):
        self.f.scope["actual_backend_pid"]=999;self.f.control["runtime_control"]["scope"]=self.f.put("scope.json",self.f.scope)
        with self.assertRaisesRegex(ValueError,"scope prompt/API/backend"):self.gate()
        self.f.refresh();self.f.source.write_bytes(b"not the actual log")
        with self.assertRaisesRegex(ValueError,"source byte interval"):self.gate()

    def test_old23_exact_success_is_preserved(self):
        result={"sha256":M.RESULT23_SHA};launch={"sha256":M.LAUNCH23_SHA};doc={"actual_backend_pid":M.PID23}
        M.verify_preserved23(M.P23,result,launch,doc)
        for args in (("a-new-uuid",result,launch,doc),(M.P23,{"sha256":"0"*64},launch,doc),(M.P23,result,{"sha256":"0"*64},doc),(M.P23,result,launch,{"actual_backend_pid":12345})):
            with self.subTest(args=args),self.assertRaisesRegex(ValueError,"Preserve the real successful23"):M.verify_preserved23(*args)

    def test_old_graph_sources_and_actual_withdrawal_stay_preserved(self):
        result=self.actor.failed26_history(self.union,self.f.contract)
        self.assertEqual(result["original_ui"]["sha256"],M.PREVIOUS26_UI_SHA)
        broken=deepcopy(self.f.contract);broken["first_failed_prompt_id"]="other"
        with self.assertRaises(ValueError):self.actor.failed26_history(self.union,broken)

def load_tests(loader,tests,pattern):
    suite=unittest.TestSuite();suite.addTests(loader.loadTestsFromTestCase(OLD.AssemblyCPU));suite.addTests(loader.loadTestsFromTestCase(DynamicAssemblerV3));return suite

if __name__=="__main__":unittest.main(verbosity=2)
