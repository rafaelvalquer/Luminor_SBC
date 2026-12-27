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

O perfil `FULL_DATAGRAM` captura Ethernet/IPv4/UDP integralmente até 2.048 bytes por trama, com ringbuf de 256 páginas. Datagramas maiores e falhas de cópia ou de reserva incrementam o contador de descartes. O gate exige igualdade byte a byte entre a trama e o PCAP completo. O auditor rejeita qualquer identidade repetida em uma fonte, inclusive retransmissão com trama idêntica. Uma retransmissão com IPv4 ID diferente é distinguível pelo próprio fio. O PCAP permanece na ordem e no relógio em que foi gravado.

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

No WSL de laboratório, `run_bridge.py --lifecycle --monotonic-probe /tmp/probe-full` inicia os coletores no mesmo namespace das chamadas. O processo que invoca o launcher precisa ter a capacidade BPF já disponível no namespace de usuário inicial. A opção de prova recusa `--userns`. O runner grava o relatório em `protocol-clock-report.json` e os insumos em `wall.pcap`, `monotonic.log` e `tcpdump.log`.

Os dois perfis C compilaram com `-Werror` e 15 testes offline passaram, incluindo correspondência completa sob recuo do PCAP, byte alterado após o prefixo, retransmissão ambígua, inversão NG monotônica e RTP unilateral. O carregamento da cópia de tamanho variável e a operação conjunta sob uma chamada real continuam pendentes. Este perfil tem limite de 50.000 datagramas analisados por fonte e destina-se a um canário de baixa taxa.
