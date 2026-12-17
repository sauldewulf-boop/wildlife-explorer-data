param([Parameter(Mandatory)][string]$Snapshot)
$ErrorActionPreference = 'Stop'
$rsa = [Security.Cryptography.RSA]::Create()
try {
    $rsa.ImportFromPem($env:SAOLA_PREVIEW_CATALOGUE_PEM)
    $expected = (Get-Content -Raw (Join-Path $PSScriptRoot 'hosted-preview-key.txt')).Trim()
    if ([Convert]::ToBase64String($rsa.ExportSubjectPublicKeyInfo()) -cne $expected) {
        throw 'Unexpected Preview catalogue signing key'
    }
    $manifestPath = Join-Path $Snapshot 'manifest.json'
    $utf8 = [Text.UTF8Encoding]::new($false)
    $payload = $utf8.GetString([IO.File]::ReadAllBytes($manifestPath))
    if (!$payload.StartsWith('{')) {throw 'Expected JSON object'}
    $signature = $rsa.SignData($utf8.GetBytes("SAOLA catalog v1`npreview`n" + $payload),
        [Security.Cryptography.HashAlgorithmName]::SHA256,[Security.Cryptography.RSASignaturePadding]::Pkcs1)
    $header = '{"_saola_signature":"' + [Convert]::ToBase64String($signature) + '",'
    [IO.File]::WriteAllText((Join-Path $Snapshot 'preview-signed.json'),$header+$payload.Substring(1),$utf8)
} finally { $rsa.Dispose() }

