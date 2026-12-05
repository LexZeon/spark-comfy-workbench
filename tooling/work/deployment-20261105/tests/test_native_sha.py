"""Synthetic CPU-only SHA dispatch/TOCTOU fixtures; never scans installed assets."""
import hashlib
import importlib.util
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

SOURCE = Path(__file__).resolve().parents[3] / "purge_and_align_encoders.py"
SPEC = importlib.util.spec_from_file_location("native_sha_fixture_subject", SOURCE)
CORE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CORE)


class NativeShaTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="native-sha-fixture-", dir=Path(__file__).parent)
        self.folder = Path(self.temporary.name)
        self.source = self.folder / "encoder [literal]';.weights"
        self.payload = b"synthetic encoder bytes only\x00\xff" * 128
        self.source.write_bytes(self.payload)
        self.expected = hashlib.sha256(self.payload).hexdigest()

    def tearDown(self): self.temporary.cleanup()

    def test_full_large_dispatch_and_backend_identity(self):
        with patch.object(CORE,"NATIVE_SHA_MIN_BYTES",1), patch.object(CORE,"_on_windows",return_value=True), patch.object(CORE,"_native_full_sha256",return_value=self.expected) as native, patch.object(CORE.shutil,"which",return_value="mock-pwsh"):
            self.assertEqual(CORE.sha256(self.source),self.expected)
            self.assertEqual(CORE.sha256_backend_name(self.source),"windows-pwsh-dotnet")
        native.assert_called_once_with(self.source,len(self.payload))

    def test_small_and_range_hashes_stay_python(self):
        with patch.object(CORE,"_on_windows",return_value=True), patch.object(CORE,"_native_full_sha256",side_effect=AssertionError("must not dispatch")):
            self.assertEqual(CORE.sha256(self.source),self.expected)
            with patch.object(CORE,"NATIVE_SHA_MIN_BYTES",1):
                self.assertEqual(CORE.sha256(self.source,start=3,count=17),hashlib.sha256(self.payload[3:20]).hexdigest())
                self.assertEqual(CORE.sha256(self.source,start=3),hashlib.sha256(self.payload[3:]).hexdigest())

    def test_missing_pwsh_uses_complete_python_fallback(self):
        with patch.object(CORE,"NATIVE_SHA_MIN_BYTES",1), patch.object(CORE,"_on_windows",return_value=True), patch.object(CORE.shutil,"which",return_value=None), patch.object(CORE.subprocess,"run",side_effect=AssertionError("no process may launch")):
            self.assertEqual(CORE.sha256(self.source),self.expected)

    def test_constant_script_and_literal_argument_cleanup(self):
        created=[]
        def launch(command,**kwargs):
            script=Path(command[command.index("-File")+1]); created.append(script)
            self.assertEqual(script.parent.resolve(),Path(tempfile.gettempdir()).resolve())
            self.assertEqual(script.read_text(encoding="utf-8-sig"),CORE.NATIVE_SHA_SCRIPT)
            self.assertNotIn(str(self.source),script.read_text(encoding="utf-8-sig"))
            self.assertEqual(command[-2:],["-LiteralPath",str(CORE.absolute(self.source))])
            return SimpleNamespace(stdout=self.expected+"\n")
        with patch.object(CORE,"NATIVE_SHA_MIN_BYTES",1), patch.object(CORE,"_on_windows",return_value=True), patch.object(CORE.shutil,"which",return_value="mock-pwsh"), patch.object(CORE.subprocess,"run",side_effect=launch):
            self.assertEqual(CORE.sha256(self.source),self.expected)
        self.assertTrue(created)
        self.assertTrue(all(not path.exists() for path in created))

    def test_bad_native_output_is_rejected_and_temp_removed(self):
        created=[]
        def launch(command,**kwargs):
            created.append(Path(command[command.index("-File")+1])); return SimpleNamespace(stdout="not a full digest")
        with patch.object(CORE,"NATIVE_SHA_MIN_BYTES",1), patch.object(CORE,"_on_windows",return_value=True), patch.object(CORE.shutil,"which",return_value="mock-pwsh"), patch.object(CORE.subprocess,"run",side_effect=launch):
            with self.assertRaisesRegex(ValueError,"Invalid native SHA256"): CORE.sha256(self.source)
        self.assertTrue(all(not path.exists() for path in created))

    def test_file_stat_change_is_rejected(self):
        def mutate(path,size):
            previous=path.stat(); os.utime(path,ns=(previous.st_atime_ns,previous.st_mtime_ns+1_000_000_000)); return self.expected
        with patch.object(CORE,"NATIVE_SHA_MIN_BYTES",1), patch.object(CORE,"_on_windows",return_value=True), patch.object(CORE,"_native_full_sha256",side_effect=mutate):
            with self.assertRaisesRegex(RuntimeError,"File changed"): CORE.sha256(self.source)

    def test_large_fsync_copy_hashes_after_copy_without_python_stream_hash(self):
        destination=self.folder/"copy.weights"
        with patch.object(CORE,"NATIVE_SHA_MIN_BYTES",1), patch.object(CORE,"_on_windows",return_value=True), patch.object(CORE,"_native_full_sha256",return_value=self.expected) as native, patch.object(CORE.hashlib,"sha256",side_effect=AssertionError("no stream Python hashing")):
            CORE.fsync_copy(self.source,destination,self.expected)
        self.assertEqual(destination.read_bytes(),self.payload)
        native.assert_called_once_with(destination,len(self.payload))

    def test_flux_sha_calls_host_and_preserves_signature_cache(self):
        host=Mock(return_value=self.expected)
        deploy=CORE.Flux2Deploy({"sha256":host},self.folder,None,self.folder/"work")
        self.assertEqual(deploy.sha(self.source),self.expected)
        self.assertEqual(deploy.sha(self.source),self.expected)
        self.assertEqual(host.call_count,1)
        old=self.source.stat(); os.utime(self.source,ns=(old.st_atime_ns,old.st_mtime_ns+1_000_000_000))
        self.assertEqual(deploy.sha(self.source),self.expected)
        self.assertEqual(host.call_count,2)


if __name__ == "__main__": unittest.main(verbosity=2)
