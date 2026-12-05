"""Normal shutdown only after saved validation and explicit authorization pass twice.

Default/check-only performs validation and audit logging, without power API calls.
Only --execute requests shutdown after a20-second delay; no forced app closure.
"""
import argparse
import atexit
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import subprocess
import threading
import time

SPARK = Path(__file__).resolve().parent.parent
BENCH = SPARK / "Creative-Workbench"
AUDIT = SPARK / "creative-logs/shutdown-after-validation.audit.jsonl"


def audit(event, **details):
    AUDIT.parent.mkdir(parents=True, exist_ok=True)
    entry = {"utc": datetime.now(timezone.utc).isoformat(), "event": event, **details}
    with AUDIT.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry, ensure_ascii=True) + "\n")
    print(json.dumps(entry, ensure_ascii=True), flush=True)


def queue_empty(port):
    # A closed loopback port can take about2 seconds to report WSAECONNREFUSED
    # on Windows. Keep timeouts as failures, but allow the refusal to arrive.
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        client.request("GET", "/prompt", headers={"Connection": "close"})
        response = client.getresponse()
        if response.status != 200:
            raise RuntimeError("Queue summary HTTP failure")
        body = response.read(4097)
        if len(body) > 4096:
            raise RuntimeError("Queue summary too large")
        payload = json.loads(body)
        info = payload.get("exec_info", {})
        if set(payload) != {"exec_info"} or set(info) != {"queue_remaining"}:
            raise RuntimeError("Unexpected queue summary")
        if type(info["queue_remaining"]) is not int or info["queue_remaining"] != 0:
            raise RuntimeError("Comfy queue is not empty")
        return "empty"
    except ConnectionRefusedError:
        return "server_stopped_connection_refused"
    finally:
        client.close()


def gates(report_path, authorization_path, port):
    report = json.loads(report_path.read_text(encoding="utf-8-sig"))
    auth = json.loads(authorization_path.read_text(encoding="utf-8-sig"))
    if (auth.get("user_request") != "做完关机" or auth.get("force_close_apps") is not False
            or auth.get("action") != "normal Windows shutdown after completion"):
        raise RuntimeError("Required explicit normal-shutdown authorization absent")
    if report.get("status") != "complete" or report.get("quality_default_generations_passed") != 12:
        raise RuntimeError("Final report is not complete with12 validations")
    generations = report.get("generations", [])
    if (len(generations) != 12 or len({g.get("api") for g in generations}) != 12
            or any(g.get("status") != "success" for g in generations)):
        raise RuntimeError("Saved12-generation evidence incomplete")
    for generation in generations:
        if not generation.get("files") or any(not Path(p).is_file() for p in generation["files"]):
            raise RuntimeError("Saved generation output missing")
    model_count = report.get("total_unique_model_assets", 0)
    if type(model_count) is not int or model_count < 37:
        raise RuntimeError("Fewer than37 verified model assets in final report")
    models = json.loads((report_path.parent / "Model-manifest.json").read_text(encoding="utf-8-sig"))
    if len({m["path"].casefold() for m in models}) < 37:
        raise RuntimeError("Saved model manifest has fewer than37 unique paths")
    return {"report": str(report_path), "authorization": str(authorization_path),
            "validations": 12, "models": model_count, "queue": queue_empty(port)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--execute", action="store_true")
    modes.add_argument("--check-only", action="store_true")
    parser.add_argument("--report", type=Path, default=BENCH / "Quality-installation-report.json")
    parser.add_argument("--authorization", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8188)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Invalid loopback port")
    release = None
    try:
        audit("initial_gates_passed", mode="execute" if args.execute else "check_only",
              **gates(args.report, args.authorization, args.port))
        if not args.execute:
            return 0
        owner = threading.get_ident()
        set_state = ctypes.WinDLL("kernel32").SetThreadExecutionState
        set_state.argtypes, set_state.restype = [wintypes.DWORD], wintypes.DWORD
        if not set_state(0x80000001):
            raise RuntimeError("Temporary SystemRequired request failed")
        held = True
        def cleanup():
            nonlocal held
            if held:
                if threading.get_ident() != owner or not set_state(0x80000000):
                    raise RuntimeError("Temporary execution-state cleanup failed")
                held = False
        release = cleanup
        atexit.register(release)
        audit("delay_started", seconds=20, screen_required=False)
        time.sleep(20)
        audit("final_gates_passed", **gates(args.report, args.authorization, args.port))
        command = [str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/shutdown.exe"), "/s", "/t", "0"]
        audit("normal_shutdown_requested", argv=command, force_close_apps=False)
        subprocess.run(command, check=True, shell=False)
        audit("shutdown_command_accepted", normal_shutdown=True)
        return 0
    except (Exception, KeyboardInterrupt) as error:
        audit("aborted", error_type=type(error).__name__, reason=str(error))
        return 1
    finally:
        if release is not None:
            release()
            atexit.unregister(release)


if __name__ == "__main__":
    raise SystemExit(main())
