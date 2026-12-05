$ErrorActionPreference = 'Stop'
$musicDir = $PSScriptRoot
$utf8 = New-Object System.Text.UTF8Encoding($false)
$base = Get-Content -LiteralPath (Join-Path $musicDir 'official_audio_ace_step_1_5_checkpoint.json') -Raw -Encoding UTF8

function Save-Json($Name, $Object) {
    [System.IO.File]::WriteAllText((Join-Path $musicDir $Name), ($Object | ConvertTo-Json -Depth 100), $utf8)
}

function New-MusicArtifacts($Stem, $Seconds, $Tags, $Lyrics, $Language, $GenerateCodes) {
    $wf = $base | ConvertFrom-Json
    $seed = 20261022
    $prefix = 'audio/' + $Stem
    foreach ($node in $wf.nodes) {
        switch ($node.id) {
            94 {
                $node.widgets_values = @($Tags, $Lyrics, $seed, 'fixed', 92, $Seconds, '4', $Language, 'C major', $GenerateCodes, 2.0, 0.85, 0.9, 0, 0.0)
            }
            98 { $node.widgets_values = @($Seconds, 1) }
            99 { $node.widgets_values = @($Seconds, 'fixed') }
            102 { $node.widgets_values = @($seed, 'fixed') }
            3 { $node.widgets_values = @($seed, 'fixed', 8, 1.0, 'euler', 'simple', 1.0) }
            106 { $node.widgets_values = @($prefix, 'flac') }
            105 {
                $node.widgets_values = @("# ACE-Step 1.5 本地音乐`n`n时长：$Seconds 秒；采样：8 步；固定种子：$seed。`n`n修改 TextEncodeAceStepAudio1.5 的 tags 和 lyrics。修改 Song Duration 会同时设置编码时长和音频潜变量时长。`n`n首次测试关闭 generate_audio_codes 可减少语言模型推理；需要完整歌词歌曲可使用 30 秒中文歌曲示例。`n`n模型：ace_step_1.5_turbo_aio.safetensors`n`n来源：https://docs.comfy.org/tutorials/audio/ace-step/ace-step-v1-5`nhttps://huggingface.co/Comfy-Org/ACE-Step-1.5`n`n结果保存在 ComfyUI/output/audio/。")
            }
        }
    }
    Save-Json ($Stem + '.workflow.json') $wf
    $api = [ordered]@{
        '97' = @{ class_type = 'CheckpointLoaderSimple'; inputs = @{ ckpt_name = 'ace_step_1.5_turbo_aio.safetensors' }; _meta = @{ title = 'ACE-Step 1.5 Turbo AIO' } }
        '94' = @{ class_type = 'TextEncodeAceStepAudio1.5'; inputs = @{ clip = @('97', 1); tags = $Tags; lyrics = $Lyrics; seed = $seed; bpm = 92; duration = $Seconds; timesignature = '4'; language = $Language; keyscale = 'C major'; generate_audio_codes = $GenerateCodes; cfg_scale = 2.0; temperature = 0.85; top_p = 0.9; top_k = 0; min_p = 0.0 }; _meta = @{ title = '音乐描述和歌词' } }
        '78' = @{ class_type = 'ModelSamplingAuraFlow'; inputs = @{ model = @('97', 0); shift = 3.0 } }
        '98' = @{ class_type = 'EmptyAceStep1.5LatentAudio'; inputs = @{ seconds = $Seconds; batch_size = 1 } }
        '47' = @{ class_type = 'ConditioningZeroOut'; inputs = @{ conditioning = @('94', 0) } }
        '3' = @{ class_type = 'KSampler'; inputs = @{ model = @('78', 0); positive = @('94', 0); negative = @('47', 0); latent_image = @('98', 0); seed = $seed; steps = 8; cfg = 1.0; sampler_name = 'euler'; scheduler = 'simple'; denoise = 1.0 } }
        '18' = @{ class_type = 'VAEDecodeAudio'; inputs = @{ samples = @('3', 0); vae = @('97', 2) } }
        '106' = @{ class_type = 'SaveAudioAdvanced'; inputs = @{ audio = @('18', 0); filename_prefix = $prefix; format = 'flac' }; _meta = @{ title = '保存音乐 FLAC' } }
    }
    Save-Json ($Stem + '.api.json') $api
}

New-MusicArtifacts 'ACE-Step1.5_20s_instrumental' 20.0 'Instrumental chillhop, warm electric piano, soft bass, gentle brushed drums, relaxed sunny afternoon, clean studio sound, no vocals, 92 BPM' '[Instrumental]' 'en' $false
$chineseLyrics = "[Verse]`n晨光照窗台`n[Chorus]`n一起唱起来"
New-MusicArtifacts 'ACE-Step1.5_30s_Chinese_song' 30.0 'Mandarin acoustic pop, warm female vocal, acoustic guitar, soft piano, gentle drums, hopeful and intimate, clear Chinese lyrics, 92 BPM' $chineseLyrics 'zh' $true

$info = [ordered]@{
    model = 'Comfy-Org/ACE-Step-1.5'
    path_in_repository = 'checkpoints/ace_step_1.5_turbo_aio.safetensors'
    download_url = 'https://huggingface.co/Comfy-Org/ACE-Step-1.5/resolve/main/checkpoints/ace_step_1.5_turbo_aio.safetensors?download=true'
    installed_path = (Join-Path $env:LOCALAPPDATA 'Programs/SparkAI/ComfyUI/models/checkpoints/ace_step_1.5_turbo_aio.safetensors')
    expected_bytes = [int64]10025478736
    expected_sha256 = '67b0f43aa5c51c840bd0228e6a935d8ff416ec87e5df2fc0637da17a561252bc'
    workflow_source = 'https://raw.githubusercontent.com/Comfy-Org/workflow_templates/main/templates/audio_ace_step_1_5_checkpoint.json'
    tutorial = 'https://docs.comfy.org/tutorials/audio/ace-step/ace-step-v1-5'
    test_status = 'Prepared; GPU generation requires parent coordination'
    api_usage = 'The .api.json files contain a plain prompt map. POST {"prompt": <map>} to http://127.0.0.1:8188/prompt.'
}
Save-Json 'model_manifest.json' $info
Get-ChildItem -LiteralPath $musicDir -File | Select-Object Name,Length
