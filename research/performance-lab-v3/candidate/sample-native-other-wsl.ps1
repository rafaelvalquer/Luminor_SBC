param(
    [Parameter(Mandatory)][string]$Distribution,
    [Parameter(Mandatory)][string]$OutputPath,
    [switch]$PersistentWsl,
    [string]$StopPath
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'invoke-lab-native-command.ps1')
$absolute = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath)
$stream = [IO.File]::Open($absolute, 'CreateNew', 'Write', 'Read')
$writer = [IO.StreamWriter]::new($stream, [Text.UTF8Encoding]::new($false))
$writer.NewLine = "`n"
$writer.AutoFlush = $true
$streams = @{}
$expected = @()
try {
    if ($PersistentWsl) {
        . (Join-Path $PSScriptRoot 'persistent-wsl-observation.ps1')
        $expected = @(Get-LabRunningWsl $Distribution)
        foreach ($name in $expected) { $streams[$name] = Start-LabWslStream $name }
    }
    while ($true) {
        if ($PersistentWsl) {
            try {
                $running = @(Get-LabRunningWsl $Distribution)
                if (($running -join "`n") -cne ($expected -join "`n")) { throw 'wsl-running-set-changed' }
                # Ainda não existe amostra de admissão enquanto algum stream inicializa.
                $deadline = [DateTimeOffset]::UtcNow.AddSeconds(20)
                do {
                    $wsl = Read-LabWslStreams $streams
                    if ($wsl.Status -ne 2) { break }
                    if ([DateTimeOffset]::UtcNow -ge $deadline) {
                        $missing = @($streams.Keys | Where-Object { $null -eq $streams[$_].Epoch })
                        throw "wsl-stream-startup-timeout/$($missing -join ',')"
                    }
                    Start-Sleep -Milliseconds 100
                } while ($true)
            }
            catch { $wsl = @{ Status = 2; Origins = @(); Reason = $_.Exception.Message } }
        }
        else {
            $wsl = Get-LabWslProcesses $Distribution 'qemu-system-x86|sipp|rtpengine|opensips' 8 $Distribution
        }
        $windows = Get-LabWindowsProcesses
        $status = if ($wsl.Status -eq 0 -or $windows.Status -eq 0) { 'busy' }
                  elseif ($wsl.Status -eq 1 -and $windows.Status -eq 1) { 'quiet' }
                  else { 'unknown' }
        $stamp = [DateTimeOffset]::UtcNow.ToString('o')
        $processIds = @($wsl.Origins | ForEach-Object { "wsl:$_" }) + @($windows.Pids | ForEach-Object { "windows:$_" })
        $writer.WriteLine("$stamp`t$status`t$($processIds -join ',')`twindows+other-wsl")
        if ($status -eq 'unknown') {
            $failures = @($wsl.Reason, $windows.Reason) | Where-Object { $_ }
            [IO.File]::AppendAllText("$absolute.probe-error.tsv", "$stamp`t$($failures -join ',')`n",
                                    [Text.UTF8Encoding]::new($false))
        }
        if ($status -ne 'quiet') { exit 2 }
        if ($StopPath -and (Test-Path -LiteralPath $StopPath -PathType Leaf)) { break }
        Start-Sleep -Seconds 3
    }
} finally {
    $writer.Dispose()
    foreach ($stream in $streams.Values) { Stop-LabWslStream $stream }
}
