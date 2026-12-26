param(
    [Parameter(Mandatory)][string]$Distribution,
    [Parameter(Mandatory)][string]$OutputPath,
    [ValidateRange(2, 100000)][int]$Count = 60,
    [ValidateRange(1000, 60000)][int]$IntervalMs = 1000
)

$ErrorActionPreference = 'Stop'

function Get-ClockAnchor {
    param([string]$Phase)
    $best = $null
    for ($attempt = 0; $attempt -lt 3; $attempt++) {
        $start = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
        $tick = & wsl.exe -d $Distribution -- date '+%s.%N'
        $end = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
        if ($LASTEXITCODE -ne 0 -or $tick -notmatch '^[0-9]+\.[0-9]{9}$' -or $end -lt $start) {
            continue
        }
        if ($null -eq $best -or ($end - $start) -lt ($best.end_epoch_ms - $best.start_epoch_ms)) {
            $best = [ordered]@{
                kind = 'clock'
                phase = $Phase
                start_epoch_ms = $start
                end_epoch_ms = $end
                guest_epoch = $tick
            }
        }
    }
    if ($null -eq $best) { throw "Falha ao consultar o relógio WSL em $Phase" }
    $best
}

$path = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath)
$stream = [IO.File]::Open($path, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::Read)
$writer = [IO.StreamWriter]::new($stream, [Text.UTF8Encoding]::new($false))
$writer.AutoFlush = $true
$process = [Diagnostics.Process]::GetCurrentProcess()
try {
    $expectedCpus = (Get-CimInstance Win32_ComputerSystem -OperationTimeoutSec 5).NumberOfLogicalProcessors
    $writer.WriteLine((Get-ClockAnchor 'before' | ConvertTo-Json -Compress))
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $next = 0
    $process.Refresh()
    $cpuBefore = $process.TotalProcessorTime.TotalMilliseconds
    for ($i = 0; $i -lt $Count; $i++) {
        $delay = [int][Math]::Ceiling($next - $timer.Elapsed.TotalMilliseconds)
        if ($delay -gt 0) { Start-Sleep -Milliseconds $delay }

        $monoStart = $timer.Elapsed.TotalMilliseconds
        $wallStart = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
        $cores = @(Get-CimInstance Win32_PerfFormattedData_Counters_ProcessorInformation -OperationTimeoutSec 5 |
            Where-Object Name -Match '^\d+,\d+$' |
            Sort-Object Name |
            Select-Object Name,ProcessorFrequency,PercentProcessorPerformance,PercentProcessorTime,PercentPrivilegedTime,
                Timestamp_Sys100NS,Frequency_Sys100NS,Timestamp_PerfTime,Frequency_PerfTime)
        $wallEnd = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
        $monoEnd = $timer.Elapsed.TotalMilliseconds
        if (!$expectedCpus -or $cores.Count -ne $expectedCpus) { throw 'Inventário de CPUs lógicas incompleto' }
        $writer.WriteLine(([ordered]@{
            kind = 'sample'
            start_epoch_ms = $wallStart
            end_epoch_ms = $wallEnd
            monotonic_start_ms = $monoStart
            monotonic_end_ms = $monoEnd
            cores = $cores
        } | ConvertTo-Json -Depth 4 -Compress))

        $next += $IntervalMs
        if ($next -lt $timer.Elapsed.TotalMilliseconds) {
            $next = $timer.Elapsed.TotalMilliseconds + $IntervalMs
        }
    }
    $process.Refresh()
    $writer.WriteLine(([ordered]@{
        kind = 'summary'
        count = $Count
        logical_processors = $expectedCpus
        interval_ms = $IntervalMs
        collection_wall_ms = $timer.Elapsed.TotalMilliseconds
        collector_cpu_ms = $process.TotalProcessorTime.TotalMilliseconds - $cpuBefore
    } | ConvertTo-Json -Compress))
    $writer.WriteLine((Get-ClockAnchor 'after' | ConvertTo-Json -Compress))
} finally {
    $writer.Dispose()
    $process.Dispose()
}
