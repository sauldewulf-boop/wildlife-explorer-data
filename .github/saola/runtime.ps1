param([Parameter(Mandatory)][ValidateSet("init","save","seal","restore")][string]$Mode)
$ErrorActionPreference='Stop'
$root=$env:RUNNER_TEMP
$rt=Join-Path $root 'pack'
$envelope=Join-Path $PSScriptRoot 'runner-envelope.ps1'
$group=$env:CHANNEL+'-'+$env:SAOLA_TEST+'-v1'
if ($env:CHANNEL -notin @('weekly','monthly') -or $env:SAOLA_TEST -notin @('1','0')) {throw 'Bad scope'}
switch ($Mode) {
 'init' {
    $source=Join-Path $PSScriptRoot 'runner-inputs-v1.enc'
    if ((Get-FileHash $source).Hash -cne '883EF93C4EA0814F4EDE2CC3E55D7A2B34C145703FF5657591128E2B7C619699') {throw 'Runtime checksum mismatch'}
    & $envelope open $source "$root/runtime.zip" 'runtime-v1'
    [IO.Compression.ZipFile]::ExtractToDirectory("$root/runtime.zip",$rt)
    $taxonomyUpgrade=Join-Path $PSScriptRoot 'taxonomy-upgrade.py'
    $taxonomyManifest=Join-Path $PSScriptRoot 'taxonomy-upgrade.json'
    if ((Get-FileHash $taxonomyUpgrade).Hash -cne '83519B7D1357844D757AD901F5C80B85B4E426FD0BF994D828EEEF87AFB21F9D' -or
        (Get-FileHash $taxonomyManifest).Hash -cne 'C419F944F152B741017902E540DA537844ECC9800CBB09690353D77740938618') {throw 'Taxonomy upgrade checksum mismatch'}
    & python3 $taxonomyUpgrade $rt
    if ($LASTEXITCODE -ne 0) {throw 'Taxonomy upgrade failed'}
    if (Test-Path -LiteralPath "$root/prior/checkpoint.enc") {
        & $envelope open "$root/prior/checkpoint.enc" "$root/state.zip" "state-$group"
        [IO.Compression.ZipFile]::ExtractToDirectory("$root/state.zip","$rt/state")
        Write-Output 'Previous checkpoint authenticated and restored'
    }
 }
 'save' {
    [IO.Compression.ZipFile]::CreateFromDirectory("$rt/state","$root/checkpoint.zip")
    & $envelope seal "$root/checkpoint.zip" "$root/checkpoint.enc" "state-$group"
 }
 'seal' { & $envelope seal "$rt/transfer.zip" "$root/candidate.enc" "transfer-$group-$env:GITHUB_RUN_ID" }
 'restore' { & $envelope open "$root/candidate.enc" "$rt/transfer.zip" "transfer-$group-$env:GITHUB_RUN_ID" }
}
