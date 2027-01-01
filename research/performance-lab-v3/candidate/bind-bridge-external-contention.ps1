param(
    [Parameter(Mandatory)][string]$Result,
    [Parameter(Mandatory)][string]$LaunchProfile,
    [Parameter(Mandatory)][string]$ObservationDirectory,
    [ValidatePattern('^khomp-lab-vsbc-[A-Za-z0-9_.-]+$')][string]$PausedKhomp
)

$ErrorActionPreference = 'Stop'
$samples = Join-Path $ObservationDirectory 'external-contention-samples.jsonl'
$verdict = Join-Path $ObservationDirectory 'external-contention-result.json'
$destination = Split-Path -Parent (Resolve-Path -LiteralPath $LaunchProfile).ProviderPath
$binding = [ordered]@{
    result_sha256 = (Get-FileHash -LiteralPath $Result).Hash.ToLowerInvariant()
    launch_profile_sha256 = (Get-FileHash -LiteralPath $LaunchProfile).Hash.ToLowerInvariant()
    observation_status_sha256 = $null
    observation_samples_sha256 = $null
    maximum_sample_gap_s = $null
    external_contention_verified = $false
    reason = $null
    required_paused_khomp = $PausedKhomp
}

try {
    $binding.observation_status_sha256 = (Get-FileHash -LiteralPath $verdict).Hash.ToLowerInvariant()
    $binding.observation_samples_sha256 = (Get-FileHash -LiteralPath $samples).Hash.ToLowerInvariant()
    $status = Get-Content -Raw -LiteralPath $verdict | ConvertFrom-Json
    $window = (Get-Content -Raw -LiteralPath $Result | ConvertFrom-Json).window
    $start = [double]$window.start_epoch
    $end = [double]$window.end_epoch
    if (![double]::IsFinite($start) -or ![double]::IsFinite($end) -or $start -le 0 -or $end -le $start) {
        throw 'Janela sustentada ausente ou inválida.'
    }
    if ($status.scope -ne 'bridge_external_docker_and_wsl_contention' -or $status.status -ne 'PASS' -or
        $status.reason -or [string]$status.required_paused_khomp -cne $PausedKhomp -or
        @($status.khomp_lifecycle_events).Count -ne 0) {
        throw 'O observador externo não aprovou a rodada.'
    }
    $epochs = @(Get-Content -LiteralPath $samples | ForEach-Object {
        $row = $_ | ConvertFrom-Json
        if ($row.status -ne 'quiet' -or $null -eq $row.docker_exit_code -or $row.docker_exit_code -ne 0 -or
            $row.wsl_probe_status -ne 1 -or @($row.khomp).Count -ne 0 -or @($row.wsl).Count -ne 0) {
            throw 'Amostra externa com concorrência ou sonda indeterminada.'
        }
        $paused = @($row.paused_khomp | Where-Object { $_ })
        if (($PausedKhomp -and ($paused.Count -ne 1 -or $paused[0] -cne "$PausedKhomp paused")) -or
            (!$PausedKhomp -and $paused.Count)) {
            throw 'Estado de pausa do Khomp divergente da admissão.'
        }
        ([DateTimeOffset]$row.utc).ToUnixTimeMilliseconds() / 1000.0
    })
    if ($epochs.Count -lt 2 -or $status.sample_count -ne $epochs.Count -or
        $epochs[0] -gt $start -or $epochs[-1] -lt $end) {
        throw 'As amostras externas não delimitam a janela sustentada.'
    }
    $maxGap = 0.0
    for ($i = 1; $i -lt $epochs.Count; $i++) {
        $gap = $epochs[$i] - $epochs[$i-1]
        if ($gap -le 0) { throw 'Amostras externas fora de ordem.' }
        $maxGap = [Math]::Max($maxGap, $gap)
    }
    $binding.maximum_sample_gap_s = $maxGap
    if ($maxGap -gt 15) { throw 'Há mais de 15 segundos entre amostras externas consecutivas.' }
    $binding.external_contention_verified = $true
}
catch {
    $binding.reason = $_.Exception.Message
}

$binding | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $destination 'external-contention-binding.json') -Encoding utf8NoBOM
if (!$binding.external_contention_verified) {
    $binding.reason | Add-Content -LiteralPath (Join-Path $destination 'invalidated-host-observation.txt') -Encoding utf8NoBOM
    exit 2
}
exit 0
