param(
    [Parameter(Mandatory)][string]$OutputDirectory,
    [Parameter(Mandatory)][string]$NativeCommandHelper,
    [string]$HistoricalDistribution = 'LuminorP7Debian13',
    [ValidatePattern('^khomp-lab-vsbc-[A-Za-z0-9_.-]+$')][string]$PausedKhomp
)

$ErrorActionPreference = 'Stop'
. $NativeCommandHelper
function Get-BridgeWslSnapshot([string]$ExcludeDistribution) {
    $encoding = if ($env:WSL_UTF8 -eq '1') { [Text.Encoding]::UTF8 } else { [Text.Encoding]::Unicode }
    $list = Invoke-LabNativeCommand 'wsl.exe' @('--list','--running','--quiet') 4 $encoding
    if ($list.TimedOut -or $list.ExitCode -ne 0 -or !$list.Lines.Count) {
        return @{ Status = 2; Origins = @(); Details = @() }
    }
    $names = @($list.Lines | ForEach-Object { $_.Trim([char]0xFEFF).Trim() })
    if ($names | Where-Object { !$_ -or $_.StartsWith('-') -or $_ -match '[\x00-\x1f\x7f\ufffd]' }) {
        return @{ Status = 2; Origins = @(); Details = @() }
    }
    $details = @(
        foreach ($name in ($names | Select-Object -Unique)) {
            if ($name -eq $ExcludeDistribution) { continue }
            $ps = Invoke-LabNativeCommand 'wsl.exe' @('-d',$name,'--exec','ps','-eo','pid=,ppid=,stat=,comm=') 4
            if ($ps.TimedOut -or $ps.ExitCode -ne 0 -or !$ps.Lines.Count) {
                return @{ Status = 2; Origins = @(); Details = @() }
            }
            foreach ($line in $ps.Lines) {
                if ($line -notmatch '^\s*(?<pid>\d+)\s+(?<parent>\d+)\s+(?<state>[A-Za-z]\S*)\s+(?<name>\S.*?)\s*$') {
                    return @{ Status = 2; Origins = @(); Details = @() }
                }
                $process = $Matches
                $command = $process.name -creplace ' <defunct>$', ''
                if ($command -cnotmatch '^(qemu-system-x86(?:_64)?|sipp|rtpengine|opensips)$') { continue }
                [ordered]@{
                    distro = [uri]::EscapeDataString($name)
                    pid = [int]$process.pid
                    ppid = [int]$process.parent
                    name = $command
                    state = $process.state
                }
            }
        }
    )
    return @{
        Status = [int]($details.Count -eq 0)
        Origins = @($details | ForEach-Object { "$($_.distro)/$($_.pid)" })
        Details = $details
    }
}

function Test-BridgeFrozenKhompProcess($Process, [string]$ContainerId) {
    if ($Process.distro -cne 'docker-desktop' -or $ContainerId -cnotmatch '^[0-9a-f]{64}$') { return $false }
    $probe = @'
set -eu
entry=$(cat "/proc/$1/cgroup")
case "$entry" in 0::/*) group=${entry#0::} ;; *) exit 2 ;; esac
case "$group" in */"$2"|*/docker-"$2".scope) ;; *) exit 1 ;; esac
grep -qx 'frozen 1' "/sys/fs/cgroup$group/cgroup.events"
'@
    $verification = Invoke-LabNativeCommand 'wsl.exe' @('-d','docker-desktop','--exec','sh','-c',($probe -replace '\r',''),'bridge-freezer',
        [string]$Process.pid,$ContainerId) 4
    return !$verification.TimedOut -and $verification.ExitCode -eq 0
}

$stop = Join-Path $OutputDirectory 'stop'
$samples = Join-Path $OutputDirectory 'external-contention-samples.jsonl'
$started = [DateTimeOffset]::UtcNow
$eventProgram = [Diagnostics.ProcessStartInfo]::new('docker.exe')
$eventProgram.UseShellExecute = $false
$eventProgram.CreateNoWindow = $true
$eventProgram.RedirectStandardOutput = $true
$eventProgram.RedirectStandardError = $true
foreach ($argument in @('events','--since',$started.ToString('o'),
        '--filter','type=container','--filter','event=start','--filter','event=restart',
        '--filter','event=unpause','--filter','event=rename',
        '--format','{{.TimeNano}} {{.Action}} {{index .Actor.Attributes "name"}}')) {
    $eventProgram.ArgumentList.Add($argument)
}

$status = 'PASS'
$failure = $null
$contentionEvents = @()
$observer = $null
$count = 0
try {
    $observer = [Diagnostics.Process]::Start($eventProgram)
    $eventOutput = $observer.StandardOutput.ReadToEndAsync()
    $eventError = $observer.StandardError.ReadToEndAsync()
    do {
        if ($observer.HasExited) { throw 'O stream de eventos Docker encerrou antes do fim.' }
        $lastSample = Test-Path -LiteralPath $stop
        $docker = Invoke-LabNativeCommand 'docker.exe' @('ps','--format','{{.Names}} {{.State}}') 4
        $contenders = @($docker.Lines | Where-Object { $_ -match '^khomp-lab-vsbc-' })
        $paused = @($contenders | Where-Object { $PausedKhomp -and $_ -ceq "$PausedKhomp paused" })
        $khomp = @($contenders | Where-Object { $_ -cnotin $paused })
        $pauseMissing = $PausedKhomp -and $paused.Count -ne 1
        $wsl = Get-BridgeWslSnapshot $HistoricalDistribution
        $frozenProcesses = @()
        if ($paused.Count -eq 1 -and $wsl.Status -eq 0 -and @($wsl.Details | Where-Object distro -CEQ 'docker-desktop').Count) {
            $inspect = Invoke-LabNativeCommand 'docker.exe' @('inspect','--format','{{.Id}} {{.State.Paused}}',$PausedKhomp) 4
            if (!$inspect.TimedOut -and $inspect.ExitCode -eq 0 -and $inspect.Lines.Count -eq 1 -and
                $inspect.Lines[0] -cmatch '^([0-9a-f]{64}) true$') {
                $containerId = $Matches[1]
                $frozenProcesses = @($wsl.Details | Where-Object { Test-BridgeFrozenKhompProcess $_ $containerId })
                $wsl.Details = @($wsl.Details | Where-Object { $_ -notin $frozenProcesses })
                $wsl.Origins = @($wsl.Details | ForEach-Object { "$($_.distro)/$($_.pid)" })
                $wsl.Status = [int]($wsl.Details.Count -eq 0)
            }
        }
        $timestamp = [DateTimeOffset]::UtcNow
        $sampleStatus = if ($khomp.Count -or $pauseMissing -or $wsl.Status -eq 0) { 'busy' }
                        elseif ($docker.TimedOut -or $docker.ExitCode -ne 0 -or $wsl.Status -ne 1) { 'unknown' }
                        else { 'quiet' }
        $systemDrive = Get-PSDrive -Name C -ErrorAction SilentlyContinue
        $evidenceDrive = Get-PSDrive -Name E -ErrorAction SilentlyContinue
        $dockerDisk = Get-Item -LiteralPath (Join-Path $env:LOCALAPPDATA 'Docker/wsl/disk/docker_data.vhdx') -ErrorAction SilentlyContinue
        $diskSample = [ordered]@{
            c_free_bytes = $systemDrive.Free
            e_free_bytes = $evidenceDrive.Free
            default_docker_vhdx_length_bytes = $dockerDisk.Length
            default_docker_vhdx_last_write_utc = if ($dockerDisk) { $dockerDisk.LastWriteTimeUtc.ToString('o') }
        }
        $row = [ordered]@{
            disks = $diskSample
            utc = $timestamp.ToString('o')
            status = $sampleStatus
            khomp = $khomp
            paused_khomp = $paused
            wsl = @($wsl.Origins)
            wsl_process_details = @($wsl.Details)
            frozen_khomp_wsl_processes = $frozenProcesses
            wsl_probe_status = $wsl.Status
            docker_exit_code = $docker.ExitCode
        }
        [IO.File]::AppendAllText($samples, ($row | ConvertTo-Json -Compress) + "`n", [Text.UTF8Encoding]::new($false))
        $count++
        if ($sampleStatus -ne 'quiet') { throw "Observação de concorrência: $sampleStatus." }
        if (!$lastSample) { Start-Sleep -Seconds 3 }
    } until ($lastSample)
    if ($observer.HasExited) { throw 'O stream de eventos Docker perdeu a cobertura.' }
}
catch {
    $status = 'INVALID_MEASUREMENT'
    $failure = $_.Exception.Message
}
finally {
    if ($null -ne $observer) {
        if (!$observer.HasExited) {
            try { $observer.Kill() } catch [InvalidOperationException] { if (!$observer.HasExited) { throw } }
        }
        if (!$observer.WaitForExit(2500) -or !$eventOutput.Wait(2500) -or !$eventError.Wait(2500)) {
            $status = 'INVALID_MEASUREMENT'
            $failure = 'Não foi possível concluir a captura de eventos Docker.'
        } else {
            $contentionEvents = @($eventOutput.Result -split '\r?\n' | Where-Object {
                $_ -match '^\d+ (start|restart|unpause|rename) khomp-lab-vsbc-'
            })
            if ($contentionEvents.Count -or $eventError.Result.Trim()) {
                $status = 'INVALID_MEASUREMENT'
                if (!$failure) { $failure = 'Docker reportou concorrência ou falha no stream de eventos.' }
            }
        }
        $observer.Dispose()
    }
    [ordered]@{
        scope = 'bridge_external_docker_and_wsl_contention'
        started_utc = $started.ToString('o')
        finished_utc = [DateTimeOffset]::UtcNow.ToString('o')
        status = $status
        reason = $failure
        sample_count = $count
        required_paused_khomp = $PausedKhomp
        khomp_lifecycle_events = $contentionEvents
    } | ConvertTo-Json -Depth 3 | Set-Content -Encoding utf8NoBOM (Join-Path $OutputDirectory 'external-contention-result.json')
}
if ($status -ne 'PASS') { exit 2 }
