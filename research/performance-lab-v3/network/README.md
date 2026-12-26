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

## Bridge PCMA c10 em veth

Na referência Ryzen com Debian 13 em WSL2, o executor fixa PCMA bidirecional
a 20 ms, 10 chamadas simultâneas, 2 CAPS e 60 s sustentados. A captura SIP
fica em `sbcv`, o NG no loopback do SBC e o SIPp em `genv`. O executor
vincula o endereço de rede do gerador ao descritor do namespace e confere
o NSID pelo kernel. O namespace de PID descartável encerra os processos
do ensaio em caso de falha.

~~~bash
sudo bash research/performance-lab-v3/network/run_veth_bridge.sh "$EVIDENCE" "$RUNTIME"
python3 -B research/performance-lab-v3/network/audit_veth_bridge.py "$EVIDENCE"
(cd "$EVIDENCE" && sha256sum -c manifest.sha256)
~~~

Use um diretório novo em um volume gravável. As CPUs reservadas na
bancada são 16/18/20/22 para SBC, 24/26 para SIPp, 12/8 para as capturas
veth e 14 para orquestração, SIP e NG. O executor guarda os PCAPs em tmpfs
durante a carga e valida a cópia antes de liberar o espaço. A auditoria
exige captura íntegra, correspondência de datagramas no veth, confirmação
SIP e NG, PCMA em quatro pernas com 160 ticks por pacote adjacente,
drenagem e inventário do host conferido. Os deltas são recompostos dos
snapshots brutos. Cada snapshot tem seus próprios limites monotônicos.
A janela de 60 s usada nos PCAPs é comum às duas pontas.

O primeiro ensaio gravou diretamente no volume montado do Windows
e registrou 819 descartes de captura em `sbcv` e 815 em `genv`.
A repetição em tmpfs e com CPUs de captura distintas verificou 143.054
datagramas por ponta e 59.793 pares PCMA com zero descartes.
A alteração combinada qualifica a coleta neste cenário. A causa de cada
descarte da rodada inicial ficou indeterminada.

A execução final encerrou com `PASS` em
`.work/wsl-p5-veth-bridge-c10-final-20261226`, com OpenSIPS 3.6,
RTPengine 12.5.1.31 em userspace e kernel WSL2 6.6.87.2 no Ryzen 9
5950X. O SIPp concluiu 142/142 chamadas em cada ponta, a 2,00 CAPS
e com 10 chamadas em média na janela. Cada lado observou 143.114
datagramas, 120.956 deles na janela comum. Os conteúdos coincidiram
e nenhum coletor descartou pacotes.

| Indicador | Resultado |
| --- | ---: |
| Estabelecimento SIP p99 | 1,694 ms |
| Encaminhamento RTP p99 | 0,103 ms |
| Maior jitter por fluxo | 3,95 ms |
| CPU RTPengine (% de uma CPU) | 4,119% |
| Pico de RSS do SBC | 89,11 MiB |
| Pares PCMA | 29.881 ida e 29.937 volta |
| Confirmações NG | 142 OFFER, 142 ANSWER e 142 DELETE |
| Sessões e grupos residuais | 0 |

A análise registrou 130 SSRCs pareados em cada sentido, intervalos
adjacentes de 160 ticks, zero perdas de sequência e payloads idênticos.
As janelas dos snapshots de rede duraram 59,992 s. As leituras das
duas pontas ficaram a até 12,799 ms entre si na abertura e 1,556 ms no
fechamento. Nenhuma interface teve erros ou descartes. Um controle
Linux confirmou a rejeição de outro par com ifindex coincidente.

O SHA-256 de `audit.json` é
`5675fb674fd6729c2f6d8c3ca51bbb26b1b918fa77536fbab740100b03343ffb`.
O manifesto local de 45 arquivos conferiu,
com SHA-256 `5300183785617e88aead01f08a7025ad630ff810a581500f223cb51832c404bf`.
O replay no Debian foi idêntico e as 149 regressões passaram.
O patamar seguinte, c128 por veth, está descrito abaixo. Enlace físico
e métricas de NIC seguem pendentes.

## Bridge PCMA c128 em veth

O patamar c128 usa quatro shards SIPp e quatro threads RTPengine, com
128 chamadas simultâneas, 10 CAPS e 30 s sustentados. As CPUs 24/26
atendem o UAC e 28/30 atendem o UAS. O SBC e os coletores mantêm as
reservas do c10. SIP e RTP trafegam entre os namespaces. NG permanece
no loopback do SBC.

Cada chamada dura 12,8 s. Para as 480 chamadas previstas, 50 quadros/s
por perna e 230 bytes por registro, a estimativa de RTP é 283 MB em cada
ponta. O executor exige 1.280 MiB livres em tmpfs para as capturas, o
arquivo temporário e a auditoria. A compressão é feita depois da carga.
O manifesto inclui os PCAPs integrais, os logs e o resultado final.
O arquivo compactado é comparado com os originais e a cópia é conferida
byte a byte antes de liberar o tmpfs.

~~~bash
sudo bash research/performance-lab-v3/network/run_veth_bridge.sh "$EVIDENCE" "$RUNTIME" c128
(cd "$EVIDENCE" && sha256sum -c archive.sha256)
REPLAY=$(mktemp -d)
tar -C "$REPLAY" -xzf "$EVIDENCE/trial.tar.gz"
(cd "$REPLAY" && sha256sum -c --quiet manifest.sha256)
python3 -B research/performance-lab-v3/network/audit_veth_bridge.py "$REPLAY"
~~~

O primeiro ensaio passou. Cada ponta registrou 1.232.808 datagramas,
770.608 na janela comum. A auditoria confirmou 383.654 pares PCMA,
480/480 chamadas, zero descartes e zero resíduos. O SHA-256 do arquivo
`.work/wsl-p5-veth-bridge-c128-20261226/trial.tar.gz` é
`f5e84c7621b14166864d5d6f047cf6f226bb0c5154a104a7ffe3750454003246`.

A repetição também passou. Nas duas rodadas houve 10,00 CAPS e 128
chamadas simultâneas em média. O NG confirmou 480 OFFER, 480 ANSWER e
480 DELETE em cada rodada, e o encerramento deixou o inventário vazio.
A auditoria registrou zero perda de sequência nos quatro caminhos RTP.

| Medida da janela sustentada | Primeira rodada | Repetição |
| --- | ---: | ---: |
| Datagramas por ponta na janela | 770.608 | 770.192 |
| Pares PCMA | 383.654 | 383.446 |
| SIP p99 (ms) | 7,301 | 6,750 |
| RTP p99 (ms) | 0,089 | 0,084 |
| Maior jitter por fluxo (ms) | 4,824 | 5,490 |
| CPU RTPengine (% de uma CPU) | 35,345 | 38,931 |
| Pico de RSS do SBC (MiB) | 116,89 | 118,89 |

A repetição gravou 1.232.194 datagramas por ponta com zero descartes.
O SHA-256 de `.work/wsl-p5-veth-bridge-c128-repeat-20261226/trial.tar.gz`
é `d2ff6f3a5f7c4f35fbf4b581257f76f0cf32a626153f6cba80efc3108ab80d61`.
O arquivo da primeira rodada ocupou 52.339.373 bytes e o da repetição
51.786.216 bytes. Os manifestos de 61 e 64 arquivos conferiram. Os dois replays produziram JSON idêntico e as 149 regressões no Debian passaram.
A variação de CPU entre rodadas mede repetibilidade nesta bancada. A primeira medição de virtio-net e a comparação com
interface física exigem controles próprios.

## Pré-flight VirtIO no QEMU

A VM Debian 13 usa kernel `6.12.122+deb13-amd64`, QEMU 10.0.13
com TCG e uma interface `virtio-net-pci` ligada ao TAP `p5tap`.
O executor roda em namespace de rede e PID descartável, sem NAT
ou bridge e sem rota padrão IPv4 ou IPv6. O host mantém suas
interfaces, endereços e rotas. O guest atesta `virtio_net` pelo
sysfs e o barramento `virtio` pelo inventário da interface.

~~~bash
sudo bash research/performance-lab-v3/network/run_virtio_probe.sh "$EVIDENCE"
(cd "$EVIDENCE" && sha256sum -c --quiet manifest.sha256)
python3 -B research/performance-lab-v3/network/audit_virtio_probe.py "$EVIDENCE"
~~~

O executor usa a imagem de kernel e o initramfs Debian em `/boot`,
com `ip`, `tcpdump`, Go e QEMU do ambiente local. Uma extensão
descartável do initramfs inicia a sonda e encerra a VM após a captura.
Um nonce de 128 bits identifica o ensaio. A auditoria exige a mesma
porta cliente nas pontas, 100 requisições e respostas alternadas em
ordem, payload idêntico em ambas as capturas e zero descartes. O RTT
usa o relógio monotônico do cliente no host e inclui o eco dentro do
guest. Os PCAPs são comparados por fluxo e conteúdo. Os relógios do
host e do guest têm origens próprias.

A primeira execução funcional e a execução final confirmaram 100 ecos
e 200 datagramas em cada PCAP. Uma rodada intermediária completou o
eco, mas o console compartilhado intercalou mensagens do kernel nos
bytes da captura serial. A auditoria rejeitou esse artefato. O executor
final reserva `ttyS0` ao kernel e `ttyS1` à prova. A repetição confirmou
a exportação mesmo com mensagens de relógio no console do kernel.

A rodada final registrou zero descartes em ambas as capturas e zero
erros ou descartes nos contadores do TAP e da interface VirtIO. O RTT
de eco teve p99 de 1,533 ms e máximo de 9,267 ms. O QEMU desligou
normalmente, o inventário do host conferiu e os dois arquivos de
status retornaram zero. Os 22 arquivos passaram no manifesto, o
replay reproduziu o JSON byte a byte e as 151 regressões passaram.

Artefatos em `.work/wsl-p5-virtio-probe-serial-20261226`. O SHA-256 de
`audit.json` é `9b8ae63096407f279bfa8473b3ce427c69c83d7b41bd6a5fcb7789702a5bd24a`.
O SHA-256 de `manifest.sha256` é
`e549613c784b37b7aaafea5fd354b5613677e364f2fd1df294ede45490493f43`.
A prova qualifica o enlace e a coleta de PCAP da VM. O próximo ensaio
é Bridge PCMA c10 usando o mesmo TAP com captura nas duas pontas.

## Bridge PCMA c10 em VirtIO

O modo Bridge do mesmo executor usa OpenSIPS e RTPengine no namespace
privado do host. As duas pontas SIPp ficam no guest Debian TCG e
atravessam o TAP na sinalização e nas quatro pernas RTP. O NG fica
em `127.0.0.1:2223` no namespace do SBC. São 142 chamadas no total,
2 CAPS, duração de 5 s por chamada e 60 s de janela após a rampa e
a estabilização.

~~~bash
sudo bash research/performance-lab-v3/network/run_virtio_probe.sh "$EVIDENCE" "$RUNTIME"
(cd "$EVIDENCE" && sha256sum -c --quiet manifest.sha256)
python3 -B research/performance-lab-v3/network/audit_virtio_bridge.py "$EVIDENCE"
~~~

A auditoria exige INVITE/200, ACK e BYE/200 com tags e CSeq coerentes
em cada perna, e OFFER, ANSWER e DELETE confirmados por Call-ID no NG.
A janela parte do primeiro INVITE na captura do host. Os PCAPs integrais
do TAP e da VM são reconciliados pelo conteúdo dos datagramas e pelas
tuplas UDP. O atraso de encaminhamento usa somente a captura do host.
O sampler acompanha os processos do SBC durante a janela, e o CSV do
guest confirma a carga do SIPp.

No primeiro ensaio a verificação do listener procurava a porta numérica
em uma saída do `ss` com resolução de nomes. A repetição abriu a VM
e completou as 142 chamadas, mas as capturas reportaram 1.479 descartes
no host e 94 na VM. A auditoria rejeitou a evidência de mídia.
A coleta seguinte gravou em RAM nas duas pontas com buffers maiores,
reservou a CPU 12 para a captura do host, a 14 para a do NG e usou
quatro vCPUs QEMU nas CPUs 24/26/28/30. Essas mudanças foram aplicadas
em conjunto.

A captura em RAM fechou com 145.080 datagramas idênticos por ponta e
zero descartes nos coletores. Mesmo assim, a auditoria achou 657
ingressos PCMA sem egresso em oito sessões. As tuplas SDP e o DELETE
NG confirmaram três ingressos após o fim da sessão, entre 1,686 e
7,959 ms. Os outros 654 chegaram antes da confirmação. Em 95 casos
o BYE de ingresso ainda não tinha sido capturado.

Na mesma rodada, a captura do host registrou até 742 pacotes PCMA
em 10 ms, e a da VM até 653 em seus próprios intervalos de 10 ms.
O RTPengine emitiu 20 alertas de fila UDP acima de 50 datagramas
entre 24,893 e 24,912 s da janela. A origem da rajada permanece
em investigação. Evidência bruta em
`.work/wsl-p5-virtio-bridge-c10-ram-20261226` e resumo em
`.work/p5-virtio-bridge-burst-diagnostic.json` (SHA-256
`598905fead50f80b25d739c2130c97658f0c00effa45a175069e5b5cea060ff1`).

O ensaio com as faixas SIPp do controle veth gravou 143.139 datagramas
idênticos por ponta, sem descartes ou alertas de fila. A auditoria
encontrou um único ingresso sem egresso. Ele chegou 0,556 ms depois
do pedido DELETE e 3,199 ms antes da confirmação. A regra de integridade
preserva o intervalo inteiro até a confirmação. Consulte
`.work/wsl-p5-virtio-bridge-c10-wideports-20261226` e
`.work/p5-virtio-bridge-wideports-diagnostic.json`.

A repetição com o mesmo perfil e as mesmas faixas passou em
`.work/wsl-p5-virtio-bridge-c10-repeat-20261226`. Os dois SIPp
concluíram 142/142 chamadas, com 10 simultâneas em média e 2,00 CAPS
por 60 s. As duas pernas SIP tiveram 142 diálogos confirmados cada.
O NG confirmou 142 ciclos completos por Call-ID e terminou vazio.
Os PCAPs integrais tiveram 143.034 datagramas idênticos por ponta,
120.880 na janela e zero descartes. Foram 29.885 pares PCMA de ida
e 29.895 de volta, sem divergência de payload ou ingressos sem egresso
na janela. A repetição tem estes resultados no host.

| Indicador | Resultado |
| --- | ---: |
| Estabelecimento SIP de ingresso p99 | 5,093 ms |
| Encaminhamento RTP p99 | 0,116 ms |
| Maior jitter por fluxo RTP | 8,848 ms |
| CPU do RTPengine (% de uma CPU) | 4,237% |
| Pico de RSS do SBC | 94,14 MiB |
| Amostras de recursos do SBC na janela | 60 |

A montagem qualifica uma rodada funcional do caminho Bridge sobre
VirtIO TCG. As ocorrências das rodadas anteriores permanecem na
matriz. O ensaio mede recursos dos processos SBC no host. O consumo
dos processos SIPp dentro do guest exige amostragem própria.

O SHA-256 de `audit.json` da rodada aprovada é
`dd66e8f92ca933803e3aa20a63a2def8978f0e265d6f87c19b8dd244f32eb66c`.
O manifesto de 40 arquivos tem SHA-256
`ed2907c08011e6a83cb233b8715d30d192b822d952966dd8039741e763693d9e`.
O modo de eco também passou com o novo binário em
`.work/wsl-p5-virtio-probe-bridge-regression-20261226`.
Os dois manifestos conferiram, os replays foram idênticos e as 154 regressões passaram.

### Repetição e origem observada da rajada

Uma segunda rodada aprovada no mesmo perfil, em
`.work/wsl-p5-virtio-bridge-c10-repro-20261226`, concluiu 142 chamadas,
com 2,00 CAPS e média de 10,008 simultâneas. As duas capturas
registraram 143.024 datagramas idênticos por ponta e zero descartes.
As duas pernas SIP e os 142 ciclos NG conferiram. A janela de 60 s
reuniu 59.776 pares PCMA, sem perda antes do DELETE confirmado.
O p99 SIP foi 5,503 ms e o p99 RTP 0,142 ms. O maior jitter por
fluxo foi 11,002 ms, e o maior atraso de encaminhamento individual,
20,672 ms. No host o RTPengine usou 4,763% de uma CPU. O pico RSS
do SBC foi 92,39 MiB.

O auditor de cadência escolhe a janela deslizante mais densa de
10 ms em cada sentido. Ele verifica a identidade dos datagramas
nas duas capturas e calcula a duração do mesmo conjunto em cada
relógio local. Para o egresso do SBC, identifica o ingresso
correspondente no mesmo PCAP do host por remetente, SSRC, seq,
timestamp e payload PCMA. As correspondências ambíguas ficam fora
da medição de atraso. O resultado descreve a cadência e o tempo
entre os dois pontos no TAP.

~~~bash
python3 -B research/performance-lab-v3/network/audit_virtio_cadence.py "$EVIDENCE"
~~~

| Rodada | Pico guest → SBC no TAP | Pico SBC → guest no TAP | Duração do ingresso dos mesmos pacotes do pico de egresso |
| --- | ---: | ---: | ---: |
| RAM com perda | 51 | 1.018 | 2.958,606 ms |
| Faixas veth, perda na transição DELETE | 35 | 35 | 8,914 ms |
| Primeira aprovada | 35 | 35 | 5,383 ms |
| Segunda aprovada | 38 | 38 | 8,843 ms |

Na rodada com perda, os 1.018 datagramas do pico de egresso saíram
em 9,999 ms no TAP e ocuparam 21,246 ms na captura do guest. Antes
da rajada houve 3.605,945 ms sem egresso PCMA, durante os quais
3.604 datagramas PCMA chegaram ao TAP. A resposta a um ANSWER NG
levou 3.903,244 ms e a uma consulta `statistics` 3.591,745 ms,
com ambas concluídas na retomada do egresso. O sampler teve um
intervalo de 3.594,396 ms tanto no relógio monotônico quanto no
realtime. A evidência localiza o acúmulo entre a entrada e a saída
do SBC. O ponto de bloqueio em userspace ou no kernel permanece
em investigação.

O manifesto verificado antes da compactação tinha 40 arquivos e SHA-256
`e9d2cf5f82ed06f2c36037946220e3611282460712917c26b58fd0551765da0e`.
O `audit.json` tem SHA-256
`fc2cc17517c1f37f17375d58257a01a36d0cdf0c780c5a19b60da1cb16899650`.
As cadências estão em `.work/p5-virtio-cadence-{ram,wideports,repeat,repro}.json`.
Os detalhes da pausa e do NG estão em
`.work/p5-virtio-egress-gap-diagnostic.json` e
`.work/p5-virtio-ng-gap-diagnostic.json`.

Durante uma tentativa de compactação com o volume D: cheio, a cópia
temporária usada na restauração foi removida pelo ambiente. Ficaram
indisponíveis os PCAPs do guest e do NG da segunda rodada. O PCAP do
host, os relatórios e os hashes permanecem preservados. O replay
daquela rodada havia passado antes do incidente. Para preservar a
captura bruta em um volume com espaço limitado, o executor auxiliar
grava a rodada inteira em tmpfs e compara o arquivo compactado antes
de copiá-lo ao workspace.

Os manifestos interno e externo e os replays da rodada arquivada conferiram. As 160 regressões passaram.

A rodada gravada integralmente em tmpfs também passou, com 142
chamadas, 143.168 datagramas por ponta, zero descartes de captura
e 59.840 pares PCMA. O p99 SIP foi 4,200 ms e o p99 RTP 0,108 ms.
O maior jitter por fluxo foi 9,808 ms. O pico de egresso no TAP foi
de 35 datagramas em 9,935 ms. Os mesmos ingressos ocuparam 9,981 ms.
Essa execução usou tmpfs também para os logs, uma diferença de
ambiente em relação aos dois ensaios anteriores no volume montado.

O arquivo integral de 5.087.024 bytes está em
`.work/wsl-p5-virtio-bridge-c10-archive-20261226/trial.tar.gz` e tem
SHA-256 `cda39033c4653fb195378efcb8a7092279697b3c0feb915780d09979418c945a`.
Use o manifesto externo e o manifesto dentro do tar para verificar
a prova. O auditor ordena as marcas de tempo do PCAP e rejeita
recuo igual ou maior que a janela de 10 ms. O cálculo de intervalos
locais preserva pequenas inversões entre fluxos sem inferir atraso
unidirecional entre a VM e o host.

~~~bash
sudo bash research/performance-lab-v3/network/run_virtio_bridge_archive.sh "$EVIDENCE" "$RUNTIME"
(cd "$EVIDENCE" && sha256sum -c --quiet manifest.sha256)
~~~

### Escalonamento dos TIDs do RTPengine no c10

O WSL2 expõe os tracepoints `sched_switch` e `sched_wakeup` em
tracefs. A coleta usa uma instância própria e filtros restritos
aos TIDs do RTPengine, com buffers por CPU. O processo coletor
roda na CPU 10, fora das reservas de captura, SBC e QEMU. As
âncoras de relógio convertem a janela SIP/RTP do host para
`CLOCK_MONOTONIC`. O auditor exige cobertura da janela e
ausência de perdas nos buffers.

~~~bash
sudo env LUMINOR_VIRTIO_SCHED_TRACE=1 bash research/performance-lab-v3/network/run_virtio_bridge_archive.sh "$EVIDENCE" "$RUNTIME"
(cd "$EVIDENCE" && sha256sum -c --quiet manifest.sha256)
REPLAY=$(mktemp -d)
tar -C "$REPLAY" -xzf "$EVIDENCE/trial.tar.gz"
(cd "$REPLAY" && sha256sum -c --quiet manifest.sha256)
python3 -B research/performance-lab-v3/network/audit_virtio_sched_trace.py "$REPLAY"
~~~

Uma amostra perf por TID liga seu ID local ao `prev_pid` global
do kernel. Para provocar a troca de contexto inclusive em threads
dormentes, a calibração pausa e retoma o daemon de laboratório
por pidfd antes da primeira chamada. A geração dos TIDs confere
antes e depois. O estado de espera provém do switch-out, e os
wakeups separam o bloqueio observado da espera por CPU. Casos sem
reconciliação de wakeup ficam como espera indeterminada. Intervalos
abertos pelos limites do trace ficam fora dos quantis.

A primeira rodada Bridge passou, mas a trilha ficou vazia porque
os IDs visíveis na montagem original de `/proc` ainda diferiam
dos IDs globais do tracepoint. A rodada com a calibração registrou
214.165 eventos, dos quais 71.826 foram sobrescritos em quatro
CPUs com buffers de 2 MiB por CPU. O Bridge passou novamente,
e a trilha foi rejeitada para quantificar espera por TID.
O buffer de 8 MiB por CPU foi definido a partir dessa observação.


O c10 instrumentado passou a 2 CAPS. O Bridge verificou 142 chamadas,
142 ciclos NG e 59.778 pares PCMA. As capturas de cada ponta
registraram 143.014 datagramas, sem descartes. SIP p99 foi 3,743 ms,
RTP p99 0,128 ms, jitter máximo por fluxo 10,623 ms, CPU do
RTPengine 4,407% de um núcleo e pico RSS SBC 91,36 MiB.

A trilha registrou 209.863 eventos sem perda, com incerteza de
alinhamento de até 0,604 ms nos limites da janela comum. O processo
coletor consumiu 284,3 ms de CPU, equivalentes a 0,340% de um
núcleo durante sua execução. O p99 de espera em fila dos quatro
pollers foi de 10 a 11 µs, o máximo entre eles foi 1,480 ms,
e cada poller executou de 587,080 a 616,918 ms na janela.
A pausa histórica permanece sem causa identificada. O próximo
bloco será pareado para medir o efeito completo da instrumentação
e procurar recorrência sob a mesma configuração.

A evidência está em
`.work/wsl-p5-virtio-bridge-c10-sched-full-20261226/trial.tar.gz`
com SHA-256
`5d02d99e6781cff156d9cc394e4bcf3977b7360faf25b98462b7ad6a149d6d96`.
Os manifestos interno e externo e os replays de Bridge, cadência
e escalonamento conferiram.

### Auditoria da pausa de egresso

~~~bash
python3 -B research/performance-lab-v3/network/audit_virtio_egress_gap.py "$REPLAY"
~~~

Na janela SIP de carga sustentada, o auditor procura o maior
intervalo entre dois egressos PCMA do TAP com pelo menos um
ingresso no interior do intervalo. O resultado inclui os
comandos NG respondidos que cruzam o intervalo e o maior
intervalo de amostragem sobreposto. Os horários de captura
vêm do host. A contagem agrega as duas direções e serve para
localizar a pausa antes de examinar diálogos e threads.

O replay da rodada histórica em RAM reproduziu 3.605,945 ms de
pausa, 3.604 ingressos, ANSWER de 3.903,244 ms e `statistics`
de 3.591,745 ms. O intervalo de amostragem foi de 3.594,396 ms
nos relógios de parede e monotônico.

### Comparação pareada com rastreamento de escalonamento

O Debian principal retornou `Wsl/Service/CreateInstance/E_FAIL`
antes da carga. O `LuminorP7Recovery` executou o bloco com o
mesmo kernel do guest, initrd base, SIPp, OpenSIPS, RTPengine
e perfil de tráfego. Cada braço iniciou uma VM própria e guardou
os PCAPs em tmpfs antes de arquivá-los em E:. A ordem foi
A → B → B → A, com rastreamento ativo nos braços B. Cada
janela sustentada teve 60 s a 2 CAPS.

| Braço | Pares PCMA | SIP p99 (ms) | RTP p99 (ms) | Jitter máximo (ms) | CPU RTPengine (% de um núcleo) | Pico RSS SBC (MiB) | Maior pausa com ingresso (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1-A | 59.772 | 3,675 | 0,110 | 9,043 | 4,203 | 94,11 | 20,675 |
| 2-B | 59.808 | 2,780 | 0,124 | 9,358 | 4,288 | 93,61 | 21,655 |
| 3-B | 59.774 | 3,527 | 0,126 | 10,212 | 4,508 | 94,36 | 21,269 |
| 4-A | 59.773 | 4,895 | 0,124 | 9,964 | 4,746 | 92,11 | 20,493 |

Os quatro braços completaram 568 chamadas e seus ciclos NG,
com 239.127 pares PCMA, zero descartes e zero sessões residuais.
O maior ANSWER NG levou 0,259 ms. As duas trilhas somaram
417.341 eventos sem perda. O coletor usou 0,341–0,343% de um
núcleo e a espera máxima por CPU dos pollers foi de 0,755 ms.

A CPU do RTPengine variou +2,02% e −5,01% nos dois pares
instrumentado/controle, e o p99 RTP aumentou 0,014 e 0,002 ms.
Os controles diferiram 12,92% em CPU. Uma VM concorrente iniciou
às 08:59:59 com afinidade 0–31, sobrepondo parte do terceiro
braço e o controle final. O custo do rastreamento segue
inconclusivo. A pausa histórica não ocorreu nesse bloco.

Os quatro arquivos estão em
`E:/Luminor-SBC-evidence/P5-VirtIO-c10-ABBA.iGqkoZfD`.
Cada diretório contém `trial.tar.gz` e o manifesto externo.
Os manifestos internos e externos, os quatro replays e as
170 regressões conferiram. O manifesto da raiz tem SHA-256
`9a0f0515ac7996180f3929fd30ee7b33527b71093ed4abf83179c6ef4e521ea2`.

| Braço | SHA-256 do arquivo |
| --- | --- |
| 1-A | `d086773bb45e50dd9f2e790625c48427056f8272ca174c7912ebe69d0fc2c817` |
| 2-B | `efb5a4676a77b318eb899917f0db77f7aaa34e37e7a5151e0ba8b75d5ee74381` |
| 3-B | `53d3a669647f83246b0e771af47a5ff705f20855d3595042a72c88e924c21d83` |
| 4-A | `a5e414e514d39434b798cae504b5ac3328fdd4ff31844ecb5ffb82455f543c30` |

### Bridge PCMA c128 em VirtIO

~~~bash
sudo bash research/performance-lab-v3/network/run_virtio_bridge_archive.sh \
  "$EVIDENCE" "$RUNTIME" c128
~~~

O perfil usa 480 chamadas de 12,8 s a 10 CAPS com 30 s
sustentados. Há um SIPp por ponta em um guest de quatro vCPUs.
O ensaio funcional em VirtIO usa essa topologia e o controle
veth anterior tem quatro shards. A comparação causal entre
enlaces exige a mesma geração de carga.

A estimativa de captura é de 283 MB por ponta. O guest tem
1.536 MiB de RAM, imagem ext4 de 512 MiB e exige 340 MiB livres
na imagem montada. O executor exige 2.048 MiB livres em tmpfs,
4.096 MiB de RAM disponível no host e 256 MiB livres no destino
do arquivo compactado. A coleta grava os PCAPs em RAM durante
a carga, com buffers de captura de 64 MiB por ponta.

O perfil verifica de 126 a 130 chamadas simultâneas na média
por perna, mínimo amostrado de 116, intervalos e identidades
SIP, paridade dos dois PCAPs, mídia PCMA e drenagem NG. O
auditor também rejeita uma pausa agregada de egresso maior
que 100 ms com ingressos no TAP, inclusive na borda da janela.
O manifesto interno preserva o relatório de pausa com o
código de saída. O manifesto externo inclui o arquivo
compactado e as auditorias de mídia e cadência.

Na primeira rodada, 480 chamadas completaram nas duas pernas
e a média foi 128,656 chamadas a 10 CAPS. O filtro de captura
do guest contou os 1.233.393 datagramas vistos no TAP. O PCAP
do guest registrou 1.232.878. Os 515 ausentes estavam depois
do último datagrama pareado e mais de 12 s após o fim da
janela. Nenhuma das capturas relatou descarte de kernel. O
executor rejeitou o braço por falta de paridade e preservou
o arquivo e a análise em
`E:/Luminor-SBC-evidence/P5-VirtIO-c128.UEBfgg93`.
As repetições ativaram captura imediata no guest para evitar a
retenção do bloco final antes do encerramento do tcpdump.

Na repetição, os dois PCAPs coincidiram e o maior intervalo
sem egresso agregado com ingressos foi de 9,495 ms. Os 480
ciclos NG foram confirmados. Dois pacotes, um por direção e
em diálogos distintos, chegaram 62 e 77 µs após o pedido
NG DELETE, 227 e 213 µs antes da resposta. A auditoria
preservou a falha e os dados em
`E:/Luminor-SBC-evidence/P5-VirtIO-c128.dQ799rZC`.
O limite de comparação continua sendo o DELETE confirmado.

A terceira rodada repetiu a divergência na mesma transição.
Os dois PCAPs registraram 1.233.083 datagramas cada, sem
descartes. Dois pacotes de diálogos diferentes ingressaram
128 e 163 µs após o pedido e 173 e 59 µs antes da confirmação
NG. O maior intervalo agregado com ingresso foi de 9,720 ms.
Os rastros disponíveis medem o intervalo no fio. O instante
interno de remoção da sessão no daemon permanece em aberto.
O c128 segue reprovado no gate de mídia. O próximo controle
deve separar o fim do RTP do início do DELETE, mantendo a
mesma carga de mídia e os gates.

| Rodada | Resultado | SHA-256 de `trial.tar.gz` |
| --- | --- | --- |
| `UEBfgg93` | Captura do guest incompleta | `9569b984ec3fad08e44ccb8a9bbca8f4757db47571256059e3f4c60e14c3cf6e` |
| `dQ799rZC` | PCAPs íntegros, dois ingressos sem egresso | `f4b47cde23ac53f493fbecf2b6413925095d35a86156d9277d7572fac4a4ad9a` |
| `GbH2SoXD` | PCAPs íntegros, dois ingressos sem egresso | `d7d9de4cb1d0cafb9f76b873410ca4e4cb086c4018b5054f4cfda7a90bb25b22` |

Os três arquivos e seus manifestos conferiram no Debian de
recuperação. O último está em
`E:/Luminor-SBC-evidence/P5-VirtIO-c128.GbH2SoXD`.
O replay c10 original preservou os resultados de Bridge,
cadência e escalonamento. As 174 regressões passaram.
As rodadas ocorreram em QEMU TCG, com outra VM detectada no
pré-flight. Os dados não qualificam capacidade da NIC.

#### Controle de fim de mídia antes do DELETE

~~~bash
sudo bash research/performance-lab-v3/network/run_virtio_bridge_archive.sh \
  "$EVIDENCE" "$RUNTIME" c128-drain
~~~

O perfil de controle mantém 480 chamadas a 10 CAPS e entrega
640 quadros previstos de PCMA por direção, com 12,8 s de áudio
por chamada. O SIPp mantém o diálogo aberto por mais 160 ms
para permitir o término da mídia antes do BYE. O alvo de mídia
continua c128. O alvo da concorrência de sinalização inclui
o intervalo adicional.

O auditor do controle associa as quatro tuplas de cada chamada
ao ciclo NG e compara todos os quadros no TAP. Ele exige 640
pares contínuos por direção, preservação dos bytes e da ordem
ingresso → egresso, intervalo de 12.680 a 12.880 ms entre o
primeiro e o último ingresso da mesma direção e pelo
menos 20 ms entre o último quadro e o pedido DELETE em todos
os fluxos. O gate se soma à auditoria Bridge de janela,
paridade TAP/guest, maior pausa de egresso e drenagem NG.

O piloto com intervalo nominal de 80 ms não produziu a
separação exigida. Os dois PCAPs continham os mesmos
1.234.072 datagramas. O auditor de chamadas completas
registrou 614.397 ingressos e 614.395 egressos PCMA, com
16 direções reprovadas. O pior intervalo medido foi
−669 µs, com mídia posterior ao pedido DELETE. A evidência
está em `E:/Luminor-SBC-evidence/P5-VirtIO-c128-drain.nalTQRIE`.
O perfil histórico c128 permanece com o gerador e os gates
originais.

O primeiro ensaio com 160 ms registrou 1.234.075 datagramas
idênticos por ponta. Houve 614.398 ingressos e 614.397
egressos PCMA, e 10 direções reprovaram no veredito combinado.
O pior intervalo entre mídia e DELETE foi −71 µs. Outra VM
estava ativa no pré-flight desse braço.

Na direção afetada com 638 ingressos e 637 egressos, a maior
lacuna entre quadros consecutivos foi de 104,685 ms no guest
e 104,955 ms no TAP, entre as sequências 632 e 633. Os dois
PCAPs mostraram a última sequência ingressante 637. O último
ingresso ficou 247 µs antes da confirmação NG. A cadência
irregular já aparece na saída do guest. A evidência vem de
`E:/Luminor-SBC-evidence/P5-VirtIO-c128-drain.o1YSFbHP`.
O manifesto e o replay de drenagem conferiram.
No relógio do mesmo guest, quatro fluxos UAC de diálogos
consecutivos tiveram hiatos de 104,587 a 104,809 ms. Seus
inícios se concentraram em 527 µs e seus fins em 305 µs.
Essa coincidência localiza a interrupção antes do TAP e
permite investigar um atraso comum no envio de mídia.

O primeiro ensaio após a saída da outra VM teve 163 amostras
de processos QEMU e nenhuma VM concorrente observada. O
Bridge passou com 480 chamadas, 384.039 pares PCMA na
janela e 1.234.080 datagramas idênticos por ponta. O
controle integral confirmou 614.400 quadros por ponta.
O menor intervalo real até o DELETE foi de 42,198 ms.
Uma direção teve duração de 12.679,560 ms, 0,440 ms abaixo
do limite de 12.680 ms. Essa direção manteve os 640 quadros
pareados e a continuidade. O resultado combinado foi
reprovado pelo gate de duração. A evidência está em
`E:/Luminor-SBC-evidence/P5-VirtIO-c128-drain-solo.CQTn9wkZ`.

A repetição com os mesmos 160 ms passou em todos os gates.
Foram 480 chamadas a 10 CAPS, 1.234.080 datagramas idênticos
por ponta, 384.054 pares PCMA na janela e 614.400 pares nas
chamadas completas. Os 960 fluxos tiveram ao menos 68,976 ms
até o pedido DELETE. O menor intervalo entre primeiro e
último ingresso na mesma direção foi de 12.683,091 ms.
O maior hiato de egresso agregado foi de 5,771 ms. SIP p99
de 14,730 ms, RTP p99 de 0,057 ms, jitter máximo de 17,679 ms,
CPU do RTPengine de 28,241% de um núcleo e pico RSS do SBC
de 119,61 MiB. Nenhuma outra VM apareceu nas 163 amostras de
processos QEMU. O pacote está em
`E:/Luminor-SBC-evidence/P5-VirtIO-c128-drain-solo.qOPxHQJJ`.

| Rodada | Resultado | SHA-256 de `trial.tar.gz` |
| --- | --- | --- |
| `nalTQRIE` | FAIL, controle de 80 ms | `8519d9c9cc52042b0ca549fd7fdf079e6130429219c8533bb012fb393ba633a0` |
| `o1YSFbHP` | FAIL, 160 ms com outra VM no pré-flight | `43bad59846010595ee60537c4864c870cd1515ce7a93cd4fad7fe4a317d30cef` |
| `CQTn9wkZ` | Bridge PASS, duração integral FAIL | `a24bb7ff58cb753ced4ac9ef47c650b194b5933b0bafe4bd3f04e4270946d032` |
| `qOPxHQJJ` | PASS, controle de 160 ms | `6a68441b583a43785e8fe62577e06aaf8f85bca6b6a024bfd9906dc0dd51adb0` |

Os dois braços sem outra VM observada preservaram o PCMA
integral. A aprovação combinada ocorreu em um deles. A
referência c128 sem intervalo continua reprovada na transição
DELETE. O próximo teste é parear os dois perfis na mesma
janela reservada. Capacidade de máquina e NIC física seguem
fora do escopo desta prova funcional em QEMU TCG.

Os manifestos e os replays de Bridge, cadência, pausa e
drenagem das duas rodadas conferiram. O replay do c10
histórico e 180 regressões também passaram.

#### Bloco pareado com e sem intervalo de drenagem

Os braços A usam `c128`, e os braços B usam `c128-drain`
com 160 ms nominais. A ordem é A → B → B → A. A comparação
exige paridade TAP/guest reproduzida, hashes comuns de engines,
kernel, initrd base, SIPp, configuração SIP e versão QEMU,
drenagem NG e diferença de até 1% no volume de ingressos PCMA
da janela sustentada dentro de cada par. A sonda de processos
QEMU amostra a bancada durante o ciclo NG de cada braço.
Um intervalo amostral superior a 2,5 s ou outra VM observada
nesse período torna o par inelegível para a comparação.
O braço B combina áudio de duração finita e o intervalo
nominal antes de BYE. A comparação exercita esse controle
completo. Os hashes das fixtures e o prefixo dos primeiros
640 quadros por direção são verificados no replay.

~~~bash
python3 -B research/performance-lab-v3/network/audit_virtio_delete_window.py "$REPLAY"
~~~

O auditor compara identidade e payload no TAP, associa a
tupla RTP ao OFFER e ao ANSWER NG e classifica ingressos
sem par antes do pedido, entre pedido e confirmação e
após a confirmação. Quadros com o mesmo timestamp de
captura do pedido ou da confirmação têm contagem própria.
O auditor usa o horário do ingresso para atribuir quadros
à janela sustentada e o do egresso para órfãos. Os contadores
dos quadros que ingressaram durante DELETE indicam a
exposição, inclusive quando todos os quadros têm par.

Os dois pares foram elegíveis para a comparação. As quatro
rodadas concluíram 480 chamadas a 10 CAPS cada. A maior
diferença de ingressos na janela sustentada entre braços
pareados foi de +0,089%. A maior lacuna entre amostras
QEMU foi de 1,014 s, sem outra VM observada durante os ciclos
NG. Os quatro replays preservaram os resultados, os hashes
comuns e a paridade TAP/guest.

| Braço | Ingressos PCMA na janela | Ingressos durante DELETE | Sem egresso durante DELETE | Veredito combinado |
| --- | ---: | ---: | ---: | --- |
| 1-A | 383.729 | 5 | 3 | FAIL no pareamento |
| 2-B | 384.021 | 0 | 0 | FAIL na duração integral |
| 3-B | 384.027 | 0 | 0 | FAIL na duração integral |
| 4-A | 383.686 | 9 | 8 | FAIL no pareamento |

Nos braços A, 20 quadros ingressaram entre o pedido e a
confirmação no conjunto das chamadas completas, e 14 ficaram
sem egresso. Outros 104 chegaram após a confirmação.
Nos braços B, todos os 1.228.800 quadros tiveram par e o
intervalo mínimo até o pedido DELETE foi de 61,098 ms.
Cada B teve três direções abaixo do limite de 12.680 ms de
duração. A menor duração foi de 12.660,547 ms. O maior hiato
entre ingressos consecutivos de um fluxo foi de 95,158 ms no
guest e 95,523 ms no TAP. O maior hiato agregado de egresso
foi de 8,326 ms no bloco.

O controle B retirou a exposição RTP ao DELETE nas duas
repetições. A comparação não estima a taxa de perda sob
exposição com o perfil B, pois nenhum quadro ingressou no
intervalo. O gate de cadência integral continua aberto.
O replay do c10 e 182 regressões passaram.

O resumo e os PCAPs estão em
`E:/Luminor-SBC-evidence/P5-VirtIO-c128-delete-ABBA.zZ8mumrG`.

| Braço | SHA-256 de `trial.tar.gz` |
| --- | --- |
| 1-A | `ebdaedf33386f39c8f27427f4781b82c51f8926d92140e2d329587b4683fdf3c` |
| 2-B | `7f2fb7f109446fd373b6ae77e0ae4f52414ba666b7860c1b36c9a46d766c34a5` |
| 3-B | `5d207d1ee82f47cfcbb69c214206060f08f810f45be50fafddc77437653b44b8` |
| 4-A | `eba8bede7b43c7673e65cc3a4cb3bef93759b9a986154930441c3dd549a98a43` |

Para a comparação entre enlaces, o plano de quatro shards do
veth fornece 120 diálogos por shard, fases de 0, 100, 200 e
300 ms, pares SIP e faixas RTP por IP. O guest VirtIO ainda
usa um par SIP. O próximo perfil de comparação deve consumir
o plano compartilhado, validar os quatro listeners antes da
carga e aplicar a mesma âncora de janela. As auditorias PCMA,
RTP e de paridade já aceitam múltiplos pares. A leitura SIP e
o mapeamento de pares na cadência e no SDP NG exigem adaptação.
A comparação deve ainda alinhar a faixa RTP do relay e
registrar a distribuição das CPUs do gerador no guest.

#### Qualificação VirtIO com quatro shards

~~~bash
sudo bash research/performance-lab-v3/network/run_virtio_bridge_archive.sh +  "$EVIDENCE" "$RUNTIME" c128-shards
~~~

O perfil compartilha o plano do veth para 480 diálogos, com
quatro pares SIP de IPs dedicados, destinos 7000–7003, 120
diálogos por par, período de 400 ms e fases nominais de 0,
100, 200 e 300 ms. O guest valida os quatro listeners antes
de liberar os UACs. A afinidade do gerador é configurada
nas vCPUs 0–1 para UAC e 2–3 para UAS. O RTPengine usa
12000–14512 e as pontas reutilizam as faixas do veth em
IPs distintos.

A janela comum dura 30 s e começa 18,1 s após o primeiro
INVITE do shard 0 no TAP. A prova combina os horários
seriais de partida com os INVITEs sem retransmissões do fio.
Ela verifica o período e as fases das coortes completas
durante a janela, além de CAPS e ciclos SIP e NG em cada
par. O pareamento PCMA usa as tuplas negociadas no SDP NG
para vincular os ingressos e egressos ao mesmo diálogo.
O arquivo preserva a prova de carga separadamente do
veredito de mídia. A comparação com veth requer reproduzir
sua janela usando a mesma âncora no fio.

A primeira execução qualificou a carga em QEMU TCG no Debian
de recuperação. A fila sem outra VM expirou, e a rodada
funcional registrou concorrência em todas as amostras.
Os quatro pares confirmaram 120 diálogos e 120 ciclos NG
cada. A média foi de 128,574 chamadas simultâneas, 9,933
CAPS medidos e p99 SIP de 14,407 ms.

O guest registrou fases de 0/98,020/198,047/298,041 ms.
Os primeiros INVITEs no TAP tiveram fases de
0/83,733/184,847/288,713 ms. Nas 74 coortes completas da
janela sustentada, os shards 1, 2 e 3 mantiveram fases de
89,275–104,012 ms, 191,228–203,925 ms e 294,673–306,522 ms.
O maior desvio do período de 400 ms foi de 9,903 ms.

As duas capturas registraram 1.233.571 datagramas por ponta,
sem descartes e com paridade. A maior pausa de egresso foi
de 9,372 ms no agregado e 27,326 ms por shard e direção.
A prova de carga passou. O veredito de mídia apontou um
ingresso sem egresso no forward do shard 0 e reprovou o
perfil. As capturas estão em
`E:/Luminor-SBC-evidence/P5-VirtIO-c128-shards-functional.iWYKhDpT`.
O SHA-256 de `01/trial.tar.gz` é
`445bd73d3f1b2cff43541cf6742ca76ab6695149b7f5bd38e261e0d4fcc34af2`.

O replay integral contabilizou seis ingressos durante NG
DELETE na janela, quatro sem egresso. Nas chamadas completas
foram dez ingressos nessa transição, sete sem egresso. Os
quadros sem par chegaram 7–188 µs após o pedido DELETE e
antes da confirmação. O resultado mantém aberto o gate
PCMA na transição.

No PCAP veth histórico, o primeiro INVITE deslocou a janela
421,834 ms em relação à âncora de lançamento do executor.
A reconstrução pela âncora comum no fio encontrou 120
INVITEs por shard, 74 coortes completas e desvio máximo de
1,129 ms no período. A diferença de condições entre as
rodadas, incluindo o host compartilhado no VirtIO, deixa
pendente a comparação de cadência entre os enlaces.

#### Drenagem com quatro shards

~~~bash
sudo bash research/performance-lab-v3/network/run_virtio_bridge_archive.sh +  "$EVIDENCE" "$RUNTIME" c128-shards-drain
~~~

O controle conserva o plano de quatro shards, os destinos
SIP, as faixas RTP e a âncora no primeiro INVITE. As
fixtures têm 640 quadros PCMA por chamada e direção. O
diálogo SIP fica aberto mais 160 ms antes do BYE. A janela
sustentada continua com 30 s e começa 18,1 s depois do
primeiro INVITE do shard 0.

O veredito exige a prova SIP e NG de 120 diálogos por shard,
o pareamento PCMA, a paridade de captura, cadência e pausa.
A auditoria integral de drenagem exige 640 quadros pareados
em cada direção, duração e continuidade conformes e pelo
menos 20 ms entre o último quadro e o pedido DELETE.

O primeiro controle passou em todos os gates no Debian de
recuperação. Foram 480 chamadas, 120 por shard, 74 coortes
e 9,933 CAPS medidos. Cada ponta registrou 1.234.080
datagramas idênticos, sem descartes. Na janela houve 383.990
pares PCMA. As 960 direções tiveram 614.400 pares integrais,
com o menor intervalo real de 72,866 ms até o DELETE.

O p99 SIP foi de 13,017 ms, o p99 RTP de 0,065 ms e o
jitter máximo de 16,297 ms. As pausas máximas foram de
10,492 ms no agregado e 28,374 ms por shard e direção.
O RTPengine usou 27,793% de um núcleo e o SBC teve pico
RSS de 120,89 MiB. A sonda observou outra VM em 148 de
184 amostras. Esta rodada qualifica o funcionamento do
controle em QEMU TCG. A comparação entre enlaces segue
pendente da execução pareada em janela reservada.

Os manifestos, os replays dos gates, o c10 histórico e
188 regressões passaram. A evidência está em
`E:/Luminor-SBC-evidence/P5-VirtIO-c128-shards-drain.yPh759Zm`.
O SHA-256 de `01/trial.tar.gz` é
`afb99d0bf40ece452783eaa7da4b174e4b984d0a0444a3dfd8b2bc82966bea60`.

#### Controle veth com drenagem

~~~bash
sudo bash research/performance-lab-v3/network/run_veth_bridge.sh +  "$EVIDENCE" "$RUNTIME" c128-shards-drain
~~~

O opt-in veth usa o mesmo plano de quatro shards, 480
chamadas, 640 quadros PCMA por direção e 160 ms nominais
antes do BYE. O executor observa o primeiro INVITE inicial
do shard 0 no PCAP integral `sbc.pcap`, publica a janela
18,1 s depois desse marco e usa as mesmas bordas para os
snapshots de rede e a análise SIP e RTP.

Na primeira tentativa, o executor completou 480 chamadas.
As capturas SIP e integral registraram o mesmo INVITE com
10,014 µs de diferença, e a auditoria rejeitou a divergência
de âncora. O arquivo original foi preservado em
`E:/Luminor-SBC-evidence/P5-veth-c128-shards-drain.57TvYYb0`.
A repetição usa o PCAP integral tanto para definir a janela
ao vivo quanto para verificá-la no replay.

A repetição passou em todos os gates. Foram 480 chamadas,
74 coortes e 1.234.080 datagramas idênticos por ponta. Os
614.400 quadros PCMA tiveram egresso correspondente e o
menor intervalo até o pedido DELETE foi de 70,471 ms.
O maior desvio do período das coortes foi de 1,129 ms.
O p99 SIP foi de 6,045 ms, o p99 RTP foi de 0,135 ms e
o jitter máximo por fluxo foi de 5,103 ms. Os snapshots
da janela foram concluídos em até 69,824 ms após suas
bordas. A sonda registrou 123 amostras sem outra VM.

As fixtures UAC e UAS e os binários OpenSIPS, RTPengine
e SIPp têm hashes iguais aos usados no controle VirtIO.
O controle VirtIO foi colhido com outra VM ativa. O par
funcional habilita a repetição na mesma janela reservada;
os números dessas rodadas descrevem cada ambiente.
A evidência veth está em
`E:/Luminor-SBC-evidence/P5-veth-c128-shards-drain.z5HOf77g`.
O SHA-256 de `01/trial.tar.gz` é
`8ec87959f0eb595f00c8d4e7d4a4523dd5125edd85f523bbb80cb045ea4dbfaf`.
O resultado veth novo e o histórico foram reproduzidos
byte a byte. As 188 regressões passaram.

#### Comparação pareada veth e VirtIO

O bloco executa veth → VirtIO → VirtIO → veth e compara
os pares 1/2 e 4/3. Cada braço usa quatro shards, 480
chamadas e a janela de 30 s ancorada no primeiro INVITE
do shard 0. A coleta registra os hashes dos insumos e
amostra processos QEMU e transações apt/dpkg durante os
ciclos NG. A janela de cada braço VirtIO exige um único PID
QEMU estável no worktree. A janela veth exige ausência de
QEMU. Outra atividade monitorada ou lacuna amostral superior
a 2,5 s exclui o par da comparação.

O par também exige os gates integrados aprovados, a mesma
identidade de carga, 614.400 pares PCMA integrais por braço
e diferença de até 1% no número de pares da janela
sustentada. A análise compara p99 de SIP e RTP, jitter,
consumo de RTPengine na escala de um núcleo, RSS e
desvio de período do gerador. O contraste inclui a
execução nativa em namespace e o guest QEMU TCG.

Os quatro braços completaram 480 chamadas cada a 9,933 CAPS
medidos. Cada captura de ponta teve 1.234.080 datagramas e
cada braço validou 614.400 pares PCMA integrais, sem perdas
durante a transição de DELETE. A simultaneidade média ficou
entre 129,721 e 129,918 chamadas na janela sustentada.

| Braço | SIP p99 (ms) | RTP p99 (ms) | Jitter máx. por fluxo (ms) | CPU RTPengine (% de uma CPU) | RSS SBC pico (MiB) | Pares PCMA na janela | Mínimo até DELETE (ms) | Erro máx. de período (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1-V · veth | 7,023 | 0,197 | 6,380 | 37,276 | 115,14 | 384.036 | 63,394 | 2,094 |
| 2-Q · VirtIO | 11,686 | 0,060 | 15,702 | 27,414 | 119,64 | 383.986 | 67,121 | 10,461 |
| 3-Q · VirtIO | 15,372 | 0,060 | 15,782 | 28,310 | 120,08 | 384.076 | 69,751 | 8,882 |
| 4-V · veth | 6,598 | 0,111 | 4,994 | 36,138 | 120,39 | 384.027 | 69,137 | 1,007 |

Os dois pares ficaram elegíveis. Os hashes de OpenSIPS, RTPengine,
SIPp, módulo OpenSIPS `rtpengine.so` e fixtures coincidiram. A maior
diferença de pares PCMA na janela foi 0,013%. As 251 amostras em
torno dos 1.920 ciclos NG tiveram lacuna máxima de 1,016 s, sem
concorrência monitorada. Cada braço VirtIO teve um único PID QEMU.
As transações de pacotes observadas terminaram antes do primeiro braço.

| VirtIO menos veth | SIP p99 (ms) | RTP p99 (ms) | Jitter máx. (ms) | CPU RTPengine (p.p. de uma CPU) | RSS SBC pico (MiB) | Erro máx. de período (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2-Q − 1-V | +4,663 | −0,137 | +9,322 | −9,862 | +4,50 | +8,367 |
| 3-Q − 4-V | +8,774 | −0,051 | +10,788 | −7,828 | −0,31 | +7,875 |

O p99 RTP mede o intervalo de encaminhamento observado na
captura da interface do SBC. O consumo de CPU cobre o
processo RTPengine no host. O RSS cobre o SBC. As medições
descrevem as duas topologias locais com os geradores usados
neste bloco. Atribuir custo à interface física exige medir
o enlace e a CPU total em bancada nativa com gerador externo.

Evidência em `E:/Luminor-SBC-evidence/P5-link-drain-ABBA.l2ZUvaGU`.
Os manifestos internos e externos dos quatro braços conferiram,
os replays reproduziram os resultados arquivados e 192 regressões passaram.
O SHA-256 do manifesto geral é
`5b856b729aced618b30813b3cbae92d4c801291c6d8a81790b8c6eedf931585b`.
`summary.json` contém as métricas, as diferenças e os filtros de
elegibilidade, com SHA-256
`a697bc76a628110f77c8a0769cbf8b33d999415ff32b3232f896df041e4b040e`.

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
