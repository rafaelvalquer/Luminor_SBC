#requires -Version 7.4
param([string]$Image = 'luminor-cli-v2-putty:5457316')

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true

$openSSH = Join-Path ([Environment]::GetFolderPath([Environment+SpecialFolder]::System)) 'OpenSSH'
$ssh = Join-Path $openSSH 'ssh.exe'
$scp = Join-Path $openSSH 'scp.exe'
$sftp = Join-Path $openSSH 'sftp.exe'
$keygen = Join-Path $openSSH 'ssh-keygen.exe'
foreach ($client in $ssh, $scp, $sftp, $keygen) {
    if (-not (Test-Path -LiteralPath $client -PathType Leaf)) { throw "Cliente OpenSSH do Windows ausente: $client" }
}

$fixture = [Guid]::NewGuid().ToString('N')
$container = "luminor-windows-ssh-$fixture"
$work = Join-Path ([IO.Path]::GetTempPath()) $container
$docs = Split-Path $PSScriptRoot -Parent
$encoding = [Text.UTF8Encoding]::new($false)
$oldTerm = $env:TERM
$started = $false
$expected = (Get-Content (Join-Path $docs 'artifacts/SHA256SUMS') -TotalCount 1).Split(' ')[0]
$actual = (Get-FileHash (Join-Path $docs 'artifacts/luminorctl-linux-amd64')).Hash
if ($actual -ne $expected) { throw 'SHA-256 do candidato diverge' }

New-Item -ItemType Directory -Path $work | Out-Null
Push-Location $work
try {
    & $keygen -q -t ed25519 -N '' -f id
    $proxy = @'
import os
import socket
import sys
from threading import Thread

with socket.create_connection(("127.0.0.1", 22022), timeout=5) as stream:
    stream.settimeout(None)

    def upload():
        try:
            while data := os.read(0, 65536):
                stream.sendall(data)
            stream.shutdown(socket.SHUT_WR)
        except OSError:
            return

    Thread(target=upload, daemon=True).start()
    while data := stream.recv(65536):
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
'@
    [IO.File]::WriteAllText((Join-Path $work 'proxy.py'), $proxy, $encoding)
    docker.exe run --pull=never --detach --rm --network none --name $container `
        --mount "type=bind,source=$docs,target=/checkout,readonly" `
        --mount "type=bind,source=$work/id.pub,target=/input/id.pub,readonly" `
        --mount "type=bind,source=$work/proxy.py,target=/input/proxy.py,readonly" `
        $Image sh /checkout/banner/verify-terminal.sh /checkout/banner --ssh --windows-stdio /input/id.pub | Out-Null
    $started = $true

    $hostKey = $null
    for ($attempt = 0; $attempt -lt 40; $attempt++) {
        $hostKey = docker.exe exec $container sh -c 'if test -s /run/luminor-ssh-fixture.pub; then cut -d " " -f 1,2 /run/luminor-ssh-fixture.pub; fi'
        if ($hostKey) { break }
        Start-Sleep -Milliseconds 250
    }
    if ($hostKey -notmatch '^ssh-ed25519 [A-Za-z0-9+/]+={0,2}$') { throw 'Chave da fixture indisponível' }

    [IO.File]::WriteAllText((Join-Path $work 'known_hosts'), "luminor-fixture $hostKey`n", $encoding)
    $config = @"
Host luminor-fixture
    User fixture
    IdentityFile ./id
    UserKnownHostsFile ./known_hosts
    GlobalKnownHostsFile none
    StrictHostKeyChecking yes
    IdentitiesOnly yes
    IdentityAgent none
    BatchMode yes
    ConnectTimeout 5
    ProxyCommand docker.exe exec -i $container python3 /input/proxy.py
"@
    [IO.File]::WriteAllText((Join-Path $work 'ssh_config'), $config + "`n", $encoding)
    $differentKey = (([IO.File]::ReadAllText((Join-Path $work 'id.pub'))).Split(' ') | Select-Object -First 2) -join ' '
    [IO.File]::WriteAllText((Join-Path $work 'wrong_hosts'), "luminor-fixture $differentKey`n", $encoding)
    $PSNativeCommandUseErrorActionPreference = $false
    try {
        & $ssh -F ssh_config -o UserKnownHostsFile=./wrong_hosts -T luminor-fixture 'printf wire' > mismatch.txt 2> mismatch.err
        $mismatchExit = $LASTEXITCODE
    } finally {
        $PSNativeCommandUseErrorActionPreference = $true
    }
    if ($mismatchExit -ne 255 -or (Get-Item mismatch.txt).Length -ne 0 -or
        -not (Select-String -Quiet -SimpleMatch 'Host key verification failed.' mismatch.err)) {
        throw 'Chave de host divergente não foi recusada antes da execução'
    }

    $env:TERM = 'xterm'

    'exit' | & $ssh -F ssh_config -tt luminor-fixture > postlogin.txt 2> prelogin.txt
    $post = [IO.File]::ReadAllText((Join-Path $work 'postlogin.txt'))
    $pre = [IO.File]::ReadAllText((Join-Path $work 'prelogin.txt'))
    if ($post -notmatch 'SESSION BORDER CONTROLLER' -or $post -notmatch 'Unknown' -or
        -not $post.Contains([char]0x2588) -or -not $post.Contains(([string][char]27 + '[94m'))) {
        throw 'Banner operacional, ANSI ou Unicode ausente'
    }
    if ($pre -notmatch 'Acesso restrito a pessoas autorizadas' -or $pre -match 'Uptime|Unknown|Gerenciamento|0\.1\.0') {
        throw 'Aviso pré-login ausente ou com dados operacionais'
    }

    & $ssh -F ssh_config -T luminor-fixture 'printf wire' > noninteractive.txt 2> prelogin.txt
    & $ssh -F ssh_config -tt luminor-fixture 'printf wire' > remote-tty.txt 2> prelogin.txt
    if (([IO.File]::ReadAllText((Join-Path $work 'noninteractive.txt'))) -cne 'wire' -or
        ([IO.File]::ReadAllText((Join-Path $work 'remote-tty.txt'))).TrimEnd("`r", "`n") -cne 'wire') {
        throw 'Comando remoto recebeu saída adicional'
    }

    $payload = Join-Path $work 'payload'
    [IO.File]::WriteAllText($payload, "Luminor CLI fixture`n", $encoding)
    & $scp -q -F ssh_config -O ./payload luminor-fixture:legacy-fixture
    & $scp -q -F ssh_config -O luminor-fixture:legacy-fixture ./legacy
    & $scp -q -F ssh_config ./payload luminor-fixture:sftp-fixture
    [IO.File]::WriteAllText((Join-Path $work 'sftp_batch'), "get sftp-fixture sftp-copy`n", $encoding)
    & $sftp -q -F ssh_config -b sftp_batch luminor-fixture | Out-Null
    foreach ($file in 'legacy', 'sftp-copy') {
        if ((Get-FileHash $file).Hash -ne (Get-FileHash $payload).Hash) { throw "Conteúdo divergente em $file" }
    }
    $probeNotice = 'Luminor ANSI prelogin fixture'
    docker.exe exec $container sh -ec 'printf "\033[94mLuminor ANSI prelogin fixture\033[0m\n" >/etc/luminor/sbc/issue.luminor'
    & $ssh -F ssh_config -T luminor-fixture 'printf wire' > noninteractive.txt 2> prelogin.txt
    $pre = [IO.File]::ReadAllText((Join-Path $work 'prelogin.txt'))
    $remoteOutput = [IO.File]::ReadAllText((Join-Path $work 'noninteractive.txt'))
    if ($pre.TrimEnd("`r", "`n") -cne $probeNotice -or $remoteOutput -cne 'wire') {
        throw 'Aviso ANSI esperado como texto em stderr, com stdout reservado ao comando remoto'
    }
    Write-Output 'PASS 29.2 ANSI OpenSSH Windows: aviso textual sem SGR em stderr redirecionado'
    & $ssh -V
    Write-Output "PASS OpenSSH Windows: SHA-256 $actual, chave de host fixada e divergência recusada, pré-login, SGR, Unicode, SSH remoto, SCP e SFTP"
} finally {
    try {
        if ($started -and (docker.exe ps -a -q --filter "name=^/$container$")) {
            docker.exe stop --time 1 $container | Out-Null
        }
    } finally {
        $env:TERM = $oldTerm
        Pop-Location
        foreach ($name in 'id', 'id.pub', 'proxy.py', 'known_hosts', 'wrong_hosts', 'ssh_config', 'postlogin.txt',
                'prelogin.txt', 'mismatch.txt', 'mismatch.err', 'noninteractive.txt', 'remote-tty.txt', 'payload',
                'legacy', 'sftp_batch', 'sftp-copy') {
            $file = Join-Path $work $name
            if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }
        }
        [IO.Directory]::Delete($work)
    }
}
