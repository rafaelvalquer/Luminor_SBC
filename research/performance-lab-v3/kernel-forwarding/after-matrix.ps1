param(
    [string]$MatrixContainer = 'luminor-expoll-codex-matrix',
    [Parameter(Mandatory = $true)][string]$ExpectedCommit
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../../..')).Path
$proofDir = 'research/performance-lab-v3/kernel-forwarding'
$run = Get-Date -Format 'yyyyMMdd-HHmmss'
$output = (New-Item -ItemType Directory (Join-Path '.work' "p3-qemu-$run")).FullName
$status = docker wait $MatrixContainer
if ($LASTEXITCODE -ne 0 -or "$status".Trim() -ne '0') {
    throw "A matriz encerrou sem completar o plano. Revise docker logs $MatrixContainer antes da VM."
}
git diff --quiet $ExpectedCommit -- $proofDir benchmarks/capacity-cps10/generator benchmarks/capacity-cps10/scripts/local_experiment.sh lab/verify-rc2-kernel-flows.py lab/rtpengine_ng.py
if ($LASTEXITCODE -ne 0) { throw 'Arquivos do ensaio mudaram desde o agendamento.' }
$other = docker ps --format '{{.Names}}' | Where-Object { $_ -match 'benchmark|sipp|sbcprof|expoll|perf-ryzen' }
if ($LASTEXITCODE -ne 0 -or $other) {
    throw "Não foi possível confirmar a exclusividade da bancada Ryzen."
}

$repo = (Get-Location).Path
$canaryOut = "/repo/benchmarks/capacity-cps10/results/profiling/v3-canary-$run"
$canaryArgs = @(
    'run', '--rm', '--name', "luminor-v3-canary-$run", '--pull', 'never', '--network', 'none',
    '--cap-add', 'NET_ADMIN', '--mount', "type=bind,source=$repo,target=/repo",
    '--mount', 'type=volume,src=luminor-ngfix-assets,dst=/assets,readonly',
    '--mount', 'type=volume,src=luminor-benchmark-ryzen-lock,dst=/lock',
    '--entrypoint', '/usr/bin/flock', 'luminor-sbc-prof:local', '-n', '/lock/lock',
    '/usr/bin/taskset', '-c', '14', '/bin/bash', '/repo/benchmarks/capacity-cps10/scripts/local_experiment.sh',
    '--machine', 'ryzen', '--mode', 'bridge', '--calls', '128', '--caps', '10', '--window', '20',
    '--sbc-cpus', '16,18,20,22', '--gen-cpus', '24,26,28,30', '--tcpdump-cpu', '14',
    '--rtpengine-threads', '4', '--rtpengine-poller-per-thread', '--rtp-sample-count', '3',
    '--qualification', '--keep-full-pcap', '--out', $canaryOut
)
docker @canaryArgs
$LASTEXITCODE | Set-Content -LiteralPath (Join-Path $output 'canary.exit')
$canaryOut | Set-Content -LiteralPath (Join-Path $output 'canary.path')

$tag = "luminor-p3-qemu:$run"
docker build --platform linux/amd64 -f "$proofDir/Dockerfile" -t $tag .
if ($LASTEXITCODE -ne 0) { throw 'Falha ao preparar a imagem do guest.' }
docker image inspect $tag --format '{{.Id}}' | Set-Content -LiteralPath (Join-Path $output 'image.id')
$guestArgs = @(
    'run', '--rm', '--network', 'none', '--cap-drop', 'ALL', '--cap-add', 'DAC_OVERRIDE',
    '--security-opt', 'no-new-privileges=true',
    '--mount', "type=bind,source=$output,target=/out",
    '--mount', 'type=volume,src=luminor-benchmark-ryzen-lock,dst=/lock',
    '--entrypoint', '/usr/bin/flock', $tag, '-n', '/lock/lock', '/bin/bash', '/usr/local/sbin/luminor-qemu'
)
docker @guestArgs
exit $LASTEXITCODE
