param(
    [string]$Distribution = 'LuminorP7Recovery',
    [string]$AnchorFile
)

$ErrorActionPreference = 'Stop'
function Get-HostMonotonicNs {
    $ticks = [Diagnostics.Stopwatch]::GetTimestamp()
    [long][Math]::Floor(([decimal]$ticks * 1000000000) / [Diagnostics.Stopwatch]::Frequency)
}

$python = @'
import sys
from time import CLOCK_MONOTONIC_RAW, clock_gettime_ns, monotonic_ns, time_ns

for line in sys.stdin:
    if line.rstrip() == "stop":
        break
    before = monotonic_ns()
    raw_before = clock_gettime_ns(CLOCK_MONOTONIC_RAW)
    wall = time_ns()
    raw_after = clock_gettime_ns(CLOCK_MONOTONIC_RAW)
    after = monotonic_ns()
    print(f"{line.strip()} {before} {raw_before} {wall} {raw_after} {after}", flush=True)
'@
$launch = [Diagnostics.ProcessStartInfo]::new('wsl.exe')
$launch.UseShellExecute = $false
$launch.CreateNoWindow = $true
$launch.RedirectStandardInput = $true
$launch.RedirectStandardOutput = $true
foreach ($arg in @('-d', $Distribution, '--exec', 'python3', '-u', '-c', $python)) {
    $launch.ArgumentList.Add($arg)
}

$process = [Diagnostics.Process]::Start($launch)
try {
    $process.StandardInput.AutoFlush = $true
    $rows = @(0..39 | ForEach-Object {
        $seq = $_
        $begin = Get-HostMonotonicNs
        $process.StandardInput.WriteLine($seq.ToString([Globalization.CultureInfo]::InvariantCulture))
        $line = $process.StandardOutput.ReadLineAsync()
        if (!$line.Wait(5000)) { throw 'O processo WSL não respondeu dentro de 5 s.' }
        $end = Get-HostMonotonicNs
        if ($line.Result -notmatch '^(\d+) (\d+) (\d+) (\d+) (\d+) (\d+)$' -or [int]$Matches[1] -ne $seq) {
            throw 'Resposta inesperada na amostragem de relógios.'
        }
        $guestBegin = [long]$Matches[2]
        $guestRawBegin = [long]$Matches[3]
        $guestWall = [long]$Matches[4]
        $guestRawEnd = [long]$Matches[5]
        $guestEnd = [long]$Matches[6]
        if ($end -lt $begin -or $guestEnd -lt $guestBegin -or $guestRawEnd -lt $guestRawBegin) {
            throw 'Os limites monotônicos estão invertidos.'
        }
        if ($seq -ge 5) {
            [pscustomobject]@{
                sequence = $seq
                host_before_ns = $begin
                host_after_ns = $end
                guest_before_ns = $guestBegin
                guest_raw_before_ns = $guestRawBegin
                guest_realtime_ns = $guestWall
                guest_raw_after_ns = $guestRawEnd
                guest_after_ns = $guestEnd
            }
        }
    })
    $process.StandardInput.WriteLine('stop')
    if (!$process.WaitForExit(5000) -or $process.ExitCode -ne 0) {
        throw 'O processo de amostragem WSL não encerrou corretamente.'
    }
}
finally {
    if (!$process.HasExited) { $process.Kill() }
    $process.Dispose()
}

$offsetLower = ($rows | ForEach-Object { $_.guest_after_ns - $_.host_after_ns } |
    Sort-Object | Select-Object -Last 1)
$offsetUpper = ($rows | ForEach-Object { $_.guest_before_ns - $_.host_before_ns } |
    Sort-Object | Select-Object -First 1)
if ($offsetUpper -lt $offsetLower) { throw 'As âncoras não aceitam um offset constante no trecho observado.' }
$rawOffsetLower = ($rows | ForEach-Object { $_.guest_raw_after_ns - $_.host_after_ns } |
    Sort-Object | Select-Object -Last 1)
$rawOffsetUpper = ($rows | ForEach-Object { $_.guest_raw_before_ns - $_.host_before_ns } |
    Sort-Object | Select-Object -First 1)
if ($rawOffsetUpper -lt $rawOffsetLower) { throw 'O relógio RAW do guest não apresenta offset constante neste trecho.' }
$wallLower = ($rows | ForEach-Object { $_.guest_realtime_ns - $_.guest_after_ns } |
    Sort-Object | Select-Object -Last 1)
$wallUpper = ($rows | ForEach-Object { $_.guest_realtime_ns - $_.guest_before_ns } |
    Sort-Object | Select-Object -First 1)
if ($wallUpper -lt $wallLower) { throw 'O relógio de parede do guest não apresenta offset constante neste trecho.' }
$roundTrips = @($rows | ForEach-Object { $_.host_after_ns - $_.host_before_ns } | Sort-Object)
$summary = [ordered]@{
    scope = 'host_qpc_guest_wsl_short_clock_anchors'
    sample_count = $rows.Count
    guest_minus_host_offset_width_ns = [long]($offsetUpper - $offsetLower)
    guest_raw_minus_host_offset_width_ns = $rawOffsetUpper - $rawOffsetLower
    guest_realtime_minus_monotonic_offset_width_ns = $wallUpper - $wallLower
    round_trip_p95_ns = $roundTrips[[int][Math]::Ceiling(.95 * $rows.Count) - 1]
    round_trip_max_ns = $roundTrips[-1]
    host_span_ns = $rows[-1].host_after_ns - $rows[0].host_before_ns
}
if ($AnchorFile) {
    [ordered]@{
        summary = $summary
        guest_minus_host_offset_ns = @([long]$offsetLower, [long]$offsetUpper)
        guest_raw_minus_host_offset_ns = @($rawOffsetLower, $rawOffsetUpper)
        guest_realtime_minus_monotonic_offset_ns = @($wallLower, $wallUpper)
        anchors = $rows
    } | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $AnchorFile -Encoding utf8NoBOM
}
$summary | ConvertTo-Json
