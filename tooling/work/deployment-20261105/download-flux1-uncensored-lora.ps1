$ErrorActionPreference='Stop'
$taskRoot=$PSScriptRoot
$taskDirectory=(Join-Path $env:LOCALAPPDATA 'Programs/SparkAI/ComfyUI/models/loras')
$taskTarget=Join-Path $taskDirectory 'flux_uncensored_v1.safetensors'
$taskExpectedSize=39763904L
$taskExpectedSHA='02edc4e776a347934f54115ec28f82c7e1f34d5de40a6ede596c5a0969a54b5b'
$taskRevision='a9fb062d29202921c9add5576d78d73ab54c8b46'
$taskURL="https://huggingface.co/salomonsky/flux-lora-uncensored/resolve/$taskRevision/flux-lora-uncensored.safetensors"
$taskPartial=Join-Path $taskDirectory ('flux_uncensored_v1.safetensors.part-'+[guid]::NewGuid().ToString('N'))
$taskPython=(Join-Path $env:LOCALAPPDATA 'Programs/SparkAI/envs/creative/Scripts/python.exe')
$env:PYTHONUTF8='1'
$env:PYTHONIOENCODING='utf-8'
function Emit-TaskEvent([object]$taskEvent) {$taskEvent | ConvertTo-Json -Depth 8 -Compress | Write-Output}
try {
 if (-not (Test-Path -LiteralPath $taskDirectory)) {New-Item -ItemType Directory -Path $taskDirectory | Out-Null}
 $taskFolder=Get-Item -LiteralPath $taskDirectory
 if (-not $taskFolder.PSIsContainer -or $taskFolder.LinkType) {throw 'Expected ordinary target LoRA directory'}
 if (Test-Path -LiteralPath $taskTarget) {throw 'Target appeared before download; inspect and preserve it rather than overwrite'}
 Emit-TaskEvent @{phase='download_started';repo='salomonsky/flux-lora-uncensored';revision=$taskRevision;expected_size=$taskExpectedSize;base_model='black-forest-labs/FLUX.1-dev';workflow_bindings=@()}
 $taskCurl=(Get-Command curl.exe -CommandType Application -ErrorAction Stop).Source
 & $taskCurl --fail --location --silent --show-error --retry 5 --retry-delay 2 --connect-timeout 20 --max-time 900 --output $taskPartial --url $taskURL
 if ($LASTEXITCODE -ne 0) {throw "curl download failed with exit $LASTEXITCODE"}
 $taskDownloaded=Get-Item -LiteralPath $taskPartial
 if ($taskDownloaded.Length -ne $taskExpectedSize) {throw "Unexpected size: $($taskDownloaded.Length)"}
 $taskSHA=(Get-FileHash -LiteralPath $taskPartial -Algorithm SHA256).Hash.ToLowerInvariant()
 if ($taskSHA -ne $taskExpectedSHA) {throw 'Complete file SHA256 differs from the pinned Hugging Face LFS digest'}
 $taskValidationCode=@'
import collections, json, math, pathlib, struct, sys
p=pathlib.Path(sys.argv[1]); size=p.stat().st_size
with p.open('rb') as stream:
    raw=stream.read(8)
    assert len(raw)==8
    length=struct.unpack('<Q',raw)[0]
    assert 0<length<=16*1024**2 and length<size-8
    header=json.loads(stream.read(length))
widths={'BOOL':1,'U8':1,'I8':1,'F8_E4M3':1,'F8_E5M2':1,'U16':2,'I16':2,'F16':2,'BF16':2,'U32':4,'I32':4,'F32':4,'U64':8,'I64':8,'F64':8}
ranges=[]; dtypes=collections.Counter(); shapes={}
for name,row in header.items():
    if name=='__metadata__':
        assert isinstance(row,dict)
        continue
    assert isinstance(row,dict)
    begin,end=row['data_offsets']; shape=row['shape']; dtype=row['dtype']
    assert isinstance(shape,list) and all(type(n) is int and n>=0 for n in shape)
    assert type(begin) is int and type(end) is int and 0<=begin<=end<=size-8-length
    assert dtype in widths and end-begin==math.prod(shape)*widths[dtype]
    ranges.append((begin,end)); dtypes[dtype]+=1; shapes[name]=shape
assert ranges
cursor=0
for begin,end in sorted(ranges):
    assert begin==cursor
    cursor=end
assert cursor==size-8-length
print(json.dumps({'status':'safetensors_header_valid','tensor_count':len(ranges),'dtype_counts':dict(dtypes),'sample_tensor_shapes':dict(list(shapes.items())[:4]),'tensor_names_sample':list(shapes)[:4]},ensure_ascii=True))
'@
 $taskHeaderText=& $taskPython -c $taskValidationCode $taskPartial
 if ($LASTEXITCODE -ne 0) {throw 'SafeTensors tensor header validation failed'}
 $taskHeader=$taskHeaderText | ConvertFrom-Json
 if (Test-Path -LiteralPath $taskTarget) {throw 'Target appeared during download; preserve it for inspection'}
 Move-Item -LiteralPath $taskPartial -Destination $taskTarget
 if ((Get-Item -LiteralPath $taskTarget).Length -ne $taskExpectedSize) {throw 'Final destination size differs'}
 $taskReceipt=[ordered]@{status='downloaded_verified';created_utc=[DateTime]::UtcNow.ToString('o');path=$taskTarget;size=$taskExpectedSize;sha256=$taskSHA;repo='salomonsky/flux-lora-uncensored';revision=$taskRevision;remote_path='flux-lora-uncensored.safetensors';requested_url='https://huggingface.co/salomonsky/flux-lora-uncensored/resolve/main/flux-lora-uncensored.safetensors';download_url=$taskURL;base_model='black-forest-labs/FLUX.1-dev';compatible_with_FLUX2='not_compatible_not_bound';category='loras';tags=@('lora','flux','FLUX.1-dev','author-declared-uncensored');header=$taskHeader;GPU_validation='not_run';workflow_bindings=@();model_weights_modified=$false}
 $taskReceipt | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $taskRoot 'flux1-uncensored-lora-download-result.json') -Encoding utf8
 Emit-TaskEvent $taskReceipt
} catch {
 $taskFailure=@{status='failed';created_utc=[DateTime]::UtcNow.ToString('o');error_type=$_.Exception.GetType().Name;message=$_.Exception.Message;partial_preserved=$taskPartial;generation_passed=$false}
 $taskFailure | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $taskRoot 'flux1-uncensored-lora-download-failure.json') -Encoding utf8
 Emit-TaskEvent $taskFailure
 exit 1
}
