param(
    [Parameter(Mandatory)][string]$NativeCommandHelper,
    [ValidatePattern('^khomp-lab-vsbc-[A-Za-z0-9_.-]+$')][string]$Khomp = 'khomp-lab-vsbc-1',
    [ValidateRange(0, [long]::MaxValue - 256MB)][long]$PlannedCaptureBytes = 0
)
$ErrorActionPreference = 'Stop'
. $NativeCommandHelper

$free = (Get-PSDrive -Name C).Free
$minimum = $PlannedCaptureBytes + 256MB
if ($null -eq $free -or $free -lt $minimum) {
    throw "C: dispõe de $free bytes. A captura planejada e a reserva do ensaio exigem pelo menos $minimum bytes."
}
$windows = Get-LabWindowsProcesses
if ($windows.Status -ne 1) {
    throw "Concorrência Windows ou consulta indeterminada. PIDs: $($windows.Pids -join ', ')."
}
# O QEMU do Khomp pode estar ativo no Docker Desktop neste preflight.
# O observador durante a corrida confere a origem e o congelamento no cgroup.
$wsl = Get-LabWslProcesses 'LuminorP7Recovery' 'qemu-system-x86|sipp|rtpengine|opensips' 4 'docker-desktop'
if ($wsl.Status -ne 1) {
    throw "Concorrência WSL ou consulta indeterminada. Processos: $($wsl.Origins -join ', '). Consulta: $($wsl.Reason)."
}
$containers = Invoke-LabNativeCommand 'docker.exe' @('ps','-a','--filter','label=io.luminor.lab-run','--format','{{.Names}}') 4
$volumes = Invoke-LabNativeCommand 'docker.exe' @('volume','ls','--filter','label=io.luminor.lab-run','--format','{{.Name}}') 4
if ($containers.TimedOut -or $containers.ExitCode -ne 0 -or $containers.Lines.Count -or
    $volumes.TimedOut -or $volumes.ExitCode -ne 0 -or $volumes.Lines.Count) {
    throw 'Há contêiner ou volume de outro ensaio, ou a consulta Docker falhou.'
}
$state = Invoke-LabNativeCommand 'docker.exe' @('inspect','--format','{{.State.Running}} {{.State.Paused}}',$Khomp) 4
if ($state.TimedOut -or $state.ExitCode -ne 0 -or $state.Lines.Count -ne 1 -or $state.Lines[0] -cne 'true false') {
    throw 'O Khomp não foi confirmado em execução normal.'
}
[ordered]@{
    status = 'PASS'
    free_c_bytes = $free
    planned_capture_bytes = $PlannedCaptureBytes
    minimum_free_c_bytes = $minimum
    windows_contenders = $windows.Pids.Count
    wsl_contenders_excluding_docker_desktop = $wsl.Pids.Count
    docker_desktop_scope = 'verified_after_pause_by_external_observer'
    khomp = $Khomp
    khomp_state = 'running'
    pause_attempted = $false
} | ConvertTo-Json
