param(
    [ValidateRange(1,65535)][int[]]$Targets = @(1000,1250,1500)
)
$ErrorActionPreference='Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$out = "benchmarks/capacity-cps10/results/profiling/v3-p10-bridge-$stamp"
$dockerArgs = @(
    'run', '--name', "luminor-v3-p10-bridge-$stamp", '--pull', 'never', '--network', 'none',
    '--cap-add', 'NET_ADMIN',
    '--mount', "type=bind,src=$repo,dst=/repo",
    '--mount', 'type=volume,src=luminor-ngfix-assets,dst=/assets,readonly',
    '--mount', 'type=volume,src=luminor-benchmark-ryzen-lock,dst=/lock',
    '--entrypoint', '/usr/bin/flock', 'luminor-sbc-prof:local', '-w', '360', '/lock/lock',
    '/usr/bin/taskset', '-c', '14', '/usr/bin/python3', '-B',
    '/repo/research/performance-lab-v3/capacity/bridge_bracket.py', "/repo/$out"
)
$dockerArgs += $Targets | ForEach-Object { [string]$_ }
docker @dockerArgs
$status=$LASTEXITCODE
Write-Output "Evidências em $out"
exit $status
