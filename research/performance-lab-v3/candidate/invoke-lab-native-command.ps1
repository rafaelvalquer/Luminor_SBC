# Executa "docker" e "wsl" no host Windows sem esperar indefinidamente pela API.
function Invoke-LabNativeCommand([string]$Executable, [string[]]$Arguments, [int]$TimeoutSeconds,
    [System.Text.Encoding]$OutputEncoding) {
    $start = [System.Diagnostics.ProcessStartInfo]::new($Executable)
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    if ($OutputEncoding) { $start.StandardOutputEncoding = $OutputEncoding }
    foreach ($argument in $Arguments) { $start.ArgumentList.Add($argument) }

    $deadline = [System.Diagnostics.Stopwatch]::StartNew()
    $process = [System.Diagnostics.Process]::Start($start)
    $stdoutReader = $process.StandardOutput
    $stderrReader = $process.StandardError
    try {
        $stdout = $stdoutReader.ReadToEndAsync()
        $stderr = $stderrReader.ReadToEndAsync()
        $remaining = [int][Math]::Max(0, 1000 * $TimeoutSeconds - $deadline.ElapsedMilliseconds)
        if (!$process.WaitForExit($remaining)) {
            return @{ TimedOut = $true; ExitCode = $null; Lines = @(); ErrorText = '' }
        }

        $remaining = [int][Math]::Max(0, 1000 * $TimeoutSeconds - $deadline.ElapsedMilliseconds)
        if (![System.Threading.Tasks.Task]::WaitAll(@($stdout, $stderr), $remaining)) {
            return @{ TimedOut = $true; ExitCode = $null; Lines = @(); ErrorText = '' }
        }

        return @{
            TimedOut = $false
            ExitCode = $process.ExitCode
            Lines = @($stdout.Result -split '\r?\n' | Where-Object { $_ -ne '' })
            ErrorText = $stderr.Result
        }
    }
    finally {
        try {
            if (!$process.HasExited) {
                try { $process.Kill() }
                catch [System.InvalidOperationException] { if (!$process.HasExited) { throw } }
            }
        }
        finally {
            $stdoutReader.Dispose()
            $stderrReader.Dispose()
            $process.Dispose()
        }
    }
}

function Get-LabWindowsProcesses {
    try {
        $processIds = @(Get-Process -ErrorAction Stop | Where-Object {
            $_.ProcessName -match '^(qemu-system-[a-z0-9_]+(?:w|-headless)?|qemu-kvm|vmware-vmx|VirtualBoxVM|VBoxHeadless|sipp|rtpengine|opensips)$'
        } | ForEach-Object Id)
        return @{ Status = [int]($processIds.Count -eq 0); Pids = $processIds }
    }
    catch {
        return @{ Status = 2; Pids = @(); Reason = 'windows-process-query' }
    }
}

function Get-LabWslProcesses([string]$Distribution, [string]$Pattern, [int]$TimeoutSeconds,
    [string]$ExcludeDistribution) {
    $encoding = if ($env:WSL_UTF8 -eq '1') { [Text.Encoding]::UTF8 } else { [Text.Encoding]::Unicode }
    $list = Invoke-LabNativeCommand 'wsl.exe' @('--list', '--running', '--quiet') $TimeoutSeconds $encoding
    if ($list.TimedOut -or $list.ExitCode -ne 0 -or !$list.Lines.Count) {
        $reason = if ($list.TimedOut) { 'wsl-list-timeout' } else { 'wsl-list-unavailable' }
        return @{ Status = 2; Pids = @(); Origins = @(); Reason = $reason }
    }
    $names = @($list.Lines | ForEach-Object { $_.Trim([char]0xFEFF).Trim() })
    if ($names | Where-Object { !$_ -or $_.StartsWith('-') -or $_ -match '[\x00-\x1f\x7f\ufffd]' }) {
        return @{ Status = 2; Pids = @(); Origins = @(); Reason = 'wsl-list-invalid' }
    }
    $pids = [System.Collections.Generic.List[string]]::new()
    $origins = [System.Collections.Generic.List[string]]::new()
    foreach ($name in (@($Distribution) + $names | Select-Object -Unique)) {
        if ($name -notin $names -or $name -eq $ExcludeDistribution) { continue }
        $origin = [Uri]::EscapeDataString($name)
        $probe = Invoke-LabNativeCommand 'wsl.exe' @('-d', $name, '--exec', 'pgrep', '-x', $Pattern) $TimeoutSeconds
        if ($probe.TimedOut -or $probe.ExitCode -notin 0,1 -or
                (($probe.ExitCode -eq 0) -ne ($probe.Lines.Count -gt 0)) -or
                ($probe.Lines | Where-Object { $_ -notmatch '^[1-9][0-9]*$' })) {
            $reason = if ($probe.TimedOut) { 'wsl-process-timeout' } else { 'wsl-process-unavailable' }
            return @{ Status = 2; Pids = @(); Origins = @(); Reason = "$reason/$origin" }
        }
        foreach ($processId in $probe.Lines) {
            $pids.Add($processId)
            $origins.Add("$origin/$processId")
        }
    }
    return @{ Status = [int]($pids.Count -eq 0); Pids = @($pids.ToArray()); Origins = @($origins.ToArray()) }
}
