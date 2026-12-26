# P3 — Prova funcional do encaminhamento em kernel

A fixture liga um guest Debian 13 amd64 com QEMU TCG em um contêiner Docker. O
guest não tem NIC e aceita somente a interface de loopback. O contêiner executa o
QEMU sem rede, KVM, dispositivos do host ou modo privilegiado. O módulo
xt_RTPENGINE é compilado contra os headers do kernel do guest e carregado no
guest. A imagem usa a distribuição Debian do daemon, do módulo DKMS e da
extensão iptables fixados em 12.5.1.31-1+deb13u1. O build precisa acessar os repositórios
Debian. A execução usa somente os artefatos da imagem.

| Instância de teste | Tabela | NG local | Faixa RTP |
| --- | ---: | ---: | --- |
| reference | 43 | 22230 | 30000–30099 |
| optimized | 44 | 22231 | 30100–30199 |

Os nomes reference e optimized são identificadores do verificador reutilizado
de lab/verify-rc2-kernel-flows.py. As duas instâncias usam o mesmo executável
Debian. A prova envia PCMA sintético bidirecional, verifica sequência, SSRC e
payload, exige contadores em ambas as tabelas e encerra uma sessão durante o
tráfego da outra. Confere ausência de sessões e fluxos residuais, remoção das
tabelas ao parar os daemons e regras nftables estáveis durante o ensaio.

## Executar na raiz do worktree

PowerShell, com a bancada livre e o Docker Desktop em modo Linux.

~~~powershell
$proofDir = 'research/performance-lab-v3/kernel-forwarding'
$out = (New-Item -ItemType Directory -Force '.work/p3-kernel-qemu').FullName
docker build --platform linux/amd64 -f "$proofDir/Dockerfile" -t luminor-p3-qemu:local .
if ($LASTEXITCODE -ne 0) { throw 'Falha ao preparar a imagem do guest' }
docker run --rm --network none --security-opt no-new-privileges=true --mount "type=bind,source=$out,target=/out" luminor-p3-qemu:local
~~~

Cada execução cria um diretório novo em /out. O executor preserva o console
serial, o estado do QEMU, os hashes de kernel e initrd e extrai offline o segundo
disco ext4 com debugfs. Os discos temporários são descartados. A evidência
extraída contém versões dos pacotes, hashes do executável e do módulo, argumentos
dos daemons, configuração de loopback, tabelas, regras, logs e dados NG. O
manifesto cobre os arquivos conservados. O estado final requer saída zero do
QEMU, marcador PASS no console e estado PASS no disco. Um timeout, problema de
boot ou divergência na mídia impede a aprovação.

O resultado cobre fluxo PCMA via NG, isolamento funcional entre duas instâncias e
encerramento de sessões. A comparação de capacidade depende de um host Linux
dedicado, gerador qualificado e medições pareadas em hardware. A fixture TCG
também deixa pendentes a sinalização OpenSIPS, métricas com G.729 ou tráfego misto
e o comparativo com userspace e modo híbrido do EXP-RTP-001.
