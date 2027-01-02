$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'persistent-wsl-observation.ps1')

$stamp = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
$probe = @{
    Process = @{ HasExited = $false }
    Epoch = $null
    Next = [Threading.Tasks.Task]::FromResult[string]("$stamp`tbusy`t101,203")
}
$busy = Read-LabWslStreams @{ 'docker-desktop' = $probe }
if ($busy.Status -ne 0 -or ($busy.Origins -join ',') -cne 'docker-desktop/101,docker-desktop/203') {
    throw 'A sonda perdeu a identificação do processo concorrente.'
}

$waiting = [Threading.Tasks.TaskCompletionSource[string]]::new()
$probe.Next = $waiting.Task
$probe.Epoch = $stamp
$fresh = Read-LabWslStreams @{ 'docker-desktop' = $probe }
if ($fresh.Status -ne 1) { throw 'Uma amostra recente deve cobrir o intervalo entre leituras.' }

function Assert-NoCoverage($Entry, [string]$Reason) {
    try {
        Read-LabWslStreams @{ 'docker-desktop' = $Entry } | Out-Null
    }
    catch {
        if ($_.Exception.Message -like "$Reason/*") { return }
        throw
    }
    throw "A sonda aceitou o estado inválido $Reason."
}

$probe.Epoch = $stamp - 9
Assert-NoCoverage $probe 'wsl-stream-stale'
$probe.Epoch = $null
$probe.Next = [Threading.Tasks.Task]::FromResult[string]("$stamp`tunknown`t")
Assert-NoCoverage $probe 'wsl-stream-process-query'
$probe.Next = [Threading.Tasks.Task]::FromResult[string]($null)
Assert-NoCoverage $probe 'wsl-stream-invalid-or-closed'

'PASS_PERSISTENT_WSL_OBSERVATION_TESTS'
