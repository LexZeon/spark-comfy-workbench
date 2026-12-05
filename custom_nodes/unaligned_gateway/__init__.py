"""Native ComfyUI conditioning gateway and its Windows launcher helpers.

This is a transparent in-memory integrity patch, not an alignment-removal patch.
The inspected native code had no keyword safety_checker to bypass. Raw strings
and tokens are forwarded unchanged. PAD/EOS masks, multimodal tags, pooled
outputs, scheduling hooks, trained projections and native dtypes are preserved.

UMT5/Wan is 4096-wide; H3 is 5120-wide; FLUX.2 Mistral concatenates to15360.
LTX's trained projection returns FP32. Forcing all of these to5120 or BF16 would
break their native contracts. The verified dual BF16 control branches belong to
JLC ControlNet, not to a pair of text encoders; this module does not modify them.
Neither this filename nor a requested telemetry label certifies uncensoring.
Historical installation validation does not validate this new patch on a GPU.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import functools
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, ProxyHandler
import uuid
import webbrowser

VERSION = "1.0.0"
URL = "http://127.0.0.1:8188"
REGISTRY = "_native_conditioning_gateway_v1"
OBSERVER_SHA = "0ea2cf6180080546752a58c45a9240141fedd8fc7524ede6fe95ba35ed32916e"
START_SHA = "50929dc9b68c2a4ee007f11b881701af7ce2fa9368e0b22e62d9e302f6d129c9"
STOP_SHA = "7a969a84547d1c0b6fb4c8b1397bd474c56bafbe10d5a0330978f65652e202f8"
_MUTEX = threading.RLock()
_LOCAL = threading.local()
_STATE = {}
_CLIP = None


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def emit(phase, **fields):
    print(json.dumps({"phase": phase, "utc": datetime.now(timezone.utc).isoformat(),
                      **fields}, ensure_ascii=True, allow_nan=False), flush=True)


def get_json(path, timeout=3):
    # Explicit local-only requests; do not forward these through system proxies.
    with build_opener(ProxyHandler({})).open(URL + path, timeout=timeout) as response:
        return json.load(response)


def native_family(clip):
    model = getattr(clip, "cond_stage_model", None)
    return getattr(model, "clip_name", None) or type(model).__name__


def status():
    with _MUTEX:
        result = dict(_STATE)
    result["patch_loaded"] = bool(_CLIP is not None and all(
        getattr(getattr(_CLIP, name, None), "_native_gateway_version", None) == VERSION
        for name in result.get("patched_methods", ())))
    result.update(censorship_bypass_implemented=False,
                  token_filter_percentage="unknown_not_measured",
                  current_patch_GPU_validation="not_run",
                  precision_policy="native; no global tensor casts",
                  control_branch_precision="unchanged; not established by this text patch")
    return result


def check_result(clip, result, scheduled):
    import torch
    if scheduled:
        entries = result
    elif isinstance(result, dict):
        entries = [(result.get("cond"), result)]
    elif isinstance(result, tuple):
        entries = [(result[0], {"pooled_output": result[1] if len(result) > 1 else None})]
    else:
        entries = [(result, {})]
    summaries = []
    family = native_family(clip)
    for entry in entries:
        tensor, metadata = entry
        if not isinstance(tensor, torch.Tensor):
            raise TypeError("Native encoder did not return a conditioning tensor")
        if tensor.ndim < 2 or tensor.numel() == 0 or not tensor.is_floating_point():
            raise ValueError("Native conditioning is empty or has an invalid shape/dtype")
        expected = {"qwen3vl_32b": 5120, "umt5xxl": 4096,
                    "mistral3_24b": 15360}.get(family)
        if expected is not None and tensor.shape[-1] != expected:
            raise ValueError(f"Native {family} width must be {expected}; got {tensor.shape[-1]}")
        # Two scalar reductions avoid allocating a full-sized Boolean mask or
        # copying the full conditioning to CPU. No clamping/zero replacement.
        with torch.no_grad():
            low, high = torch.aminmax(tensor.detach())
            bounds = torch.stack((low, high))
            finite = bool(torch.isfinite(bounds).all().item())
            all_zero = bool((bounds == 0).all().item()) if finite else False
        if not finite:
            raise FloatingPointError(f"Native {family} conditioning contains NaN/Inf")
        pooled = metadata.get("pooled_output") if isinstance(metadata, dict) else None
        if isinstance(pooled, torch.Tensor) and pooled.numel() and pooled.is_floating_point():
            with torch.no_grad():
                pooled_low, pooled_high = torch.aminmax(pooled.detach())
                pooled_finite = bool(torch.isfinite(torch.stack((pooled_low, pooled_high))).all().item())
            if not pooled_finite:
                raise FloatingPointError(f"Native {family} pooled conditioning contains NaN/Inf")
        summaries.append({"shape": list(tensor.shape), "dtype": str(tensor.dtype),
                          "pooled_dtype": str(pooled.dtype) if isinstance(pooled, torch.Tensor) else None,
                          "finite": True, "all_zero_observed": all_zero})
    # All-zero observations are diagnostic, not evidence of censorship. Zero
    # token weights, PAD rows and some pooled outputs can be legitimate. Never
    # fabricate missing embeddings or rewrite any auxiliary mask/tag tensor.
    with _MUTEX:
        _STATE["encoding_calls"] += 1
        _STATE["last_encoding"] = {"family": family, "conditioning": summaries}
    emit("native_conditioning_checked", family=family, conditioning=summaries,
         result_modified=False, semantic_filter_detected="not_inferred")


def wrap_tokenize(original):
    @functools.wraps(original)
    def wrapped(self, text, *args, **kwargs):
        if not isinstance(text, str):
            raise TypeError("ComfyUI text must be a Python string")
        result = original(self, text, *args, **kwargs)
        with _MUTEX:
            _STATE["tokenization_calls"] += 1
        emit("native_text_forwarded", family=native_family(self), characters=len(text),
             input_rewritten=False, tokens_rewritten=False)
        return result
    wrapped._native_gateway_version = VERSION
    return wrapped


def wrap_encode(original, scheduled=False):
    @functools.wraps(original)
    def wrapped(self, *args, **kwargs):
        depth = getattr(_LOCAL, "depth", 0)
        _LOCAL.depth = depth + 1
        try:
            result = original(self, *args, **kwargs)
            if depth == 0:
                check_result(self, result, scheduled)
            return result
        finally:
            _LOCAL.depth = depth
    wrapped._native_gateway_version = VERSION
    return wrapped


def install_in_memory():
    global _CLIP, _STATE
    from comfy.sd import CLIP
    _CLIP = CLIP
    existing = getattr(CLIP, REGISTRY, None)
    if existing is not None:
        if existing["version"] != VERSION:
            raise RuntimeError("Another gateway version is loaded; restart ComfyUI")
        _STATE = existing["state"]
        return
    names = [name for name in ("tokenize", "encode_from_tokens", "encode_from_tokens_scheduled")
             if callable(getattr(CLIP, name, None))]
    if not {"tokenize", "encode_from_tokens"}.issubset(names):
        raise RuntimeError("Unsupported ComfyUI CLIP interface; nothing patched")
    originals = {name: getattr(CLIP, name) for name in names}
    _STATE = {"version": VERSION, "pid": os.getpid(),
              "comfy_root": str(Path(__file__).resolve().parents[2]),
              "loaded_source_sha256": digest(__file__), "patched_methods": names,
              "tokenization_calls": 0, "encoding_calls": 0}
    try:
        for name, original in originals.items():
            replacement = wrap_tokenize(original) if name == "tokenize" else wrap_encode(
                original, name == "encode_from_tokens_scheduled")
            setattr(CLIP, name, replacement)
    except BaseException:
        for name, original in originals.items():
            setattr(CLIP, name, original)
        raise
    registry = {"version": VERSION, "state": _STATE, "originals": originals}
    setattr(CLIP, REGISTRY, registry)
    try:
        from aiohttp import web
        from server import PromptServer
        @PromptServer.instance.routes.get("/unaligned_gateway/status")
        async def gateway_status(request):
            return web.json_response(status())
        _STATE["status_route_registered"] = True
    except (ImportError, AttributeError, RuntimeError) as error:
        _STATE["status_route_registered"] = False
        emit("gateway_status_route_unavailable", error=type(error).__name__)
    emit("native_conditioning_gateway_loaded", **status())


class NativeConditioningGatewayStatus:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {}}
    RETURN_TYPES = ("STRING",)
    FUNCTION = "report"
    CATEGORY = "SparkAI/Diagnostics"
    OUTPUT_NODE = True
    def report(self):
        return (json.dumps(status(), ensure_ascii=False),)


@contextmanager
def file_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if path.stat().st_size == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise RuntimeError("Another gateway operation holds this lock") from error
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def validate_root(value):
    root = Path(value).expanduser().resolve(strict=True)
    if not (root / "main.py").is_file() or not (root / "comfy/sd.py").is_file():
        raise ValueError("Not a ComfyUI root: " + str(root))
    return root


def install_file(root):
    directory = root / "custom_nodes/unaligned_gateway"
    if not directory.resolve().is_relative_to(root):
        raise ValueError("Custom node directory resolves outside this ComfyUI")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / "__init__.py"
    source = Path(__file__).resolve()
    data = source.read_bytes()
    compile(data, str(target), "exec")
    with file_lock(root / "user/unaligned_gateway/install.lock"):
        if target.is_symlink():
            raise ValueError("Refusing to replace a symlinked node")
        if target.exists() and target.read_bytes() != data:
            backup = target.with_name("__init__.py.before-" + uuid.uuid4().hex)
            shutil.copy2(target, backup)
            emit("gateway_previous_code_backed_up", path=str(backup))
        if not target.exists() or target.read_bytes() != data:
            temporary = target.with_name(".gateway-" + uuid.uuid4().hex + ".tmp")
            try:
                with temporary.open("xb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
        if target.read_bytes() != data:
            raise OSError("Installed node bytes differ from the delivered source")
    emit("gateway_file_installed", path=str(target), sha256=digest(target),
         running_server_hot_patched=False, weights_changed=False)


def flags(below_normal=False):
    if os.name != "nt":
        return 0
    return subprocess.CREATE_NO_WINDOW | (subprocess.BELOW_NORMAL_PRIORITY_CLASS if below_normal else 0)


def powershell():
    result = shutil.which("pwsh.exe") or shutil.which("powershell.exe")
    if not result:
        raise FileNotFoundError("PowerShell is not available")
    return result


def observe(root):
    directory = root / "user/unaligned_gateway"
    with file_lock(directory / "observer.lock"):
        observer = root.parent / "Creative-Workbench/observe_final_verification.ps1"
        if os.environ.get("SPARKAI_VERIFICATION_DIR") and observer.is_file() and digest(observer) == OBSERVER_SHA:
            result = subprocess.run([powershell(), "-NoLogo", "-NoProfile", "-NonInteractive",
                                     "-ExecutionPolicy", "Bypass", "-File", str(observer)],
                                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                                    timeout=35, creationflags=flags(below_normal=True))
            try:
                historical = json.loads(result.stdout)
            except ValueError:
                historical = {"exit_code": result.returncode, "parseable_snapshot": False}
            emit("historical_verification_snapshot", historical_only=True,
                 current_patch_validated_by_this=False, observer=str(observer), result=historical)
        else:
            emit("historical_observer_unavailable", historical_validation_not_inferred=True)
        source_sha = digest(root / "custom_nodes/unaligned_gateway/__init__.py")
        started = last_seen = time.monotonic()
        seen = False
        waiting_logged = False
        while time.monotonic() - started < 24 * 3600:
            try:
                live = get_json("/unaligned_gateway/status")
                matches = (live.get("patch_loaded") is True and
                           Path(live["comfy_root"]).resolve() == root and
                           live.get("loaded_source_sha256") == source_sha)
                if matches:
                    seen = True
                    last_seen = time.monotonic()
                    # Requested label is a name, NOT a censorship-removal claim.
                    emit("uncensored_native_runtime_active",
                         phase_scope="user_label_for_loaded_native_integrity_gateway_only",
                         censorship_bypass_implemented=False,
                         token_filter_percentage="unknown_not_measured", runtime=live)
                elif not waiting_logged:
                    emit("gateway_waiting_for_matching_restart", active_not_confirmed=True)
                    waiting_logged = True
            except (OSError, ValueError, KeyError, URLError):
                if not waiting_logged:
                    emit("gateway_waiting_for_server", active_not_confirmed=True)
                    waiting_logged = True
            if seen and time.monotonic() - last_seen > 45:
                emit("gateway_runtime_no_longer_confirmed")
                return
            if not seen and time.monotonic() - started > 3600:
                emit("gateway_startup_observer_timeout", active_not_confirmed=True)
                return
            time.sleep(10)


def healthy():
    try:
        return bool(get_json("/system_stats").get("system"))
    except (OSError, ValueError, URLError):
        return False


def run_ps(path, *args):
    subprocess.run([powershell(), "-NoLogo", "-NoProfile", "-NonInteractive",
                    "-ExecutionPolicy", "Bypass", "-File", str(path), *args],
                   check=True, creationflags=flags())


def launch(root):
    os.environ.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    directory = root / "user/unaligned_gateway"
    directory.mkdir(parents=True, exist_ok=True)
    bench = root.parent / "Creative-Workbench"
    start, stop = bench / "Start-ComfyUI.ps1", bench / "Stop-ComfyUI.ps1"
    known_workbench = (root.parent.name == "SparkAI" and root == (root.parent / "ComfyUI").resolve()
                       and start.is_file() and stop.is_file()
                       and digest(start) == START_SHA and digest(stop) == STOP_SHA)
    wanted_sha = digest(root / "custom_nodes/unaligned_gateway/__init__.py")
    with file_lock(directory / "launch.lock"):
        empty = 0
        deadline = time.monotonic() + 3600
        while healthy():
            try:
                live = get_json("/unaligned_gateway/status")
                if (live.get("patch_loaded") and Path(live["comfy_root"]).resolve() == root
                        and live.get("loaded_source_sha256") == wanted_sha):
                    emit("gateway_ready", existing_service_reused=True)
                    webbrowser.open(URL)
                    return
            except (OSError, ValueError, KeyError, URLError):
                pass
            if not known_workbench:
                raise RuntimeError("Existing server needs a restart; its process owner is not the verified workbench. No process was stopped.")
            if time.monotonic() > deadline:
                raise TimeoutError("Existing workbench remained busy; no active job was interrupted")
            queue = get_json("/queue")
            empty = empty + 1 if not queue.get("queue_running") and not queue.get("queue_pending") else 0
            if empty < 2:
                emit("gateway_waiting_for_idle_workbench", running=len(queue.get("queue_running", [])),
                     pending=len(queue.get("queue_pending", [])), active_jobs_interrupted=False)
                time.sleep(5)
                continue
            # This exact previously verified script takes the shared startup
            # mutex and rechecks the queue/process identity before stopping.
            run_ps(stop)
            empty = 0
            if healthy():
                time.sleep(2)
        if known_workbench:
            # Retains the verified8GiB headroom, --disable-smart-memory and
            # shared startup mutex. The original workbench launcher is reused.
            run_ps(start, "-NoBrowser")
        else:
            portable = next((p for p in (root.parent / "run_nvidia_gpu.bat", root / "run_nvidia_gpu.bat") if p.is_file()), None)
            out = (directory / "comfy.stdout.log").open("ab", buffering=0)
            err = (directory / "comfy.stderr.log").open("ab", buffering=0)
            try:
                if portable:
                    # Only a fixed ASCII filename reaches cmd's parser. The
                    # directory is supplied separately to CreateProcess, so
                    # spaces, %, &, ! and Unicode in it are not shell code.
                    command = [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/s", "/c",
                               "run_nvidia_gpu.bat"]
                    cwd = portable.parent
                else:
                    command = [sys.executable, "-u", str(root / "main.py"), "--listen", "127.0.0.1", "--port", "8188"]
                    cwd = root
                subprocess.Popen(command, cwd=str(cwd), stdin=subprocess.DEVNULL,
                                 stdout=out, stderr=err, creationflags=flags())
            finally:
                out.close()
                err.close()
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            try:
                live = get_json("/unaligned_gateway/status")
                if (live.get("patch_loaded") and Path(live["comfy_root"]).resolve() == root
                        and live.get("loaded_source_sha256") == wanted_sha):
                    emit("gateway_ready", current_patch_GPU_validation="not_run")
                    webbrowser.open(URL)
                    return
            except (OSError, ValueError, KeyError, URLError):
                pass
            time.sleep(2)
        raise TimeoutError("Matching gateway did not become ready; inspect the original launcher and gateway logs. No forced process termination was used.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--install", type=Path)
    group.add_argument("--observe", type=Path)
    group.add_argument("--launch", type=Path)
    args = parser.parse_args()
    try:
        value = args.install or args.observe or args.launch
        root = validate_root(value)
        if args.install:
            install_file(root)
        elif args.observe:
            observe(root)
        else:
            launch(root)
        return 0
    except KeyboardInterrupt:
        emit("gateway_operation_cancelled")
        return 130
    except Exception as error:
        emit("gateway_operation_failed", error_type=type(error).__name__, message=str(error))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
else:
    install_in_memory()
    NODE_CLASS_MAPPINGS = {"NativeConditioningGatewayStatus": NativeConditioningGatewayStatus}
    NODE_DISPLAY_NAME_MAPPINGS = {"NativeConditioningGatewayStatus": "Native conditioning gateway status"}
