param(
    [Parameter(Mandatory)][string]$SuiteArchive,
    [Parameter(Mandatory)][string]$InputsArchive
)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
$suite = (Resolve-Path -LiteralPath $SuiteArchive).Path
$inputs = (Resolve-Path -LiteralPath $InputsArchive).Path
if ((Get-FileHash $suite).Hash -ne 'C005735E8A5EC4A0AD701260BE1936A522A166C5C916090524DDC1C18951BC09') {
    throw 'SHA-256 da suíte direcional RC.2 divergente.'
}
if ((Get-FileHash $inputs).Hash -ne '913EBD60F34D67898D384EF97335B2DF58B27EF58F09DA22C5C38C7315B4F900') {
    throw 'SHA-256 do arquivo de entradas RC.2 divergente.'
}
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$out = (New-Item -ItemType Directory (Join-Path $repo ".work/p8-direction-ryzen-$stamp")).FullName
$dockerArgs = @(
    'run', '--name', "luminor-v3-p8-direction-ryzen-$stamp", '--pull', 'never', '--network', 'none',
    '--cap-add', 'NET_ADMIN',
    '--mount', "type=bind,src=$repo,dst=/repo,readonly",
    '--mount', "type=bind,src=$out,dst=/evidence",
    '--mount', "type=bind,src=$suite,dst=/suite.tar,readonly",
    '--mount', "type=bind,src=$inputs,dst=/inputs.tar.gz,readonly",
    '--mount', 'type=volume,src=luminor-ngfix-assets,dst=/assets,readonly',
    '--mount', 'type=volume,src=luminor-benchmark-ryzen-lock,dst=/lock',
    '--entrypoint', '/usr/bin/flock', 'luminor-sbc-prof:local', '-w', '90', '/lock/lock',
    '/usr/bin/taskset', '-c', '16,18,20,22', '/bin/bash',
    '/repo/research/performance-lab-v3/transcoding/run_ryzen_direction.sh'
)
docker @dockerArgs
$status = $LASTEXITCODE
Write-Output "Evidências em $out"
exit $status
