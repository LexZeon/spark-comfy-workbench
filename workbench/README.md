# Windows creative runtime

The three bundled custom nodes target ComfyUI 0.42. The Windows scripts expect this layout with a loopback listener at 127.0.0.1:8188:

```text
SparkAI/
  ComfyUI/                 # upstream checkout with main.py
    custom_nodes/          # copy the three directories from custom_nodes/
  Creative-Workbench/      # copy the contents of workbench/ here
  envs/creative/           # Windows Python environment with the ComfyUI dependencies and psutil
```

Use `Open-ComfyUI.cmd` from `Creative-Workbench`. The launcher starts the service with an 8 GiB headroom setting and uses the installed gateway to verify the backend process before starting a queue-aware idle-sleep helper. The helper releases its request when the queue is empty. `Stop-ComfyUI.cmd` checks for running jobs and reconfirms the process identity before stopping it. `Backup-LastRun-ComfyWorkflows.ps1` can save up to three submitted frontend graphs under the local workbench. These backups can contain prompts and input references.

`unaligned_gateway` keeps the historical workflow class and route names for compatibility. It checks native conditioning tensor shapes and finite values. Its launcher pins the SHA-256 of the start and stop scripts. Copy script bytes directly from a checkout that honors the included line-ending rules. If a previously running gateway no longer matches the installed hash, stop that service through its owning terminal before switching versions.

The read-only historical observer is optional. To inspect an existing verification run, point `SPARKAI_VERIFICATION_DIR` at its directory. In-progress progress reporting also uses `SPARKAI_VERIFICATION_BUNDLE` to locate the recorded evidence. The live observer identifies the current gateway separately.

`shutdown_after_validation.py` is an independently invoked helper for a historical 12-workflow validation protocol. It requires an explicit `--authorization` record and a matching completed report. Starting the regular workbench does not invoke that helper.

## Dependencies

The nodes integrate with upstream ComfyUI and, for workflow 26, JLC-Flux2-ControlNet. The dynamic adapter validates the reviewed JLC source hashes. Test with the pinned upstream revisions and preserve the source file bytes in the JLC checkout (disable Git line-ending conversion when cloning JLC).

- ComfyUI commit `d07dff4565ea9804277fff8cdfa0c817e08c3d44`. [ComfyUI source](https://github.com/Comfy-Org/ComfyUI/tree/d07dff4565ea9804277fff8cdfa0c817e08c3d44)
- JLC-Flux2-ControlNet commit `3de82c9acb8b10ae58451e129845fbc673ecbf52`, MIT. [JLC source](https://github.com/Damkohler/JLC-Flux2-ControlNet/tree/3de82c9acb8b10ae58451e129845fbc673ecbf52)

## CPU tests

From the repository root, set `COMFYUI_ROOT` to the checked-out ComfyUI path. The dynamic adapter tests default to its `custom_nodes/JLC-Flux2-ControlNet` subdirectory. Set `JLC_ROOT` for a separate checkout. Run each test script in its own Python process. The gateway and adapter tests each create their own stand-in ComfyUI modules.

```powershell
$env:COMFYUI_ROOT = (Resolve-Path ..\SparkAI\ComfyUI).Path
$python = Join-Path (Split-Path $env:COMFYUI_ROOT -Parent) 'envs\creative\Scripts\python.exe'
Get-ChildItem ./runtime-tests/test_*.py | ForEach-Object {
    & $python -B $_.FullName
    if ($LASTEXITCODE -ne 0) { throw "CPU tests failed in $($_.Name)" }
}
```
