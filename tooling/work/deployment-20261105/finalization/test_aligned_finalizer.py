"""CPU-only metadata/receipt gates on synthetic files, not actual model validation."""
import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
import uuid

P=Path(__file__).with_name("finalize_aligned_deployment_candidate.py")
S=importlib.util.spec_from_file_location("aligned_finalizer_fixture",P)
M=importlib.util.module_from_spec(S); S.loader.exec_module(M)


class FinalizerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="aligned-finalizer-fixture-",dir=Path(__file__).parent)
        self.root=Path(self.tmp.name).resolve(strict=True); self.assertEqual(self.root.parent,Path(__file__).resolve().parent)
        self.comfy=self.root/"ComfyUI"
        self.aliases={"mistral3_small":self.comfy/"models/text_encoders/mistral.safetensors","qwen3vl_32b":self.comfy/"models/text_encoders/h3.safetensors"}
        self.main=self.comfy/"models/diffusion_models/flux2-dev.safetensors"
        self.unrelated=[{"path":str(self.comfy/"models"/(str(i)+".safetensors")),"sha256":"old"+str(i),"nested":{"preserve":i}} for i in range(40)]
        self.manifest=[*self.unrelated,*({"path":str(p),"sha256":"old-alias"} for p in self.aliases.values())]
        self.replacements={M.norm(p):{"path":str(p),"sha256":"new-alias"} for p in self.aliases.values()}
        self.replacements[M.norm(self.main)]={"path":str(self.main),"sha256":"official-main"}

    def tearDown(self): self.tmp.cleanup()

    def save(self,name,value):
        p=self.root/name; p.parent.mkdir(parents=True,exist_ok=True); p.write_text(json.dumps(value),encoding="utf-8"); return p

    def test_42_to43_preserves40_unrelated_exactly(self):
        before=json.dumps(self.manifest,sort_keys=True)
        rows,unrelated=M.build_registry(self.manifest,self.replacements,self.aliases,self.main)
        self.assertEqual(len(rows),43); self.assertEqual(unrelated,self.unrelated)
        self.assertEqual(json.dumps(self.manifest,sort_keys=True),before)

    def test_registry_repeat_does_not_add44th_model(self):
        once,_=M.build_registry(self.manifest,self.replacements,self.aliases,self.main)
        twice,_=M.build_registry(once,self.replacements,self.aliases,self.main)
        self.assertEqual(once,twice)

    def test_duplicate_alias_refused(self):
        with self.assertRaises(ValueError): M.build_registry([*self.manifest,self.manifest[-1]],self.replacements,self.aliases,self.main)

    def test_source_manifest_binds_matching_entry_not_first(self):
        source=self.root/"chosen.safetensors"; record={"source":str(source),"source_sha256":"a"*64}
        proof=self.save("sources.json",[{"path":str(self.root/"unrelated"),"size":1,"sha256":"b"*64},{"path":str(source),"size":2,"sha256":"a"*64,"status":"downloaded_verified"}])
        chosen,_=M.source_entry(proof,record); self.assertEqual(chosen["path"],str(source))

    def test_planned_source_manifest_is_not_completion_proof(self):
        path=self.root/"source.safetensors"; proof=self.save("planned.json",[{"path":str(path),"size":2,"sha256":"a"*64,"status":"planned_not_downloaded"}])
        with self.assertRaisesRegex(ValueError,"not complete"): M.source_entry(proof,{"source":str(path),"source_sha256":"a"*64})

    def test_baseline_requires_real_regular_backup_record(self):
        with self.assertRaises(ValueError): M.baseline_from_record({"backup_kind":"symlink"},"journal.jsonl",{"size":1,"sha256":"a"*64})

    def runtime_fixture(self,number="25",fresh=True,stamp=200000,cached=False):
        active=self.comfy/"user/default/workflows/SparkAI"; active.mkdir(parents=True,exist_ok=True)
        ui=self.save(str(active.relative_to(self.root)/(number+"-fixture.json")),{"nodes":[],"links":[]})
        api={"1":{"class_type":"SamplerCustomAdvanced","inputs":{}}}
        result={"prompt":[0,"id",api],"status":{"status_str":"success","completed":True,"messages":[["execution_start",{"timestamp":stamp}]]},"outputs":{}}
        if cached: result["status"]["messages"].append(["execution_cached",{"nodes":["1"]}])
        spec={"ui":str(ui),"api":str(self.save("api.json",api)),"result":str(self.save("result.json",result)),"proof":str(self.save("proof.json",{"prompt_id":"id","outputs":[]})),"visual_review":str(self.save("view.json",{})),"encoder_source_sha256":"c"*64,"swap_record_id":"rec","fresh_backend_after_swap":fresh}
        record={"source_sha256":"c"*64,"record_id":"rec","applied_at":100}
        return spec,record

    def test_old_original19_receipt_cannot_pass_as_new25(self):
        spec,record=self.runtime_fixture(stamp=90000)
        with self.assertRaisesRegex(ValueError,"predates swap"): M.runtime_evidence(None,"25",spec,record,self.comfy,None)

    def test_cached_sampling_cannot_certify_new_alias(self):
        spec,record=self.runtime_fixture(cached=True)
        with self.assertRaisesRegex(ValueError,"cached sampling"): M.runtime_evidence(None,"25",spec,record,self.comfy,None)

    def test_nonfresh_backend_attestation_is_refused(self):
        spec,record=self.runtime_fixture(fresh=False)
        with self.assertRaisesRegex(ValueError,"fresh backend"): M.runtime_evidence(None,"25",spec,record,self.comfy,None)

    def stage_fixture(self):
        api={"1":{"class_type":"MiniMaxH3ReferenceToVideo","inputs":{"prompt":"new two distinct characters"}}}
        ui={"id":str(uuid.uuid4()),"nodes":[{"id":1,"widgets_values":["new two distinct characters"]}],"links":[],"extra":{"encoder_alignment":{"runtime":"staged_not_generated"},"h3_25_staging":{"original19_sha256":"prior"}}}
        original=self.save("original19.json",{"original":"preserved"}); ap=self.save("stage-api.json",api); tp=self.save("19-private-template.json",ui)
        stage={"status":"passed_static_UI_API_contract","runtime":"not_generated","encoder_source_sha256":"c"*64,"staged_api":str(ap),"staged_api_sha256":M.digest_small(ap),"template_path":str(tp),"template_sha256":M.digest_small(tp),"original19_path":str(original),"original19_sha256":M.digest_small(original)}
        path=self.save("stage-manifest.json",stage)
        return {"staging_manifest":str(path),"staging_manifest_sha256":M.digest_small(path),"encoder_source_sha256":"c"*64},api,ui

    def test_new25_accepts_rebuilt_uuid_and_publisher_runtime_only(self):
        spec,api,ui=self.stage_fixture(); ui["id"]=str(uuid.uuid4()); ui["extra"]["encoder_alignment"]={"runtime":"actual matching new receipt"}
        self.assertTrue(M.staged25_evidence(spec,api,ui)["exact_new_api_and_ui_match"])

    def test_new25_rejects_changed_published_prompt(self):
        spec,api,ui=self.stage_fixture(); ui["nodes"][0]["widgets_values"]=["changed prompt"]
        with self.assertRaisesRegex(ValueError,"Published25 differs"): M.staged25_evidence(spec,api,ui)

    def test_new25_rejects_old19_api_even_if_fresh_result(self):
        spec,api,ui=self.stage_fixture(); api["1"]["inputs"]["prompt"]="historical one robot"
        with self.assertRaisesRegex(ValueError,"precise new two-character"): M.staged25_evidence(spec,api,ui)

    def test_cpu_png_decoder_reads_all_pixels(self):
        from PIL import Image
        image=Image.new("RGB",(1024,1024),"white"); image.putpixel((0,0),(0,0,0))
        path=self.root/"synthetic.png"; image.save(path)
        self.assertTrue(M.decode_media(path,"24")["full_decode"])

    def test_cpu_mp4_decoder_reads_video_and_audio(self):
        import av
        import numpy as np
        from fractions import Fraction
        path=self.root/"synthetic.mp4"
        with av.open(str(path),"w") as output:
            video=output.add_stream("libx264",rate=24); video.width=64; video.height=64; video.pix_fmt="yuv420p"
            audio=output.add_stream("aac",rate=48000); audio.layout="mono"
            for index in range(4):
                pixels=np.zeros((64,64,3),dtype=np.uint8); pixels[:,:,index%3]=128+index
                frame=av.VideoFrame.from_ndarray(pixels,format="rgb24"); frame.pts=index; frame.time_base=Fraction(1,24)
                for packet in video.encode(frame): output.mux(packet)
            for packet in video.encode(None): output.mux(packet)
            samples=(.1*np.sin(2*np.pi*440*np.arange(8192)/48000)).astype(np.float32)[None,:]
            frame=av.AudioFrame.from_ndarray(samples,format="fltp",layout="mono"); frame.sample_rate=48000; frame.pts=0; frame.time_base=Fraction(1,48000)
            for packet in audio.encode(frame): output.mux(packet)
            for packet in audio.encode(None): output.mux(packet)
        result=M.decode_media(path,"25")
        self.assertEqual(result["frames"],4); self.assertGreater(result["audio_samples"],0); self.assertGreater(result["audio_rms"],1e-8)


if __name__=="__main__": unittest.main(verbosity=2)
