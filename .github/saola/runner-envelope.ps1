param(
    [Parameter(Mandatory)][ValidateSet("seal","open")][string]$Mode,
    [Parameter(Mandatory)][string]$Source,
    [Parameter(Mandatory)][string]$Target,
    [Parameter(Mandatory)][string]$Purpose
)
$ErrorActionPreference='Stop'
$key=[Convert]::FromBase64String($env:SAOLA_RUNNER_ENCRYPTION)
$aes=[Security.Cryptography.AesGcm]::new($key,16)
$binding=[Text.Encoding]::UTF8.GetBytes('SAOLA v96 '+$Purpose)
try {
    $data=[IO.File]::ReadAllBytes($Source)
    if ($Mode -eq 'seal') {
        $nonce=[Security.Cryptography.RandomNumberGenerator]::GetBytes(12)
        $tag=[byte[]]::new(16)
        $cipher=[byte[]]::new($data.Length)
        $aes.Encrypt($nonce,$data,$cipher,$tag,$binding)
        $stream=[IO.File]::Create($Target)
        try {
            $stream.Write($nonce)
            $stream.Write($tag)
            $stream.Write($cipher)
        } finally { $stream.Dispose() }
    } else {
        $nonce=[byte[]]::new(12)
        $tag=[byte[]]::new(16)
        $cipher=[byte[]]::new($data.Length-28)
        [Array]::Copy($data,0,$nonce,0,12)
        [Array]::Copy($data,12,$tag,0,16)
        [Array]::Copy($data,28,$cipher,0,$cipher.Length)
        $plain=[byte[]]::new($cipher.Length)
        $aes.Decrypt($nonce,$cipher,$tag,$plain,$binding)
        [IO.File]::WriteAllBytes($Target,$plain)
    }
} finally {
    $aes.Dispose()
    [Array]::Clear($key)
    if ($plain) { [Array]::Clear($plain) }
}
