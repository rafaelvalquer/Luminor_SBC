param(
    [string]$CounterSet = 'Processador Virtual do Hipervisor Hyper-V',
    [string]$GuestCounter = '% do tempo de execução do convidado',
    [string]$DispatchCounter = 'tempo de espera da CPU por expedição'
)

$ErrorActionPreference = 'Stop'
if (!('LuminorPdhProbe' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class LuminorPdhProbe {
    [DllImport("pdh.dll", CharSet=CharSet.Unicode)]
    public static extern uint PdhOpenQueryW(string source, UIntPtr data, out IntPtr query);
    [DllImport("pdh.dll", CharSet=CharSet.Unicode)]
    public static extern uint PdhAddCounterW(IntPtr query, string path, UIntPtr data, out IntPtr counter);
    [DllImport("pdh.dll")]
    public static extern uint PdhCollectQueryDataWithTime(IntPtr query, out long time);
    [DllImport("pdh.dll")]
    public static extern uint PdhCloseQuery(IntPtr query);
    [StructLayout(LayoutKind.Sequential)]
    public struct RawCounter { public uint Status; public int TimeLow, TimeHigh; public long First, Second; public uint Multi; }
    [DllImport("pdh.dll")]
    public static extern uint PdhGetRawCounterValue(IntPtr counter, out uint type, out RawCounter value);
}
'@
}
$counterPattern = ([regex]::Escape($GuestCounter), [regex]::Escape($DispatchCounter)) -join '|'
$paths = @((Get-Counter -ListSet $CounterSet).PathsWithInstances |
    Where-Object { $_ -match "Hv VP (16|18|20|22)\)\\($counterPattern)$" })
if ($paths.Count -ne 8) { throw "Esperava oito caminhos, recebi $($paths.Count)." }
$query = [intptr]::Zero
$code = [LuminorPdhProbe]::PdhOpenQueryW([NullString]::Value,[uintptr]::Zero,[ref]$query)
if ($code) { throw "PdhOpenQueryW retornou $code" }
try {
    $counters = @(foreach ($path in $paths) {
        $counter = [intptr]::Zero
        $code = [LuminorPdhProbe]::PdhAddCounterW($query,$path,[uintptr]::Zero,[ref]$counter)
        if ($code) { throw "PdhAddCounterW retornou $code" }
        $counter
    })
    $reads = @(1..55 | ForEach-Object {
        $ts = 0L
        $s = [Diagnostics.Stopwatch]::GetTimestamp()
        $code = [LuminorPdhProbe]::PdhCollectQueryDataWithTime($query,[ref]$ts)
        if ($code) { throw "PdhCollectQueryDataWithTime retornou $code" }
        $values = @(foreach ($counter in $counters) {
            $count = [LuminorPdhProbe+RawCounter]::new()
            $type = 0u
            $code = [LuminorPdhProbe]::PdhGetRawCounterValue($counter,[ref]$type,[ref]$count)
            if ($code -or $count.Status -gt 1) { throw "PdhGetRawCounterValue retornou $code / $($count.Status)." }
            "$($count.First):$($count.Second)"
        })
        $e = [Diagnostics.Stopwatch]::GetTimestamp()
        if ($_ -gt 5) { [pscustomobject]@{ midpoint=($s+$e)/2; duration=$e-$s; time=$ts; raw_signature=($values -join '|') } }
    })
}
finally {
    $null = [LuminorPdhProbe]::PdhCloseQuery($query)
}
$f = [Diagnostics.Stopwatch]::Frequency
$dur = @($reads.duration | Sort-Object)
$gaps = @(for ($i=1; $i -lt $reads.Count; $i++) { 1000*($reads[$i].midpoint-$reads[$i-1].midpoint)/$f }) | Sort-Object
[pscustomobject]@{
    scope = 'passive_local_hyperv_counter_cadence'
    reads = $reads.Count
    read_p95_ms = [math]::Round(1000 * $dur[47] / $f, 3)
    read_max_ms = [math]::Round(1000 * $dur[-1] / $f, 3)
    midpoint_p95_gap_ms = [math]::Round($gaps[46], 3)
    midpoint_max_gap_ms = [math]::Round($gaps[-1], 3)
    distinct_query_timestamps = @($reads.time | Sort-Object -Unique).Count
    distinct_raw_signatures = @($reads.raw_signature | Sort-Object -Unique).Count
} | ConvertTo-Json
