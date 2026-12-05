# Read-only observer. No process control, model writes, or success flags.
$ErrorActionPreference='Stop'
$taskRoot=$env:SPARKAI_VERIFICATION_DIR
if (!$taskRoot) { throw 'Set SPARKAI_VERIFICATION_DIR to the directory holding the saved verification state.' }
$taskState=Get-Content -LiteralPath (Join-Path $taskRoot 'phase2-state.json') -Raw | ConvertFrom-Json
if ($taskState.phases.finalize.status -eq 'generation_passed') {
 [pscustomobject]@{phase='generation_passed';report=$taskState.phases.finalize.report;metadata=$taskState.phases.finalize.metadata} | ConvertTo-Json -Depth 5 -Compress
 return
}
$taskLockPath=Join-Path $taskRoot 'phase2-entry.lock'
if (-not (Test-Path -LiteralPath $taskLockPath)) {
 [pscustomobject]@{phase='no_coordinator_lock_no_completion';complete=$false} | ConvertTo-Json -Compress
 return
}
$taskLock=Get-Content -LiteralPath $taskLockPath -Raw | ConvertFrom-Json
$taskProcess=Get-CimInstance Win32_Process -Filter "ProcessId=$($taskLock.pid)"
if (-not $taskProcess -or $taskProcess.CommandLine -notlike '*purge_and_align_encoders.py*' -or $taskProcess.CommandLine -notlike '*--phase finalize*') {
 [pscustomobject]@{phase='owner_missing_or_not_verifier';pid=$taskLock.pid;complete=$false} | ConvertTo-Json -Compress
 return
}
if (!$env:SPARKAI_VERIFICATION_BUNDLE) { throw 'Set SPARKAI_VERIFICATION_BUNDLE to the evidence bundle for this run.' }
$taskBundle=Get-Content -LiteralPath $env:SPARKAI_VERIFICATION_BUNDLE -Raw | ConvertFrom-Json
$taskPlan=[Collections.Generic.List[object]]::new()
$taskSeen=[Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
foreach ($taskAsset in $taskBundle.assets.PSObject.Properties) {
 foreach ($taskRow in @($taskAsset.Value,$taskAsset.Value.source,$taskAsset.Value.original_backup)) {
  if ($taskRow -and $taskSeen.Add([string]$taskRow.path)) {$taskPlan.Add($taskRow)}
 }
}
$taskFound=$false
foreach ($taskChild in (Get-CimInstance Win32_Process -Filter "ParentProcessId=$($taskLock.pid)")) {
 if ($taskChild.Name -eq 'pwsh.exe' -and $taskChild.CommandLine -like '*sparkai-sha256-*' -and $taskChild.CommandLine -match '-LiteralPath\s+(.+)$') {
  $taskTarget=$Matches[1].Trim('"')
  $taskCount=0
  $taskBytes=0L
  foreach ($taskRow in $taskPlan) {
   if ([string]::Equals([string]$taskRow.path,$taskTarget,[StringComparison]::OrdinalIgnoreCase)) {break}
   $taskCount++
   $taskBytes+=[long]$taskRow.size
  }
  if ($taskCount -eq $taskPlan.Count) {throw 'Native SHA target is outside the expected asset plan'}
  [pscustomobject]@{phase='serial_full_SHA_progress_not_completion';completedFiles=$taskCount;totalFiles=$taskPlan.Count;completedGiB=[math]::Round($taskBytes/1GB,2);currentAsset=[IO.Path]::GetFileName($taskTarget);checkedAtUtc=[DateTime]::UtcNow.ToString('o')} | ConvertTo-Json -Compress
  $taskFound=$true
 }
}
if (-not $taskFound) {[pscustomobject]@{phase='verifier_alive_between_native_checks';pid=$taskLock.pid;complete=$false} | ConvertTo-Json -Compress}
if ($env:SPARKAI_VERIFICATION_STDERR) {
 Get-Item -LiteralPath $env:SPARKAI_VERIFICATION_STDERR | Select-Object @{Name='errorLogBytes';Expression={$_.Length}} | ConvertTo-Json -Compress
}
