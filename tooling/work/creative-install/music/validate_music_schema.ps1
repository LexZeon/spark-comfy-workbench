$ErrorActionPreference = 'Stop'
$schemaText = (Invoke-WebRequest -Uri 'http://127.0.0.1:8188/object_info').Content
$schemaAll = $schemaText | ConvertFrom-Json -AsHashtable -Depth 100
$report = @()
foreach ($file in Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.api.json') {
    $api = Get-Content -LiteralPath $file.FullName -Raw -Encoding UTF8 | ConvertFrom-Json -AsHashtable
    $checkpointMissing = $false
    foreach ($nodeId in $api.Keys) {
        $node = $api[$nodeId]
        if (-not $schemaAll.ContainsKey($node.class_type)) { throw ('Missing node: ' + $node.class_type) }
        $schema = $schemaAll[$node.class_type]
        foreach ($name in $schema.input.required.Keys) {
            if (-not $node.inputs.ContainsKey($name)) { throw ('Missing input: ' + $node.class_type + '.' + $name) }
            $value = $node.inputs[$name]
            $spec = $schema.input.required[$name]
            if ($name -eq 'ckpt_name' -and $value -notin $spec[0]) { $checkpointMissing = $true }
            if ($value -is [array] -and $value.Count -eq 2) {
                if (-not $api.ContainsKey([string]$value[0])) { throw 'Broken API link' }
                $upstream = $schemaAll[$api[[string]$value[0]].class_type]
                $actualType = $upstream.output[[int]$value[1]]
                if ($actualType -ne $spec[0]) { throw ('Link type mismatch: ' + $actualType + ' vs ' + $spec[0]) }
            } elseif ($name -ne 'ckpt_name') {
                if ($spec[0] -is [array]) {
                    if ($value -notin $spec[0]) { throw ('Invalid combo ' + $name) }
                } elseif ($spec[0] -eq 'COMBO') {
                    if ($value -notin $spec[1].options) { throw ('Invalid combo ' + $name) }
                } elseif ($spec[0] -eq 'COMFY_DYNAMICCOMBO_V3') {
                    if ($value -notin @($spec[1].options.key)) { throw ('Invalid dynamic combo ' + $name) }
                } elseif ($spec[0] -in @('FLOAT', 'INT')) {
                    if ($spec.Count -gt 1 -and $spec[1].ContainsKey('min') -and [decimal]$value -lt [decimal]($spec[1].min)) { throw ('Below schema min: ' + $name) }
                    if ($spec.Count -gt 1 -and $spec[1].ContainsKey('max') -and [decimal]$value -gt [decimal]($spec[1].max)) { throw ('Above schema max: ' + $name) }
                }
            }
        }
    }
    $report += [ordered]@{
        file = $file.Name
        node_count = $api.Count
        nodes_and_required_inputs_present = $true
        link_types_valid = $true
        combo_values_and_numeric_ranges_valid = $true
        checkpoint_choice_pending_rename = $checkpointMissing
    }
}
$report | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'api_schema_validation.json') -Encoding utf8
$report | ConvertTo-Json -Depth 10
