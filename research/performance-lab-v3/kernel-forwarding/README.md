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
dedicado, gerador qualificado e medições pareadas em hardware. A fixture TCG também deixa pendentes a sinalização OpenSIPS, métricas de
capacidade com G.729 ou tráfego misto e a comparação de desempenho do EXP-RTP-001.

## P3.2 · Reancoragem na mesma sessão

É possível reproduzir a auditoria dos contadores sem iniciar o guest:

```bash
python3 -B research/performance-lab-v3/kernel-forwarding/audit_hybrid_evidence.py /lab/evidence/kernel-proof.RUN
```

O replay verifica os hashes dos arquivos usados, a geração NG e os deltas por
perna antes, durante e após a reoferta. A verificação de RTP e RTCP no fio
continua vinculada à execução da fixture. O replay também confere o veredito do
guest e a concordância dos contadores com o resumo dessa execução.

A sonda usa PCMA no set da tabela 43, com a tabela 44 vazia. Após 240 pacotes
por direção a 20 ms, mede mais 20 no kernel por fluxo. Reoferta no mesmo
Call-ID e tags e troca as duas portas do endpoint A, preservando o endereço.
Mantém os sockets antigos abertos e exige recepção apenas nos endpoints
atualizados. O RTP preserva PT8, sequência, timestamp, SSRC e payload. O RTCP
SR/RR com SDES preserva os bytes antes e após a reoferta.

Com `endpoint-learning=delayed`, o lote de 20 pacotes por direção e as
suas consultas devem terminar dentro de 2,5 s contados desde o início da
reoferta. A evidência exige tabela vazia, incremento por stream no NG e
delta userspace exato de 40 no daemon exclusivo. Os campos de último pacote
NG têm resolução de segundos. A chegada de 240 pacotes posteriores por
direção permite reaprender o endpoint. Outro lote de 20 exige incremento
por porta PT8 na tabela do kernel. O ensaio termina com DELETE confirmado
e duas tabelas vazias. O guest confirma a remoção das tabelas após parar
os daemons e confere que as regras foram preservadas.

Os artefatos em `/evidence/hybrid-reoffer` registram SDP, consultas NG,
contadores, snapshots da tabela e a duração observada da janela inicial.
O limite da janela funciona como gate conservador de coleta. Um atraso na
sinalização ou no guest que exceda o limite impede a aprovação. A prova
pausa o envio durante a reoferta. Cobre a reancoragem negociada e a retomada
do offload. A classificação do caminho é restrita a RTP. Áudio perceptual,
comutação sob mídia contínua e desempenho exigem ensaios próprios.

## P3.3 · Sessões simultâneas e exclusão seletiva

O guest abre 16 diálogos PCMA simultâneos, oito por tabela. Cada diálogo usa SSRCs próprios e portas RTP/RTCP negociadas. O verificador exige que consultas ao socket NG da outra tabela recusem o Call-ID, confere os bytes em ambas as pernas e correlaciona a porta negociada aos contadores NG e do kernel. Após `DELETE` de quatro diálogos por tabela, verifica o inventário ativo antes de retomar a mídia dos sobreviventes. O teardown final exige as duas tabelas vazias e as regras do guest inalteradas.

O teste usa a mesma imagem Debian da fixture P3 quando executado via Docker. O launcher QEMU também aceita as variáveis `LUMINOR_KERNEL_GUEST_ROOT` e `LUMINOR_KERNEL_OUTPUT_ROOT` para uma raiz Debian preparada e um diretório de evidência local. Nesse modo, o guest continua sem placa de rede. O teste demonstra encaminhamento e isolamento sob concorrência funcional. A medição de capacidade depende de uma bancada Linux nativa.

## P3.4 · Qualificação dos contadores de CPU

O guest roda o mesmo executável RTPengine no socket NG da instância kernel e no controle userspace com `table=-1`. Cada braço abre oito sessões PCMA e verifica 1.920 pacotes RTP depois do aquecimento. O controle userspace tem uma faixa de portas separada da tabela de kernel. O ensaio verifica payload, origem, contadores por perna, escolha do caminho e ausência de sessões residuais. Aguarda a atualização dos contadores NG antes e depois da janela medida.

O coletor registra separadamente os ticks do processo RTPengine e os ticks ocupados de todo o guest, incluindo `system`, `irq` e `softirq`. A CPU total do guest também contém o gerador. Os dois numeradores não são somados. O relatório retém os snapshots brutos e a frequência `SC_CLK_TCK` para replay. O guest QEMU TCG serve para qualificar o coletor e a distinção dos caminhos. Atribuição de CPU do SBC e comparação de capacidade exigem gerador separado, isolamento de CPUs e IRQs e medições em execução nativa.

## Execução local sem o servidor Docker

Em um Debian amd64 dedicado ao laboratório, inclusive em uma distribuição WSL2 dedicada, o executor local prepara a raiz descartável em `/dev/shm` e reutiliza o mesmo launcher e as mesmas fixtures. O host precisa de Bash, APT com acesso aos repositórios Debian, util-linux, QEMU x86 e e2fsprogs. A preparação requer root em um namespace de montagem privado. A trava da bancada e o pré-teste recusam outra execução de laboratório já visível. Use um volume de evidências existente com espaço livre.

```bash
sudo unshare --mount --propagation private bash \
    research/performance-lab-v3/kernel-forwarding/run-local-guest.sh /mnt/e/Luminor-SBC-evidence
```

O APT baixa os pacotes para a raiz descartável. As quatro montagens de dispositivos e a montagem de `/proc` são removidas antes de criar o disco do guest. O QEMU inicia sem NIC. Cada execução mantém pré-teste, logs, hashes das fontes e a pasta `kernel-proof.*` com o manifesto e o veredito. A preparação consulta os repositórios correntes do Debian 13 e fixa a versão do RTPengine e do DKMS. O kernel efetivo consta no resultado do guest.

### Chamada SIP com OpenSIPS B2BUA

Passe como segundo argumento o diretório do runtime OpenSIPS 3.6, com `bin/opensips`, `modules/` e `lib/`. O executor usa o compilador de trunks do repositório, confere a configuração com `opensips -C` e mantém os dois peers SIP no loopback. O OpenSIPS envia NG ao RTPengine Debian da tabela 43.

```bash
sudo unshare --mount --propagation private bash \
    research/performance-lab-v3/kernel-forwarding/run-local-guest.sh \
    /mnt/e/Luminor-SBC-evidence /caminho/do/runtime-opensips
```

O veredito exige Call-IDs distintos e correlacionados nas duas pernas, SDP ancorado, RTP PCMA, PCMU e G.729 e RTCP íntegros, incremento esperado por porta no kernel e esvaziamento da lista NG e da tabela após cada BYE. Os três diálogos são executados em sequência. A pasta `guest/sip/` contém configuração, rastros da sinalização recebida, consultas NG, contadores por fluxo e hashes do runtime.

### Três codecs simultâneos

O mesmo guest abre diálogos PCMA, PCMU e G.729 em três pares de trunks. Envia todos os fluxos de cada quadro antes de aguardar as recepções e confere a tabela exclusiva, a origem, o payload, o SSRC e a sequência. Encerra seletivamente PCMA via SIP BYE e verifica mais um lote nas sessões PCMU e G.729. Qualifica a convivência funcional e a limpeza, com capacidade nativa fora da prova QEMU.

## Preparação do módulo no Linux nativo

O script `build-native-module-lab.sh` compila o pacote Debian fixado contra os headers do kernel ativo em um diretório temporário. Na bancada Lightsail usa a trava exclusiva de laboratório e verifica o `vermagic` e o SHA-256. A passagem dessa etapa confirma a build. A carga do módulo no host requer autorização específica. [Evidência da compilação](../results/p3-lightsail-native-module-build.json)

### Controle nativo userspace da Lightsail

O controle de mídia usa `probe-native-userspace-control.py` com o daemon RTPengine extraído do pacote Debian fixado e o cliente `rtpengine_ng.py` em `PYTHONPATH`. Execute em namespace novo de usuário e rede, com somente loopback, e mantenha a trava exclusiva AWS durante o teste. Os argumentos são o executável, o diretório privado de saída, o inode de namespace de rede do processo pai e o SHA-256 esperado do executável. O controle verifica a escolha de userspace nos contadores NG e o recebimento de bytes exatos. [Evidência e hashes](../results/p3-lightsail-native-userspace-control.json)

## Memória compartilhada no RTPengine 12.5.1.31

O daemon abre o controle da tabela e cria um pool com `mmap(MAP_SHARED)` em
`daemon/kernel.c`. O módulo mapeia as páginas com `remap_pfn_range`. O pool
alimenta estatísticas globais, de interfaces, fluxos, tipos de payload e SSRCs,
cujos endereços o módulo resolve nas páginas da mesma tabela. O controle
userspace com `table=-1` usa o pool local. A interface de interceptação usa
`intercept_skb_copy` e entrega dados ao leitor por `copy_to_user`. O mapeamento
do pool comprova suporte ao compartilhamento de estatísticas no código.
O transporte de payload RTP por um buffer compartilhado exigiria evidência
própria.

A próxima prova nativa deve verificar em `/proc/<pid>/maps` a região compartilhada
da tabela, amostrar as estatísticas por fluxo antes e depois do tráfego e
conciliá-las com os pacotes recebidos nas duas direções. A prova de capacidade
requer gerador qualificado e medição de CPU do daemon e do sistema, incluindo
IRQ e softirq.

[Evidência e referências do código](../results/p3-native-shared-memory-interface.json)

O guest Debian 13 confirmou em execução uma região compartilhada de 64 KiB
para cada tabela 43 e 44 e zero regiões de controle no daemon com
`table=-1`. A leitura de `/proc/<pid>/maps` foi feita com os daemons ativos
na mesma rodada que verificou mídia mista e BYE seletivo pelo OpenSIPS.
O resultado é funcional e permanece separado da comparação de CPU em Linux
nativo. [Evidência](../results/p3-qemu-stats-mappings.json)

O coletor de CPU também retém ticks por vCPU, afinidade do daemon e do
gerador e ocorrências `NET_RX`/`NET_TX` de `/proc/softirqs`. Os eventos
de softirq são contados separadamente do tempo de CPU. No controle TCG
de oito diálogos e 1.920 pacotes por braço, as afinidades se sobrepuseram
nas duas vCPUs. A medição documenta a bancada funcional e não atribui
todo o custo do guest ao SBC. [Evidência](../results/p3-qemu-cpu-distribution-control.json)
