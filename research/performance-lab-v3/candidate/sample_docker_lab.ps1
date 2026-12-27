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

function Invoke-HostProbe([string]$Executable, [string[]]$Arguments) {
    $start = [System.Diagnostics.ProcessStartInfo]::new($Executable)
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    foreach ($argument in $Arguments) { $start.ArgumentList.Add($argument) }
    $process = [System.Diagnostics.Process]::Start($start)
    try {
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        if (!$process.WaitForExit(1000 * $ProbeTimeoutSeconds)) {
            if (!$process.HasExited) { $process.Kill() }
            return @{ ExitCode = 2; Lines = @() }
        }
        $null = $stderr.GetAwaiter().GetResult()
        return @{ ExitCode = $process.ExitCode; Lines = @($stdout.GetAwaiter().GetResult().Trim() -split '\r?\n' |
            Where-Object { $_ -ne '' }) }
    }
    finally {
        $process.Dispose()
    }
}

$startDeadline = [System.Diagnostics.Stopwatch]::StartNew()
$observed = $false
$outputFile = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath)
$stream = [System.IO.File]::Open($outputFile, 'CreateNew', 'Write', 'Read')
$writer = [System.IO.StreamWriter]::new($stream, [System.Text.UTF8Encoding]::new($false))
$writer.AutoFlush = $true

try {
    while ($true) {
        $docker = Invoke-HostProbe 'docker.exe' @('ps', '--format', '{{.Names}}')
        if ($docker.ExitCode -ne 0) { throw 'Falha ao consultar os contêineres Docker.' }
        $dockerNames = $docker.Lines
        $labContainers = @($dockerNames | Where-Object { $_ -match '^luminor-(perf|rc2|v3)-' })
        $wsl = Invoke-HostProbe 'wsl.exe' @('-d', $Distribution, '--exec', 'pgrep', '-x', $probePattern)
        $wslPids = $wsl.Lines
        $wslStatus = $wsl.ExitCode
        if ($wslStatus -notin 0,1 -or (($wslStatus -eq 0) -ne ($wslPids.Count -gt 0)) -or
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
