"""CPU-only transaction fixtures. Never scans or changes installed model assets."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest import mock

MODULE_PATH = Path(os.environ.get("PURGE_TEST_MODULE", Path(__file__).with_name("purge_core_v1.py")))
spec = importlib.util.spec_from_file_location("encoder_purge_fixture_subject", MODULE_PATH)
core = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = core
spec.loader.exec_module(core)


def tensor_file(path, value=1, tokenizer=b"abc", shape=(2, 2)):
    path.parent.mkdir(parents=True, exist_ok=True)
    (path.parent / "config.json").write_text('{"model_type":"gemma3"}', encoding="utf-8")
    weight = struct.pack("<" + "e" * (shape[0] * shape[1]), *([value] * (shape[0] * shape[1])))
    header = {
        "weight": {"dtype": "F16", "shape": list(shape), "data_offsets": [0, len(weight)]},
        "spiece_model": {"dtype": "U8", "shape": [len(tokenizer)], "data_offsets": [len(weight), len(weight) + len(tokenizer)]},
    }
    encoded = json.dumps(header, separators=(",", ":")).encode()
    encoded += b" " * ((-len(encoded)) % 8)
    path.write_bytes(struct.pack("<Q", len(encoded)) + encoded + weight + tokenizer)
    return path


class Transactions(unittest.TestCase):
    def setUp(self):
        parent = Path(__file__).resolve().parent
        self.tmp = tempfile.TemporaryDirectory(prefix="encoder-fixture-", dir=parent)
        self.root = Path(self.tmp.name).resolve(strict=True)
        if self.root.parent != parent:
            raise RuntimeError("Fixture cleanup target escaped test directory")
        self.target = tensor_file(self.root / "original" / "gemma3.safetensors")
        self.source = tensor_file(self.root / "replacement" / "gemma3.safetensors", 2)
        self.original = core.sha256(self.target)
        self.journal = self.root / "journal.jsonl"
        self.observer = mock.patch.object(core, "observations", return_value={"api": [], "processes": [], "open_target_files": []})
        self.observer.start()

    def tearDown(self):
        self.observer.stop()
        if self.root.parent != Path(__file__).resolve().parent:
            raise RuntimeError("Refusing unexpected recursive fixture cleanup")
        self.tmp.cleanup()

    def entry(self, target=None, source=None, **kw):
        target, source = target or self.target, source or self.source
        return dict(target=str(target), source=str(source), expected_source_sha256=core.sha256(source), architecture="gemma3", **kw)

    def apply(self, entries=None):
        return core.apply_plan(entries or [self.entry()], [self.root], self.journal, quiescent=True, urls=())

    def test_copy_then_restore(self):
        result = self.apply()
        self.assertEqual(core.sha256(self.target), core.sha256(self.source))
        self.assertEqual(core.rollback(result, core.Journal(self.journal), [self.root]), [])
        self.assertEqual(core.sha256(self.target), self.original)

    def test_preflight_whole_plan_before_writes(self):
        second = tensor_file(self.root / "second" / "gemma3.safetensors")
        invalid = tensor_file(self.root / "invalid" / "gemma3.safetensors", shape=(2, 3))
        with self.assertRaises(ValueError):
            self.apply([self.entry(), self.entry(second, invalid)])
        self.assertEqual(core.sha256(self.target), self.original)
        self.assertFalse(self.journal.exists())

    def test_tokenizer_difference_refused(self):
        tensor_file(self.source, 2, tokenizer=b"xyz")
        with self.assertRaisesRegex(ValueError, "Tokenizer"):
            self.apply()
        self.assertEqual(core.sha256(self.target), self.original)

    def test_bin_is_not_unpickled(self):
        unsafe = self.root / "replacement" / "pytorch_model.bin"
        unsafe.write_bytes(b"not a pickle and must not be loaded")
        with self.assertRaisesRegex(ValueError, "inventory-only"):
            self.apply([self.entry(source=unsafe)])

    def test_symlink_permission_falls_back_to_copy(self):
        with mock.patch.object(core.os, "symlink", side_effect=PermissionError(13, "fixture denies symlink")):
            result = self.apply([self.entry(mode="symlink")])
        self.assertFalse(self.target.is_symlink())
        self.assertEqual(core.sha256(self.target), core.sha256(self.source))
        self.assertEqual(core.rollback(result, core.Journal(self.journal), [self.root]), [])

    def test_later_replace_failure_rolls_back_first(self):
        second = tensor_file(self.root / "second" / "gemma3.safetensors")
        original_replace = core.os.replace
        def fail_second(src, dst):
            if Path(dst) == second and ".stage-" in Path(src).name:
                raise PermissionError(13, "fixture refuses second replacement")
            return original_replace(src, dst)
        with mock.patch.object(core.os, "replace", side_effect=fail_second):
            with self.assertRaises(RuntimeError):
                self.apply([self.entry(), self.entry(target=second)])
        self.assertEqual(core.sha256(self.target), self.original)

    def test_hf_blob_and_site_packages_read_only(self):
        for folder in ("hub/models--fixture--model/blobs", "Lib/site-packages/fixture"):
            target = tensor_file(self.root / folder / "gemma3.safetensors")
            with self.subTest(folder=folder), self.assertRaises(ValueError):
                core.preflight(self.entry(target=target), [self.root])

    def test_post_swap_edit_blocks_rollback(self):
        result = self.apply()
        tensor_file(self.target, 3)
        errors = core.rollback(result, core.Journal(self.journal), [self.root])
        self.assertTrue(errors)
        self.assertEqual(core.sha256(self.target), core.sha256(tensor_file(self.root / "expected" / "gemma3.safetensors", 3)))

    def test_changed_old_referent_rejected_before_symlink_creation(self):
        referent = tensor_file(self.root / "original" / "old.safetensors")
        before = core.signature(referent, True)
        record = {"target": str(self.target), "backup_kind": "symlink", "rawlink": referent.name,
                  "old_referent": str(referent), "old_referent_signature": before,
                  "after": core.signature(self.target), "record_id": "fixture-record", "transaction_id": "fixture-transaction"}
        tensor_file(referent, 4)
        os.utime(referent, ns=(before[3] + 1_000_000_000, before[3] + 1_000_000_000))
        # Simulate successful link creation without granting Windows link privileges.
        def simulated_link(src, dst):
            core.fsync_copy(Path(dst).parent / src, Path(dst))
        with mock.patch.object(core.os, "symlink", side_effect=simulated_link) as link:
            errors = core.rollback([record], core.Journal(self.journal), [self.root])
        self.assertTrue(errors, "Original referent signature must be checked on every restoration branch")
        link.assert_not_called()

    def test_reused_journal_does_not_hide_new_swap(self):
        self.apply()
        argv = ["--root", str(self.root), "--rollback", str(self.journal), "--apply", "--quiescent", "--comfy-url", "none"]
        core.main(argv)
        self.assertEqual(core.sha256(self.target), self.original)
        tensor_file(self.source, 3)
        try:
            self.apply()
        except (RuntimeError, ValueError) as error:
            self.assertRegex(str(error).lower(), "journal|transaction|reuse")
            self.assertEqual(core.sha256(self.target), self.original)
            return
        core.main(argv)
        self.assertEqual(core.sha256(self.target), self.original, "An old rolled_back path must not hide the new record")

    def test_original_symlink_referent_change_blocks_rollback(self):
        referent = self.root / "original" / "referent.safetensors"
        self.target.replace(referent)
        try:
            os.symlink(referent.name, self.target)
        except OSError as error:
            self.skipTest(f"Native fixture symlink unavailable: {error}")
        result = self.apply()
        before = core.signature(referent, True)
        tensor_file(referent, 4)
        os.utime(referent, ns=(before[3] + 1_000_000_000, before[3] + 1_000_000_000))
        errors = core.rollback(result, core.Journal(self.journal), [self.root])
        self.assertTrue(errors, "Changed old symlink referent must not be silently restored")

    def test_telemetry_preserves_baseline_and_other_tasks(self):
        if not hasattr(core, "persist_task_state"):
            self.skipTest("Report/telemetry extension is absent in this historical snapshot")
        state = self.root / "state.json"
        original = {"status": "generation_passed", "api": "original-ltx-api", "tasks": {"other_project": {"status": "running"}}}
        core.atomic_json(state, original)
        core.persist_task_state(state, "encoder_alignment", {"status": "audit_only"})
        result = core.small_json(state)
        self.assertEqual(result["status"], original["status"])
        self.assertEqual(result["api"], original["api"])
        self.assertEqual(result["tasks"]["other_project"], original["tasks"]["other_project"])

    def test_h3_wrong_hidden_dimension_refused(self):
        if not hasattr(core, "architecture_policy"):
            self.skipTest("Native H3 policy absent in historical snapshot")
        def header(width):
            return {"model.embed_tokens.weight": {"shape": [3, width]}, "visual.block.weight": {"shape": [2, 2]}}
        with self.assertRaisesRegex(ValueError, "5120"):
            core.architecture_policy(self.root / core.H3_TARGET, self.source, header(5120), header(4096), "qwen3vl_32b")

    def test_rolled_back_registry_not_reported_as_active_success(self):
        if not hasattr(core, "structured_report"):
            self.skipTest("Structured report absent in historical snapshot")
        report = core.structured_report([self.root], [], [], {}, [{"status": "rolled_back", "target": str(self.target)}], self.root)
        self.assertNotIn("completed", report["status"], "A rolled-back transaction is not an active deployment success")


if __name__ == "__main__":
    unittest.main(verbosity=2)
