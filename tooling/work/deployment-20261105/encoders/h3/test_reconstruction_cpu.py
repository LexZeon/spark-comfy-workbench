"""CPU fixtures for byte-preserving payload shifts/patches; no model I/O."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import uuid

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("h3_reconstruction_fixture", HERE / "reconstruct_h3_exact.py")
trial = importlib.util.module_from_spec(spec); spec.loader.exec_module(trial)
_temporary = TemporaryDirectory()
FIXTURES = Path(_temporary.name)


class ReconstructionCPU(unittest.TestCase):
    def files(self):
        folder = FIXTURES / self._testMethodName; folder.mkdir()
        original, stage = folder / "original", folder / "new-stage"
        prefix = b'\x10\x00\x00\x00\x00\x00\x00\x00{ "raw" : 1 }   '
        payload = bytes(range(64)); oldprefix = b"old-prefix"
        original.write_bytes(oldprefix + payload)
        return original, stage, prefix, payload, oldprefix

    def test_exact_header_and_shifted_patch_bytes(self):
        original, stage, prefix, payload, old = self.files()
        changed = payload[:7] + b"PATCHED!" + payload[15:]
        requested = []
        def fetch(first, last):
            requested.append((first, last))
            return io.BytesIO((prefix + changed)[first:last+1])
        before = original.read_bytes()
        result = trial.build_exact_stage(original, stage, prefix, len(old), [{"relative_offsets": [7, 15]}], fetch,
                                         len(prefix)+len(payload), lambda *_: None)
        self.assertEqual(stage.read_bytes(), prefix + changed)
        self.assertEqual(requested, [(len(prefix)+7, len(prefix)+14)])
        self.assertEqual(original.read_bytes(), before)
        self.assertEqual(result["original_input_stat_before"], result["original_input_stat_after"])
        self.assertEqual(result["candidate_patch_network_bytes"], 8)

    def test_existing_stage_cannot_be_truncated(self):
        original, stage, prefix, payload, old = self.files(); stage.write_bytes(b"user existing bytes")
        with self.assertRaises(FileExistsError):
            trial.build_exact_stage(original, stage, prefix, len(old), [], None, len(prefix)+len(payload), lambda *_: None)
        self.assertEqual(stage.read_bytes(), b"user existing bytes")

    def test_truncated_patch_cannot_reach_publish(self):
        original, stage, prefix, payload, old = self.files()
        with self.assertRaisesRegex(ValueError, "truncated"):
            trial.build_exact_stage(original, stage, prefix, len(old), [{"relative_offsets": [7, 15]}], lambda *_: io.BytesIO(b"short"), len(prefix)+len(payload), lambda *_: None)

    def test_source_mutation_cannot_reach_publish(self):
        original, stage, prefix, payload, old = self.files()
        changed = [False]
        def progress(*_):
            if not changed[0]:
                changed[0] = True
                with original.open("ab") as out: out.write(b"changed")
        with self.assertRaisesRegex(ValueError, "size|changed|fit"):
            trial.build_exact_stage(original, stage, prefix, len(old), [], None, len(prefix)+len(payload), progress)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ReconstructionCPU)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    report = {"status": "passed" if result.wasSuccessful() else "failed", "tests_run": result.testsRun,
              "errors": len(result.errors), "failures": len(result.failures), "fixture_directory": str(FIXTURES),
              "public_weight_requests": 0, "gpu_used": False}
    trial.acquire.atomic_json(HERE / "reconstruction-cpu-fixture-report.json", report)
    raise SystemExit(0 if result.wasSuccessful() else 1)
