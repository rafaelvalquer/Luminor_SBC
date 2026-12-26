# P5 — Contadores Linux de rede por janela

O canário Linux em Docker com rede desabilitada e CPU 0 passou os dez testes e comparou dois snapshots de lo (ifindex 1) no WSL2 6.6.87.2. Os grupos UDP, interface, softirq e softnet ficaram completos, com 9, 8, 64 e 96 contadores, respectivamente. A distância entre os pontos médios foi 0,212 s. Evidência no worktree perf-v3-dev em `.work/p5-loopback-20261225-224622`. O canário valida a compatibilidade com procfs e sysfs reais em uma netns sem carga RTP.

snapshot_network.py coleta o dispositivo explicitado e o inventário ifindex no
namespace de rede em que o processo roda. Usa a biblioteca padrão do Python,
a consulta local de interfaces e leitura de procfs/sysfs. Os arquivos de
evidência são novos e criados com modo 0600 no Linux.

## Coleta e análise

Inicie o coletor no namespace do ensaio com um usuário comum que possa ler
os arquivos correspondentes. O tipo de caminho em --kind é uma declaração do
operador. Registre o driver e a topologia separadamente para comprovar o
caminho veth, virtio-net ou Ethernet ligado a um meio físico. O argumento
--expect-ifindex permite validar o índice esperado pelo executor.

~~~bash
python3 -B research/performance-lab-v3/network/snapshot_network.py snapshot \
    --device "$IFACE" --kind "$CAMINHO" --expect-ifindex "$IFINDEX" \
    --out "$EVIDENCE/net-inicio.json"
# Colete o segundo snapshot ao encerrar a mesma janela predefinida.
python3 -B research/performance-lab-v3/network/snapshot_network.py snapshot \
    --device "$IFACE" --kind "$CAMINHO" --expect-ifindex "$IFINDEX" \
    --out "$EVIDENCE/net-fim.json"
python3 -B research/performance-lab-v3/network/snapshot_network.py compare \
    "$EVIDENCE/net-inicio.json" "$EVIDENCE/net-fim.json" --out "$EVIDENCE/net-delta.json"
~~~

| Grupo | Escopo | Contadores |
| --- | --- | --- |
| udp | Netns, IPv4 UDP | In/OutDatagrams, NoPorts, InErrors, RcvbufErrors, SndbufErrors, InCsumErrors, IgnoredMulti, MemErrors |
| netdev | Interface selecionada | bytes, pacotes, erros e descartes RX/TX |
| softirq | Kernel, por CPU possível | NET_RX, NET_TX |
| softnet | Kernel, por CPU online | processed, dropped, time_squeeze |

Os dados de softnet conferem o ID da CPU na 13ª coluna com as CPUs online das
bordas do snapshot. Os três contadores seguem o formato dos kernels alvo. Os
vetores de softirq seguem os IDs publicados no cabeçalho. [Linux 6.6 net-procfs](https://github.com/torvalds/linux/blob/v6.6/net/core/net-procfs.c#L146-L174) · [Linux 6.12 net-procfs](https://github.com/torvalds/linux/blob/v6.12/net/core/net-procfs.c#L115-L144) · [Linux 6.12 softirqs](https://github.com/torvalds/linux/blob/v6.12/fs/proc/softirqs.c#L10-L24)

Os dois snapshots devem ter o mesmo boot ID, release de kernel, namespaces de
rede e tempo, inventário e dispositivo. As leituras têm limites monotônicos
distintos. O intervalo estimado corresponde à diferença entre seus pontos
médios. Programe snapshots no começo e no fim da janela sustentada e registre
a duração de cada leitura. A troca de CPU online invalida a comparação dos
grupos globais. Queda de um contador indica reset ou wrap e invalida o grupo.
Mudanças transitórias que restaurem toda a identidade e seus contadores entre
as duas leituras exigem telemetria contínua.

Valores ausentes ficam explícitos. Código 0 indica cobertura completa ou
deltas em todos os grupos. Código 1 indica evidência parcial ou uma comparação
incompatível. O JSON indica a causa e conserva deltas dos grupos comparáveis.
Código 2 indica erro de entrada, coleta de identidade ou gravação.

Os contadores de UDP são agregados da netns e os do kernel incluem atividade
de outras netns. RcvbufErrors pode compor InErrors. Interprete os dois
separadamente. Softirq conta atendimentos. Time_squeeze indica pressão do
orçamento de processamento. Os descartes da interface, do backlog e do
socket são pontos de observação distintos.

## Pré-flight veth no Debian WSL2

O pré-flight usou dois namespaces descartáveis, com `sbcv` e `genv` ligados diretamente. O driver foi confirmado como veth, com MTU 1500 e ifindex 2 em cada namespace. Um eco UDP exercitou 100 datagramas em cada sentido, com 20 ms entre envios e o mesmo namespace de tempo nas duas pontas. Os arquivos de pacotes das duas pontas são idênticos. O inventário de interfaces, endereços e rotas do host conferiu antes e depois.

| Ponta | Janela entre pontos médios | UDP entrada/saída | RX/TX da interface | Descartes da interface ou captura |
| --- | ---: | ---: | ---: | ---: |
| SBC | 2,323 s | 100/100 | 104/106 | 0 |
| Gerador | 2,319 s | 100/100 | 106/104 | 0 |

Os quatro grupos foram comparáveis em cada namespace e os nove contadores UDP estavam disponíveis, com zero erros. Os contadores de softnet e softirq refletiram o kernel compartilhado. No primeiro ensaio, cada captura gravou 134 dos 200 pacotes recebidos pelo filtro, com zero descartes reportados. A repetição usou `--immediate-mode` e uma espera de 250 ms antes de interromper as capturas. Gravou os 200 pacotes em cada lado.

A evidência está em `.work/wsl-p5-veth-preflight-retry-20261226`, com o executor em `run.sh` e SHA-256 `ba3a628e600ec1d6e39cd969112455ef9e26372eca58bf6ce60b37e3e4fc08d2` do TSV de pacotes em ambas as pontas. O próximo ensaio é o Bridge PCMA a c10, 2 CAPS por 60 s, com NG em loopback e janela RTP comum.

## Sequência P5

1. Reaproveite a matriz local com --network none e endereços no loopback como
   referência de syscalls e filas da netns. Para o controle veth use a
   estrutura de lab/run-routing-benchmark-native.sh, que sobe namespaces e
   cgroups transitórios com restauração do estado do host. O perfil de CDR
   desse executor tem carga própria.
2. Separe o controle WireGuard da medição de virtio-net e de Ethernet. A VM
   P3 usa TCG sem NIC, com VirtIO para discos. O ramo histórico
   lab/luminor-performance-benchmark em 2899e98 traz hold_sampler.py e
   routed_calibration.py para observação e calibração do enlace. Os pilotos
   Ryzen–Hostinger c10 e c25 pelo túnel registraram lacunas RTP. Confirme
   previamente um enlace privado autorizado e a capacidade do gerador externo.
3. Comece com Bridge PCMA bidirecional a 20 ms, 10 chamadas simultâneas,
   2 CAPS e 60 s sustentados. Compare sequência RTP das duas pontas, descartes
   da captura, SIP e drenagem NG. Avance para c128 e 10 CAPS após qualificar
   gerador e enlace. Preserve fixos binários, CPUs, caminho e configuração do
   teste. Use trava exclusiva, diretório novo, estado antes e depois e a
   integridade RTP como condição para comparações ABBA.
4. Cruze os deltas com os cgroups e processos já medidos em
   benchmarks/capacity-cps10/generator/system_sampler.py. Quando necessário,
   acrescente ss -u -m e rx_queue/drops associados ao inode do socket e à
   identidade PID/start_ticks do ensaio. Contadores de IRQ e NIC por fila,
   driver, MTU, qdisc e offloads exigem inventário da interface correspondente.
   Preserve a configuração como primeiro controle. Compare latência entre
   hosts apenas após caracterizar seus relógios.

Os testes offline alimentam procfs/sysfs artificiais e um relógio injetado.
Aprovam o contrato dos dados, cobertura parcial, identidade e rejeição de
janela inválida. Uma coleta Linux e a rodada P5 com gerador externo continuam
como evidências próprias.

~~~powershell
python -B research/performance-lab-v3/network/test_snapshot_network.py
~~~

## Observação multiporta do protocolo NG

Passe `--ports` após o diretório de saída para capturar vários listeners NG
no mesmo namespace. O coletor sela a lista em `ng-ports.txt` e vincula os
contadores de socket ao inode. O analisador valida o manifesto e concilia
comando e resposta por porta do servidor, endereço do cliente e cookie.

~~~bash
bash network/observe_ng.sh "$evidence/ng" --ports 22250,22251,22252,22253 command args
python3 network/analyze_ng_capture.py "$evidence/ng" > "$evidence/audit.json"
~~~

A execução sem `--ports` usa a porta 2223 e conserva o formato legado.
Em Debian WSL2, quatro processos RTPengine escutaram em 127.0.0.1,
portas 22250–22253, dentro do namespace do ensaio. Cada porta respondeu a
dois pings e um list vazio. A captura registrou 24 datagramas, sete amostras
por socket, zero descartes e zero respostas sem requisição. Artefatos em
`.work/wsl-p4-ng-multiport-20261226` e SHA-256 de `audit.json`
`9b2463907eae60d49b1339b0c6fa28715026ad8ffbcff44c8cd7f7ef36435599`.
O replay da captura legada do ABBA produziu o mesmo SHA-256 do relatório final.
O ensaio de carga P4 ainda precisa medir oferta, resposta, encerramento e
drenagem por daemon.
