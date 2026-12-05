"""CPU-only regression: every GPU/resource/API call is mocked; no installed asset I/O."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

SOURCE = Path(__file__).resolve().parents[3] / "purge_and_align_encoders.py"
SPEC = importlib.util.spec_from_file_location("encoder_backend_gpu_fixture", SOURCE)
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)
CSV = "0, 2, 2695, 65536, 45, 50\n1, 0, [N/A], [N/A], [N/A], [N/A]\n"


class ResourceGateTests(unittest.TestCase):
    def task(self):
        value = M.Flux2Deploy({}, "C:/fixture", None, "C:/fixture/work")
        value.request = Mock(side_effect=lambda route: {"devices":[{"type":"cuda","index":0}]} if route=="/system_stats" else {"queue_running":[],"queue_pending":[]})
        value.host_resources = Mock(return_value={"cpu_pct":2,"available_ram_bytes":32*1024**3,"commit_headroom_bytes":32*1024**3})
        return value

    def test_selected_numeric_adapter_ignores_na_and_display_contexts(self):
        task = self.task()
        def nvidia(command, **kwargs):
            # A driver may list GUI+Comfy contexts; their mere existence is not active generation.
            return SimpleNamespace(stdout="34208\n23524\n" if "--query-compute-apps=pid" in command else CSV)
        with patch.object(M.flux_subprocess,"run",side_effect=nvidia) as run, patch.object(M.flux_time,"sleep"):
            result = task.idle_gpu()
        self.assertEqual(result["selected_gpu_index"],0)
        self.assertEqual(len(result["numeric_samples"]),3)
        self.assertEqual(result["ignored_adapters"][0]["index"],1)
        self.assertEqual(run.call_count,3)
        self.assertFalse(any("--query-compute-apps=pid" in call.args[0] for call in run.call_args_list))

    def test_selected_na_is_explicitly_deferred(self):
        with self.assertRaises(M.FluxBlocked) as caught: M.Flux2Deploy.selected_gpu_row(CSV,1)
        self.assertEqual(caught.exception.status,"blocked_resources")

    def test_insufficient_host_memory_defers_without_submitting(self):
        task=self.task(); task.host_resources.return_value["available_ram_bytes"]=8*1024**3
        with patch.object(M.flux_subprocess,"run",return_value=SimpleNamespace(stdout=CSV)):
            with self.assertRaises(M.FluxBlocked) as caught: task.idle_gpu()
        self.assertEqual(caught.exception.status,"blocked_busy")
        self.assertFalse(any(call.args[0]=="/prompt" for call in task.request.call_args_list))


if __name__ == "__main__": unittest.main(verbosity=2)
