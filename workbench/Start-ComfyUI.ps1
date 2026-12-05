param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$taskSparkRoot = Split-Path -Parent $PSScriptRoot
$taskComfyRoot = Join-Path $taskSparkRoot 'ComfyUI'
$taskPython = Join-Path $taskSparkRoot 'envs\creative\Scripts\python.exe'
$taskLogs = Join-Path $taskSparkRoot 'creative-logs'
$taskUrl = 'http://127.0.0.1:8188'
New-Item -ItemType Directory -Path $taskLogs -Force | Out-Null
function Test-ComfyService {
    try {
        $taskStats = Invoke-RestMethod ($taskUrl + '/system_stats') -TimeoutSec 2
        return [bool]$taskStats.system
    } catch { return $false }
}
# Serialize service startup with deployment validation.
$taskStartupMutex = New-Object System.Threading.Mutex($false, 'Local\SparkAI-ComfyUI-8188-Startup-v1')
$taskStartupLockTaken = $false
try {
    try { $taskStartupLockTaken = $taskStartupMutex.WaitOne([TimeSpan]::FromMinutes(5)) }
    catch [System.Threading.AbandonedMutexException] { $taskStartupLockTaken = $true }
    if (!$taskStartupLockTaken) { throw 'Timed out waiting for the ComfyUI startup lock.' }
    if (!(Test-ComfyService)) {
        $taskExisting = Get-NetTCPConnection -LocalPort 8188 -State Listen -ErrorAction SilentlyContinue
        if ($taskExisting) { throw 'Port 8188 is occupied by another service.' }
        # Custom-node banners and Chinese paths must use UTF-8 when logs are redirected.
        $env:PYTHONUTF8 = '1'
        $env:PYTHONIOENCODING = 'utf-8'
        $taskServer = Start-Process -FilePath $taskPython -WorkingDirectory $taskComfyRoot -ArgumentList @('-u','main.py','--listen','127.0.0.1','--port','8188','--disable-auto-launch','--use-pytorch-cross-attention','--vram-headroom','8','--disable-smart-memory') -WindowStyle Hidden -RedirectStandardOutput (Join-Path $taskLogs 'comfy.stdout.log') -RedirectStandardError (Join-Path $taskLogs 'comfy.stderr.log') -PassThru
        $taskServer.Id | Set-Content -LiteralPath (Join-Path $taskLogs 'comfy.pid')
        $taskReady = $false
        for ($taskAttempt = 0; $taskAttempt -lt 300; $taskAttempt++) {
            if (Test-ComfyService) { $taskReady = $true; break }
            if ($taskServer.HasExited) { break }
            Start-Sleep -Seconds 1
        }
        if (!$taskReady) { throw ('ComfyUI did not become ready. See logs: ' + $taskLogs) }
    }
} finally {
    if ($taskStartupLockTaken) { $taskStartupMutex.ReleaseMutex() }
    $taskStartupMutex.Dispose()
}
# Keep only an active Comfy queue awake; this helper exits with the bound backend.
$taskAwakeScript = Join-Path $PSScriptRoot 'comfy_queue_awake.py'
$taskAwakePidFile = Join-Path $taskLogs 'comfy-queue-awake-8188.pid.json'
try {
    $taskResolvedPid = & $taskPython $taskAwakeScript --resolve-server-pid --port 8188
    if ($LASTEXITCODE -ne 0) { throw 'The local Comfy process identity could not be verified.' }
    $taskBackendPid = [int]$taskResolvedPid
    $taskNeedAwake = $true
    if (Test-Path -LiteralPath $taskAwakePidFile) {
        try {
            $taskMeta = Get-Content -LiteralPath $taskAwakePidFile -Raw | ConvertFrom-Json
            $taskAwakeProcess = Get-CimInstance Win32_Process -Filter ('ProcessId=' + [int]$taskMeta.helper_pid) -ErrorAction Stop
            if ($taskMeta.server_pid -eq $taskBackendPid -and $taskAwakeProcess.CommandLine -and $taskAwakeProcess.CommandLine.Contains($taskAwakeScript)) { $taskNeedAwake = $false }
        } catch { $taskNeedAwake = $true }
    }
    if ($taskNeedAwake) {
        Start-Process -FilePath $taskPython -ArgumentList @('-u',('"'+$taskAwakeScript+'"'),'--server-pid',[string]$taskBackendPid,'--port','8188') -WindowStyle Hidden -RedirectStandardOutput (Join-Path $taskLogs 'comfy-queue-awake.stdout.log') -RedirectStandardError (Join-Path $taskLogs 'comfy-queue-awake.stderr.log') | Out-Null
    }
} catch { Write-Warning ('ComfyUI is available; queue awake helper could not start: ' + $_.Exception.Message) }
if (!$NoBrowser) { Start-Process $taskUrl }
Write-Output ('ComfyUI is ready: ' + $taskUrl)

