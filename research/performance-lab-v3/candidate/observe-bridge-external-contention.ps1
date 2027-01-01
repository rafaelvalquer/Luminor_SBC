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
        $timestamp = [DateTimeOffset]::UtcNow
        $sampleStatus = if ($khomp.Count -or $pauseMissing -or $wsl.Status -eq 0) { 'busy' }
                        elseif ($docker.TimedOut -or $docker.ExitCode -ne 0 -or $wsl.Status -ne 1) { 'unknown' }
                        else { 'quiet' }
        $row = [ordered]@{
            utc = $timestamp.ToString('o')
            status = $sampleStatus
            khomp = $khomp
            paused_khomp = $paused
            wsl = @($wsl.Origins)
            wsl_process_details = @($wsl.Details)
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
