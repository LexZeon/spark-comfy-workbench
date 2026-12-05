"""CPU-only v3 regression/composition receipt; no production model execution."""
from datetime import datetime,timezone
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
import urllib.request

def main():
    here=Path(__file__).resolve().parent;root=here.parent;workspace=root.parents[1]
    sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
    public_dispatcher=workspace/"purge_and_align_encoders.py";public_before=sha(public_dispatcher)
    frozen={here/"resources/purge_core_12e6e461c9f36751f9e0e05252621325659cef212faa9ed68316a7d3c35234fd.py":"12e6e461c9f36751f9e0e05252621325659cef212faa9ed68316a7d3c35234fd",
            here/"assemble_unified_evidence.py":"54882a75945200fc3d41ad861d957b54958393327abb5cb4da175d05db56dc49",
            root/"finalization/unified-evidence/unified_completion_v2.py":"b383a5aa2e8c2b6c144c4523b582b63cb4887f8a92e53e5b84817ed4da9a41e7",
            root/"finalization/unified-evidence/unified_completion_v3.py":"c6f667a81472ac5e2fd5962045e372d01af2915aa964d3100d82f27d59a255a0",
            root/"later-controlnet-union/dynamic-adapter-v1/26-contract-manifest.v2.json":"c0786646b30c3424204bbbe9e1ff6fe8cbe88b641c7a53f8a9f32671fd5ca929",
            root/"later-controlnet-union/dynamic-adapter-v1/SparkAI_JLCFlux2DynamicAdapter/__init__.py":"4cba097c4934fb4013a0c6f712757e35aa25376187b94ecd4bfc77e2c241664d"}
    if any(sha(p)!=value for p,value in frozen.items()):raise RuntimeError("A frozen small artifact differs")
    suite=unittest.defaultTestLoader.discover(str(here),pattern="test_assemble_unified_evidence_v3_cpu.py")
    output=io.StringIO()
    with patch.object(urllib.request,"urlopen",side_effect=AssertionError("No network")),patch.object(subprocess,"run",side_effect=AssertionError("No subprocess/model/service execution")):
        result=unittest.TextTestRunner(stream=output,verbosity=2).run(suite)
        path=here/"review_assembler_v3_report_composition_cpu.py";spec=importlib.util.spec_from_file_location("CPU_ONLY_v3_composition",path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        from contextlib import redirect_stdout
        with redirect_stdout(output):module.main()
    composition=here/"assembler-v3-report-composition-CPU-review.json"
    heavy=sorted(set(sys.modules)&{"torch","av","huggingface_hub"});unchanged=all(sha(p)==value for p,value in frozen.items()) and sha(public_dispatcher)==public_before
    ok=result.wasSuccessful() and not heavy and unchanged
    log=here/"assembler-v3-CPU-fixtures.log";log.write_text(output.getvalue(),encoding="utf-8")
    ref=lambda p:{"path":str(Path(p).resolve()),"size":Path(p).stat().st_size,"sha256":sha(p)}
    receipt={"status":"passed" if ok else "failed","created_utc":datetime.now(timezone.utc).isoformat(),"tests":result.testsRun,"failures":len(result.failures),"errors":len(result.errors),
       "scope":"Synthetic CPU event/scope contracts and actual v3 assembler->real d37 report composition stub. Real code and preserved old26 small records are read only; no production weight/GPU work.",
       "subject":ref(here/"assemble_unified_evidence_v3.py"),"fixtures":ref(here/"test_assemble_unified_evidence_v3_cpu.py"),"runner":ref(Path(__file__)),"log":ref(log),"composition":ref(composition),
       "frozen_sources_unchanged":unchanged,"frozen_sources":[ref(p) for p in frozen],"public_dispatcher_before_after_sha256":public_before,"unexpected_heavy_modules":heavy,"network_calls":0,"GPU_jobs":0,"service_actions":0,"production_weight_reads":0,"model_full_hashes":0,"actual_view_receipts_created":0}
    destination=here/"assembler-v3-CPU-verification.json";destination.write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"status":receipt["status"],"tests":result.testsRun,"receipt":ref(destination)}))
    raise SystemExit(0 if ok else 1)

if __name__=="__main__":main()
