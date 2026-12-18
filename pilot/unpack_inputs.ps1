param([Parameter(Mandatory)][string]$Destination)
$ErrorActionPreference='Stop'
$key=[Convert]::FromBase64String($env:SAOLA_PACK_INPUT_KEY)
$blob=[IO.File]::ReadAllBytes((Join-Path $PSScriptRoot 'landpack-inputs.enc'))
$plain=[byte[]]::new($blob.Length-28)
$aes=[Security.Cryptography.AesGcm]::new($key,16)
try {
    $aes.Decrypt($blob[0..11],$blob[28..($blob.Length-1)],$blob[12..27],$plain,$null)
    $out=Join-Path $env:RUNNER_TEMP 'saola-pack-inputs.zip'
    [IO.File]::WriteAllBytes($out,$plain)
    Expand-Archive -LiteralPath $out -DestinationPath $Destination
    Remove-Item -LiteralPath $out
    if ($env:SAOLA_GAMBIA_TAXONOMY_KEY) {
        $other=[Convert]::FromBase64String($env:SAOLA_GAMBIA_TAXONOMY_KEY)
        $seed=[IO.File]::ReadAllBytes((Join-Path $PSScriptRoot 'gambia-taxonomy-seed.enc'))
        $decoded=[byte[]]::new($seed.Length-28)
        $reader=[Security.Cryptography.AesGcm]::new($other,16)
        try {
            $reader.Decrypt($seed[0..11],$seed[28..($seed.Length-1)],$seed[12..27],$decoded,$null)
            [IO.File]::WriteAllBytes((Join-Path $Destination 'data/generated/mobile_packs/taxonomy_cache.json'),$decoded)
        } finally { $reader.Dispose(); [Array]::Clear($other); [Array]::Clear($decoded) }
    }
    if ($env:SAOLA_LUXEMBOURG_SEED_KEY) {
        $other=[Convert]::FromBase64String($env:SAOLA_LUXEMBOURG_SEED_KEY)
        $seed=[IO.File]::ReadAllBytes((Join-Path $PSScriptRoot 'luxembourg-reference-seed.enc'))
        $decoded=[byte[]]::new($seed.Length-28)
        $encrypted=[byte[]]::new($seed.Length-28)
        [Array]::Copy($seed,28,$encrypted,0,$encrypted.Length)
        $reader=[Security.Cryptography.AesGcm]::new($other,16)
        try {
            $reader.Decrypt($seed[0..11],$encrypted,$seed[12..27],$decoded,$null)
            $out=Join-Path $env:RUNNER_TEMP 'saola-scope-seed.zip'
            [IO.File]::WriteAllBytes($out,$decoded)
            Expand-Archive -LiteralPath $out -DestinationPath $Destination -Force
            Remove-Item -LiteralPath $out
        } finally { $reader.Dispose(); [Array]::Clear($other); [Array]::Clear($decoded) }
    }
} finally {
    $aes.Dispose()
    [Array]::Clear($key)
    [Array]::Clear($plain)
}

