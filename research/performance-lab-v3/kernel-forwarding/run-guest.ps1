param([string]$Output)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../../..')).Path
$run = Get-Date -Format 'yyyyMMdd-HHmmss'
if (-not $Output) {
    $Output = (New-Item -ItemType Directory -Path ".work/p3-qemu-guest-$run").FullName
}
$Output = (Resolve-Path -LiteralPath $Output).Path
if (Test-Path -LiteralPath (Join-Path $Output 'build.log')) {
    throw 'Use um diretório de evidência novo para o build.'
}
$tag = "luminor-p3-qemu:$run"
Write-Output "Guest Debian em $Output"
docker build --progress plain --platform linux/amd64 -f research/performance-lab-v3/kernel-forwarding/Dockerfile -t $tag . 2>&1 |
    Tee-Object -FilePath (Join-Path $Output 'build.log')
if ($LASTEXITCODE -ne 0) { throw 'Falha ao preparar a imagem do guest.' }
docker image inspect $tag --format '{{.Id}}' | Set-Content -LiteralPath (Join-Path $Output 'image.id')
if ($LASTEXITCODE -ne 0) { throw 'Falha ao identificar a imagem do guest.' }
$guestArgs = @(
    'run', '--rm', '--name', "luminor-v3-kernel-vm-$run", '--network', 'none',
    '--cap-drop', 'ALL', '--cap-add', 'DAC_OVERRIDE', '--security-opt', 'no-new-privileges=true',
    '--mount', "type=bind,source=$Output,target=/out",
    '--mount', 'type=volume,src=luminor-benchmark-ryzen-lock,dst=/lock',
    '--entrypoint', '/usr/bin/flock', $tag, '-n', '/lock/lock', '/bin/bash', '/usr/local/sbin/luminor-qemu'
)
docker @guestArgs 2>&1 | Tee-Object -FilePath (Join-Path $Output 'guest-console.log')
$status = $LASTEXITCODE
$status | Set-Content -LiteralPath (Join-Path $Output 'guest.exit')
exit $status
