"""CPU-only regression checks for Windows Comfy listener identity fallback."""
from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch


REPO = Path(__file__).resolve().parents[1]
HELPER = REPO / 'workbench/comfy_queue_awake.py'
spec = importlib.util.spec_from_file_location("comfy_queue_awake_under_test", HELPER)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


class ListenerIdentityTests(unittest.TestCase):
    def setUp(self):
        root_patch = patch.object(helper, "COMFY_ROOT", REPO)
        root_patch.start()
        self.addCleanup(root_patch.stop)
        self.process = Mock()
        self.process.pid = 492
        self.process.create_time.return_value = 1234.0
        self.process.is_running.return_value = True
        self.process.exe.return_value = sys._base_executable
        self.process.cwd.return_value = str(helper.COMFY_ROOT)
        self.command = [str(helper.WORKBENCH_PYTHON), "-u", "main.py", "--listen", "127.0.0.1", "--port", "8188"]
        self.process.cmdline.return_value = self.command[:]
        source = helper.COMFY_ROOT / "custom_nodes/unaligned_gateway/__init__.py"
        self.status = {
            "pid": self.process.pid,
            "patch_loaded": True,
            "comfy_root": str(helper.COMFY_ROOT),
            "loaded_source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        }
        self.status_patch = patch.object(helper, "get_gateway_status", return_value=self.status)
        self.status_mock = self.status_patch.start()
        self.addCleanup(self.status_patch.stop)
        self.process.net_connections.return_value = [self.connection(helper.psutil.CONN_NONE)]

    @staticmethod
    def connection(state, host="127.0.0.1", port=8188, remote=()):
        return SimpleNamespace(status=state, laddr=SimpleNamespace(ip=host, port=port), raddr=remote)

    def test_native_process_and_source_are_attested(self):
        self.assertTrue(helper.gateway_attests(self.process, 8188))

    def test_gateway_rejects_wrong_pid_root_hash_and_patch_state(self):
        cases = {"pid": 999, "comfy_root": str(helper.COMFY_ROOT.parent / "OtherComfy"),
                 "loaded_source_sha256": "0" * 64, "patch_loaded": False}
        for key, value in cases.items():
            with self.subTest(field=key):
                changed = dict(self.status)
                changed[key] = value
                self.status_mock.return_value = changed
                self.assertFalse(helper.gateway_attests(self.process, 8188))

    def test_gateway_rejects_wrong_command_cwd_and_executable(self):
        for replacement in (
            ["C:/unrelated/python.exe", *self.command[1:]],
            [str(helper.WORKBENCH_PYTHON), "-u", "other.py", *self.command[3:]],
            [*self.command[:-1], "8189"],
            [*self.command, "--port", "8188"],
            [str(helper.WORKBENCH_PYTHON), "main.py", "--listen", "0.0.0.0", "--port", "8188"],
        ):
            with self.subTest(command=replacement):
                self.process.cmdline.return_value = replacement
                self.assertFalse(helper.gateway_attests(self.process, 8188))
        self.process.cmdline.return_value = self.command
        self.process.cwd.return_value = str(helper.COMFY_ROOT.parent)
        self.assertFalse(helper.gateway_attests(self.process, 8188))
        self.process.cwd.return_value = str(helper.COMFY_ROOT)
        self.process.exe.return_value = "C:/unrelated/python.exe"
        self.assertFalse(helper.gateway_attests(self.process, 8188))

    def test_gateway_rejects_process_reuse(self):
        self.process.create_time.side_effect = [1234.0, 5678.0]
        self.assertFalse(helper.gateway_attests(self.process, 8188))

    def test_gateway_rejects_stopped_process(self):
        self.process.is_running.return_value = False
        self.assertFalse(helper.gateway_attests(self.process, 8188))

    def test_unknown_state_requires_positive_attestation(self):
        self.assertTrue(helper.owns_ipv4_listener(self.process, 8188))
        with patch.object(helper, "gateway_attests", return_value=False):
            self.assertFalse(helper.owns_ipv4_listener(self.process, 8188))

    def test_unknown_state_requires_unconnected_loopback_endpoint(self):
        rows = [
            self.connection(helper.psutil.CONN_ESTABLISHED),
            self.connection(helper.psutil.CONN_NONE, host="0.0.0.0"),
            self.connection(helper.psutil.CONN_NONE, port=8189),
            self.connection(helper.psutil.CONN_NONE, remote=("127.0.0.1", 34567)),
        ]
        for row in rows:
            with self.subTest(row=row):
                self.process.net_connections.return_value = [row]
                self.assertFalse(helper.owns_ipv4_listener(self.process, 8188))

    def test_original_strict_listener_path_is_preserved(self):
        for host in ("127.0.0.1", "0.0.0.0"):
            with self.subTest(host=host):
                self.process.net_connections.return_value = [self.connection(helper.psutil.CONN_LISTEN, host=host)]
                with patch.object(helper, "gateway_attests", side_effect=AssertionError("Strict listener needs no fallback")):
                    self.assertTrue(helper.owns_ipv4_listener(self.process, 8188))

    def test_resolver_returns_only_attested_live_process(self):
        with patch.object(helper.psutil, "Process", return_value=self.process) as process_factory:
            self.assertEqual(helper.resolve_server_pid(8188), 492)
            process_factory.assert_called_once_with(492)

    def test_resolver_rejects_invalid_pids(self):
        for value in (0, -1, True, "492", None):
            with self.subTest(pid=value):
                self.status_mock.return_value = {**self.status, "pid": value}
                with self.assertRaises(RuntimeError):
                    helper.resolve_server_pid(8188)

    def test_resolver_rejects_failed_attestation_or_absent_listener(self):
        with patch.object(helper.psutil, "Process", return_value=self.process):
            with patch.object(helper, "gateway_attests", return_value=False):
                with self.assertRaises(RuntimeError):
                    helper.resolve_server_pid(8188)
            self.process.net_connections.return_value = []
            with self.assertRaises(RuntimeError):
                helper.resolve_server_pid(8188)


if __name__ == "__main__":
    unittest.main(verbosity=2)
