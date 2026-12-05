<#
.SYNOPSIS
Back up at most three recently executed frontend workflows before shutdown.
.DESCRIPTION
Reads only local ComfyUI history. The JSON workflows are saved as data and never
executed. API jobs without extra_data.extra_pnginfo.workflow are ignored.
This cannot save browser drafts that have never been submitted for execution.
No shutdown, process control, UI edits, model loading or GPU submission occurs.
#>
[CmdletBinding()]
param(
    [ValidateRange(1, 3)]
    [int]$MaxWorkflows = 3,
    [string]$WorkbenchDirectory = $PSScriptRoot
)

$ErrorActionPreference = 'Stop'
$historyUri = 'http://127.0.0.1:8188/history?max_items=50'
$backupDirectory = Join-Path ([IO.Path]::GetFullPath($WorkbenchDirectory)) 'backups\before-shutdown'

function Write-NewUtf8File {
    param([string]$Path, [string]$Text)
    if ([IO.File]::Exists($Path)) { return $false }
    $stream = $null
    $writer = $null
    try {
        $stream = [IO.File]::Open($Path, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::Read)
        $writer = [IO.StreamWriter]::new($stream, [Text.UTF8Encoding]::new($false))
        $writer.Write($Text)
        $writer.Flush()
        return $true
    }
    finally {
        if ($null -ne $writer) { $writer.Dispose() }
        elseif ($null -ne $stream) { $stream.Dispose() }
    }
}

try {
    $history = Invoke-RestMethod -Method Get -Uri $historyUri -TimeoutSec 20
}
catch {
    # Do not print response bodies: they may contain lyrics or prompt content.
    Write-Output 'Saved: 0. ComfyUI history was unavailable; no workflow backup was written.'
    return
}

$candidates = [Collections.Generic.List[object]]::new()
foreach ($entry in $history.PSObject.Properties) {
    $safeGuid = [guid]::Empty
    if (-not [guid]::TryParseExact([string]$entry.Name, 'D', [ref]$safeGuid)) { continue }
    $record = $entry.Value
    $queuedPrompt = @($record.prompt)
    if ($queuedPrompt.Count -lt 4) { continue }
    if ([string]$queuedPrompt[1] -ine $safeGuid.ToString('D')) { continue }
    $extraData = $queuedPrompt[3]
    $workflow = $extraData.extra_pnginfo.workflow
    if ($null -eq $workflow -or $workflow -is [string]) { continue }
    if ($workflow.PSObject.Properties.Name -notcontains 'nodes') { continue }
    if ($workflow.nodes -isnot [array]) { continue }
    $queueNumber = [double]0
    if (-not [double]::TryParse([string]$queuedPrompt[0], [ref]$queueNumber)) { continue }
    $candidates.Add([pscustomobject]@{
        PromptId = $safeGuid.ToString('D')
        QueueNumber = $queueNumber
        Workflow = $workflow
        ExecutionStatus = [string]$record.status.status_str
    })
}

$selected = @($candidates | Sort-Object -Property QueueNumber -Descending | Select-Object -First $MaxWorkflows)
[void][IO.Directory]::CreateDirectory($backupDirectory)
$indexEntries = [Collections.Generic.List[object]]::new()
$savedCount = 0
$existingCount = 0
$failedCount = 0
foreach ($candidate in $selected) {
    # The filename contains only a canonical validated GUID, never prompt text.
    $path = Join-Path $backupDirectory ('Last-used-' + $candidate.PromptId + '.json')
    try {
        if ([IO.File]::Exists($path)) {
            $writeStatus = 'existing_preserved'
            $existingCount++
        }
        else {
            $json = ConvertTo-Json -InputObject $candidate.Workflow -Depth 100 -WarningAction Stop
            $written = Write-NewUtf8File -Path $path -Text $json
            if ($written) { $writeStatus = 'saved'; $savedCount++ }
            else { $writeStatus = 'existing_preserved'; $existingCount++ }
        }
        $indexEntries.Add([pscustomobject]@{
            prompt_id = $candidate.PromptId
            queue_number = $candidate.QueueNumber
            execution_status = $candidate.ExecutionStatus
            file = [IO.Path]::GetFileName($path)
            node_count = @($candidate.Workflow.nodes).Count
            backup_status = $writeStatus
        })
    }
    catch {
        $failedCount++
        # Deliberately omit exception details, input JSON and workflow contents.
    }
}

$timestamp = [DateTime]::UtcNow
$indexPath = Join-Path $backupDirectory ('Last-used-Index-' + $timestamp.ToString('yyyyMMddTHHmmssfffffffZ') + '.json')
$index = [ordered]@{
    saved_at_utc = $timestamp.ToString('o')
    source = $historyUri
    history_limit = 50
    frontend_workflow_limit = $MaxWorkflows
    saved = $savedCount
    existing_preserved = $existingCount
    failed = $failedCount
    limitation = 'Only previously executed frontend workflow graphs are backed up. Unsubmitted browser drafts are not available in server history.'
    workflows = $indexEntries.ToArray()
}
try {
    $indexJson = ConvertTo-Json -InputObject $index -Depth 12 -WarningAction Stop
    [void](Write-NewUtf8File -Path $indexPath -Text $indexJson)
    Write-Output ('Saved: {0}; existing preserved: {1}; failed: {2}.' -f $savedCount, $existingCount, $failedCount)
    Write-Output ('Backups: ' + $backupDirectory)
    Write-Output ('Index: ' + $indexPath)
}
catch {
    Write-Output ('Saved: {0}; existing preserved: {1}; failed: {2}. Index could not be written.' -f $savedCount, $existingCount, $failedCount)
    Write-Output ('Backups: ' + $backupDirectory)
}
