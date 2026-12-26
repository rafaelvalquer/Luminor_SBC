param(
    [Parameter(Mandatory = $true)][ValidateSet('a','b','c','d','e','f','g','h','i')][string]$Candidate
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../../..')).Path
$repo = (Get-Location).Path
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$name = "luminor-v3-epoll-abba-$Candidate-$stamp"
$output = "benchmarks/capacity-cps10/results/profiling/v3-epoll-abba-$Candidate-$stamp"
$other = docker ps --format '{{.Names}}' | Where-Object { $_ -match 'benchmark|sipp|sbcprof|expoll|perf-ryzen|luminor-v3-' }
if ($LASTEXITCODE -ne 0 -or $other) { throw 'Aguardando liberação da bancada Ryzen.' }
$argsForDocker = @(
    'run', '--detach', '--name', $name, '--pull', 'never', '--network', 'none', '--cap-add', 'NET_ADMIN',
    '--mount', "type=bind,source=$repo,target=/repo",
    '--mount', 'type=volume,src=luminor-ngfix-assets,dst=/assets,readonly',
    '--mount', 'type=volume,src=luminor-benchmark-ryzen-lock,dst=/lock',
    '--entrypoint', '/usr/bin/flock', 'luminor-sbc-prof:local', '-n', '/lock/lock',
    '/usr/bin/taskset', '-c', '14', '/usr/bin/python3', '-B',
    '/repo/research/performance-lab-v2/tools/run_epoll_matrix.py', "/repo/$output", '--finalist', $Candidate
)
$container = docker @argsForDocker
if ($LASTEXITCODE -ne 0) { throw 'Falha ao iniciar a confirmação ABBA.' }
for ($attempt = 0; $attempt -lt 15 -and -not (Test-Path -LiteralPath "$output/plan.json"); $attempt++) {
    if ((docker inspect --format '{{.State.Running}}' $container) -ne 'true') {
        docker logs --tail 20 $container
        throw "A confirmação $name encerrou antes de gravar o plano."
    }
    Start-Sleep -Seconds 1
}
if (-not (Test-Path -LiteralPath "$output/plan.json")) {
    throw "O contêiner $name foi iniciado e o plano ainda não foi gravado."
}
[pscustomobject]@{ container = $name; container_id = $container; output = $output; candidate = $Candidate } |
    ConvertTo-Json
