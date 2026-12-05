[CmdletBinding()]
param([switch]$Execute, [Parameter(Mandatory)][string[]]$BackupLeafNames)

$ErrorActionPreference = 'Stop'
$comfyRoot = (Join-Path $env:LOCALAPPDATA 'Programs/SparkAI/ComfyUI')
$modelRoot = Join-Path $comfyRoot 'models'
$workflowRoot = Join-Path $comfyRoot 'user\default\workflows\SparkAI'
$workbench = (Join-Path $env:LOCALAPPDATA 'Programs/SparkAI/Creative-Workbench')
$targets = @(
    @{relative='diffusion_models\flux2_dev_fp8mixed.safetensors';bytes=35455599592L},
    @{relative='diffusion_models\minimax_h3_fl2va_pruned_int8_convrot.safetensors';bytes=20970379616L},
    @{relative='text_encoders\qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors';bytes=15687142551L},
    @{relative='vae\minimax_h3_video_vae_int8_convrot.safetensors';bytes=2811065184L}
)
$expected = @{
    'qwen3vl_32b_minimax_h3_bf16.safetensors' = 51506295256L
    'mistral_3_small_flux2_bf16.safetensors' = 35584897447L
    'gemma_3_12B_it.safetensors' = 24379468890L
}
if ($BackupLeafNames.Count -ne 3) { throw 'Supply one rollback file per encoder' }
$seen = @{}
foreach ($leaf in $BackupLeafNames) {
    if ($leaf -notmatch '^\.(.+)\.backup-[a-fA-F0-9]{32}$') { throw 'Invalid rollback filename' }
    $source = $Matches[1]
    if (-not $expected.ContainsKey($source) -or $seen.ContainsKey($source)) { throw 'Unexpected rollback source' }
    $seen[$source] = $true
    $targets += @{relative=(Join-Path 'text_encoders' $leaf);bytes=$expected[$source]}
}
$retiredNames = @(
    '05-文字生成有声视频（H3）.json',
    '06-有声视频草稿（H3）.json',
    '09-图片变有声视频（H3）.json',
    '11-高质量写实图片（FLUX2Dev）.json'
)
$aceNames = @(
    '04-纯音乐与配乐（ACE）.json',
    '07-歌词生成中文歌曲（ACE）.json',
    '13-高质量中文歌曲（ACE-XL）.json',
    '14-高质量纯音乐（ACE-XL）.json',
    '20-高质量歌曲（MiniMaxMusic3）.json'
)
$preservedModels = @(
    'checkpoints\ace_step_1.5_turbo_aio.safetensors',
    'diffusion_models\acestep_v1.5_xl_sft_bf16.safetensors',
    'text_encoders\qwen_0.6b_ace15.safetensors',
    'text_encoders\qwen_4b_ace15.safetensors',
    'vae\ace_1.5_vae.safetensors',
    'diffusion_models\flux2-dev.safetensors',
    'text_encoders\mistral_3_small_flux2_bf16.safetensors',
    'text_encoders\qwen3vl_32b_minimax_h3_bf16.safetensors',
    'text_encoders\gemma_3_12B_it.safetensors',
    'vae\flux2-vae.safetensors',
    'diffusion_models\minimax_h3_fl2va_pruned_bf16.safetensors',
    'diffusion_models\minimax_h3_ref2va_pruned_bf16.safetensors',
    'vae\minimax_h3_video_vae_fp16.safetensors',
    'vae\minimax_h3_audio_vae_fp32.safetensors',
    'loras\minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors'
)

function Check-ModelPath([string]$relative) {
    $full = [IO.Path]::GetFullPath((Join-Path $modelRoot $relative))
    if (-not $full.StartsWith($modelRoot+'\', [StringComparison]::OrdinalIgnoreCase)) {throw 'Model target escaped its approved root'}
    $parent = [IO.Path]::GetDirectoryName($full)
    while ($parent.Length -ge $comfyRoot.Length) {
        $directory = Get-Item -LiteralPath $parent -Force
        if ($directory.Attributes -band [IO.FileAttributes]::ReparsePoint) {throw "Reparse ancestor requires inspection: $parent"}
        if ($parent.Equals($comfyRoot,[StringComparison]::OrdinalIgnoreCase)) {break}
        $parent = [IO.Path]::GetDirectoryName($parent)
    }
    $item = Get-Item -LiteralPath $full -Force
    if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {throw "Expected an ordinary model file: $full"}
    return $item
}

$modelSnapshots = @($preservedModels | ForEach-Object {
    $item = Check-ModelPath $_
    [pscustomobject]@{path=$item.FullName;length=$item.Length;modifiedTicks=$item.LastWriteTimeUtc.Ticks}
})
$aceSnapshots = @($aceNames | ForEach-Object {
    $path = Join-Path $workflowRoot $_
    [pscustomobject]@{path=$path;sha256=(Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()}
})
$planned = @($targets | ForEach-Object {
    $item = Check-ModelPath $_.relative
    if ($item.Length -ne $_.bytes) {throw "Target size changed: $($item.FullName)"}
    [pscustomobject]@{path=$item.FullName;length=$item.Length;modifiedTicks=$item.LastWriteTimeUtc.Ticks}
})
$workflowSnapshots = @($retiredNames | ForEach-Object {
    $path = Join-Path $workflowRoot $_
    [pscustomobject]@{path=$path;filename=$_;sha256=(Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()}
})
if (-not $Execute) {
    [pscustomobject]@{phase='model_retirement_preview';files=$planned.Count;GiB=[Math]::Round(($planned | Measure-Object length -Sum).Sum/1GB,3);workflowsToArchive=$retiredNames;preservedMusicWorkflows=$aceNames;protectedModels=$modelSnapshots.Count} | ConvertTo-Json -Depth 4
    return
}

$tag = [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ')+'-'+[guid]::NewGuid().ToString('N').Substring(0,8)
$backup = [IO.Path]::GetFullPath((Join-Path $workbench ('backups\model-retirement-'+$tag)))
if (-not $backup.StartsWith($workbench+'\backups\',[StringComparison]::OrdinalIgnoreCase)) {throw 'Invalid archive root'}
New-Item -ItemType Directory -Path $backup | Out-Null
$archiveWorkflows = Join-Path $backup 'workflows'
New-Item -ItemType Directory -Path $archiveWorkflows | Out-Null
Copy-Item -LiteralPath (Join-Path $workbench 'Model-manifest.json') -Destination (Join-Path $backup 'Model-manifest.before.json')
foreach ($workflow in $workflowSnapshots) {
    $destination = Join-Path $archiveWorkflows $workflow.filename
    Copy-Item -LiteralPath $workflow.path -Destination $destination
    if ((Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash.ToLowerInvariant() -ne $workflow.sha256) {throw 'Workflow archive differs'}
}
$freeBefore = (Get-PSDrive -Name C).Free
$deleted = [Collections.Generic.List[object]]::new()
$failures = [Collections.Generic.List[object]]::new()
foreach ($target in $planned) {
    try {
        $relative = $target.path.Substring($modelRoot.Length+1)
        $current = Check-ModelPath $relative
        if ($current.Length -ne $target.length -or $current.LastWriteTimeUtc.Ticks -ne $target.modifiedTicks) {throw 'Target changed after preflight'}
        Remove-Item -LiteralPath $current.FullName -Force -ErrorAction Stop
        $deleted.Add($target)
        [pscustomobject]@{phase='authorized_model_deleted';file=$current.Name;GiB=[Math]::Round($target.length/1GB,3)} | ConvertTo-Json -Compress
    } catch {
        $failures.Add([pscustomobject]@{path=$target.path;reason=$_.Exception.Message})
    }
}
$archived = [Collections.Generic.List[object]]::new()
if ($deleted.Count -eq $planned.Count) {
    foreach ($workflow in $workflowSnapshots) {
        if ((Get-FileHash -LiteralPath $workflow.path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $workflow.sha256) {throw 'A workflow changed during retirement; its archived copy was preserved'}
        Remove-Item -LiteralPath $workflow.path -Force
        $archived.Add([pscustomobject]@{filename=$workflow.filename;sha256=$workflow.sha256;archive=(Join-Path $archiveWorkflows $workflow.filename)})
    }
}
foreach ($model in $modelSnapshots) {
    $current = Get-Item -LiteralPath $model.path -Force
    if ($current.Length -ne $model.length -or $current.LastWriteTimeUtc.Ticks -ne $model.modifiedTicks) {throw "Protected model changed: $($model.path)"}
}
foreach ($workflow in $aceSnapshots) {
    if ((Get-FileHash -LiteralPath $workflow.path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $workflow.sha256) {throw 'Protected music workflow changed'}
}
$freeAfter = (Get-PSDrive -Name C).Free
$receipt = [ordered]@{status=if($failures.Count){'partial_requires_followup'}else{'selected_models_deleted_workflows_archived'};utc=[DateTime]::UtcNow.ToString('o');deleted=$deleted.ToArray();failures=$failures.ToArray();archivedWorkflows=$archived.ToArray();backupDirectory=$backup;protectedModels=$modelSnapshots;musicWorkflows=$aceSnapshots;freeGiBBefore=$freeBefore/1GB;freeGiBAfter=$freeAfter/1GB;netFreedGiB=($freeAfter-$freeBefore)/1GB;GPU_submissions=0;servicesStopped=0}
$receipt | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'model-retirement-files.json') -Encoding utf8
[pscustomobject]@{phase=$receipt.status;deletedFiles=$deleted.Count;archivedWorkflows=$archived.Count;failures=$failures.Count;freeGiB=[Math]::Round($freeAfter/1GB,2);netFreedGiB=[Math]::Round(($freeAfter-$freeBefore)/1GB,2);backup=$backup} | ConvertTo-Json -Compress
if ($failures.Count) {exit 1}
