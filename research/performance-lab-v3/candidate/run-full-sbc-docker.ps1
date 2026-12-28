param(
    [Parameter(Mandatory)][ValidateSet('bridge','passthrough_g711','passthrough_g729')][string]$Mode,
    [Parameter(Mandatory)][ValidateRange(8,4000)][int]$Calls,
    [Parameter(Mandatory)][ValidateRange(30,1800)][int]$Window,
    [Parameter(Mandatory)][ValidateSet(1,2,4)][int]$Instances,
    [Parameter(Mandatory)][string]$Runtime,
    [Parameter(Mandatory)][string]$ServiceBinaries,
    [Parameter(Mandatory)][string]$ConsoleBuild,
    [Parameter(Mandatory)][string]$EvidenceRoot,
    [ValidateRange(10,999)][int]$Caps = 10,
    [ValidateRange(128,4096)][int]$ScratchMiB = 512,
    [ValidateRange(256,2048)][int]$PostgresTmpMiB = 256,
    [switch]$PostgresLongSnapshot,
    [string]$Distribution = 'LuminorP7Debian13',
    [string]$SippBinary,
    [ValidatePattern('^[a-fA-F0-9]{64}$')][string]$SippSha256
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
if ($Calls % 8 -ne 0) { throw 'Divida as chamadas igualmente pelos oito shards.' }
if ([bool]$SippBinary -xor [bool]$SippSha256) {
    throw 'Informe SippBinary e SippSha256 juntos para trocar o gerador.'
}
$sippArgs = @()
$sippOverrideHash = $null
if ($SippBinary) {
    $sippPath = (Resolve-Path -LiteralPath $SippBinary).Path
    if (!(Test-Path -LiteralPath $sippPath -PathType Leaf) -or $sippPath -match '[,"\r\n]') {
        throw 'Arquivo do gerador incompatível com a montagem Docker.'
    }
    $sippOverrideHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $sippPath).Hash.ToLowerInvariant()
    if ($sippOverrideHash -ne $SippSha256) { throw 'SHA-256 do gerador divergente.' }
    $sippArgs = @(
        '--mount', "type=bind,source=$sippPath,target=/usr/bin/sipp,readonly",
        '--env', "LUMINOR_DOCKER_SIPP_SHA256=$sippOverrideHash"
    )
}
$Mode = $Mode.ToLowerInvariant()
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../../..')).Path
$runtimePath = (Resolve-Path -LiteralPath $Runtime).Path
$bin = (Resolve-Path -LiteralPath $ServiceBinaries).Path
$console = (Resolve-Path -LiteralPath $ConsoleBuild).Path
$evidence = (Resolve-Path -LiteralPath $EvidenceRoot).Path
$modules = Join-Path $console 'node_modules'
$web = Join-Path $console 'dist'
$probe = Join-Path $repo 'research/performance-lab-v3/multi-instance/p4_console_probe.cjs'
foreach ($file in @("$bin/admin-bootstrap", "$bin/cdr-spool", "$bin/management-api",
                    "$bin/node-agent", "$web/index.html", "$modules/playwright/package.json", $probe)) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Insumo ausente: $file" }
}
foreach ($path in @($repo, $runtimePath, $bin, $modules, $web, $evidence, $probe)) {
    if ($path -match '[,"\r\n]') { throw "Caminho incompatível com a montagem Docker: $path" }
}

$id = [Guid]::NewGuid().ToString('N').Substring(0, 10)
$stamp = [DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss')
$trial = "luminor-v3-full-$id"
$pg = "luminor-p4-pg-$id"
$volume = "luminor-p4-db-$id"
$label = "io.luminor.lab-run=$id"
$out = (New-Item -ItemType Directory -Path (Join-Path $evidence "${Mode}-c${Calls}-w${Window}-i${Instances}-$stamp-$id")).FullName
Write-Output "Evidência $out"
$monitor = Join-Path $PSScriptRoot 'sample_docker_lab.ps1'

$image = docker image inspect -f '{{.Id}}' 'luminor-p4-console-gate:isolated'
if ($LASTEXITCODE -or $image -notmatch '^sha256:[a-f0-9]{64}$') { throw 'Imagem local do SBC indisponível.' }
$pgImage = docker image inspect -f '{{.Id}}' 'luminor-alpha-postgres-py:local'
if ($LASTEXITCODE -or $pgImage -notmatch '^sha256:[a-f0-9]{64}$') { throw 'Imagem local do PostgreSQL indisponível.' }
$revision = git -C $repo rev-parse HEAD
if ($LASTEXITCODE) { throw 'Não foi possível identificar a revisão da bancada.' }
$sources = @(
    'benchmarks/capacity-cps10/generator/experiment.py',
    'benchmarks/capacity-cps10/generator/scenarios.py',
    'benchmarks/capacity-cps10/generator/system_sampler.py',
    'research/performance-lab-v3/multi-instance/capacity_services.py',
    'research/performance-lab-v3/multi-instance/p4_cdr.py',
    'research/performance-lab-v3/multi-instance/p4_inventory_postgres.sh',
    'research/performance-lab-v3/candidate/docker-run.py',
    'research/performance-lab-v3/candidate/docker_clock.py',
    'research/performance-lab-v3/candidate/docker-isolated.sh',
    'research/performance-lab-v3/candidate/run-full-sbc-docker.ps1',
    'research/performance-lab-v3/candidate/sample_docker_lab.ps1'
)
$sourceHashes = [ordered]@{}
foreach ($relative in $sources) {
    $sourceHashes[$relative] = (Get-FileHash -LiteralPath (Join-Path $repo $relative)).Hash.ToLowerInvariant()
}
[ordered]@{
    revision = $revision; image = $image; postgres_image = $pgImage; mode = $Mode
    calls = $Calls; window_s = $Window; instances = $Instances; caps = $Caps
    scratch_mib = $ScratchMiB; postgres_tmp_mib = $PostgresTmpMiB
    postgres_long_snapshot = [bool]$PostgresLongSnapshot
    sipp_override_sha256 = $sippOverrideHash
    shards = 8; source_sha256 = $sourceHashes
} | ConvertTo-Json -Depth 4 | Set-Content -Encoding utf8NoBOM (Join-Path $out 'launch-profile.json')
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'docker-isolated.sh') -Destination (Join-Path $out 'runner.sh')
$tsv = Join-Path $out 'host-observations.tsv'
$setup = 'tr -d "\r" < /repo/research/performance-lab-v3/multi-instance/p4_inventory_postgres.sh > /tmp/p4-pg.sh; sh -n /tmp/p4-pg.sh && exec sh /tmp/p4-pg.sh /repo/database/migrations /bin-lab/admin-bootstrap'
$monitorJob = $null
$sampled = $false
$reservation = [System.Threading.Mutex]::new($false, 'Local\LuminorFullSbcDocker')
$reserved = $false

try {
    try { $reserved = $reservation.WaitOne(0) }
    catch [System.Threading.AbandonedMutexException] { $reserved = $true }
    if (!$reserved) { throw 'Outro lançador já reservou a bancada do SBC completo.' }
    $null = & $monitor -Distribution $Distribution -Container $trial -OutputPath (Join-Path $out 'host-preflight.tsv') -ProbeTimeoutSeconds 7 -PreflightOnly

    docker volume create --label $label $volume | Out-Null
    if ($LASTEXITCODE) { throw 'Falha ao criar o volume da rodada.' }
    docker run -d --pull never --network none --read-only --name $pg --label $label --cpuset-cpus 4 `
        --env "LUMINOR_P4_CDR_LONG_SNAPSHOT=$([int]$PostgresLongSnapshot.IsPresent)" `
        --tmpfs "/tmp:rw,size=${PostgresTmpMiB}m" --mount "type=bind,source=$repo,target=/repo,readonly" `
        --mount "type=bind,source=$bin,target=/bin-lab,readonly" `
        --mount "type=volume,src=$volume,dst=/shared" --entrypoint /bin/sh $pgImage -c $setup | Out-Null
    if ($LASTEXITCODE) { throw 'Falha ao iniciar o PostgreSQL da rodada.' }
    $ready = $false
    for ($i = 0; $i -lt 30; $i++) {
        docker exec $pg test -f /shared/ready 2>$null
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        if ((docker inspect -f '{{.State.Running}}' $pg) -ne 'true') { break }
        Start-Sleep -Seconds 1
    }
    if (!$ready) { throw 'PostgreSQL não ficou pronto.' }

    $monitorJob = Start-Job -FilePath $monitor -ArgumentList $Distribution,$trial,$tsv,5,120,6
    $observed = $false
    for ($i = 0; $i -lt 25; $i++) {
        if ((Test-Path -LiteralPath $tsv) -and (Get-Content -LiteralPath $tsv -Tail 1) -match '\t\t1\t$') {
            $observed = $true
            break
        }
        if ($monitorJob.State -eq 'Failed') { break }
        Start-Sleep -Seconds 1
    }
    if (!$observed) { throw 'Monitor não confirmou a bancada livre antes da carga.' }

    docker run -d --name $trial --label $label --pull never --network none --read-only `
        --cap-add NET_ADMIN --cap-add SYS_ADMIN --cap-add SYS_PTRACE --cap-add BPF `
        --tmpfs /clock-bin:rw,exec,nosuid,nodev,size=4m --tmpfs "/scratch:rw,size=${ScratchMiB}m" `
        --tmpfs /tmp:rw,size=64m --tmpfs /browser/tmp:rw,size=128m,mode=1777 --shm-size 128m `
        --cpuset-cpus '6,8,10,12,14,16,18,20,22,24,26,28,30' `
        -e LUMINOR_DOCKER_CLOCK_CONTROL=1 -e LUMINOR_DOCKER_WIRE=1 -e LUMINOR_DOCKER_WIRE_FORMAT=gzip `
        -e LUMINOR_DOCKER_P4_FULL=1 -e LUMINOR_DOCKER_P4_SHARD_COUNT=8 -e LUMINOR_DOCKER_P4_RTP_QUIET=1 `
        -e LUMINOR_DOCKER_P4_SAMPLE_GUARD=1 -e HOME=/tmp -e TMPDIR=/tmp -e XDG_CONFIG_HOME=/tmp -e NODE_PATH=/modules `
        @sippArgs `
        --mount "type=bind,source=$repo,target=/repo,readonly" `
        --mount "type=bind,source=$runtimePath,target=/runtime,readonly" `
        --mount "type=bind,source=$bin,target=/bin-lab,readonly" `
        --mount "type=bind,source=$out,target=/evidence" --mount "type=volume,src=$volume,dst=/shared" `
        --mount "type=bind,source=$modules,target=/browser/modules,readonly" `
        --mount "type=bind,source=$probe,target=/browser/probe/p4_console_probe.cjs,readonly" `
        --mount "type=bind,source=$web,target=/web,readonly" `
        --mount 'type=volume,src=luminor-benchmark-ryzen-lock,dst=/lock' --entrypoint /usr/bin/flock `
        $image -n /lock/lock unshare --pid --fork --kill-child --mount-proc /bin/bash `
        /evidence/runner.sh $Mode $Calls $Window $Instances $Caps | Out-Null
    if ($LASTEXITCODE) { throw 'Falha ao iniciar o SBC da rodada.' }

    $clock = [System.Diagnostics.Stopwatch]::StartNew()
    $sampleAt = [Math]::Clamp($Calls / $Caps + $Window / 2, 20, 100)
    $contended = $false
    $observationsRead = 0
    while ((docker inspect -f '{{.State.Running}}' $trial) -eq 'true') {
        if (!$sampled -and $clock.Elapsed.TotalSeconds -ge $sampleAt) {
            $sample = @(docker exec $pg sh -c 'for f in cpu.stat memory.current memory.peak cpuset.cpus.effective; do printf "%s\n" "$f"; cat "/sys/fs/cgroup/$f"; done')
            if ($LASTEXITCODE -eq 0) {
                @([DateTimeOffset]::UtcNow.ToString('o')) + $sample |
                    Set-Content -Encoding utf8NoBOM (Join-Path $out 'postgres-resources-sample.txt')
                $sampled = $true
            }
        }
        $conflict = $null
        foreach ($line in (Get-Content -LiteralPath $tsv | Select-Object -Skip $observationsRead)) {
            $fields = $line -split "`t",4
            if ($fields.Count -ne 4) { break }
            $observationsRead++
            $foreign = @($fields[1] -split ',' | Where-Object { $_ -and $_ -cne $trial })
            $competingWsl = $fields[2] -eq '0' -and $fields[3] -match '^[1-9][0-9]*(,[1-9][0-9]*)*$'
            if ($foreign.Count -or $competingWsl) { $conflict = $line; break }
        }
        if ($conflict -or $monitorJob.State -eq 'Failed') {
            @([DateTimeOffset]::UtcNow.ToString('o'), $conflict, $monitorJob.State) |
                Set-Content -Encoding utf8NoBOM (Join-Path $out 'invalidated-host-observation.txt')
            $contended = $true
            docker stop --time 20 $trial | Out-Null
            if ($LASTEXITCODE) { throw 'Falha ao encerrar o contêiner da rodada.' }
            break
        }
        Start-Sleep -Seconds 5
    }
    if ($LASTEXITCODE) { throw 'Falha ao consultar o estado do ensaio.' }
    $null = Wait-Job $monitorJob -Timeout 25
    Receive-Job $monitorJob
    $exitCode = docker inspect -f '{{.State.ExitCode}}' $trial
    if ($LASTEXITCODE) { throw 'Falha ao consultar o resultado do executor.' }
    if ($contended) { throw 'Rodada invalidada pela observação da bancada.' }
    if ($exitCode -ne '0') { throw "O executor terminou com código $exitCode." }
    if ($monitorJob.State -ne 'Completed' -or !$sampled) {
        throw 'Cobertura do monitor ou amostra do PostgreSQL incompleta.'
    }
}
finally {
    try {
        if ($reserved) {
            if ($null -ne $monitorJob) {
                try {
                    if ($monitorJob.State -eq 'Running') { Stop-Job $monitorJob }
                    Remove-Job $monitorJob
                }
                catch { Write-Warning 'Não foi possível remover o observador desta rodada.' }
            }
            foreach ($item in @(@{Name=$trial; Log='executor.log'}, @{Name=$pg; Log='postgres-provision.log'})) {
                try {
                    $owner = docker inspect -f '{{ index .Config.Labels "io.luminor.lab-run" }}' $item.Name 2>$null
                    if ($LASTEXITCODE -eq 0 -and $owner -ceq $id) {
                        try { docker logs $item.Name 2>&1 | Set-Content -Encoding utf8NoBOM (Join-Path $out $item.Log) }
                        catch { Write-Warning "Não foi possível salvar $($item.Log)." }
                        docker stop --time 20 $item.Name | Out-Null
                        docker rm $item.Name | Out-Null
                        if ($LASTEXITCODE) { Write-Warning "Contêiner da rodada preservado: $($item.Name)" }
                    }
                }
                catch { Write-Warning "Não foi possível limpar $($item.Name)." }
            }
            try {
                $owner = docker volume inspect -f '{{ index .Labels "io.luminor.lab-run" }}' $volume 2>$null
                if ($LASTEXITCODE -eq 0 -and $owner -ceq $id) {
                    docker volume rm $volume | Out-Null
                    if ($LASTEXITCODE) { Write-Warning "Volume da rodada preservado: $volume" }
                }
            }
            catch { Write-Warning "Não foi possível limpar o volume da rodada $volume." }
        }
    }
    finally {
        if ($reserved) { $reservation.ReleaseMutex() }
        $reservation.Dispose()
    }
}
