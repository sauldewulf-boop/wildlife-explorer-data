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
} finally {
    $aes.Dispose()
    [Array]::Clear($key)
    [Array]::Clear($plain)
}

