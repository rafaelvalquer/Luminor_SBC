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
    [ValidateRange(800000,2000000)][int]$RtpSamplePackets = 800000,
    [ValidateRange(8192,131072)][int]$WireBufferKiB = 8192,
    [ValidateRange(256,2048)][int]$PostgresTmpMiB = 256,
    [switch]$PostgresLongSnapshot,
    [string]$Distribution = 'LuminorP7Debian13',
    [string]$SippBinary,
    [ValidatePattern('^[a-fA-F0-9]{64}$')][string]$SippSha256,
    [switch]$NgDiagnostic,
    [switch]$SchedDiagnostic,
    [switch]$RotateRelayCpus,
    [switch]$SchedCpuOccupancy,
    [ValidateRange(1,3)][int]$SchedRtpSample,
    [switch]$UdpStageDiagnostic,
    [ValidateRange(8192,131072)][int]$UdpStageRecords = 8192,
    [switch]$SipProcessOrder
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
if ($Calls % 8 -ne 0) { throw 'Divida as chamadas igualmente pelos oito shards.' }
$minimumScratchForLargerSamples = [Math]::Ceiling(3L * $RtpSamplePackets * 272 / 1MB) + 192
if ($RtpSamplePackets -gt 800000 -and $ScratchMiB -lt $minimumScratchForLargerSamples) {
    throw "As três amostras RTP ampliadas exigem pelo menos $minimumScratchForLargerSamples MiB em ScratchMiB."
}
# Espelha o contrato de --p4-rtp-quiet no gerador antes de criar recursos Docker.
$quietAndMarginMs = 1160
if ((50 * $Calls) % $Caps -ne 0 -or (1000 * $Window - $quietAndMarginMs) * $Caps -le 1000 * $Calls) {
    throw 'A janela do Perfil F deve exceder a duração do diálogo mais 1,160 s, com mídia em múltiplos de 20 ms.'
}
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
if (($NgDiagnostic -or $SchedDiagnostic) -and ($Mode -cne 'bridge' -or $Caps -ne 10 -or $Calls -gt 752 -or $Window -gt 120)) {
    throw 'O diagnóstico exige Bridge, 10 CAPS, até c752 e até 120 s.'
}
if ($RotateRelayCpus -and (!$SchedDiagnostic -or $Instances -ne 4)) {
    throw 'A rotação de CPUs exige diagnóstico de escalonamento Bridge 4×1.'
}
if ($SchedCpuOccupancy -and (!$SchedDiagnostic -or $Instances -ne 4)) {
    throw 'A ocupação de CPUs exige diagnóstico de escalonamento Bridge 4×1.'
}
if ($SchedRtpSample -and !$SchedDiagnostic) {
    throw 'A seleção de recorte RTP exige diagnóstico de escalonamento.'
}
if ($PSBoundParameters.ContainsKey('UdpStageRecords') -and !$UdpStageDiagnostic) {
    throw 'A capacidade em registros exige -UdpStageDiagnostic.'
}
$stageRecords = if ($UdpStageDiagnostic) { $UdpStageRecords }
if ($UdpStageDiagnostic -and (!$SchedDiagnostic -or $SchedRtpSample -ne 1 -or $Mode -cne 'bridge' -or
        $Calls -ne 32 -or $Window -ne 30 -or $Instances -ne 4 -or $Caps -ne 10 -or $RotateRelayCpus)) {
    throw 'A sonda UDP exige Bridge 4×1, c32/30 s, 10 CAPS, afinidade padrão e -SchedDiagnostic -SchedRtpSample 1.'
}
if ($SipProcessOrder -and ($Mode -cne 'bridge' -or $Instances -ne 4 -or $Caps -ne 10 -or
        $Calls -gt 752 -or $Window -gt 120 -or $NgDiagnostic -or $SchedDiagnostic)) {
    throw 'A ordem SIP/NG por processo exige Bridge 4×1, 10 CAPS, até c752/120 s e sem outras sondas.'
}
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

$script:preserveRun = $false
. (Join-Path $PSScriptRoot 'invoke-lab-native-command.ps1')

function Suspend-RunControl([string]$Reason, [string]$Operation) {
    $script:preserveRun = $true
    [ordered]@{
        timestamp_utc = [DateTimeOffset]::UtcNow.ToString('o')
        reason = $Reason
        operation = $Operation
        trial = $trial
        postgres = $pg
        volume = $volume
        label = $label
    } | ConvertTo-Json | Set-Content -Encoding utf8NoBOM (Join-Path $out 'docker-control-interrupted.json')
    throw "Controle da rodada interrompido ($Reason, $Operation). Confirme o estado pelo rótulo $label."
}

function Invoke-RunDocker([string[]]$ArgumentList, [int]$TimeoutSeconds = 7) {
    $command = Invoke-LabNativeCommand 'docker.exe' $ArgumentList $TimeoutSeconds
    if ($command.TimedOut) { Suspend-RunControl "timeout de ${TimeoutSeconds}s" $ArgumentList[0] }
    return $command
}

$imageProbe = Invoke-RunDocker @('image','inspect','-f','{{.Id}}','luminor-p4-console-gate:isolated')
$image = $imageProbe.Lines -join ''
if ($imageProbe.ExitCode -ne 0 -or $image -notmatch '^sha256:[a-f0-9]{64}$') { throw 'Imagem local do SBC indisponível.' }
$pgImageProbe = Invoke-RunDocker @('image','inspect','-f','{{.Id}}','luminor-alpha-postgres-py:local')
$pgImage = $pgImageProbe.Lines -join ''
if ($pgImageProbe.ExitCode -ne 0 -or $pgImage -notmatch '^sha256:[a-f0-9]{64}$') { throw 'Imagem local do PostgreSQL indisponível.' }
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
    'research/performance-lab-v3/candidate/sip_process_order.c',
    'research/performance-lab-v3/candidate/ng_probe.py',
    'research/performance-lab-v3/network/bridge_sched_trace.py',
    'research/performance-lab-v3/network/virtio_sched_trace.py',
    'research/performance-lab-v3/network/virtio_sched_tid.c',
    'research/performance-lab-v3/candidate/docker-isolated.sh',
    'research/performance-lab-v3/candidate/run-full-sbc-docker.ps1',
    'research/performance-lab-v3/candidate/sample_docker_lab.ps1',
    'research/performance-lab-v3/candidate/invoke-lab-native-command.ps1'
)
if ($UdpStageDiagnostic) {
    $sources += @(
        'benchmarks/capacity-cps10/generator/bridge_udp_probe.py',
        'research/performance-lab-v3/native-rtp/bridge_udp_stage.c',
        'research/performance-lab-v3/native-rtp/audit_bridge_udp_stage.py',
        'research/performance-lab-v3/native-rtp/audit_p4_udp_stage.py'
    )
}
$sourceHashes = [ordered]@{}
foreach ($relative in $sources) {
    $sourceHashes[$relative] = (Get-FileHash -LiteralPath (Join-Path $repo $relative)).Hash.ToLowerInvariant()
}
[ordered]@{
    revision = $revision; image = $image; postgres_image = $pgImage; mode = $Mode
    calls = $Calls; window_s = $Window; instances = $Instances; caps = $Caps
    scratch_mib = $ScratchMiB; postgres_tmp_mib = $PostgresTmpMiB
    rtp_sample_packets = $RtpSamplePackets; wire_buffer_kib = $WireBufferKiB
    postgres_long_snapshot = [bool]$PostgresLongSnapshot
    sipp_override_sha256 = $sippOverrideHash
    ng_diagnostic = [bool]$NgDiagnostic
    sched_diagnostic = [bool]$SchedDiagnostic
    rotate_relay_cpus = [bool]$RotateRelayCpus
    sched_cpu_occupancy = [bool]$SchedCpuOccupancy
    sched_rtp_sample = $SchedRtpSample
    udp_stage_diagnostic = [bool]$UdpStageDiagnostic
    udp_stage_records = $stageRecords
    sip_process_order = [bool]$SipProcessOrder
    shards = 8; source_sha256 = $sourceHashes
} | ConvertTo-Json -Depth 4 | Set-Content -Encoding utf8NoBOM (Join-Path $out 'launch-profile.json')
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'docker-isolated.sh') -Destination (Join-Path $out 'runner.sh')
$tsv = Join-Path $out 'host-observations.tsv'
$setup = 'tr -d "\r" < /repo/research/performance-lab-v3/multi-instance/p4_inventory_postgres.sh > /tmp/p4-pg.sh; sh -n /tmp/p4-pg.sh && exec sh /tmp/p4-pg.sh /repo/database/migrations /bin-lab/admin-bootstrap'
$monitorJob = $null
$sampled = $false
$reservation = [System.Threading.Mutex]::new($false, 'Local\LuminorFullSbcDocker')
$reserved = $false
$resourcesAttempted = $false

try {
    try { $reserved = $reservation.WaitOne(0) }
    catch [System.Threading.AbandonedMutexException] { $reserved = $true }
    if (!$reserved) { throw 'Outro lançador já reservou a bancada do SBC completo.' }
    $null = & $monitor -Distribution $Distribution -Container $trial -OutputPath (Join-Path $out 'host-preflight.tsv') -ProbeTimeoutSeconds 7 -PreflightOnly

    $previousContainers = Invoke-RunDocker @('ps','-a','--filter','label=io.luminor.lab-run','--format','{{.Names}}')
    $previousVolumes = Invoke-RunDocker @('volume','ls','--filter','label=io.luminor.lab-run','--format','{{.Name}}')
    if ($previousContainers.ExitCode -ne 0 -or $previousVolumes.ExitCode -ne 0) {
        Suspend-RunControl 'inventário anterior indeterminado' 'preflight'
    }
    $previous = @($previousContainers.Lines | Where-Object { $_ -cmatch '^luminor-(v3-full|p4-pg)-[a-f0-9]{10}$' })
    $previous += @($previousVolumes.Lines | Where-Object { $_ -cmatch '^luminor-p4-db-[a-f0-9]{10}$' })
    if ($previous.Count) {
        throw "Reconcilie os recursos de ensaios anteriores antes da carga: $($previous -join ', ')."
    }

    $resourcesAttempted = $true
    $created = Invoke-RunDocker @('volume','create','--label',$label,$volume)
    if ($created.ExitCode -ne 0) { throw 'Falha ao criar o volume da rodada.' }
    $pgArguments = @(
        'run','-d','--pull','never','--network','none','--read-only','--name',$pg,'--label',$label,'--cpuset-cpus','4',
        '--env',"LUMINOR_P4_CDR_LONG_SNAPSHOT=$([int]$PostgresLongSnapshot.IsPresent)",
        '--tmpfs',"/tmp:rw,size=${PostgresTmpMiB}m",'--mount',"type=bind,source=$repo,target=/repo,readonly",
        '--mount',"type=bind,source=$bin,target=/bin-lab,readonly",
        '--mount',"type=volume,src=$volume,dst=/shared",'--entrypoint','/bin/sh',$pgImage,'-c',$setup
    )
    $started = Invoke-RunDocker $pgArguments 30
    if ($started.ExitCode -ne 0) { throw 'Falha ao iniciar o PostgreSQL da rodada.' }
    $ready = $false
    for ($i = 0; $i -lt 30; $i++) {
        $check = Invoke-RunDocker @('exec',$pg,'test','-f','/shared/ready')
        if ($check.ExitCode -eq 0) { $ready = $true; break }
        $pgState = Invoke-RunDocker @('inspect','-f','{{.State.Running}}',$pg)
        if ($pgState.ExitCode -ne 0 -or ($pgState.Lines -join '') -ne 'true') { break }
        Start-Sleep -Seconds 1
    }
    if (!$ready) { throw 'PostgreSQL não ficou pronto.' }

    $monitorJob = Start-Job -ArgumentList $monitor,$Distribution,$trial,$tsv -ScriptBlock {
        param($MonitorPath, $WslDistribution, $TrialName, $TsvPath)
        $ErrorActionPreference = 'Stop'
        & $MonitorPath -Distribution $WslDistribution -Container $TrialName -OutputPath $TsvPath `
            -IntervalSeconds 5 -StartTimeoutSeconds 120 -ProbeTimeoutSeconds 6
    }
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

    $trialArguments = @(
        'run','-d','--name',$trial,'--label',$label,'--pull','never','--network','none','--read-only',
        '--cap-add','NET_ADMIN','--cap-add','SYS_ADMIN','--cap-add','SYS_PTRACE','--cap-add','BPF',
        '--tmpfs','/clock-bin:rw,exec,nosuid,nodev,size=4m','--tmpfs',"/scratch:rw,size=${ScratchMiB}m",
        '--tmpfs','/tmp:rw,size=64m','--tmpfs','/browser/tmp:rw,size=128m,mode=1777','--shm-size','128m',
        '--cpuset-cpus','6,8,10,12,14,16,18,20,22,24,26,28,30',
        '-e','LUMINOR_DOCKER_CLOCK_CONTROL=1','-e','LUMINOR_DOCKER_WIRE=1','-e','LUMINOR_DOCKER_WIRE_FORMAT=gzip',
        '-e','LUMINOR_DOCKER_P4_FULL=1','-e','LUMINOR_DOCKER_P4_SHARD_COUNT=8','-e','LUMINOR_DOCKER_P4_RTP_QUIET=1',
        '-e','LUMINOR_DOCKER_P4_SAMPLE_GUARD=1','-e','HOME=/tmp','-e','TMPDIR=/tmp','-e','XDG_CONFIG_HOME=/tmp',
        '-e',"LUMINOR_DOCKER_RTP_SAMPLE_PACKETS=$RtpSamplePackets",'-e',"LUMINOR_DOCKER_WIRE_BUFFER_KIB=$WireBufferKiB",
        '-e','NODE_PATH=/modules','-e',"LUMINOR_DOCKER_NG_DIAGNOSTIC=$([int]$NgDiagnostic.IsPresent)",
        '-e',"LUMINOR_DOCKER_SCHED_DIAGNOSTIC=$([int]$SchedDiagnostic.IsPresent)",
        '-e',"LUMINOR_DOCKER_ROTATE_RELAY_CPUS=$([int]$RotateRelayCpus.IsPresent)",
        '-e',"LUMINOR_DOCKER_SCHED_CPU_OCCUPANCY=$([int]$SchedCpuOccupancy.IsPresent)",
        '-e',"LUMINOR_DOCKER_SCHED_RTP_SAMPLE=$SchedRtpSample",
        '-e',"LUMINOR_DOCKER_UDP_STAGE_DIAGNOSTIC=$([int]$UdpStageDiagnostic.IsPresent)",
        '-e',"LUMINOR_DOCKER_UDP_STAGE_RECORDS=$stageRecords",
        '-e',"LUMINOR_DOCKER_SIP_PROCESS_ORDER=$([int]$SipProcessOrder.IsPresent)"
    ) + $sippArgs + @(
        '--mount',"type=bind,source=$repo,target=/repo,readonly",
        '--mount',"type=bind,source=$runtimePath,target=/runtime,readonly",
        '--mount',"type=bind,source=$bin,target=/bin-lab,readonly",
        '--mount',"type=bind,source=$out,target=/evidence",'--mount',"type=volume,src=$volume,dst=/shared",
        '--mount',"type=bind,source=$modules,target=/browser/modules,readonly",
        '--mount',"type=bind,source=$probe,target=/browser/probe/p4_console_probe.cjs,readonly",
        '--mount',"type=bind,source=$web,target=/web,readonly",
        '--mount','type=volume,src=luminor-benchmark-ryzen-lock,dst=/lock','--entrypoint','/usr/bin/flock',
        $image,'-n','/lock/lock','unshare','--pid','--fork','--kill-child','--mount-proc','/bin/bash',
        '/evidence/runner.sh',$Mode,$Calls,$Window,$Instances,$Caps
    )
    $started = Invoke-RunDocker $trialArguments 30
    if ($started.ExitCode -ne 0) { throw 'Falha ao iniciar o SBC da rodada.' }

    $clock = [System.Diagnostics.Stopwatch]::StartNew()
    $sampleAt = [Math]::Clamp($Calls / $Caps + $Window / 2, 20, 100)
    $contended = $false
    $observationsRead = 0
    while ($true) {
        $trialState = Invoke-RunDocker @('inspect','-f','{{.State.Running}}',$trial)
        $running = $trialState.Lines -join ''
        if ($trialState.ExitCode -ne 0 -or $running -cnotin 'true','false') {
            Suspend-RunControl 'estado do executor indeterminado' 'inspect'
        }
        if ($running -ceq 'false') { break }

        $conflict = $null
        foreach ($line in (Get-Content -LiteralPath $tsv | Select-Object -Skip $observationsRead)) {
            $fields = $line -split "`t",4
            if ($fields.Count -ne 4) { break }
            $observationsRead++
            $foreign = @($fields[1] -split ',' | Where-Object { $_ -and $_ -cne $trial })
            $competingWsl = $fields[2] -eq '0' -and $fields[3] -match '^[1-9][0-9]*(,[1-9][0-9]*)*$'
            if ($foreign.Count -or $competingWsl) { $conflict = $line; break }
        }
        if ($conflict) {
            @([DateTimeOffset]::UtcNow.ToString('o'), $conflict, $monitorJob.State) |
                Set-Content -Encoding utf8NoBOM (Join-Path $out 'invalidated-host-observation.txt')
            $contended = $true
            $stopped = Invoke-RunDocker @('stop','--time','20',$trial) 25
            if ($stopped.ExitCode -ne 0) { Suspend-RunControl 'encerramento do executor indeterminado' 'stop' }
            break
        }
        if ($monitorJob.State -notin 'Running','NotStarted') {
            Suspend-RunControl 'observador indisponível' 'host-observer'
        }
        if (!$sampled -and $clock.Elapsed.TotalSeconds -ge $sampleAt) {
            $sample = Invoke-RunDocker @('exec',$pg,'sh','-c','for f in cpu.stat memory.current memory.peak cpuset.cpus.effective; do printf "%s\n" "$f"; cat "/sys/fs/cgroup/$f"; done')
            if ($sample.ExitCode -eq 0) {
                @([DateTimeOffset]::UtcNow.ToString('o')) + $sample.Lines |
                    Set-Content -Encoding utf8NoBOM (Join-Path $out 'postgres-resources-sample.txt')
                $sampled = $true
            }
        }
        Start-Sleep -Seconds 5
    }
    $null = Wait-Job $monitorJob -Timeout 25
    if (!$contended -and $monitorJob.State -ne 'Completed') {
        Suspend-RunControl 'observador sem encerramento confirmado' 'host-observer'
    }
    Receive-Job $monitorJob
    $trialExit = Invoke-RunDocker @('inspect','-f','{{.State.ExitCode}}',$trial)
    $exitCode = $trialExit.Lines -join ''
    if ($trialExit.ExitCode -ne 0) { throw 'Falha ao consultar o resultado do executor.' }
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
            if ($resourcesAttempted -and !$script:preserveRun) {
                try {
                    $inventory = Invoke-RunDocker @('ps','-a','--filter',"label=$label",'--format','{{.Names}}')
                    if ($inventory.ExitCode -ne 0) { Suspend-RunControl 'inventário da rodada indeterminado' 'ps' }
                    foreach ($item in @(@{Name=$trial; Log='executor.log'}, @{Name=$pg; Log='postgres-provision.log'})) {
                        if ($item.Name -cnotin $inventory.Lines) { continue }
                        $owner = Invoke-RunDocker @('inspect','-f','{{.Id}} {{index .Config.Labels "io.luminor.lab-run"}}',$item.Name)
                        $identity = $owner.Lines -join ''
                        if ($owner.ExitCode -ne 0) { Suspend-RunControl 'identidade do contêiner indeterminada' 'inspect' }
                        if ($identity -cmatch "^([a-f0-9]{64}) $id$") { $containerId = $Matches[1] }
                        else { Suspend-RunControl 'identidade do contêiner divergente' 'inspect' }
                        $logs = Invoke-RunDocker @('logs',$containerId) 15
                        if ($logs.ExitCode -ne 0) { Suspend-RunControl 'coleta de log do contêiner incompleta' 'logs' }
                        @($logs.Lines) + @($logs.ErrorText) |
                            Set-Content -Encoding utf8NoBOM (Join-Path $out $item.Log)
                        $stopped = Invoke-RunDocker @('stop','--time','20',$containerId) 25
                        if ($stopped.ExitCode -ne 0) { throw "Contêiner da rodada preservado: $($item.Name)" }
                        $removed = Invoke-RunDocker @('rm',$containerId)
                        if ($removed.ExitCode -ne 0) { throw "Contêiner da rodada preservado: $($item.Name)" }
                    }
                    $owner = Invoke-RunDocker @('volume','inspect','-f','{{ index .Labels "io.luminor.lab-run" }}',$volume)
                    if ($owner.ExitCode -eq 0 -and ($owner.Lines -join '') -ceq $id) {
                        $removed = Invoke-RunDocker @('volume','rm',$volume)
                        if ($removed.ExitCode -ne 0) { throw "Volume da rodada preservado: $volume" }
                    }
                }
                catch { Write-Warning $_.Exception.Message }
            }
        }
    }
    finally {
        if ($reserved) { $reservation.ReleaseMutex() }
        $reservation.Dispose()
    }
}
