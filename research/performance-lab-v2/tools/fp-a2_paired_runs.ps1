# Repeticoes pareadas FP-A2 (patch do poller) contra controle B0.
# Alterna controle/A2 por rodada para reduzir deriva termica.
# Uso: powershell -File fp-a2_paired_runs.ps1 -Runs 3
param(
    [int]$Runs = 3,
    [string]$Lab = "D:/Projetos/Luminor_SBC_RTP_Lab",
    [string]$Image = "luminor-sbc-lab:candidate-20261129"
)

$experiment = "$Lab/benchmarks/capacity-cps10/scripts/local_experiment.sh"
$common = @(
    "--rm", "--network", "none", "--cap-add", "NET_ADMIN",
    "-v", "${Lab}:/repo",
    "-v", "luminor-ngfix-assets:/assets:ro",
    "--entrypoint", "/bin/bash"
)
$bench = @(
    "/repo/benchmarks/capacity-cps10/scripts/local_experiment.sh",
    "--machine", "ryzen", "--mode", "bridge", "--calls", "1000", "--caps", "10",
    "--window", "60", "--settle", "5",
    "--sbc-cpus", "16,18,20,22", "--gen-cpus", "24,26,28,30",
    "--uac-cpus", "24", "--uas-cpus", "26", "--capture", "sip"
)

function Invoke-Run([string]$binDir, [string]$tag) {
    $out = "/repo/benchmarks/capacity-cps10/results/exploration/$tag"
    $args = @("run") + $common + @(
        "-v", "${binDir}:/assets/bin", $Image
    ) + $bench + @("--out", $out, "--tag", $tag)
    Write-Host "== $tag =="
    & docker @args 2>&1 | Select-String -Pattern '"classification"|"sbc_cpu_avg_pct"|"jitter|"loss|"setup_p99_ms"'
}

for ($i = 1; $i -le $Runs; $i++) {
    Invoke-Run "$Lab/.work/bin-override"     "fa0-c1000-p$i"
    Invoke-Run "$Lab/.work/bin-override-a2"  "fa2-c1000-p$i"
}
Write-Host "Concluido. Consolide os resultados em FP-A_SOURCE_ANALYSIS.md se p2/p3 confirmarem."
