param(
    [Parameter(Mandatory)][string]$Distribution,
    [Parameter(Mandatory)][string]$OutputPath
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'invoke-lab-native-command.ps1')
$absolute = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath)
$stream = [IO.File]::Open($absolute, 'CreateNew', 'Write', 'Read')
$writer = [IO.StreamWriter]::new($stream, [Text.UTF8Encoding]::new($false))
$writer.AutoFlush = $true
try {
    while ($true) {
        $probe = Get-LabWslProcesses $Distribution 'qemu-system-x86|sipp|rtpengine|opensips' 5 $Distribution
        $status = switch ($probe.Status) { 0 { 'busy' } 1 { 'quiet' } default { 'unknown' } }
        $stamp = [DateTimeOffset]::UtcNow.ToString('o')
        $writer.WriteLine("$stamp`t$status`t$($probe.Pids -join ',')")
        if ($status -ne 'quiet') { exit 2 }
        Start-Sleep -Seconds 3
    }
} finally {
    $writer.Dispose()
}
