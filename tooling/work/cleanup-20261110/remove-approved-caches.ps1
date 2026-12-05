[CmdletBinding()]
param([switch]$Execute)

$ErrorActionPreference = 'Stop'
$approvedRoots = @(
    (Join-Path $env:LOCALAPPDATA 'Programs/SparkAI/install-cache'),
    (Join-Path $env:LOCALAPPDATA 'Programs/SparkAI/encoder-pool')
)
$manifestPath = (Join-Path $env:LOCALAPPDATA 'Programs/SparkAI/Creative-Workbench/Model-manifest.json')
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
$protected = @($manifest | ForEach-Object {
    $path = [IO.Path]::GetFullPath($_.path)
    $item = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
    [pscustomobject]@{ path = $path; existed = ($null -ne $item); length = if ($item) {$item.Length} else {$null} }
})

function Assert-ApprovedPath {
    param([string]$Path, [string]$Root)
    $full = [IO.Path]::GetFullPath($Path).TrimEnd('\')
    $base = [IO.Path]::GetFullPath($Root).TrimEnd('\')
    if ($approvedRoots -notcontains $base) { throw "Root is outside the two selected targets: $base" }
    if (-not ($full.Equals($base, [StringComparison]::OrdinalIgnoreCase) -or $full.StartsWith($base+'\', [StringComparison]::OrdinalIgnoreCase))) {
        throw "Path escaped its authorized directory: $full"
    }
    $ancestor = if ([IO.Directory]::Exists($full)) {$full} else {[IO.Path]::GetDirectoryName($full)}
    while ($ancestor -and ($ancestor.Equals($base, [StringComparison]::OrdinalIgnoreCase) -or $ancestor.StartsWith($base+'\', [StringComparison]::OrdinalIgnoreCase))) {
        $entry = Get-Item -LiteralPath $ancestor -Force
        if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Reparse ancestor requires inspection: $ancestor" }
        if ($ancestor.Equals($base, [StringComparison]::OrdinalIgnoreCase)) { break }
        $ancestor = [IO.Path]::GetDirectoryName($ancestor)
    }
    return $full
}

$plans = [Collections.Generic.List[object]]::new()
foreach ($root in $approvedRoots) {
    $absolute = [IO.Path]::GetFullPath($root).TrimEnd('\')
    foreach ($model in $protected) {
        if ($model.path.Equals($absolute, [StringComparison]::OrdinalIgnoreCase) -or $model.path.StartsWith($absolute+'\', [StringComparison]::OrdinalIgnoreCase)) {
            throw "A registered model is inside an approved cache target: $($model.path)"
        }
    }
    if (-not (Test-Path -LiteralPath $absolute)) {
        $plans.Add([pscustomobject]@{root=$absolute;status='already_absent';files=@();directories=@();links=@();logicalBytes=0L})
        continue
    }
    $checked = Assert-ApprovedPath -Path $absolute -Root $absolute
    if (-not [IO.Directory]::Exists($checked)) { throw "Expected a directory: $checked" }
    $pending = [Collections.Generic.Stack[string]]::new()
    $pending.Push($checked)
    $files = [Collections.Generic.List[object]]::new()
    $directories = [Collections.Generic.List[string]]::new()
    $links = [Collections.Generic.List[string]]::new()
    $bytes = 0L
    while ($pending.Count) {
        $directory = $pending.Pop()
        $null = Assert-ApprovedPath -Path $directory -Root $absolute
        $directories.Add($directory)
        foreach ($entry in (Get-ChildItem -LiteralPath $directory -Force)) {
            if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                $links.Add($entry.FullName)
                continue
            }
            if ($entry.PSIsContainer) { $pending.Push($entry.FullName); continue }
            $files.Add([pscustomobject]@{path=$entry.FullName;length=$entry.Length;modifiedTicks=$entry.LastWriteTimeUtc.Ticks})
            $bytes += $entry.Length
        }
    }
    $plans.Add([pscustomobject]@{root=$absolute;status='planned';files=$files.ToArray();directories=$directories.ToArray();links=$links.ToArray();logicalBytes=$bytes})
}

if (-not $Execute) {
    $plans | ForEach-Object {
        [pscustomobject]@{phase='preview';root=$_.root;status=$_.status;files=$_.files.Count;logicalGiB=[Math]::Round($_.logicalBytes/1GB,3);reparsePointsSkipped=$_.links.Count;protectedModels=$protected.Count} | ConvertTo-Json -Compress
    }
    return
}

$freeBefore = (Get-PSDrive -Name C).Free
$results = [Collections.Generic.List[object]]::new()
foreach ($plan in $plans) {
    $deleted = 0
    $deletedBytes = 0L
    $skipped = [Collections.Generic.List[object]]::new()
    foreach ($file in $plan.files) {
        try {
            $full = Assert-ApprovedPath -Path $file.path -Root $plan.root
            $current = Get-Item -LiteralPath $full -Force -ErrorAction SilentlyContinue
            if (-not $current) { continue }
            if ($current.PSIsContainer -or ($current.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $current.Length -ne $file.length -or $current.LastWriteTimeUtc.Ticks -ne $file.modifiedTicks) {
                $skipped.Add([pscustomobject]@{path=$file.path;reason='changed_after_preview'})
                continue
            }
            Remove-Item -LiteralPath $full -Force -ErrorAction Stop
            $deleted++
            $deletedBytes += $file.length
        } catch {
            $skipped.Add([pscustomobject]@{path=$file.path;reason=$_.Exception.Message})
        }
    }
    foreach ($directory in ($plan.directories | Sort-Object Length -Descending)) {
        try {
            if (-not (Test-Path -LiteralPath $directory)) { continue }
            $full = Assert-ApprovedPath -Path $directory -Root $plan.root
            $enumerator = [IO.Directory]::EnumerateFileSystemEntries($full).GetEnumerator()
            try { $empty = -not $enumerator.MoveNext() } finally { $enumerator.Dispose() }
            if ($empty) { Remove-Item -LiteralPath $full -Force -ErrorAction Stop }
        } catch {
            $skipped.Add([pscustomobject]@{path=$directory;reason=$_.Exception.Message})
        }
    }
    $result = [pscustomobject]@{root=$plan.root;deletedFiles=$deleted;deletedLogicalBytes=$deletedBytes;rootRemoved=(-not (Test-Path -LiteralPath $plan.root));skipped=$skipped.ToArray();reparsePointsPreserved=$plan.links}
    $results.Add($result)
    [pscustomobject]@{phase='deleted_authorized_cache';root=$plan.root;files=$deleted;logicalGiB=[Math]::Round($deletedBytes/1GB,3);rootRemoved=$result.rootRemoved;skipped=$skipped.Count} | ConvertTo-Json -Compress
}

$modelChecks = @($protected | ForEach-Object {
    $current = Get-Item -LiteralPath $_.path -Force -ErrorAction SilentlyContinue
    [pscustomobject]@{path=$_.path;existedBefore=$_.existed;existsAfter=($null -ne $current);sameLength=if ($_.existed -and $current) {$current.Length -eq $_.length} else {$null}}
})
$freeAfter = (Get-PSDrive -Name C).Free
$receipt = [ordered]@{status='approved_cache_cleanup_finished';utc=[DateTime]::UtcNow.ToString('o');approvedTargets=$approvedRoots;results=$results.ToArray();protectedModelChecks=$modelChecks;freeBytesBefore=$freeBefore;freeBytesAfter=$freeAfter;netFreeGiB=[Math]::Round(($freeAfter-$freeBefore)/1GB,3);scope='Only numbered items1-6 authorized by user; model deletion list remains read-only';servicesStopped=0}
$receiptPath = Join-Path $PSScriptRoot ('cleanup-result-'+[DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ')+'.json')
$receipt | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $receiptPath -Encoding utf8
if (@($modelChecks | Where-Object {$_.existedBefore -and (-not $_.existsAfter -or -not $_.sameLength)}).Count) {
    throw "Registered-model presence/size changed; inspect receipt $receiptPath"
}
[pscustomobject]@{phase='cleanup_summary';freeGiBBefore=[Math]::Round($freeBefore/1GB,2);freeGiBAfter=[Math]::Round($freeAfter/1GB,2);netFreedGiB=$receipt.netFreeGiB;protectedModels=$modelChecks.Count;receipt=$receiptPath} | ConvertTo-Json -Compress
