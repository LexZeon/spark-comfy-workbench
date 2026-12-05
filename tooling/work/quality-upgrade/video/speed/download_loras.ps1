$ErrorActionPreference = 'Stop'
$modelRoot = (Join-Path $env:LOCALAPPDATA 'Programs/SparkAI/ComfyUI/models/loras')
$cacheRoot = (Join-Path $env:LOCALAPPDATA 'Programs/SparkAI/install-cache/wan14b-lightx2v-quality')
$revision = 'ee6f4a40737a995bf5818954cfce6d59443b0f04'
$repo = 'Comfy-Org/Wan_2.2_ComfyUI_Repackaged'
New-Item -ItemType Directory -Path $modelRoot -Force | Out-Null
New-Item -ItemType Directory -Path $cacheRoot -Force | Out-Null
$assets = @(
    @{ Name='wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors'; Bytes=[int64]1226977424; Hash='d176c808d6fc461999b68e321efcb7501b20b8c3797523ed0df14f7d1deff11e' },
    @{ Name='wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors'; Bytes=[int64]1226977424; Hash='024f21de095bc8fad9809ded3e9e49a2e170dcf27075da8145ba7d60d8aab7f9' }
)
$records = @()
foreach ($asset in $assets) {
    $destination = Join-Path $modelRoot $asset.Name
    $part = Join-Path $cacheRoot ($asset.Name + '.part')
    $remotePath = 'split_files/loras/' + $asset.Name
    $url = 'https://huggingface.co/' + $repo + '/resolve/' + $revision + '/' + $remotePath + '?download=true'
    $status = 'downloaded_verified'
    if (Test-Path -LiteralPath $destination) {
        if ((Get-Item -LiteralPath $destination).Length -ne $asset.Bytes) { throw ('Existing file differs in size; preserved: ' + $destination) }
        $hash = (Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($hash -ne $asset.Hash) { throw ('Existing file differs in hash; preserved: ' + $destination) }
        $status = 'verified_existing'
    } else {
        Write-Output ('Downloading ' + $asset.Name + ' (' + $asset.Bytes + ' bytes)')
        & curl.exe --location --fail --silent --show-error --connect-timeout 30 --speed-time 120 --speed-limit 1024 --retry 6 --retry-delay 5 --retry-all-errors --continue-at - --output $part $url
        if ($LASTEXITCODE -ne 0) { throw ('Download failed: ' + $asset.Name) }
        if ((Get-Item -LiteralPath $part).Length -ne $asset.Bytes) { throw ('Downloaded size differs: ' + $asset.Name) }
        $hash = (Get-FileHash -LiteralPath $part -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($hash -ne $asset.Hash) { throw ('SHA256 differs: ' + $asset.Name) }
        if (Test-Path -LiteralPath $destination) { throw ('Destination appeared while downloading; preserving both: ' + $destination) }
        Move-Item -LiteralPath $part -Destination $destination
    }
    $records += [ordered]@{ path=$destination; size=$asset.Bytes; sha256=$hash; repo=$repo; revision=$revision; status=$status; remote_path=$remotePath; url=$url }
    $records | ConvertTo-Json -AsArray -Depth 12 | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'models-manifest.json') -Encoding utf8
    Write-Output ('Verified ' + $asset.Name)
}
Write-Output 'Both official I2V V1 LoRAs complete and SHA256 verified. No GPU tasks submitted.'
