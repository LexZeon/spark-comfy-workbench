"""Small synthetic CPU fixtures only; never read production weights/services."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zlib

SPEC = importlib.util.spec_from_file_location("unified_completion", Path(__file__).with_name("unified_completion.py"))
m = importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(m)


def png(path):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    scan = b"".join(b"\0" + bytes((x * 13 % 256, y * 17 % 256, 70)) * 16 for y in range(16) for x in [y])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 16, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(scan)) + chunk(b"IEND", b""))


class Fixture:
    def __init__(self, root, number="21"):
        self.root = root; self.number = number; self.comfy = root / "Comfy"
        self.media = self.comfy / "output/demo.png"; png(self.media)
        self.api = {"1": {"class_type": "UNETLoader", "inputs": {"unet_name": "tiny.safetensors"}}, "2": {"class_type": "SamplerCustomAdvanced", "inputs": {"model": ["1", 0]}}}
        self.result = {"prompt": [0, "fixture-prompt", self.api], "outputs": {"3": {"images": [{"filename": "demo.png", "subfolder": "", "type": "output"}]}}, "status": {"completed": True, "status_str": "success", "messages": [["execution_start", {"timestamp": 2000000}], ["execution_cached", {"nodes": []}]]}}
        self.telemetry = {"prompt_id": "fixture-prompt", "guard_interrupted": False}
        self.review = {"status": "passed", "method": "actual_view", "reviewer": "synthetic fixture only", "media_path": str(self.media), "media_sha256": self.digest(self.media)}
        self.catalog = {"UNETLoader": {"python_module": "nodes"}, "SamplerCustomAdvanced": {"python_module": "comfy_extras.nodes_custom_sampler"}}
        self.spec = {"expected_prompt_id": "fixture-prompt", "asset_ids": ["tiny"], "asset_bindings": {"1.unet_name": "tiny"}, "expected_media": {"width": 16, "height": 16}, "runtime_provenance": "reused_exact_api", "asset_identity_unchanged": True, "reuse_explanation": "Synthetic historical fixture; not a production result"}
        self.proof = {"prompt_id": "fixture-prompt", "fresh_backend_actual_pid": 123, "outputs": [{"path": str(self.media), "sha256": self.digest(self.media), "decode_verified": True}]}
        self.refresh()

    def digest(self, path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def put(self, name, data):
        path = self.root / name; path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return {"path": str(path), "sha256": self.digest(path)}

    def refresh(self):
        self.spec["api"] = self.put("api.json", self.api)
        self.spec["result"] = self.put("result.json", self.result)
        self.spec["telemetry"] = self.put("telemetry.json", self.telemetry)
        self.spec["ui"] = self.put("Comfy/user/default/workflows/SparkAI/" + self.number + "-fixture.json", {"id": "fixture"})
        for k in ("api", "result", "telemetry"):
            self.proof[k + "_sha256"] = self.spec[k]["sha256"]
        self.spec["proof"] = self.put("proof.json", self.proof)
        self.spec["visual_review"] = self.put("view.json", self.review)

    def run(self, swaps=None):
        return m.runtime(self.spec, self.number, self.comfy, self.catalog, swaps or {}, {"tiny"})

    def fresh(self):
        self.spec.update(runtime_provenance="new_after_required_swaps", required_swaps=["gemma3"])
        self.launch = {"actual_created_utc": "1970-01-01T00:25:00Z", "actual_backend_pid": 123, "swap_record_ids": ["actual-record"], "child_environment_requested": {**{k: "1" for k in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_DATASETS_OFFLINE", "HF_HUB_DISABLE_TELEMETRY")}, **{k: "http://127.0.0.1:9" for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")}, "NO_PROXY": "127.0.0.1,localhost,::1"}}
        self.spec["fresh_backend_launch"] = self.put("launch.json", self.launch)
        return {"gemma3": {"record_id": "actual-record", "applied_at": 1000}}


class Gates(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name).resolve(); self.f = Fixture(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_exact_historical21_real_synthetic_png_decode(self):
        report = self.f.run(); self.assertEqual(report["runtime_provenance"], "reused_exact_api"); self.assertEqual(report["media"][0]["width"], 16)

    def test_failed_or_guarded_runtime_rejected(self):
        self.f.telemetry["guard_interrupted"] = True; self.f.refresh()
        with self.assertRaisesRegex(ValueError, "guard interrupted"): self.f.run()

    def test_exact_api_required(self):
        self.f.result["prompt"][2] = {}; self.f.refresh()
        with self.assertRaisesRegex(ValueError, "exact-API"): self.f.run()

    def test_cached_sampling_rejected(self):
        self.f.result["status"]["messages"][1][1]["nodes"] = ["2"]; self.f.refresh()
        with self.assertRaisesRegex(ValueError, "cached"): self.f.run()

    def test_different_telemetry_id_rejected(self):
        self.f.telemetry["prompt_id"] = "wrong"; self.f.refresh()
        with self.assertRaisesRegex(ValueError, "prompt-ID"): self.f.run()

    def test_stale_proof_hash_rejected(self):
        self.f.proof["api_sha256"] = "0" * 64; self.f.spec["proof"] = self.f.put("proof.json", self.f.proof)
        with self.assertRaisesRegex(ValueError, "bind api"): self.f.run()

    def test_changed_media_rejected(self):
        self.f.media.write_bytes(self.f.media.read_bytes() + b"changed")
        with self.assertRaisesRegex(ValueError, "actual output"): self.f.run()

    def test_actual_view_bound_to_same_bytes(self):
        self.f.review["media_sha256"] = "0" * 64; self.f.refresh()
        with self.assertRaisesRegex(ValueError, "different bytes"): self.f.run()

    def test_all_runtime_outputs_must_decode(self):
        self.f.result["outputs"]["3"]["images"].append({"filename": "unproved.png", "subfolder": "", "type": "output"}); self.f.refresh()
        with self.assertRaisesRegex(ValueError, "all saved media"): self.f.run()

    def test_fresh_after_actual_swap(self):
        self.f.number = "23"; self.f.refresh(); swaps = self.f.fresh()
        self.assertEqual(self.f.run(swaps)["fresh_backend"]["actual_backend_pid"], 123)

    def test_old_backend_cannot_validate_new_encoder(self):
        self.f.number = "23"; self.f.refresh(); swaps = self.f.fresh(); swaps["gemma3"]["applied_at"] = 1600
        with self.assertRaisesRegex(ValueError, "predates"): self.f.run(swaps)

    def test_child_proxy_scope_required(self):
        self.f.number = "23"; self.f.refresh(); swaps = self.f.fresh(); self.f.launch["child_environment_requested"]["HTTPS_PROXY"] = ""
        self.f.spec["fresh_backend_launch"] = self.f.put("launch.json", self.f.launch)
        with self.assertRaisesRegex(ValueError, "proxy scope"): self.f.run(swaps)

    def test_remote_api_node_rejected(self):
        self.f.catalog["UNETLoader"]["python_module"] = "comfy_api_nodes.nodes_service"
        with self.assertRaisesRegex(ValueError, "remote API"): self.f.run()

    def test_custom_node_needs_source_review(self):
        self.f.catalog["UNETLoader"]["python_module"] = "custom_nodes.fixture"
        with self.assertRaisesRegex(ValueError, "custom-module review"): self.f.run()

    def test_unknown_catalog_class_rejected(self):
        del self.f.catalog["UNETLoader"]
        with self.assertRaisesRegex(ValueError, "missing from bound object_info"): self.f.run()

    def test_unchanged_assets_required_for_reuse(self):
        self.f.spec["asset_identity_unchanged"] = False
        with self.assertRaisesRegex(ValueError, "Historical21"): self.f.run()

    def test_non21_may_not_reuse(self):
        self.f.number = "23"; self.f.refresh()
        with self.assertRaisesRegex(ValueError, "fresh runtime provenance"): self.f.run()

    def test_unbound_selected_weight_rejected(self):
        self.f.spec["asset_bindings"] = {}
        with self.assertRaisesRegex(ValueError, "unbound model"): self.f.run()

    def test_full_sha_asset_and_changed_stat(self):
        p = self.root / "tiny.bin"; p.write_bytes(b"abc")
        spec = {"path": str(p), "size": 3, "sha256": hashlib.sha256(b"abc").hexdigest()}
        self.assertTrue(m.Verifier().asset(spec)["full_sha_rechecked"])
        with patch.object(m, "LARGE", 1):
            with self.assertRaisesRegex(ValueError, "native SHA"): m.Verifier().asset(spec)
            def mutating(_): p.write_bytes(b"abcdef"); return spec["sha256"]
            with self.assertRaisesRegex(ValueError, "changed while hashing"): m.Verifier(mutating).asset(spec)

    def test_safetensors_header_without_loading_tensors(self):
        p = self.root / "tiny.safetensors"; header = json.dumps({"model.embed_tokens.weight": {"dtype": "BF16", "shape": [2, 2], "data_offsets": [0, 8]}}).encode()
        p.write_bytes(struct.pack("<Q", len(header)) + header + b"\0" * 8)
        facts = m.tensor_facts(p); self.assertEqual(facts["embedding_shapes"]["model.embed_tokens.weight"], [2, 2]); self.assertEqual(facts["dtype_tensor_bytes"], {"BF16": 8})

    def test_ltx_global_and_unrelated_tasks_preserved(self):
        before = {"status": "blocked_old_global", "x": 7, "tasks": {"other": {"v": 1}, "gemma3_ltx": {"status": "pending"}}}; after = deepcopy(before)
        after["tasks"]["gemma3_ltx"] = {"status": "generation_passed"}
        self.assertTrue(m.assert_state_preserved(before, after, ("gemma3_ltx",)))
        after["status"] = "generation_passed"
        with self.assertRaisesRegex(ValueError, "Global LTX"): m.assert_state_preserved(before, after, ("gemma3_ltx",))

    def test_global_ltx_pass_does_not_replace_phase1_gate(self):
        spec = {"schema_version": 1, "template_only": False, "phase1_completion_report": self.f.put("phase1.json", {"status": "blocked", "global_LTX_status": "generation_passed"})}
        with self.assertRaisesRegex(ValueError, "Actual phase1"): m.build_report(spec)

    def test_new_report_namespace_and_no_overwrite(self):
        report = {"schema_version": 1, "status": "generation_passed", "report_scope": "four_creative_interfaces_plus_control26", "workflows": {n: {"status": "generation_passed"} for n in m.WORKFLOWS}, "new_encoder_swaps": 3}; path = self.root / "Unified-Creative-Interfaces-Control26-fixture.json"
        m.write_new_report(path, report); original = path.read_bytes()
        with self.assertRaisesRegex(ValueError, "existing destination"): m.write_new_report(path, report)
        self.assertEqual(path.read_bytes(), original)
        with self.assertRaisesRegex(ValueError, "NEW protected"): m.write_new_report(self.root / "Aligned-Deployment-Completion-Report.json", report)

    def test_complete_synthetic_bundle_and_required_three_swaps(self):
        # This tests orchestration with mocked header geometry/decoder/canonical
        # pacing, whose primitives have separate tests. It is NOT weight/media
        # validation for any installed model and never opens production paths.
        f = self.f; assets = {}; records = []; swap_specs = {}
        for aid in ("gemma3", "mistral3_small", "qwen3vl_32b", "umt5", "union"):
            path = self.root / (aid + ".safetensors"); path.write_bytes(("fixture-" + aid).encode())
            spec = {"path": str(path), "size": path.stat().st_size, "sha256": f.digest(path), "repo": "synthetic/fixture", "revision": "a"*40, "remote_path": path.name, "safetensors": True, "provenance": f.put(aid + "-provenance.json", {"synthetic_only": True})}
            if aid in m.SWAP_ROLES:
                source = self.root / (aid + "-source.safetensors"); source.write_bytes(path.read_bytes()); backup = self.root / (aid + "-backup.safetensors"); backup.write_bytes(b"original")
                spec["source"] = {"path": str(source), "size": source.stat().st_size, "sha256": f.digest(source)}; spec["original_backup"] = {"path": str(backup), "size": backup.stat().st_size, "sha256": f.digest(backup)}
                records.append({"record_id": aid, "status": "replaced", "target": str(path), "source": str(source), "source_sha256": spec["sha256"], "backup_kind": "regular", "backup": str(backup), "applied_at": 1000})
            assets[aid] = spec
        record_ref = f.put("swaps.json", records)
        for aid in m.SWAP_ROLES: swap_specs[aid] = {"records": record_ref, "record_id": aid, "asset_id": aid}
        wfs = {}; catalog = {}; by_number = {}; media_shapes = {"21": {"width": 1280, "height": 720, "frames": 81, "fps": 16}, "23": {"width": 1024, "height": 576, "frames": 121, "fps": 24, "audio_required": True}, "24": {"width": 1024, "height": 1024}, "25": {"width": 1344, "height": 768, "frames": 124, "fps": 24, "audio_required": True}, "26": {"width": 1024, "height": 1024}}
        for n in m.WORKFLOWS:
            x = Fixture(self.root / n, n); x.comfy = f.comfy; x.media = f.comfy / ("output/" + n + ".png"); png(x.media)
            role = {"21": "umt5", "23": "gemma3", "24": "mistral3_small", "25": "qwen3vl_32b", "26": "mistral3_small"}[n]
            cls = "LTXAVTextEncoderLoader" if n == "23" else "CLIPLoader"; field = "text_encoder" if n == "23" else "clip_name"
            x.api["1"] = {"class_type": cls, "inputs": {field: Path(assets[role]["path"]).name, "type": "minimax" if n == "25" else "flux2"}}
            x.result["prompt"][1] = m.H3_PROMPT if n == "25" else "fixture-" + n; x.result["outputs"]["3"]["images"][0]["filename"] = n + ".png"
            x.spec.update(expected_prompt_id=x.result["prompt"][1], asset_ids=[role], asset_bindings={"1." + field: role}, expected_media=media_shapes[n]); x.proof.update(prompt_id=x.result["prompt"][1]); x.proof["outputs"][0].update(path=str(x.media), sha256=f.digest(x.media)); x.review.update(media_path=str(x.media), media_sha256=f.digest(x.media)); x.telemetry["prompt_id"] = x.result["prompt"][1]
            x.refresh(); x.spec["ui"] = f.put("Comfy/user/default/workflows/SparkAI/" + n + "-fixture.json", {"id": n})
            if n != "21":
                x.fresh(); x.spec["required_swaps"] = [role]
                x.launch["swap_record_ids"] = list(m.SWAP_ROLES); x.spec["fresh_backend_launch"] = x.put("launch.json", x.launch)
            x.catalog = {cls: {"python_module": "comfy_extras.fixture"}, "SamplerCustomAdvanced": {"python_module": "comfy_extras.nodes_custom_sampler"}}; catalog.update(x.catalog); wfs[n] = x.spec; by_number[n] = x
        maps = {}
        wfs["21"]["reused_asset_manifests"] = [f.put("historical21-assets.json", [{**assets["umt5"], "status": "verified_existing"}])]
        for i, semantic in ((16, "pose"), (17, "depth")):
            p = f.comfy / ("input/" + semantic + ".png"); png(p); maps[semantic] = {"path": str(p), "sha256": f.digest(p)}
            by_number["26"].api[str(i)] = {"class_type": "LoadImage", "inputs": {"image": semantic + ".png"}}
        x = by_number["26"]; x.api["18"] = {"class_type": "JLCFlux2ControlNetOrchestrator", "inputs": {"slot_count": 2, "control_image_1": ["16", 0], "control_image_2": ["17", 0], "strength_1": .5, "strength_2": .5, "start_percent_1": 0., "start_percent_2": 0., "end_percent_1": 1., "end_percent_2": 1.}}
        x.api["19"] = {"class_type": "JLCFlux2ControlNetLoader", "inputs": {"controlnet_name": "union.safetensors"}}; x.spec["asset_ids"].append("union"); x.spec["asset_bindings"]["19.controlnet_name"] = "union"; x.refresh(); x.spec["ui"] = f.put("Comfy/user/default/workflows/SparkAI/26-fixture.json", {"id": "26"})
        catalog.update({"LoadImage": {"python_module": "nodes"}, "JLCFlux2ControlNetOrchestrator": {"python_module": "custom_nodes.JLC"}, "JLCFlux2ControlNetLoader": {"python_module": "custom_nodes.JLC"}}); x.spec["local_custom_module_reviews"] = {"custom_nodes.JLC": f.put("custom-review.json", {"synthetic_only": True})}
        h3 = by_number["25"]; h3.spec["staging_manifest"] = f.put("stage25.json", {"synthetic_only": True})
        phase1 = {"status": "generation_passed", "workflows": {n: {"prompt_id": wfs[n]["expected_prompt_id"], "api_sha256": wfs[n]["api"]["sha256"], "result_sha256": wfs[n]["result"]["sha256"]} for n in ("24", "25")}}
        code_root = f.comfy / "custom_nodes/JLC"; code_root.mkdir(parents=True); installed = []; official = []
        for i in range(31):
            p = code_root / (str(i) + ".py"); p.write_text("# fixture " + str(i), encoding="utf-8"); installed.append({"path": str(p), "sha256": f.digest(p)}); official.append({"path": p.name, "sha256": f.digest(p)})
        native_refs = {}
        for name in ("flux2_text_encoder", "h3_text_encoder", "h3_model"):
            p = self.root / (name + ".py"); p.write_text("# fixture layer=[10, 20, 30]", encoding="utf-8"); native_refs[name] = {"path": str(p), "sha256": f.digest(p)}
        p = self.root / "precision.log"; p.write_text("CLIP/text encoder model load device: cuda:0, offload device: cpu, current: cpu, dtype: torch.float16\nmodel weight dtype torch.bfloat16\nVAE load device: cuda:0, offload device: cpu, dtype: torch.float16", encoding="utf-8")
        spec = {"schema_version": 1, "template_only": False, "phase1_completion_report": f.put("phase1.json", phase1), "comfy_root": str(f.comfy), "object_info": f.put("object-info.json", catalog), "assets": assets, "encoder_swaps": swap_specs, "umt5_retained": {"asset_id": "umt5", "swap_performed": False, "status": "retained_native_pretrained_base"}, "workflows": wfs, "gemma_integration_state": f.put("gemma-state.json", {"status": "generation_passed"}), "native_source_evidence": native_refs, "ltx_state_baseline": f.put("ltx-baseline.json", {"status": "historical_blocked", "tasks": {"other": {"x": 7}}}), "h3_precision_log": {"path": str(p), "sha256": f.digest(p)}, "control26": {"deployment_receipt": f.put("control-deployment.json", {"status": "installed_not_generated", "planned_only": False, "file_installation_verified": True, "model": assets["union"]}), "union_asset_id": "union", "code_snapshot": {"revision": m.JLC_REVISION, "installed_root": str(code_root), "manifest": f.put("source-code-manifest.json", {"revision": m.JLC_REVISION, "files": official}), "files": installed}, "input_maps": maps, "base24_api_sha256": wfs["24"]["api"]["sha256"], "base24_ui_sha256": wfs["24"]["ui"]["sha256"]}}
        def header(path):
            name = str(path); role = next((r for r in m.SWAP_ROLES if r in name), "umt5"); shape = {"gemma3": [262208, 3840], "mistral3_small": [131072, 5120], "qwen3vl_32b": [151936, 5120], "umt5": [256384, 4096]}[role]
            return {"embedding_shapes": {"model.embed_tokens.weight": shape}, "dtype_counts": {"BF16": 1}, "schema_sha256": role}
        def decoder(path):
            shape = media_shapes[path.stem]; return {**shape, "kind": "synthetic_contract_fixture", "full_decode": True, "audio_streams": 1, "audio_samples": 10, "audio_rms": .1}
        with patch.object(m, "tensor_facts", header), patch.object(m, "verify_canonical_pacing", return_value={"synthetic_only": True}) as pacing, patch.object(m, "H3_API", wfs["25"]["api"]["sha256"]), patch.object(m, "H3_STAGE", wfs["25"]["staging_manifest"]["sha256"]), patch.object(m, "UNION_SHA", assets["union"]["sha256"]), patch.object(m, "UNION_SIZE", assets["union"]["size"]):
            report = m.build_report(spec, decoder=decoder); self.assertEqual(report["new_encoder_swaps"], 3); self.assertEqual(report["ltx_baseline"]["global_fields"]["status"], "historical_blocked"); pacing.assert_called_once()
            spec["encoder_swaps"]["umt5"] = deepcopy(spec["encoder_swaps"]["gemma3"])
            with self.assertRaisesRegex(ValueError, "Exactly three actual"): m.build_report(spec, decoder=decoder)

    def test_summary_only_pacing_receipt_cannot_replace_canonical_helper(self):
        spec = {"pacing_audit_helper": self.f.put("wrong_helper.json", {"status": "passed"})}
        with self.assertRaisesRegex(ValueError, "Unreviewed canonical pacing helper"): m.verify_canonical_pacing(spec, {})

    def test_canonical_auditor_recomputed_not_just_status_flag(self):
        helper = self.root / "auditor.py"
        helper.write_text("def audit(spec):\n    return {**spec, 'raw_log_validated': True}\n", encoding="utf-8")
        helper_ref = {"path": str(helper), "sha256": self.f.digest(helper)}
        evidence = {"status": "passed_runtime_v2_pacing_coverage", "prompt_id": m.H3_PROMPT, "api_sha256": m.H3_API, "pacing_node_sha256": m.H3_PACING, "staging_manifest_sha256": m.H3_STAGE, "result_sha256": "a"*64, "completed_native_forwards": 25, "capture_skips": 0, "observer_joined_and_exited_each": True, "fixed_block_rests_each": 50, "api": str(self.root/'api.json'), "result": str(self.root/'result.json')}
        spec = {"pacing_audit_helper": helper_ref, "pacing_audit_input": self.f.put("pacing-input.json", evidence), "pacing_audit": self.f.put("pacing-output.json", {**evidence, "raw_log_validated": False})}
        h3 = {"references": {"result": {"sha256": "a"*64, "path": str(self.root/'result.json')}, "api": {"path": str(self.root/'api.json')}, "telemetry": {"path": str(self.root/'telemetry.json')}}}
        with patch.object(m, "CANONICAL_PACING_HELPER_SHA", helper_ref["sha256"]):
            with self.assertRaisesRegex(ValueError, "raw-log recomputation"): m.verify_canonical_pacing(spec, h3)
            spec["pacing_audit"] = self.f.put("pacing-output.json", {**evidence, "raw_log_validated": True})
            self.assertTrue(m.verify_canonical_pacing(spec, h3)["recomputed_from_exact_source_log_bytes"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
