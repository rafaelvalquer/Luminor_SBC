param(
    [Parameter(Mandatory)][string]$Distribution,
    [Parameter(Mandatory)][string]$OutputPath
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'invoke-lab-native-command.ps1')
$absolute = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath)
$stream = [IO.File]::Open($absolute, 'CreateNew', 'Write', 'Read')
$writer = [IO.StreamWriter]::new($stream, [Text.UTF8Encoding]::new($false))
$writer.NewLine = "`n"
$writer.AutoFlush = $true
try {
    while ($true) {
        $wsl = Get-LabWslProcesses $Distribution 'qemu-system-x86|sipp|rtpengine|opensips' 5 $Distribution
        $windows = Get-LabWindowsProcesses
        $status = if ($wsl.Status -eq 0 -or $windows.Status -eq 0) { 'busy' }
                  elseif ($wsl.Status -eq 1 -and $windows.Status -eq 1) { 'quiet' }
                  else { 'unknown' }
        $stamp = [DateTimeOffset]::UtcNow.ToString('o')
        $processIds = @($wsl.Origins | ForEach-Object { "wsl:$_" }) + @($windows.Pids | ForEach-Object { "windows:$_" })
        $writer.WriteLine("$stamp`t$status`t$($processIds -join ',')`twindows+other-wsl")
        if ($status -ne 'quiet') { exit 2 }
        Start-Sleep -Seconds 3
    }
} finally {
    $writer.Dispose()
}
