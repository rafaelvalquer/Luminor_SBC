param(
    [Parameter(Mandatory)][string]$Distribution,
    [Parameter(Mandatory)][ValidatePattern('^luminor-(perf|rc2|v3)-[A-Za-z0-9_.-]+$')][string]$Container,
    [Parameter(Mandatory)][string]$OutputPath,
    [ValidateRange(1, 60)][int]$IntervalSeconds = 5,
    [ValidateRange(1, 300)][int]$StartTimeoutSeconds = 60,
    [ValidateRange(1, 30)][int]$ProbeTimeoutSeconds = 6,
    [switch]$PreflightOnly
)

$ErrorActionPreference = 'Stop'
$probePattern = 'qemu-system-x86|sipp|rtpengine|opensips'

. (Join-Path $PSScriptRoot 'invoke-lab-native-command.ps1')

$startDeadline = [System.Diagnostics.Stopwatch]::StartNew()
$observed = $false
$outputFile = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath)
$stream = [System.IO.File]::Open($outputFile, 'CreateNew', 'Write', 'Read')
$writer = [System.IO.StreamWriter]::new($stream, [System.Text.UTF8Encoding]::new($false))
$writer.AutoFlush = $true

try {
    while ($true) {
        $docker = Invoke-LabNativeCommand 'docker.exe' @('ps', '--format', '{{.Names}}') $ProbeTimeoutSeconds
        if ($docker.TimedOut -or $docker.ExitCode -ne 0) { throw 'Falha ao consultar os contêineres Docker.' }
        $dockerNames = $docker.Lines
        $labContainers = @($dockerNames | Where-Object { $_ -match '^luminor-(perf|rc2|v3)-' })
        $wsl = Invoke-LabNativeCommand 'wsl.exe' @('-d', $Distribution, '--exec', 'pgrep', '-x', $probePattern) $ProbeTimeoutSeconds
        $wslPids = $wsl.Lines
        $wslStatus = $wsl.ExitCode
        if ($wsl.TimedOut -or $wslStatus -notin 0,1 -or (($wslStatus -eq 0) -ne ($wslPids.Count -gt 0)) -or
                ($wslPids | Where-Object { $_ -notmatch '^[1-9][0-9]*$' })) {
            $wslStatus = 2
            $wslPids = @()
        }

        $stamp = [DateTimeOffset]::UtcNow.ToString('o')
        $writer.WriteLine("$stamp`t$($labContainers -join ',')`t$wslStatus`t$($wslPids -join ',')")
        if ($PreflightOnly) {
            if ($labContainers.Count -ne 0 -or $wslStatus -ne 1) {
                throw 'A observação inicial não confirmou uma bancada sem outros processos de laboratório.'
            }
            break
        }
        if ($Container -cin $labContainers) {
            $observed = $true
        } elseif ($observed) {
            break
        } elseif ($startDeadline.Elapsed.TotalSeconds -ge $StartTimeoutSeconds) {
            throw "Contêiner $Container não apareceu no período de espera."
        }
        Start-Sleep -Seconds $IntervalSeconds
    }
}
finally {
    $writer.Dispose()
}
