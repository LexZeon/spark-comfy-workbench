$ErrorActionPreference = 'Stop'
$modelRoot = (Join-Path $env:LOCALAPPDATA 'Programs/SparkAI/ComfyUI/models')
$cacheRoot = (Join-Path $env:LOCALAPPDATA 'Programs/SparkAI/install-cache/music-quality')
$revision = '6707deb277e9e0907fd9c14ce6b6f1d695c6a3fc'
New-Item -ItemType Directory -Path $cacheRoot -Force | Out-Null
$assets = @(
    @{ Remote='split_files/text_encoders/qwen_0.6b_ace15.safetensors'; Folder='text_encoders'; Name='qwen_0.6b_ace15.safetensors'; Bytes=[int64]1191588248; Hash='fd4590c82153b8ddb67e15a2e7aaa8afa8b83a858c8a9b82a4831063156aa7a7' },
    @{ Remote='split_files/vae/ace_1.5_vae.safetensors'; Folder='vae'; Name='ace_1.5_vae.safetensors'; Bytes=[int64]337431732; Hash='6de92e3a862acd287e08b024ac90f0783a8635451b728721a33ff03565bcb2bb' },
    @{ Remote='split_files/diffusion_models/acestep_v1.5_xl_sft_bf16.safetensors'; Folder='diffusion_models'; Name='acestep_v1.5_xl_sft_bf16.safetensors'; Bytes=[int64]9974719930; Hash='3c05ae268353b3540fb1fd7db4fd77ffbda9802ec641b624e15648e030ecf3ce' },
    @{ Remote='split_files/text_encoders/qwen_4b_ace15.safetensors'; Folder='text_encoders'; Name='qwen_4b_ace15.safetensors'; Bytes=[int64]8379154232; Hash='ffe5ffb855086c2ab55e467e9859fb01894781020a0376484dd19de166b79873' }
)
$records = @()
foreach ($asset in $assets) {
    $destDir = Join-Path $modelRoot $asset.Folder
    New-Item -ItemType Directory -Path $destDir -Force | Out-Null
    $destination = Join-Path $destDir $asset.Name
    $part = Join-Path $cacheRoot ($asset.Name + '.part')
    $url = 'https://huggingface.co/Comfy-Org/ACE-Step-1.5/resolve/' + $revision + '/' + $asset.Remote + '?download=true'
    $reused = $false
    if (Test-Path -LiteralPath $destination) {
        $existing = Get-Item -LiteralPath $destination
        if ($existing.Length -ne $asset.Bytes) { throw ('Existing file differs in size; preserving it: ' + $destination) }
        $hash = (Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($hash -ne $asset.Hash) { throw ('Existing file differs in hash; preserving it: ' + $destination) }
        $reused = $true
    } else {
        Write-Output ('Downloading ' + $asset.Name + ' (' + $asset.Bytes + ' bytes)')
        & curl.exe --location --fail --silent --show-error --retry 6 --retry-delay 5 --continue-at - --output $part $url
        if ($LASTEXITCODE -ne 0) { throw ('Download failed: ' + $asset.Name) }
        $downloaded = Get-Item -LiteralPath $part
        if ($downloaded.Length -ne $asset.Bytes) { throw ('Downloaded size differs: ' + $asset.Name) }
        $hash = (Get-FileHash -LiteralPath $part -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($hash -ne $asset.Hash) { throw ('SHA256 differs: ' + $asset.Name) }
        if (Test-Path -LiteralPath $destination) { throw ('Destination appeared while downloading; preserving both: ' + $destination) }
        Move-Item -LiteralPath $part -Destination $destination
    }
    $records += [ordered]@{ file=$asset.Name; path=$destination; bytes=$asset.Bytes; sha256=$hash; verified=$true; reused=$reused; source=$url }
    [ordered]@{ repository='Comfy-Org/ACE-Step-1.5'; revision=$revision; status='downloading'; completed_assets=$records } | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'model_manifest.json') -Encoding utf8
    Write-Output ('Verified ' + $asset.Name)
}
[ordered]@{ repository='Comfy-Org/ACE-Step-1.5'; revision=$revision; status='complete'; completed_assets=$records } | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'model_manifest.json') -Encoding utf8
Write-Output 'All ACE-Step XL SFT quality assets complete and SHA256 verified.'
