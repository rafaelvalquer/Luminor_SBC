param(
    [Parameter(Mandatory)][string]$Distribution,
    [Parameter(Mandatory)][ValidatePattern('^luminor-(perf|rc2|v3)-[A-Za-z0-9_.-]+$')][string]$Container,
    [Parameter(Mandatory)][string]$OutputPath,
    [ValidateRange(1, 60)][int]$IntervalSeconds = 5,
    [ValidateRange(1, 300)][int]$StartTimeoutSeconds = 60
)

$ErrorActionPreference = 'Stop'
$startDeadline = [System.Diagnostics.Stopwatch]::StartNew()
$observed = $false
$outputFile = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath)
$stream = [System.IO.File]::Open($outputFile, 'CreateNew', 'Write', 'Read')
$writer = [System.IO.StreamWriter]::new($stream, [System.Text.UTF8Encoding]::new($false))
$writer.AutoFlush = $true

try {
    while ($true) {
        $dockerNames = @(docker ps --format '{{.Names}}')
        if ($LASTEXITCODE -ne 0) { throw 'Falha ao consultar os contêineres Docker.' }
        $labContainers = @($dockerNames | Where-Object { $_ -match '^luminor-(perf|rc2|v3)-' })
        $wslPids = @(wsl.exe -d $Distribution --exec pgrep -x 'qemu-system-x86|sipp|rtpengine|opensips')
        $wslStatus = $LASTEXITCODE
        if ($wslStatus -notin 0,1 -or (($wslStatus -eq 0) -ne ($wslPids.Count -gt 0)) -or
                ($wslPids | Where-Object { $_ -notmatch '^[1-9][0-9]*$' })) {
            throw "Falha ao consultar processos de laboratório em $Distribution."
        }

        $stamp = [DateTimeOffset]::UtcNow.ToString('o')
        $writer.WriteLine("$stamp`t$($labContainers -join ',')`t$wslStatus`t$($wslPids -join ',')")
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
