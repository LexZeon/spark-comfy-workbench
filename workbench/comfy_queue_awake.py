"""Temporary Windows idle-sleep request only while a particular Comfy server has work.

No power-plan changes, display request, service, task submission or prompt-content reads.
The workbench launcher passes the actual server process ID; the helper exits with it.
"""
from __future__ import annotations

import argparse
import atexit
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import http.client
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import sys
import threading
import time
import uuid

import psutil

VERSION = 1
COMFY_ROOT = Path(__file__).resolve().parent.parent / "ComfyUI"
WORKBENCH_PYTHON = COMFY_ROOT.parent / "envs/creative/Scripts/python.exe"
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


class StateLog:
    """No heartbeat, prompt IDs, queue entries, response bodies or prompt text."""

    def __init__(self, path: Path):
        self.path = path
        self.last_state = None

    def transition(self, state: str, **fields):
        if state == self.last_state:
            return
        self.last_state = state
        entry = {"utc": datetime.now(timezone.utc).isoformat(), "state": state, **fields}
        text = json.dumps(entry, ensure_ascii=True)
        with self.path.open("a", encoding="utf-8") as log:
            log.write(text + "\n")
        print(text, flush=True)


class SystemAwake:
    """All calls, including atexit/finally cleanup, belong to one OS thread."""

    def __init__(self):
        self.owner_thread = threading.get_ident()
        self.held = False
        self.set_state = ctypes.WinDLL("kernel32").SetThreadExecutionState
        self.set_state.argtypes = [wintypes.DWORD]
        self.set_state.restype = wintypes.DWORD

    def _check_thread(self):
        if threading.get_ident() != self.owner_thread:
            raise RuntimeError("Execution-state cleanup must use the owning thread")

    def hold(self):
        self._check_thread()
        if not self.held:
            if not self.set_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED):
                raise RuntimeError("SetThreadExecutionState could not acquire SystemRequired")
            self.held = True

    def release(self):
        self._check_thread()
        if self.held:
            if not self.set_state(ES_CONTINUOUS):
                raise RuntimeError("SetThreadExecutionState could not release SystemRequired")
            self.held = False


def same_server(process: psutil.Process, expected_create_time: float) -> bool:
    try:
        return process.is_running() and process.create_time() == expected_create_time
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        return False


def get_gateway_status(port: int) -> dict:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1.5)
    try:
        connection.request("GET", "/unaligned_gateway/status",
                           headers={"Accept": "application/json", "Connection": "close"})
        response = connection.getresponse()
        if response.status != 200:
            raise ConnectionError("Native gateway identity unavailable")
        body = response.read(16385)
        if len(body) > 16384:
            raise ValueError("Native gateway identity exceeds expected size")
        payload = json.loads(body)
        if not isinstance(payload, dict):
            raise ValueError("Invalid native gateway identity")
        return payload
    finally:
        connection.close()


def gateway_attests(process: psutil.Process, port: int) -> bool:
    """Confirm the locally installed gateway and its exact workbench process."""
    try:
        created = process.create_time()
        command = process.cmdline()
        if (not command or Path(command[0]).resolve() != WORKBENCH_PYTHON.resolve()
                or Path(process.exe()).resolve() != Path(sys._base_executable).resolve()
                or Path(process.cwd()).resolve() != COMFY_ROOT.resolve()
                or command.count("--port") != 1 or command.count("--listen") != 1):
            return False
        if (command[command.index("--port") + 1] != str(port)
                or command[command.index("--listen") + 1] != "127.0.0.1"
                or not any(argument in {"main.py", str(COMFY_ROOT / "main.py")}
                           for argument in command[1:])):
            return False
        status = get_gateway_status(port)
        source = COMFY_ROOT / "custom_nodes/unaligned_gateway/__init__.py"
        return (type(status.get("pid")) is int and status["pid"] == process.pid
                and status.get("patch_loaded") is True
                and Path(status["comfy_root"]).resolve() == COMFY_ROOT.resolve()
                and status.get("loaded_source_sha256") == hashlib.sha256(source.read_bytes()).hexdigest()
                and same_server(process, created))
    except (OSError, ValueError, KeyError, IndexError, TypeError,
            http.client.HTTPException, psutil.Error):
        return False


def owns_ipv4_listener(process: psutil.Process, port: int) -> bool:
    """Bind the loopback endpoint to the validated PID rather than any reused port."""
    unknown_listener = False
    for connection in process.net_connections(kind="tcp"):
        if (connection.status == psutil.CONN_LISTEN and connection.laddr
                and connection.laddr.port == port
                and connection.laddr.ip in {"127.0.0.1", "0.0.0.0"}):
            return True
        # Some Windows network-table snapshots omit the state and owner PID.
        # Require both this process's unconnected endpoint and the gateway proof.
        if (connection.status == psutil.CONN_NONE and connection.laddr
                and connection.laddr.ip == "127.0.0.1"
                and connection.laddr.port == port and not connection.raddr):
            unknown_listener = True
    return unknown_listener and gateway_attests(process, port)


def resolve_server_pid(port: int) -> int:
    status = get_gateway_status(port)
    pid = status.get("pid")
    if type(pid) is not int or pid <= 0:
        raise RuntimeError("Native gateway did not identify a valid process")
    process = psutil.Process(pid)
    if not gateway_attests(process, port) or not owns_ipv4_listener(process, port):
        raise RuntimeError("Native gateway process identity could not be verified")
    return pid


def decode_queue_count(body: bytes) -> int:
    payload = json.loads(body)
    if not isinstance(payload, dict) or set(payload) != {"exec_info"}:
        raise ValueError("Unexpected queue summary shape")
    info = payload["exec_info"]
    if not isinstance(info, dict) or set(info) != {"queue_remaining"}:
        raise ValueError("Unexpected queue summary fields")
    count = info["queue_remaining"]
    if type(count) is not int or not 0 <= count <= 1000000:
        raise ValueError("Invalid queue count")
    return count


def get_queue_count(port: int) -> int:
    # http.client connects directly: no environment proxy support and no redirect following.
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1.5)
    try:
        connection.request("GET", "/prompt", headers={"Accept": "application/json", "Connection": "close"})
        response = connection.getresponse()
        if response.status != 200:
            raise ConnectionError("Queue summary unavailable")
        body = response.read(4097)
        if len(body) > 4096:
            raise ValueError("Queue summary exceeds expected size")
        return decode_queue_count(body)
    finally:
        connection.close()


class InstanceFile:
    """A separate OS file lock prevents duplicates; the JSON remains readable."""

    def __init__(self, path: Path):
        self.path = path
        self.lock = None
        self.token = uuid.uuid4().hex

    def acquire(self):
        self.lock = self.path.with_suffix(self.path.suffix + ".lock").open("a+b")
        self.lock.seek(0, os.SEEK_END)
        if self.lock.tell() == 0:
            self.lock.write(b"1")
            self.lock.flush()
        self.lock.seek(0)
        try:
            msvcrt.locking(self.lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            self.lock.close()
            self.lock = None
            raise RuntimeError("Another helper owns this port's PID-file lock; no process was stopped") from None

    def write(self, metadata: dict):
        metadata = {**metadata, "instance_token": self.token}
        temp = self.path.with_name(self.path.name + "." + self.token + ".tmp")
        try:
            temp.write_text(json.dumps(metadata, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
            os.replace(temp, self.path)
        finally:
            if temp.exists():
                temp.unlink()

    def close(self):
        if self.lock is None:
            return
        try:
            if self.path.exists():
                try:
                    metadata = json.loads(self.path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    metadata = {}
                if metadata.get("instance_token") == self.token and metadata.get("helper_pid") == os.getpid():
                    self.path.unlink()
        finally:
            self.lock.seek(0)
            msvcrt.locking(self.lock.fileno(), msvcrt.LK_UNLCK, 1)
            self.lock.close()
            self.lock = None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--server-pid", type=int)
    mode.add_argument("--resolve-server-pid", action="store_true")
    parser.add_argument("--port", type=int, default=8188)
    parser.add_argument("--interval", type=float, default=2.0)
    parser.add_argument("--pid-file", type=Path)
    parser.add_argument("--log-file", type=Path)
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("This helper requires native Windows Python")
    if ((args.server_pid is not None and args.server_pid <= 0)
            or not 1 <= args.port <= 65535 or not 0.5 <= args.interval <= 30):
        parser.error("Invalid PID, port or interval")
    if args.resolve_server_pid:
        try:
            print(resolve_server_pid(args.port))
            return 0
        except (OSError, ValueError, RuntimeError, http.client.HTTPException, psutil.Error) as error:
            print(str(error), file=sys.stderr)
            return 1

    spark = Path(__file__).resolve().parent.parent
    pid_file = args.pid_file or spark / "creative-logs" / f"comfy-queue-awake-{args.port}.pid.json"
    log_file = args.log_file or spark / "creative-logs" / f"comfy-queue-awake-{args.port}.log"
    pid_file.parent.mkdir(parents=True, exist_ok=True)
    log_file.parent.mkdir(parents=True, exist_ok=True)
    log = StateLog(log_file)
    instance = InstanceFile(pid_file)
    guard = None
    cleanup = None
    try:
        server = psutil.Process(args.server_pid)
        server_create_time = server.create_time()
        current = psutil.Process(os.getpid())
        # Fail closed for wakefulness if a non-server PID was supplied.
        if not owns_ipv4_listener(server, args.port):
            raise RuntimeError("The supplied PID does not own the expected IPv4 listening port")
        instance.acquire()
        instance.write({"version": VERSION, "helper_pid": current.pid,
                        "helper_create_time": current.create_time(), "helper_executable": current.exe(),
                        "helper_script": str(Path(__file__).resolve()),
                        "server_pid": server.pid, "server_create_time": server_create_time,
                        "server_executable": server.exe(), "host": "127.0.0.1", "port": args.port,
                        "started_utc": datetime.now(timezone.utc).isoformat()})
        guard = SystemAwake()
        cleanup = guard.release
        atexit.register(cleanup)
        log.transition("monitoring", server_pid=server.pid, port=args.port)
        last_poll = time.monotonic()
        while True:
            now = time.monotonic()
            if now - last_poll > 60:
                guard.release()
                log.transition("resumed")
            last_poll = now
            if not same_server(server, server_create_time):
                guard.release()
                log.transition("server_exited", server_pid=server.pid)
                return 0
            try:
                if not owns_ipv4_listener(server, args.port):
                    raise ConnectionError("Expected server listener unavailable")
                count = get_queue_count(args.port)
                if not same_server(server, server_create_time):
                    guard.release()
                    log.transition("server_exited", server_pid=server.pid)
                    return 0
            except (OSError, ValueError, http.client.HTTPException, psutil.Error) as error:
                guard.release()
                log.transition("connection_unavailable", error_type=type(error).__name__)
            else:
                if count:
                    guard.hold()
                    log.transition("active", queue_remaining=count)
                else:
                    guard.release()
                    log.transition("idle")
            time.sleep(args.interval)
    except KeyboardInterrupt:
        log.transition("stopped")
        return 0
    except (OSError, RuntimeError, psutil.Error) as error:
        if guard is not None:
            guard.release()
        log.transition("failed", error_type=type(error).__name__)
        return 1
    finally:
        try:
            if cleanup is not None:
                cleanup()
                atexit.unregister(cleanup)
        finally:
            instance.close()


if __name__ == "__main__":
    raise SystemExit(main())
