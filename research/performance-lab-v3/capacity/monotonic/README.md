# Canário de timestamp monotônico no loopback

O filtro eBPF usa `bpf_ktime_get_ns` em cada skb de teste e grava o timestamp e os primeiros 64 bytes em um ringbuf de 16 páginas. O socket AF_PACKET fica vinculado a `lo` e ignora as cópias de saída. O filtro aceita Ethernet, IPv4 sem opções e UDP na porta 39027. A captura tcpdump grava os mesmos datagramas com o relógio de parede e a aplicação confirma o envio e a recepção dos 16 pacotes.

O auditor exige 16 registros em cada fonte, zero descartes, tupla exata, conteúdo dos datagramas na captura completa e concordância nos 64 bytes de cada par. Cada timestamp eBPF deve ser estritamente crescente e estar entre os instantes monotônicos da aplicação imediatamente antes do envio e após a recepção. Um recuo de parede é compatível com o objetivo da prova. O relatório conta recuos observados no PCAP e alterações de offset estimadas entre os envios. A evidência inclui hashes dos arquivos e dos insumos da compilação.

## Execução em contêiner descartável

Execute na bancada Docker do Ryzen a partir da raiz da worktree e sem sobrepor uma rodada de carga. O comando usa imagem local, loopback privado, fonte somente leitura e diretório de evidência novo. `SETGID` e `SETUID` ficam disponíveis para a inicialização de credenciais do tcpdump com `-Z root`. O Docker mantém o seccomp padrão.

```powershell
$src = (Resolve-Path 'research/performance-lab-v3/capacity/monotonic').Path
$out = 'E:/Luminor-SBC-evidence/docker-bridge-monotonic-c1.' + [guid]::NewGuid().ToString('N').Substring(0,8)
New-Item -ItemType Directory -ErrorAction Stop -Path $out | Out-Null
$image = 'sha256:d5aa1e34af0b3a8482423b6966c4cda8a2533f18e0961cff359607e8b1e94a71'
docker run --rm --pull never --network none --read-only --cpuset-cpus 8 `
    --cap-drop ALL --cap-add BPF --cap-add NET_RAW --cap-add SETUID --cap-add SETGID `
    --tmpfs /tmp:rw,exec,size=32m `
    --mount "type=bind,source=$src,target=/src,readonly" `
    --mount "type=bind,source=$out,target=/evidence" `
    --entrypoint /bin/sh $image -c 'set -eu; cc -std=c11 -O2 -Wall -Wextra -Werror /src/socket_probe.c -o /tmp/probe; python3 -B /src/canary.py run /evidence /tmp/probe --spacing-ms 6000 > /tmp/report.json; mv /tmp/report.json /evidence/report.json'
```

O relatório é gerado após 16 pacotes distribuídos por 90 s. Se nenhum recuo de parede aparecer, a prova registra a consistência da captura durante a janela observada. Para reproduzir a análise offline, use `python -B research/performance-lab-v3/capacity/monotonic/canary.py verify DIRETORIO`.

## Limites

Sete testes offline passaram. O contêiner Ryzen aprovou 16 datagramas em 90,003 s de relógio monotônico e zero descartes. O auditor conciliou o prefixo e a tupla por pacote entre eBPF e tcpdump e verificou os limites monotônicos do envio e da recepção. Foram observados três recuos de offset entre envios, de 1,746, 2,068 e 1,638 ms. O timestamp de parede permaneceu crescente entre os datagramas, espaçados em seis segundos. Os artefatos estão em `E:/Luminor-SBC-evidence/docker-bridge-monotonic-c1.9d8b99c1`.

O filtro, a fila e a representação de eventos foram dimensionados para datagramas sintéticos de baixa taxa. A extensão para SIP, NG e RTP precisa identificar as tuplas e os tamanhos esperados, conferir os bytes de todos os candidatos a par e validar truncamento, perdas e capacidade do coletor sob concorrência. Para calcular latência entre pernas, deve ainda demonstrar a posição da captura no loopback, ordenar registros de CPUs distintas e qualificar ambas as pernas em ensaios com e sem o coletor. O protótipo permanece fora do executor de benchmark.

## Perfil opt-in de datagramas completos

O perfil `FULL_DATAGRAM` captura Ethernet/IPv4/UDP integralmente até 8.192 bytes por trama, com ringbuf de 1.024 páginas. Datagramas maiores e falhas de cópia ou de reserva incrementam o contador de descartes. A primeira prova protocolar encontrou 40 datagramas NG acima do limite inicial de 2.048 bytes, com máximo de 5.034 bytes no PCAP. O gate exige igualdade byte a byte entre a trama e o PCAP completo. O auditor rejeita qualquer identidade repetida em uma fonte, inclusive retransmissão com trama idêntica. Uma retransmissão com IPv4 ID diferente é distinguível pelo próprio fio. O PCAP permanece na ordem e no relógio em que foi gravado.

O replay conta SIP, NG, RTP, RTCP e outros datagramas. O canário exige INVITE/200 e BYE/200, offer/answer/delete com cookie e resposta NG `ok` em ordem monotônica e RTP nos dois sentidos com pelo menos dois peers. A opção `--require-reinvite` exige CSeqs INVITE distintos em um diálogo SIP. Esses gates complementam a prova funcional da carga, que continua responsável pela negociação, associação por diálogo, integridade do áudio e drenagem.

### Preparar a captura ativa

Os dois coletores e a chamada precisam estar no mesmo namespace sem rede externa. Mantenha as capacidades de laboratório `BPF` e `NET_RAW` e o seccomp padrão. O tcpdump pode exigir `SETGID` e `SETUID` com `-Z root`. A preparação da rede exclusiva do SBC fica a cargo do harness. `run_bridge.py` cria seu próprio namespace, então iniciar os coletores antes desse launcher em outro namespace não cobre a chamada. O perfil fica pronto para um harness que ofereça uma barreira no namespace da chamada antes de iniciar o tráfego.

Com o repositório em `/repo` e um diretório de evidência novo em `/evidence`, compile antes da rodada:

```bash
src=/repo/research/performance-lab-v3/capacity/monotonic
cc -std=c11 -O2 -Wall -Wextra -Werror -DFULL_DATAGRAM "$src/socket_probe.c" -o /tmp/probe-full
```

Os comandos a seguir representam o ciclo que o harness deve executar no namespace da chamada:

```bash
umask 077
LC_ALL=C tcpdump -n -i lo -Q in -y EN10MB --immediate-mode -U -s 0 -Z root \
    -w /evidence/wall.pcap 'ip and udp' 2>/evidence/tcpdump.log &
tcpdump_pid=$!
/tmp/probe-full >/evidence/monotonic.log 2>/evidence/probe-full.stderr &
probe_pid=$!
# Aguarde "listening on lo" e "ready". Execute a chamada e finalize a drenagem.
kill -INT "$probe_pid" "$tcpdump_pid"
wait "$probe_pid"
wait "$tcpdump_pid"
python3 -B "$src/protocol_canary.py" /evidence --ng-port 22250 --require-reinvite > /evidence/protocol-report.json
```

Informe as portas NG realmente usadas, repetindo `--ng-port` quando necessário. O relatório preserva as inversões observadas. Se datagramas idênticos, truncamento ou descartes impedirem a prova, preserve o caso para diagnóstico.

O auditor exige unicidade dos timestamps monotônicos por padrão. Para uma rodada nova, `--allow-independent-rtp-ties` aceita um empate apenas entre datagramas RTP do mesmo lado do SBC, todos com tuplas e SSRCs distintos. Um grupo com ingresso e egresso fica inválido, pois pode conter uma relação causal. A opção preserva as recusas para SIP, NG, RTCP e tráfego sem identificação RTP inequívoca. O relatório inclui o timestamp compartilhado, as identidades RTP e os índices em cada captura, com `causal_order` igual a `not_inferred`. O PCAP e a coleta monotônica permanecem intactos. O opt-in exige evidência produzida em uma rodada nova e não reclassifica as rodadas anteriores.

No WSL de laboratório, `run_bridge.py --lifecycle --monotonic-probe /tmp/probe-full` inicia os coletores no mesmo namespace das chamadas. O processo que invoca o launcher precisa ter a capacidade BPF já disponível no namespace de usuário inicial. A opção de prova recusa `--userns`. O runner grava o relatório em `protocol-clock-report.json` e os insumos em `wall.pcap`, `monotonic.log` e `tcpdump.log`.

Os dois perfis C compilaram com `-Werror` e 17 testes offline passaram, incluindo datagramas NG de 5.000 bytes, correspondência completa sob recuo do PCAP, byte alterado após o prefixo, retransmissão ambígua, inversão NG monotônica e RTP unilateral. A execução funcional no WSL2 passou em Bridge 2×2. eBPF e tcpdump concordaram em todos os 1.472 datagramas em 5,823 s, com zero descartes. O auditor identificou 330 NG, 133 SIP, 896 RTP e 112 RTCP e validou reoferta, encerramento e drenagem. Os artefatos estão em `E:/Luminor-SBC-evidence/bridge-p4-clock-protocol.7b37146f`. SHA-256 de `protocol-clock-report.json` `c83e725c187d828a037ee20e640c3d62ef3c23edbfe6fb02e1ecf3dba002c953`. A janela protocolar não cruzou um recuo observado. Este perfil tem limite de 50.000 datagramas analisados por fonte e destina-se a um canário de baixa taxa.

A opção `--monotonic-hold-seconds 90` mantém os quatro diálogos ativos antes de CANCEL e re-INVITE e amostra RTP e RTCP. O auditor calcula o deslocamento de relógio em relação ao timestamp monotônico pela mediana dos pares em cada segundo com pelo menos cinco pacotes. Recuos de 0,25 ms ou mais entre segundos adjacentes são registrados sem alterar os timestamps gravados. A comparação de sobrecarga em carga permanece pendente.

A prova Bridge 2×2 estendida passou em 96,256 s de captura, com 22.600 datagramas conciliados e zero descartes. O PCAP apresentou dois recuos entre registros consecutivos. Na comparação com eBPF, três mudanças de offset foram observadas, de −1,721, −0,817 e −1,892 ms. O auditor verificou 1.442 NG, 133 SIP, 18.688 RTP e 2.336 RTCP, com reoferta, BYE e drenagem completa. Artefato em `E:/Luminor-SBC-evidence/bridge-p4-clock-hold90.39385ac7`, SHA-256 do relatório `b503f16e8e57d876054f9a38aa472031b7e0dfa9347c165903787989159a002f`. O volume é de canário funcional e o resultado não estima a capacidade do coletor sob carga.

Use `--media-hold-seconds 90` com e sem `--monotonic-probe` para medir sobrecarga em baixa taxa. Nos dois braços, o PCAP usa as mesmas opções de direção, link e tamanho de captura. O relatório `media-hold.json` registra tempo monotônico, quantidade de rodadas de RTP/RTCP e ticks acumulados por processo durante a janela. Compare custo por rodada e variação da cadência antes de levar o coletor a carga de capacidade.

## Sidecar seletivo de SIP, NG e marcadores

O perfil opt-in `CONTROL_ONLY` descarta tráfego de mídia antes de reservar o registro no ringbuf. O filtro confere IPv4/UDP e captura a porta 5060 com o SBC `192.168.56.20` em uma das pontas. Para NG exige `127.0.0.1` nas duas pontas e uma porta declarada em origem ou destino. Para marcadores exige `127.0.0.1` nas duas pontas e uma porta de destino declarada. Use as portas efetivas do ensaio, por exemplo 22250 e 22251 para o c128 2×2. No Docker, o gravador contínuo usa 31998 para as barreiras de início e fim e o gerador usa 31999 para a barreira final do controle.

No PCAP histórico c500/300 s, `tcpdump -r` com a expressão seletiva retornou 62.031 datagramas. Eram 39.072 SIP, 22.958 NG e um marcador em 31999. O filtro excluiu 20.000 datagramas RTP em tuplas de mídia que usavam o número 22250. O maior registro tinha 5.129 bytes. O perfil conserva o limite de 8.192 bytes por trama e o ringbuf de 1.024 páginas. O auditor aceita até 250.000 registros e 256 MiB por fonte, com SHA-256 calculado em streaming. O índice de comparação fica em memória.

Compile e gere a expressão do tcpdump a partir das mesmas opções usadas no seletor. O exemplo Bash usa as portas de uma execução Docker P4 com 2×2:

```bash
src=/repo/research/performance-lab-v3/capacity/monotonic
cc -std=c11 -O2 -Wall -Wextra -Werror -DCONTROL_ONLY "$src/socket_probe.c" -o /tmp/probe-control
control=(--ng-port 22250 --ng-port 22251 --marker-port 31998 --marker-port 31999)
expression=$(/tmp/probe-control "${control[@]}" --print-filter)
```

Os dois coletores precisam estar ativos na mesma netns isolada antes do primeiro marcador. A coleta deve continuar até a drenagem, a barreira final e o fim do gravador contínuo. No fechamento, use SIGINT e confirme o status de cada processo.

```bash
umask 077
LC_ALL=C tcpdump -n -i lo -Q in -y EN10MB --immediate-mode -U -s 0 -Z root \
    -w /evidence/wall.pcap "$expression" 2>/evidence/tcpdump.log &
tcpdump_pid=$!
/tmp/probe-control "${control[@]}" >/evidence/monotonic.bin 2>/evidence/sidecar.stderr &
probe_pid=$!
# O harness aguarda “listening on lo” e “ready”, executa a carga e drena as sessões.
kill -INT "$probe_pid" "$tcpdump_pid"
wait "$probe_pid"
wait "$tcpdump_pid"
python3 -B "$src/protocol_canary.py" /evidence --control-only \
    "${control[@]}" > /evidence/control-clock-report.json
```

`monotonic.bin` começa com os oito bytes `LMRCTL1\n`. Cada registro contém timestamp monotônico de 64 bits e tamanho de 32 bits em little-endian, seguidos dos bytes da trama. Timestamp e tamanho iguais a zero introduzem o contador final de descartes de 64 bits. O auditor verifica a bijeção byte a byte com o PCAP, zero descartes, INVITE/200 e BYE/200, comandos NG confirmados em ordem causal em cada porta declarada e presença de marcadores nas portas declaradas. Trama fora do filtro ou timestamp de controle empatado reprova a análise. `scope: sip_ng_control_only` identifica a evidência do sidecar. Mantenha a captura contínua de RTP, a contabilidade por DELETE, os recortes e os gates de mídia do ensaio normal.

A compilação dos três perfis e os testes offline passaram. O executor Docker aceita o sidecar com `LUMINOR_DOCKER_CLOCK_CONTROL=1`, captura contínua gzip e CPU 8 reservada. Acrescente `--cap-add BPF` e `--tmpfs /clock-bin:rw,exec,nosuid,nodev,size=4m` ao comando Docker. Use os mesmos recursos no controle, sem ativar a variável. A montagem executável é exclusiva do coletor. A primeira tentativa, preservada em `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-i2-wire-gzip-quiet160-guard-clock-active.facb831f`, parou antes da carga porque `/tmp` estava montado com `noexec`.

O primeiro braço c128/30 s em 2×2 conciliou 8.472 datagramas em 71,324 s, incluindo 5.280 SIP, 3.190 NG e dois marcadores. Cada porta NG cobriu 240 OFFER, 240 ANSWER e 240 DELETE. Houve dois recuos amostrais de offset de −1,247 e −0,923 ms e zero descartes. Os sete gates usuais de mídia e resultado passaram separadamente. Artefatos em `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-i2-wire-gzip-quiet160-guard-clock-active.babc0146`.

Para Bridge 2×2 c500 a 10 CAPS, a captura de cinco minutos teve 62.073 datagramas em 3.552 chamadas. Extrapolar para 18.552 chamadas em 30 minutos dá cerca de 324 mil registros e 198 MiB por arquivo. O auditor seletivo passou de 250 mil para 400 mil registros por fonte, dentro do teto independente de 256 MiB por arquivo. Uma fixture de 325.000 registros com SIP, NG e marcadores sintéticos passou no replay integral. A suíte teve 37 testes aprovados e RSS máximo de 274.440 KiB no Linux WSL2. O replay dos 61.232 datagramas da captura original 1×4 de cinco minutos também passou. A fixture demonstra o orçamento do auditor. A próxima janela real precisa verificar perda de captura, ordenação, memória e drenagem sob carga. [Artefatos da janela de cinco minutos](../../EXECUTION_STATE.json)

O replay offline [audit_clock_lifecycle.py](../../candidate/audit_clock_lifecycle.py) aceita `--allow-independent-sip-ties` para SIP P4 de shards distintos com Call-IDs locais e vinculados disjuntos. O resultado conserva os timestamps originais e registra os hashes e shards dos datagramas empatados. O auditor verifica a ordem causal dentro de cada ciclo por diálogo. O opt-in rejeita empates NG e de marcadores. Com `--media`, os BYEs e seus 200 OK são vinculados ao frame exato para a análise suplementar no relógio de parede. O critério da coleta ao vivo permanece estrito.

### Comparação do sidecar em Bridge c128/30 s

O braço com coletor foi executado primeiro. Ambos passaram nos sete gates, com 480 chamadas a 10 CAPS e zero sessões residuais. O comparador verifica os perfis, a imagem, os hashes de fonte, a integridade das entradas da auditoria monotônica e a ausência de sobreposição.

| Métrica | Sidecar ativo | CPU reservada |
| --- | ---: | ---: |
| CPU do contêiner por pacote NG contabilizado (µs) | 51,503 | 47,017 |
| CPU RTPengine por pacote NG contabilizado (µs) | 20,787 | 18,576 |
| CPU SIPp por pacote NG contabilizado (µs) | 24,745 | 23,206 |
| RSS pico do SBC (MiB) | 154,16 | 161,41 |
| SIP p99 (ms) | 26,843 | 18,534 |
| RTP p99 amostral (ms) | 0,111 | 1,141 |
| Jitter máximo amostral de ingresso (ms) | 3,519 | 3,642 |

Com o sidecar ligado, a CPU do contêiner por pacote foi 9,54% maior. A diferença inclui deriva entre braços no host compartilhado. Reproduza com `python3 -B candidate/audit_clock_control_pair.py AUDITORIA_ATIVA AUDITORIA_RESERVA` a partir do laboratório. A saída está em `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-i2-wire-gzip-quiet160-guard-clock-reserve.56178f54/audit.kzI5trzr/clock-control-pair.json`, SHA-256 `cde973c61a7d32e00fd6ae3f140ef148042dd93aa1190efa35372edcb3a44117`. Use o sidecar para diagnosticar sinalização e repita a comparação em ordem inversa para estimar seu custo.

A primeira tentativa de medir sobrecarga ficou inválida no braço instrumentado. Os 22.448 datagramas foram pareados sem descartes. O único empate no relógio monotônico ocorreu entre dois egressos RTP com tuplas e SSRCs distintos. Seus ingressos correspondentes ocorreram 123,895 e 82,486 µs antes de ambos os egressos. Os artefatos estão em `E:/Luminor-SBC-evidence/bridge-p4-clock-cost-monotonic.d4ec1785`. Preserve o veredito do auditor estrito. A opção `--allow-independent-rtp-ties` deixa os egressos independentes sem ordem entre si, preserva todos os timestamps e mantém rejeição para empates em SIP, NG, RTCP, pares RTP e pacotes do mesmo fluxo. Use a opção apenas em uma nova rodada.

A nova rodada instrumentada passou com 22.592 datagramas, três empates preservados entre egressos RTP independentes e três recuos no PCAP. Ambos os braços completaram 139 ciclos de mídia. O controle usou 0,62 s de CPU RTPengine, 0,39 s de tcpdump e 0,89 s do launcher nos 90,265 s de mídia. O braço instrumentado usou 0,72 s de RTPengine, 0,41 s de tcpdump, 0,39 s do leitor monotônico e 1,14 s do launcher em 90,594 s. A soma observada passou de 1,90 para 2,66 s de CPU, um aumento de 40,0% neste par de baixa taxa. Para ensaios de capacidade, qualifique em bloco independente uma captura SIP/NG integral e um registro RTP compacto ou amostral. Preserve a verificação contínua de cobertura e a contabilidade por DELETE. Os artefatos são `E:/Luminor-SBC-evidence/bridge-p4-clock-cost-control.14212be4` e `E:/Luminor-SBC-evidence/bridge-p4-clock-cost-independent-ties.2b19f02d`. SHA-256 do relatório monotônico `0b38984283a2c2d1013587616f67938398ef006bd707b6063f8efb5b2e140fef`.
