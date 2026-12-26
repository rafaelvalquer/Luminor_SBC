param(
    [Parameter(Mandatory = $true)][string]$RecoveryModules
)

$ErrorActionPreference = 'Stop'
$RecoveryModules = (Resolve-Path -LiteralPath $RecoveryModules).Path
Set-Location -LiteralPath (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../../..')).Path
$batch = (New-Item -ItemType Directory -Path ('.work/hostinger-p2-recovery-abba-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))).FullName
$observer = 'research/performance-lab-v3/opensips'
$modules = @('tm.so', 'rtp_relay.so', 'b2b_logic.so', 'b2b_entities.so', 'rtpengine.so')
tar.exe -cf "$batch/recovery-modules.tar" -C $RecoveryModules @modules
if ($LASTEXITCODE) { throw 'Falha ao empacotar os módulos recovery.' }
tar.exe -cf "$batch/observer.tar" "$observer/watch_threads.py" "$observer/collect_threads.py" "$observer/replay_stall.py"
if ($LASTEXITCODE) { throw 'Falha ao empacotar o observador.' }
git archive --output="$batch/runner.tar" 5bdf3376 benchmarks/capacity-cps10/generator
if ($LASTEXITCODE) { throw 'Falha ao empacotar o gerador versionado.' }
Copy-Item -LiteralPath "$observer/hostinger_observe.sh","$observer/prepare_recovery_runtime.sh" -Destination $batch
$inputs = Get-ChildItem -LiteralPath $batch -File | Get-FileHash
$inputs | Export-Csv "$batch/input-hashes.csv"

$plan = [ordered]@{
    schema = 1
    runner_commit = '5bdf3376'
    mode = 'luminor'
    calls = 350
    caps = 10
    window_s = 60
    order = @('standard', 'recovery', 'recovery', 'standard') * 3
}
$plan | ConvertTo-Json | Set-Content "$batch/plan.json"
Write-Output "P2 ABBA em $batch"
for ($i = 0; $i -lt $plan.order.Count; $i++) {
    $variant = $plan.order[$i]
    $name = '{0:d2}-{1}' -f ($i + 1), $variant
    $out = (New-Item -ItemType Directory -Path "$batch/$name").FullName
    $remote = ssh -o BatchMode=yes luminor-hostinger-vps 'mktemp -d /tmp/luminor-codex-p2.XXXXXX'
    if ($LASTEXITCODE -or $remote -notmatch '^/tmp/luminor-codex-p2\.[a-zA-Z0-9]+$') {
        throw 'Falha ao criar diretório exclusivo na bancada.'
    }
    $remote | Set-Content "$out/remote.path"
    scp -q "$batch/runner.tar" "$batch/observer.tar" "$batch/hostinger_observe.sh" "luminor-hostinger-vps:${remote}/"
    if ($LASTEXITCODE) { throw 'Falha ao enviar gerador e observador.' }
    $prepare = 'true'
    if ($variant -eq 'recovery') {
        scp -q "$batch/recovery-modules.tar" "$batch/prepare_recovery_runtime.sh" "luminor-hostinger-vps:${remote}/"
        if ($LASTEXITCODE) { throw 'Falha ao enviar os módulos recovery.' }
        $prepare = "bash '$remote/prepare_recovery_runtime.sh' '$remote'"
    }
    Write-Output "$name em $remote"
    ssh -o BatchMode=yes luminor-hostinger-vps "$prepare && LAB_P2_VARIANT=$variant bash '$remote/hostinger_observe.sh' '$remote'" 2>&1 |
        Tee-Object -FilePath "$out/console.log"
    $LASTEXITCODE | Set-Content "$out/ssh.status"
    $files = @('anchor.txt','watch.log','watch.status','threads.jsonl','bench.log','bench.status',
               'result/result.json','result/manifest.sha256','result/sampler.jsonl',
               'result/opensips.log','result/rtpengine.log','result/uac.csv','result/capture.log',
               'result/opensips.cfg')
    if ($variant -eq 'recovery') {
        $files += 'recovery-baseline.check', 'recovery-modules.check', 'recovery-runtime.sha256'
    }
    foreach ($file in $files) {
        scp -q "luminor-hostinger-vps:$remote/$file" "$out/"
        if ($LASTEXITCODE) { throw "Faltou $file em $name." }
    }
}
