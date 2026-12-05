"""CPU-only transaction/range-resume fixtures. No public model requests."""
import argparse
import hashlib
import http.server
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
import uuid

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("h3_acquisition_fixture", HERE / "acquire_h3_heretic.py")
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
_temporary = TemporaryDirectory()
FIXTURES = Path(_temporary.name)


class Progress:
    def update(self, count=0, **_): pass


class CPUAcquisitionTests(unittest.TestCase):
    def folder(self):
        path = FIXTURES / self._testMethodName
        path.mkdir(exist_ok=False)
        return path

    @staticmethod
    def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()

    def test_verified_create_is_atomic_and_reuses_inode(self):
        folder = self.folder(); stage = folder / "stage"; target = folder / "target"
        stage.write_bytes(b"known BF16 fixture payload")
        module.publish_verified(stage, target, stage.stat().st_size, self.digest(stage), self.digest)
        self.assertTrue(stage.samefile(target))

    def test_bad_hash_cannot_publish(self):
        folder = self.folder(); stage = folder / "stage"; target = folder / "target"
        stage.write_bytes(b"corrupt staged fixture")
        with self.assertRaises(ValueError): module.publish_verified(stage, target, stage.stat().st_size, "0" * 64, self.digest)
        self.assertFalse(target.exists()); self.assertTrue(stage.exists())

    def test_existing_path_cannot_be_replaced(self):
        folder = self.folder(); stage = folder / "stage"; target = folder / "target"
        stage.write_bytes(b"new"); target.write_bytes(b"old")
        with self.assertRaises(FileExistsError): module.publish_verified(stage, target, 3, self.digest(stage), self.digest)
        self.assertEqual(target.read_bytes(), b"old"); self.assertEqual(stage.read_bytes(), b"new")

    def test_hardlinked_assembly_cannot_be_truncated(self):
        folder = self.folder(); original = folder / "protected"; assembled = folder / "payload.assembled"
        original.write_bytes(b"protected hardlink bytes")
        module.os.link(original, assembled)
        with self.assertRaisesRegex(ValueError, "truncate"):
            module.assembly_rebuild_allowed(assembled)
        self.assertEqual(original.read_bytes(), b"protected hardlink bytes")

    def test_existing_symlink_referent_is_immutable(self):
        folder = self.folder(); stage = folder / "stage"; target = folder / "target"; old = folder / "old"
        stage.write_bytes(b"new"); old.write_bytes(b"protected old blob")
        try: target.symlink_to(old)
        except OSError as error: self.skipTest(str(error))
        with self.assertRaises(FileExistsError): module.publish_verified(stage, target, 3, self.digest(stage), self.digest)
        self.assertEqual(old.read_bytes(), b"protected old blob"); self.assertTrue(target.is_symlink())

    def test_stage_symlink_is_refused(self):
        folder = self.folder(); actual = folder / "actual"; stage = folder / "stage"; target = folder / "target"
        actual.write_bytes(b"new")
        try: stage.symlink_to(actual)
        except OSError as error: self.skipTest(str(error))
        with self.assertRaises(ValueError): module.publish_verified(stage, target, 3, self.digest(actual), self.digest)
        self.assertFalse(target.exists())

    def test_mutation_during_hash_cannot_publish(self):
        folder = self.folder(); stage = folder / "stage"; target = folder / "target"
        stage.write_bytes(b"new"); expected = self.digest(stage)
        def mutating_sha(path):
            path.write_bytes(b"changed size")
            return expected
        with self.assertRaises(ValueError): module.publish_verified(stage, target, 3, expected, mutating_sha)
        self.assertFalse(target.exists())

    def test_http_resume_and_ignored_range_rejection(self):
        folder = self.folder(); payload = bytes(range(256)) * 256; seen = []
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_GET(self):
                if self.path == "/ignored":
                    self.send_response(200); self.send_header("Content-Length", str(len(payload))); self.end_headers(); self.wfile.write(payload); return
                value = self.headers.get("Range"); seen.append(value)
                first, last = map(int, value.removeprefix("bytes=").split("-"))
                self.send_response(206); self.send_header("Content-Range", f"bytes {first}-{last}/{len(payload)}")
                self.send_header("Content-Length", str(last-first+1)); self.end_headers(); self.wfile.write(payload[first:last+1])
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        try:
            partial = folder / "00000000000000.downloading"; partial.write_bytes(payload[:113])
            url = f"http://127.0.0.1:{server.server_address[1]}"
            result = module.download_chunk(url + "/range", 0, len(payload)-1, len(payload), folder, Progress())
            self.assertEqual(result.read_bytes(), payload); self.assertEqual(seen, [f"bytes=113-{len(payload)-1}"])
            self.assertFalse(partial.exists())
            with self.assertRaises(ValueError): module.range_bytes(url + "/ignored", 0, 7, len(payload))
        finally: server.shutdown(); server.server_close(); thread.join(timeout=3)

    def test_wrong_reviewed_core_sha_blocks_before_import_or_model_io(self):
        self.folder()
        args = argparse.Namespace(expected_core_sha256="0" * 64, native_sha_receipt="unused.json")
        with self.assertRaisesRegex(ValueError, "Core changed"): module.execute(args, {})


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(CPUAcquisitionTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    report = {"status": "passed" if result.wasSuccessful() else "failed", "tests_run": result.testsRun,
              "errors": len(result.errors), "failures": len(result.failures), "skipped": len(result.skipped),
              "fixture_directory": str(FIXTURES), "public_weight_downloads": 0, "gpu_used": False,
              "cases": [x.id().rsplit(".", 1)[-1] for x in unittest.defaultTestLoader.loadTestsFromTestCase(CPUAcquisitionTests)]}
    module.atomic_json(HERE / "cpu-fixture-report.json", report)
    raise SystemExit(0 if result.wasSuccessful() else 1)
