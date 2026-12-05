$ErrorActionPreference = 'Stop'
$taskSparkRoot = Split-Path -Parent $PSScriptRoot
$taskPython = Join-Path $taskSparkRoot 'envs\creative\Scripts\python.exe'
$taskLogFile = Join-Path $taskSparkRoot 'creative-logs\comfy.pid'
$taskUrl = 'http://127.0.0.1:8188'
$taskAwakeScript = Join-Path $PSScriptRoot 'comfy_queue_awake.py'
function Get-WorkbenchBackendPid {
    $taskResolvedPid = & $taskPython $taskAwakeScript --resolve-server-pid --port 8188
    if ($LASTEXITCODE -ne 0) { throw 'The local Comfy process identity could not be verified; nothing stopped.' }
    return [int]$taskResolvedPid
}
$taskStartupMutex = New-Object System.Threading.Mutex($false, 'Local\SparkAI-ComfyUI-8188-Startup-v1')
$taskStartupLockTaken = $false
try {
    try { $taskStartupLockTaken = $taskStartupMutex.WaitOne([TimeSpan]::FromMinutes(5)) }
    catch [System.Threading.AbandonedMutexException] { $taskStartupLockTaken = $true }
    if (!$taskStartupLockTaken) { throw 'Timed out waiting for the ComfyUI startup lock; no process stopped.' }
    $taskOwner = Get-NetTCPConnection -LocalPort 8188 -State Listen -ErrorAction SilentlyContinue | Where-Object {$_.LocalAddress -eq '127.0.0.1'} | Select-Object -First 1
    $taskHealthy = $false
    try { $taskHealthy = [bool](Invoke-RestMethod ($taskUrl + '/system_stats') -TimeoutSec 2).system } catch {}
    if ($taskOwner -or $taskHealthy) {
        $taskBackendPid = Get-WorkbenchBackendPid
        $taskProcess = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $taskBackendPid) -ErrorAction Stop
        if (!$taskProcess.CommandLine -or !$taskProcess.CommandLine.Contains($taskPython) -or $taskProcess.CommandLine -notmatch 'main\.py' -or $taskProcess.CommandLine -notmatch '--port 8188') { throw 'Port8188 is not the expected workbench process; nothing stopped.' }
        for ($taskIdleSample = 0; $taskIdleSample -lt 2; $taskIdleSample++) {
            $taskQueue = Invoke-RestMethod ($taskUrl + '/queue') -TimeoutSec 5
            if (@($taskQueue.queue_running).Count -gt 0 -or @($taskQueue.queue_pending).Count -gt 0) { throw 'ComfyUI queue is busy. Existing tasks remain running; stop them in ComfyUI before closing the service.' }
            if ($taskIdleSample -eq 0) { Start-Sleep -Milliseconds 500 }
        }
        $taskCurrentBackendPid = Get-WorkbenchBackendPid
        $taskCurrentProcess = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $taskBackendPid) -ErrorAction Stop
        if ($taskCurrentBackendPid -ne $taskBackendPid -or $taskCurrentProcess.CreationDate -ne $taskProcess.CreationDate) { throw 'Workbench process identity changed; nothing stopped.' }
        $taskQueue = Invoke-RestMethod ($taskUrl + '/queue') -TimeoutSec 5
        if (@($taskQueue.queue_running).Count -gt 0 -or @($taskQueue.queue_pending).Count -gt 0) { throw 'A task entered the queue; service stop cancelled.' }
        Stop-Process -Id $taskBackendPid -ErrorAction Stop
        if (Test-Path -LiteralPath $taskLogFile) { Remove-Item -LiteralPath $taskLogFile }
    }
    Write-Output 'ComfyUI stopped or was already idle and closed. Models remain installed.'
} finally {
    if ($taskStartupLockTaken) { $taskStartupMutex.ReleaseMutex() }
    $taskStartupMutex.Dispose()
}
