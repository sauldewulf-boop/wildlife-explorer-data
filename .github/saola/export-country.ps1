$ErrorActionPreference='Stop'
$root=$env:RUNNER_TEMP
$rsa=[Security.Cryptography.RSA]::Create()
$read=0
$PublicKey=(Get-Content -Raw (Join-Path $PSScriptRoot 'west-africa-transfer-public.txt')).Trim()
$rsa.ImportSubjectPublicKeyInfo([Convert]::FromBase64String($PublicKey),[ref]$read)
if ($rsa.KeySize -ne 3072) { throw 'Unexpected transfer key size' }
$key=[Security.Cryptography.RandomNumberGenerator]::GetBytes(32)
try {
    [IO.File]::WriteAllBytes("$root/transfer-key.enc",$rsa.Encrypt($key,[Security.Cryptography.RSAEncryptionPadding]::OaepSHA256))
    $env:SAOLA_RUNNER_ENCRYPTION=[Convert]::ToBase64String($key)
    & (Join-Path $PSScriptRoot 'runner-envelope.ps1') seal "$root/public-stage.zip" "$root/transfer.enc" "preview-transfer-v1-$env:SOURCE_RUN-$env:CC-$env:VERSION"
} finally { [Array]::Clear($key);$rsa.Dispose();Remove-Item Env:SAOLA_RUNNER_ENCRYPTION -ErrorAction SilentlyContinue }
