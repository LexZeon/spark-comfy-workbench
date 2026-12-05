"""Run one local quality validation with conservative monitoring and no hardware changes."""
from pathlib import Path
import argparse
import atexit
import ctypes
import json
import os
import subprocess
import time
import requests
import psutil

class PerformanceInfo(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong)] + [(name, ctypes.c_size_t) for name in
        ("CommitTotal", "CommitLimit", "CommitPeak", "PhysicalTotal", "PhysicalAvailable", "SystemCache", "KernelTotal", "KernelPaged", "KernelNonpaged", "PageSize")] + [(name, ctypes.c_ulong) for name in ("HandleCount", "ProcessCount", "ThreadCount")]

def commit_reading():
    if os.name != "nt":
        return {}
    info = PerformanceInfo()
    info.cb = ctypes.sizeof(info)
    if not ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(info), info.cb):
        return {}
    scale = info.PageSize / 1024**3
    return {"commit_used_GiB": round(info.CommitTotal*scale, 2),
            "commit_limit_GiB": round(info.CommitLimit*scale, 2),
            "commit_headroom_GiB": round((info.CommitLimit-info.CommitTotal)*scale, 2)}

parser = argparse.ArgumentParser()
parser.add_argument("prompt", type=Path)
parser.add_argument("--timeout", type=int, default=5400)
parser.add_argument("--max-temp", type=float, default=82)
parser.add_argument("--min-thermal-margin", type=float, default=7,
                    help="Stop if the driver's GPU T.Limit margin stays below this value")
parser.add_argument("--enqueue", action="store_true", help="Join the existing serial queue without unloading an active job")
parser.add_argument("--queue-wait", type=int, default=1800)
args = parser.parse_args()
if os.name == "nt":
    set_execution_state = ctypes.WinDLL("kernel32", use_last_error=True).SetThreadExecutionState
    set_execution_state.argtypes = [ctypes.c_ulong]
    set_execution_state.restype = ctypes.c_ulong
    if not set_execution_state(0x80000000 | 0x1):
        raise RuntimeError("Temporary system execution request was not accepted")
    atexit.register(set_execution_state, 0x80000000)
base = "http://127.0.0.1:8188"
session = requests.Session()
graph = json.loads(args.prompt.read_text(encoding="utf-8-sig"))
if "prompt" in graph:
    graph = graph["prompt"]

def queue_state():
    return session.get(base + "/queue", timeout=15).json()

if not args.enqueue:
    wait_until = time.monotonic() + args.queue_wait
    while True:
        queue = queue_state()
        if not queue.get("queue_running") and not queue.get("queue_pending"):
            break
        if time.monotonic() > wait_until:
            raise RuntimeError("User queue remained busy; no validation job submitted.")
        time.sleep(5)
    session.post(base + "/free", json={"unload_models": True, "free_memory": True}, timeout=15).raise_for_status()
    time.sleep(2)
submitted_at_ms = time.time() * 1000
response = session.post(base + "/prompt", json={"prompt": graph, "client_id": "SparkAI-quality-validation"}, timeout=60)
if not response.ok:
    print(response.text, flush=True)
response.raise_for_status()
ticket = response.json()
assert not ticket.get("node_errors"), ticket
prompt_id = ticket["prompt_id"]
print(json.dumps(ticket), flush=True)
started = time.monotonic()
readings = []
hot_samples = 0
low_memory_samples = 0
low_commit_samples = 0
telemetry_path = args.prompt.with_suffix(".telemetry.json")
last_progress = 0.0
active_elapsed = 0.0
last_poll = started
monitor_pauses = []
while active_elapsed < args.timeout:
    now = time.monotonic()
    interval = now - last_poll
    if interval > 60:
        monitor_pauses.append({"after_elapsed_seconds": round(last_poll-started, 1), "gap_seconds": round(interval, 1)})
        print(json.dumps({"monitor_resumed_after_pause_seconds": round(interval, 1), "prompt_id": prompt_id}), flush=True)
        interval = 5.0
        if os.name == "nt":
            set_execution_state(0x80000000 | 0x1)
    active_elapsed += interval
    last_poll = now
    history = session.get(base + "/history/" + prompt_id, timeout=30).json()
    if prompt_id in history:
        result = history[prompt_id]
        args.prompt.with_suffix(".result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        active_readings = [r for r in readings if r.get("own_running", True)]
        elapsed = time.monotonic() - started
        engine_times = {name: payload["timestamp"] for name, payload in result.get("status", {}).get("messages", [])
                        if name in {"execution_start", "execution_success"} and "timestamp" in payload}
        if args.enqueue and "execution_start" in engine_times and "execution_success" in engine_times:
            elapsed = (engine_times["execution_success"]-engine_times["execution_start"])/1000
        summary = {"prompt_id": prompt_id, "elapsed_seconds": round(elapsed, 2),
                   "software_max_temperature_C": args.max_temp,
                   "software_min_thermal_margin_C": args.min_thermal_margin,
                   "minimum_gpu_thermal_margin_C": min((r["gpu_thermal_margin_C"] for r in active_readings if "gpu_thermal_margin_C" in r), default=None),
                   "max_temperature_C": max((r.get("temperature_C", 0) for r in active_readings), default=None),
                   "max_gpu_memory_MiB": max((r.get("gpu_memory_MiB", 0) for r in active_readings), default=None),
                   "minimum_available_ram_GiB": min((r["available_ram_GiB"] for r in active_readings), default=None),
                   "minimum_commit_headroom_GiB": min((r["commit_headroom_GiB"] for r in active_readings if "commit_headroom_GiB" in r), default=None),
                   "monitor_active_elapsed_seconds": round(active_elapsed, 2),
                   "monitor_pauses": monitor_pauses,
                   "readings": readings}
        if args.enqueue:
            summary["queue_wait_seconds"] = round(max(0, (engine_times.get("execution_start", submitted_at_ms)-submitted_at_ms)/1000), 2)
        telemetry_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        status_summary = {key: result.get("status", {}).get(key) for key in ("status_str", "completed")}
        status_summary["errors"] = [{key: details.get(key) for key in ("node_id", "node_type", "exception_type", "exception_message")}
                                    for name, details in result.get("status", {}).get("messages", []) if name == "execution_error"]
        print(json.dumps({"status": status_summary, "outputs": result.get("outputs"), "telemetry": {k:v for k,v in summary.items() if k != "readings"}}, ensure_ascii=False), flush=True)
        if result.get("status", {}).get("status_str") != "success":
            raise SystemExit(1)
        break
    queue = queue_state()
    own_running = any(len(job) > 1 and job[1] == prompt_id for job in queue.get("queue_running", []))
    reading = {"elapsed_seconds": round(time.monotonic()-started, 1), "active_elapsed_seconds": round(active_elapsed, 1), "own_running": own_running,
               "available_ram_GiB": round(psutil.virtual_memory().available / 1024**3, 2)}
    reading.update(commit_reading())
    if own_running:
        sample = subprocess.run(["nvidia-smi", "--id=0", "--query-gpu=temperature.gpu,temperature.gpu.tlimit,memory.used,utilization.gpu,clocks_event_reasons.sw_thermal_slowdown", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=15)
        if sample.returncode == 0:
            try:
                fields = [x.strip() for x in sample.stdout.strip().split(",")]
                temperature, memory, utilization = float(fields[0]), float(fields[2]), float(fields[3])
                reading.update(temperature_C=temperature, gpu_memory_MiB=memory, gpu_utilization_percent=utilization)
                if fields[1] != "[N/A]" and fields[1] != "N/A":
                    reading["gpu_thermal_margin_C"] = float(fields[1])
                reading["gpu_software_thermal_slowdown"] = fields[4]
            except ValueError:
                pass
        hot = (reading.get("temperature_C", 0) >= args.max_temp
               or reading.get("gpu_thermal_margin_C", 1000) < args.min_thermal_margin
               or reading.get("gpu_software_thermal_slowdown") == "Active")
        hot_samples = hot_samples + 1 if hot else 0
        low_memory_samples = low_memory_samples + 1 if reading["available_ram_GiB"] < 2 else 0
        low_commit_samples = low_commit_samples + 1 if reading.get("commit_headroom_GiB", 1000) < 4 else 0
        if hot_samples >= 3 or low_memory_samples >= 2 or low_commit_samples >= 2:
            session.post(base + "/interrupt", json={"prompt_id": prompt_id}, timeout=15).raise_for_status()
            readings.append(reading)
            reasons = []
            if hot_samples >= 3:
                reasons.append("three_consecutive_temperature_or_margin_or_thermal_slowdown_samples")
            if low_memory_samples >= 2:
                reasons.append("two_consecutive_available_RAM_samples_below_2_GiB")
            if low_commit_samples >= 2:
                reasons.append("two_consecutive_commit_headroom_samples_below_4_GiB")
            telemetry_path.write_text(json.dumps({
                "prompt_id": prompt_id, "guard_interrupted": True,
                "software_max_temperature_C": args.max_temp,
                "software_min_thermal_margin_C": args.min_thermal_margin,
                "guard_debounce_samples": {"thermal": 3, "available_RAM": 2, "commit": 2},
                "guard_reasons": reasons,
                "consecutive_samples_at_interrupt": {"thermal": hot_samples, "available_RAM": low_memory_samples, "commit": low_commit_samples},
                "monitor_active_elapsed_seconds": round(active_elapsed, 2),
                "monitor_pauses": monitor_pauses, "readings": readings,
            }, indent=2), encoding="utf-8")
            raise RuntimeError("Validation stopped by conservative temperature/memory guard; hardware settings were not changed.")
    readings.append(reading)
    if time.monotonic() - last_progress > 45:
        print(json.dumps({"quality_validation": args.prompt.stem, "running": own_running, **reading}), flush=True)
        last_progress = time.monotonic()
    time.sleep(5)
else:
    session.post(base + "/queue", json={"delete": [prompt_id]}, timeout=15).raise_for_status()
    session.post(base + "/interrupt", json={"prompt_id": prompt_id}, timeout=15).raise_for_status()
    telemetry_path.write_text(json.dumps({"prompt_id": prompt_id, "timed_out": True, "monitor_active_elapsed_seconds": active_elapsed, "monitor_pauses": monitor_pauses, "readings": readings}, indent=2), encoding="utf-8")
    raise TimeoutError(f"This validation job was stopped after its timeout: {prompt_id}")
