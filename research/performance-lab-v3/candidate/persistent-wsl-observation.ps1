# Mantém uma sessão de leitura por distribuição WSL durante a observação.
function Get-LabRunningWsl([string]$ExcludeDistribution) {
    $encoding = if ($env:WSL_UTF8 -eq '1') { [Text.Encoding]::UTF8 } else { [Text.Encoding]::Unicode }
    $list = Invoke-LabNativeCommand 'wsl.exe' @('--list', '--running', '--quiet') 4 $encoding
    if ($list.TimedOut -or $list.ExitCode -ne 0 -or !$list.Lines.Count) {
        throw 'wsl-list-unavailable'
    }
    $names = @($list.Lines | ForEach-Object { $_.Trim([char]0xFEFF).Trim() })
    if ($names | Where-Object { !$_ -or $_.StartsWith('-') -or $_ -match '[\x00-\x1f\x7f\ufffd]' }) {
        throw 'wsl-list-invalid'
    }
    if ($ExcludeDistribution -notin $names) { throw 'wsl-lab-distribution-not-running' }
    $names | Where-Object { $_ -ne $ExcludeDistribution } | Sort-Object -Unique
}

function Start-LabWslStream([string]$Name) {
    $script = @'
while :; do
    stamp=$(date +%s) || exit 2
    if pids=$(pgrep -x 'qemu-system-x86|sipp|rtpengine|opensips'); then
        printf '%s\tbusy\t%s\n' "$stamp" "$(printf '%s' "$pids" | tr '\n' ',')"
        exit 0
    else
        status=$?
        if [ "$status" -ne 1 ]; then
            printf '%s\tunknown\t\n' "$stamp"
            exit 2
        fi
    fi
    printf '%s\tquiet\t\n' "$stamp" || exit 2
    sleep 2 || exit 2
done
'@
    $start = [Diagnostics.ProcessStartInfo]::new('wsl.exe')
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $start.StandardOutputEncoding = [Text.Encoding]::UTF8
    foreach ($argument in @('-d', $Name, '--exec', 'sh', '-c', ($script -replace '\r', ''))) {
        $start.ArgumentList.Add($argument)
    }
    $process = [Diagnostics.Process]::Start($start)
    return @{
        Process = $process
        Next = $process.StandardOutput.ReadLineAsync()
        Error = $process.StandardError.ReadToEndAsync()
        Epoch = $null
    }
}

function Read-LabWslStreams([hashtable]$Streams) {
    $ready = $true
    foreach ($name in $Streams.Keys) {
        $origin = [uri]::EscapeDataString($name)
        $stream = $Streams[$name]
        while ($stream.Next.IsCompleted) {
            if (!$stream.Next.IsCompletedSuccessfully) { throw "wsl-stream-read/$origin" }
            $line = $stream.Next.Result
            if ($line -notmatch '^([1-9][0-9]{8,11})\t(quiet|busy|unknown)\t([0-9,]*)$') {
                throw "wsl-stream-invalid-or-closed/$origin"
            }
            $match = $Matches
            $epoch = [long]$match[1]
            if ($null -ne $stream.Epoch -and ($epoch -le $stream.Epoch -or $epoch - $stream.Epoch -gt 7)) {
                throw "wsl-stream-cadence/$origin"
            }
            $stream.Epoch = $epoch
            if ($match[2] -eq 'busy' -and $match[3] -match '^[1-9][0-9]*(,[1-9][0-9]*)*$') {
                return @{ Status = 0; Origins = @($match[3] -split ',' | ForEach-Object { "$origin/$_" }) }
            }
            if ($match[2] -ne 'quiet' -or $match[3]) { throw "wsl-stream-process-query/$origin" }
            $stream.Next = $stream.Process.StandardOutput.ReadLineAsync()
        }
        if ($stream.Process.HasExited) { throw "wsl-stream-exited/$origin" }
        if ($null -eq $stream.Epoch) {
            $ready = $false
        }
        else {
            $age = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - $stream.Epoch
            if ($age -lt 0 -or $age -gt 7) { throw "wsl-stream-stale/$origin" }
        }
    }
    return @{ Status = if ($ready) { 1 } else { 2 }; Origins = @() }
}

function Stop-LabWslStream($Stream) {
    $process = $Stream.Process
    try {
        if (!$process.HasExited) {
            try { $process.Kill() }
            catch [InvalidOperationException] { if (!$process.HasExited) { throw } }
        }
    }
    finally { $process.Dispose() }
}
