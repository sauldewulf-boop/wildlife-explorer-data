param([Parameter(Mandatory)][ValidateSet("open","seal")][string]$Mode)
$ErrorActionPreference='Stop'
$root=$env:RUNNER_TEMP
$rt=Join-Path $root 'pack'
$envelope=Join-Path $PSScriptRoot 'runner-envelope.ps1'
if ($env:CC -cnotmatch '^[A-Z]{2}$' -or $env:VERSION -cnotmatch '^\d{4}\.\d{2}\.\d{2}\.add[a-z]{2}1$') {throw 'Unexpected scope'}
$purpose="country-v1-$env:CHECK_ONLY-$env:CC-$env:VERSION"
if ($Mode -eq 'open') {
    if (Test-Path -LiteralPath "$root/prior/data.enc") {
        & $envelope open "$root/prior/data.enc" "$root/restore.zip" $purpose
        [IO.Compression.ZipFile]::ExtractToDirectory("$root/restore.zip",$rt)
        Write-Output 'Controlepunt geverifieerd en hersteld'
    }
} else {
    & $envelope seal "$root/progress.zip" "$root/data.enc" $purpose
}
