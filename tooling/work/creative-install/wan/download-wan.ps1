param([Parameter(Mandatory=$true)][string]$ModelName)
$ErrorActionPreference='Stop'
$cache=(Join-Path $env:LOCALAPPDATA 'Programs/SparkAI/install-cache/wan')
 $taskDir=Split-Path -Parent $MyInvocation.MyCommand.Path
$models=@(
 @{ name='wan2.2_ti2v_5B_fp16.safetensors'; subdir='diffusion_models'; repo='Comfy-Org/Wan_2.2_ComfyUI_Repackaged'; size=9999658848; sha256='456f901338bd9eadbded3828b819109a9b68e8a525ca5cf8d0049a69fcfeca1e' },
 @{ name='umt5_xxl_fp8_e4m3fn_scaled.safetensors'; subdir='text_encoders'; repo='Comfy-Org/Wan_2.1_ComfyUI_repackaged'; size=6735906897; sha256='c3355d30191f1f066b26d93fba017ae9809dce6c627dda5f6a66eaa651204f68' },
 @{ name='wan2.2_vae.safetensors'; subdir='vae'; repo='Comfy-Org/Wan_2.2_ComfyUI_Repackaged'; size=1409400960; sha256='e40321bd36b9709991dae2530eb4ac303dd168276980d3e9bc4b6e2b75fed156' }
)
$m=$models | Where-Object {$_.name -eq $ModelName}
if (!$m) {throw 'Unknown model'}
New-Item -ItemType Directory -Force -Path $cache | Out-Null
$part=Join-Path $cache ($m.name+'.part')
$target=Join-Path $cache $m.name
$installed=Join-Path (Join-Path (Join-Path $env:LOCALAPPDATA 'Programs/SparkAI/ComfyUI/models') $m.subdir) $m.name
if(Test-Path -LiteralPath $installed) {$target=$installed}
$url='https://huggingface.co/'+$m.repo+'/resolve/main/split_files/'+$m.subdir+'/'+$m.name
if (!(Test-Path -LiteralPath $target)) {
 & curl.exe --location --fail --retry 6 --retry-delay 5 --continue-at - --output $part $url
 if ($LASTEXITCODE -ne 0) { throw "curl exit $LASTEXITCODE" }
 if ((Get-Item -LiteralPath $part).Length -ne $m.size) {throw 'Size mismatch'}
 $hash=(Get-FileHash -LiteralPath $part -Algorithm SHA256).Hash.ToLowerInvariant()
 if ($hash -ne $m.sha256) {throw 'SHA256 mismatch'}
 Move-Item -LiteralPath $part -Destination $target
} else {
 if ((Get-Item -LiteralPath $target).Length -ne $m.size) {throw 'Existing size mismatch'}
 $hash=(Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLowerInvariant()
 if ($hash -ne $m.sha256) {throw 'Existing SHA256 mismatch'}
}
@{name=$m.name; path=$target; sha256=$hash; size=$m.size; source=$url; verified=(Get-Date).ToString('o')} | ConvertTo-Json | Set-Content -Encoding utf8 -LiteralPath (Join-Path $taskDir ($m.name+'.verified.json'))
Write-Output ('VERIFIED '+$target)


