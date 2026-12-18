param([Parameter(Mandatory)][string]$Directory)
$ErrorActionPreference='Stop'
$rsa=[Security.Cryptography.RSA]::Create()
try {
    $rsa.ImportFromPem($env:SAOLA_LIVE_CATALOGUE_PEM)
    $expected=(Get-Content -Raw (Join-Path $PSScriptRoot 'main-public-key.txt')).Trim()
    if ([Convert]::ToBase64String($rsa.ExportSubjectPublicKeyInfo()) -cne $expected) {throw 'Wrong live key'}
    $utf8=[Text.UTF8Encoding]::new($false)
    $payload=[IO.File]::ReadAllText((Join-Path $Directory 'payload.json'),$utf8)
    if (!$payload.StartsWith('{')) {throw 'Unexpected catalogue payload'}
    $auth=$rsa.SignData($utf8.GetBytes("SAOLA catalog v1`nmain`n"+$payload),
        [Security.Cryptography.HashAlgorithmName]::SHA256,[Security.Cryptography.RSASignaturePadding]::Pkcs1)
    $header='{"_saola_signature":"'+[Convert]::ToBase64String($auth)+'",'
    [IO.File]::WriteAllText((Join-Path $Directory 'signed.json'),$header+$payload.Substring(1),$utf8)
} finally {$rsa.Dispose()}
