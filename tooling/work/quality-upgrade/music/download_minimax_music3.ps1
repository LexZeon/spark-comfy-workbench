$ErrorActionPreference = 'Stop'
$modelRoot = (Join-Path $env:LOCALAPPDATA 'Programs/SparkAI/ComfyUI/models')
$cacheRoot = (Join-Path $env:LOCALAPPDATA 'Programs/SparkAI/install-cache/music3-quality')
$revision = '9e364ccd290a401561091fb441ed19cd7de92550'
New-Item -ItemType Directory -Path $cacheRoot -Force | Out-Null
$assets = @(
    @{ Remote='vae/minimax_music3_dav.safetensors'; Folder='vae'; Name='minimax_music3_dav.safetensors'; Bytes=[int64]216696128; Hash='2a32155b769be01445fcc2a8663b910fc9e1751e18dc1c3ec528064512d9ef0c' },
    @{ Remote='diffusion_models/minimax_music3_dit_fp16.safetensors'; Folder='diffusion_models'; Name='minimax_music3_dit_fp16.safetensors'; Bytes=[int64]4914197682; Hash='45494a2b6b69af115902ff28eaf54118d19067aa54da01000f3e3efce7ba0e34' },
    @{ Remote='text_encoders/minimax_music3_text_encoder_bf16.safetensors'; Folder='text_encoders'; Name='minimax_music3_text_encoder_bf16.safetensors'; Bytes=[int64]18472478038; Hash='9805d045978ce917cd1e6327b5cd8b85df1a46e4c69b61c9acf3eb29891c3958' }
)
$records = @()
foreach ($asset in $assets) {
    $destDir = Join-Path $modelRoot $asset.Folder
    New-Item -ItemType Directory -Path $destDir -Force | Out-Null
    $destination = Join-Path $destDir $asset.Name
    $part = Join-Path $cacheRoot ($asset.Name + '.part')
    $url = 'https://huggingface.co/Comfy-Org/MiniMax-Music-3/resolve/' + $revision + '/' + $asset.Remote + '?download=true'
    $reused = $false
    if (Test-Path -LiteralPath $destination) {
        $existing = Get-Item -LiteralPath $destination
        if ($existing.Length -ne $asset.Bytes) { throw ('Existing file differs in size; preserving it: ' + $destination) }
        $hash = (Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($hash -ne $asset.Hash) { throw ('Existing file differs in hash; preserving it: ' + $destination) }
        $reused = $true
    } else {
        Write-Output ('Downloading ' + $asset.Name + ' (' + $asset.Bytes + ' bytes)')
        & curl.exe --location --fail --silent --show-error --connect-timeout 30 --speed-time 120 --speed-limit 1024 --retry 6 --retry-delay 5 --retry-all-errors --continue-at - --output $part $url
        if ($LASTEXITCODE -ne 0) { throw ('Download failed: ' + $asset.Name) }
        $downloaded = Get-Item -LiteralPath $part
        if ($downloaded.Length -ne $asset.Bytes) { throw ('Downloaded size differs: ' + $asset.Name) }
        $hash = (Get-FileHash -LiteralPath $part -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($hash -ne $asset.Hash) { throw ('SHA256 differs: ' + $asset.Name) }
        if (Test-Path -LiteralPath $destination) { throw ('Destination appeared while downloading; preserving both: ' + $destination) }
        Move-Item -LiteralPath $part -Destination $destination
    }
    $records += [ordered]@{ file=$asset.Name; path=$destination; bytes=$asset.Bytes; sha256=$hash; verified=$true; reused=$reused; source=$url }
    [ordered]@{ repository='Comfy-Org/MiniMax-Music-3'; revision=$revision; status='downloading'; original_license='https://huggingface.co/MiniMaxAI/MiniMax-Music3/blob/main/LICENSE'; completed_assets=$records } | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'minimax_music3_manifest.json') -Encoding utf8
    Write-Output ('Verified ' + $asset.Name)
}
[ordered]@{ repository='Comfy-Org/MiniMax-Music-3'; revision=$revision; status='complete'; original_license='https://huggingface.co/MiniMaxAI/MiniMax-Music3/blob/main/LICENSE'; completed_assets=$records } | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'minimax_music3_manifest.json') -Encoding utf8
Write-Output 'All MiniMax Music3 quality assets complete and SHA256 verified.'
