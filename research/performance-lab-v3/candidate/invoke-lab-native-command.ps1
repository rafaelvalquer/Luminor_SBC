# Executa "docker" e "wsl" no host Windows sem esperar indefinidamente pela API.
function Invoke-LabNativeCommand([string]$Executable, [string[]]$Arguments, [int]$TimeoutSeconds) {
    $start = [System.Diagnostics.ProcessStartInfo]::new($Executable)
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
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
