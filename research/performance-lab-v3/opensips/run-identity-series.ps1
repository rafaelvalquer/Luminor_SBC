$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../../..')).Path
$record = (New-Item -ItemType Directory -Path ('.work/p2-identities-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))).FullName
$observer = 'research/performance-lab-v3/opensips'
tar.exe -cf "$record/observer.tar" "$observer/watch_threads.py" "$observer/collect_threads.py" "$observer/replay_stall.py"
if ($LASTEXITCODE) { throw 'Falha ao empacotar o observador.' }
$runnerFiles = Get-ChildItem benchmarks/capacity-cps10/generator -File -Filter '*.py' | ForEach-Object {
    "benchmarks/capacity-cps10/generator/$($_.Name)"
}
tar.exe -cf "$record/runner.tar" @runnerFiles
if ($LASTEXITCODE) { throw 'Falha ao empacotar o gerador.' }
Get-FileHash "$record/runner.tar","$record/observer.tar","$observer/hostinger_observe.sh" |
    Export-Csv -NoTypeInformation "$record/input-hashes.csv"

$plan = @(
    @{ count = 1; seed = '' }, @{ count = 10; seed = '' }, @{ count = 1024; seed = '' },
    @{ count = 100; seed = '' }, @{ count = 100; seed = '25001' }
)
$plan | ConvertTo-Json | Set-Content "$record/plan.json"
Write-Output "P2 evidências em $record"
foreach ($round in $plan) {
    $output = (New-Item -ItemType Directory -Path "$record/$($round.count)-$($round.seed)").FullName
    $remote = ssh -o BatchMode=yes luminor-hostinger-vps 'mktemp -d /tmp/luminor-codex-p2.XXXXXX'
    if ($LASTEXITCODE -or $remote -notmatch '^/tmp/luminor-codex-p2\.[a-zA-Z0-9]+$') {
        throw 'Falha ao criar diretório exclusivo na bancada.'
    }
    $remote | Set-Content "$output/remote.path"
    scp -q "$record/observer.tar" "$record/runner.tar" "$observer/hostinger_observe.sh" "luminor-hostinger-vps:${remote}/"
    if ($LASTEXITCODE) { throw 'Falha ao transferir executores.' }
    Write-Output "P2 $($round.count) origens em $remote"
    ssh -o BatchMode=yes luminor-hostinger-vps "bash -n '$remote/hostinger_observe.sh' && bash '$remote/hostinger_observe.sh' '$remote' $($round.count) '$($round.seed)'" 2>&1 |
        Tee-Object -FilePath "$output/console.log"
    $LASTEXITCODE | Set-Content "$output/ssh.status"
    foreach ($file in 'anchor.txt','watch.log','watch.status','threads.jsonl','bench.log','bench.status',
                      'result/result.json','result/manifest.sha256','result/sampler.jsonl',
                      'result/opensips.log','result/rtpengine.log','result/uac.csv',
                      'result/uac-callers.csv','result/capture.pcap') {
        scp -q "luminor-hostinger-vps:$remote/$file" "$output/"
    }
    if (-not (Test-Path "$output/result.json")) { throw 'Ensaio sem resultado JSON.' }
}
