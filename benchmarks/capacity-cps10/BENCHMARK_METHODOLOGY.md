# Metodologia da Campanha CAPS 10

## 1. Modelo de carga

| Parâmetro | Valor |
| --- | --- |
| Taxa de abertura (CAPS) | 10 chamadas/s contínuas até o fim da janela |
| Implementação SIPp | `-r 1 -rp 100` (1 chamada a cada 100 ms) |
| Duração da chamada | `D = concorrência_alvo / 10` segundos |
| Pausa SIPp | `<pause/>` controlado por `-d D*1000` ms |
| Concorrência em regime | `≈ 10 × D = concorrência_alvo` |
| Rampa | `≈ D` s (tempo para a coorte encher) |
| Início da janela | `launch + D + settle` (`settle` padrão 3 s) |
| Drenagem | `≈ D` s após o fim da janela (última chamada encerra) |
| Duração total aproximada | `2D + settle + janela` |

Cada chamada tem fase de estabelecimento SIP (INVITE/100/200/ACK), toca RTP real bidirecional durante `D` e encerra com BYE/200. O UAC continua abrindo chamadas a 10 CAPS durante toda a rampa, janela e drenagem; o UAS responde com o codec da perna de saída.

### Modos

| Modo | Codec UAC→UAS | Codec UAS→UAC | Caminho de mídia | Engine RC.2 / NG |
| --- | --- | --- | --- | --- |
| `bridge` | PCMA/8000 (pt 8) | PCMA/8000 | RTPengine bridge sem transcoding | — / 2223 |
| `passthrough_g711` | PCMU/8000 (pt 0) | PCMU/8000 | RTPengine pass-through sem transcoding | — / 2223 |
| `passthrough_g729` | G.729/8000 (pt 18) | G.729/8000 | RTPengine pass-through sem transcoding | — / 2223 |
| `standard` | PCMA/8000 | G.729/8000 | RTPengine transcoding PCMA↔G.729 | Standard (reference) / 22230 |
| `luminor` | PCMA/8000 | G.729/8000 | RTPengine transcoding PCMA↔G.729 | Optimized / 22231 |

### Cenários e fixtures

- Cenários SIPp renderizados por `generator/scenarios.py` para cada modo e duração `D`.
- Fixtures determinísticas por `generator/media.py`: G.711 (PCMA/PCMU, 8 kHz, 160 bytes/quadro, 50 quadros/s) e G.729 (20 bytes/quadro, 50 quadros/s, sem Annex B, 20 ms) geradas cobrindo `D + 15 s`, com metadados e SHA-256.
- `rtp_stream` do SIPp 3.7.3 usa `filename,1,payload_type,rtpmap` (`loop_count=1`), garantindo RTP real nos quatro sentidos.

## 2. Isolamento e topologia

- Endereços de teste exclusivamente em `lo`: `192.168.56.10` (UAC), `192.168.56.20` (SBC), `192.168.56.30` (UAS).
- Verificação obrigatória de ausência de rota padrão dentro do container/namespace de carga.
- Ryzen: container Docker `--network none --cap-add NET_ADMIN`, imagem `luminor-sbc-lab:candidate-20261129`, runtime `/assets` do volume read-only `luminor-ngfix-assets` e bibliotecas privadas RC.2 montadas read-only em `/rc2`.
- Alocação Ryzen: SBC nas CPUs `16,18,20,22`; gerador em 12 núcleos físicos `0,2,4,6,8,10,12,14,24,26,28,30` (UAC `0,2,4,6,8,10`, UAS `12,14,24,26,28,30`). CPUs pares evitam irmãos SMT.
- Hostinger: namespace de rede próprio (`unshare -n`), runtime verificado em `/tmp/luminor-25375d0-runtime`, código em `/tmp/luminor-cps10-src`, SIPp 3.7.3 + bibliotecas empacotadas do container Debian 13; sem alteração de SSH, firewall, interfaces, rotas ou discos do host.
- Lightsail: namespace de rede próprio via `sudo -n unshare -n`, código em `/var/tmp/luminor-cps10/src`, saídas em `/var/tmp/luminor-cps10/runs`; SSH, firewall, interfaces e rotas preservados.

## 3. Execução de uma rodada

1. Validar hashes e runtime; gerar fixtures e cenários; compilar `opensips.cfg` com `engines/opensips/compile-trunks.py` (e `--rc2-affinity` quando RC.2), injetando `mpath` e a linha de relay de codec nos modos RC.2.
2. Subir RTPengine isolado (NG em porta dedicada, faixa RTP dimensionada, `--table=-1`, log em stderr) e aguardar `ping` NG.
3. Subir OpenSIPS com `-m` (SHM dimensionado por patamar) e validar listener; aguardar estabilização.
4. Iniciar captura SIP (`tcpdump` em `lo`, UDP/5060) e, na janela, uma amostra curta de RTP (2 s até 250 chamadas; 1 s acima; filtro RTP sem SIP/NG/loopback, snaplen 256, limite de pacotes configurável).
5. Subir UAS SIPp e UAC SIPp com `-trace_stat`/`-stf` (CSV a 1 Hz), `-trace_err`, portas RTP disjuntas, `-l` e `-m` calculados; aguardar UAC e drenagem do UAS.
6. Encerrar capturas; consultar NG `ping`/`list`/`statistics`; validar drenagem (`ng_calls_after_bye=0`).
7. Analisar PCAP SIP (`sip_analysis.py`), amostra RTP (`rtp_analysis.py`), amostragem de sistema (`system_sampler.py`) restrita à janela de medição; gravar `result.json` e `manifest.sha256` com SHA-256 de todos os arquivos mantidos.
8. Remover PCAP integral grande (padrão), mantendo amostra pequena e metadados/hashes; opção `--keep-full-pcap` para evidências de qualificação.

## 4. Métricas e definições

### SIP (PCAP)
- **Tentativas**: primeiros INVITEs únicos por Call-ID na perna.
- **Estabelecidas**: INVITEs com resposta final 200 e ACK; **concluídas**: com BYE/200.
- **CAPS observado**: estabelecimentos únicos na janela / duração da janela.
- **Concorrência ativa**: diálogos entre ACK e BYE amostrados ao longo da janela (média/mín/máx).
- **Latência INVITE→200**: tempo entre INVITE inicial e primeira resposta 200 na mesma perna (min/avg/p50/p95/p99/max).
- **Retransmissões**: mensagens SIP duplicadas observadas.

### RTP (amostra de PCAP)
- Quatro direções: `uac_to_sbc`, `sbc_to_uas`, `uas_to_sbc`, `sbc_to_uac`.
- Por fluxo/SSRC: pacotes, bytes, pps, bitrate, payloads, span de sequência, perda interna, duplicatas, fora de ordem, jitter RFC 3550 (ms).
- **Perda interna**: sequências presentes na entrada (UAC→SBC ou UAS→SBC) ausentes na saída correspondente do RTPengine dentro do intervalo de sequência observado na saída; perdas de borda/cauda no BYE são contadas separadamente.
- **Atraso de encaminhamento**: `t_saída - t_entrada` de pacotes casados por `(SSRC, sequência)` na entrada e saída do RTPengine (min/avg/p50/p95/p99/max, ms). Inclui o processamento do relay/transcoding observado no ponto de captura.
- Amostra é considerada limitada quando atinge o limite de pacotes (`packet_cap_hit`) ou quando o `tcpdump` registra descartes; nesse caso perdas não são atribuídas ao SBC.

### Sistema (amostragem 1 Hz na janela)
- CPU: por CPU selecionada (user/sys/idle/iowait/steal), média/percentil por processo (`opensips`, `rtpengine`, `sipp`) normalizada pelos CPUs alocados e por núcleo lógico; frequência; load; context switches/s.
- Memória: disponível mínima, swap usado máximo, RSS atual/pico/crescimento de SBC e gerador, threads, descritores.
- Rede: bytes/pacotes/erros/drops em `lo`; SNMP UDP `InErrors`, `RcvbufErrors`, `SndbufErrors`, `InDatagrams`, `OutDatagrams`, `NoPorts`.
- NG: séries de sessões, `transcodedmedia`, packetrate/byterate, totais (`relayedpackets`, erros, sessões gerenciadas/rejeitadas/timeouts/terminadas), `transcoders` por cadeia.

### Transcrição de desempenho
- **Capacidade estável**: maior patamar com classificação PASS em janela oficial e repetições aplicáveis.
- **CPU por chamada**: derivada entre a CPU média dos processos SBC na janela e a concorrência ativa média (horas de CPU por chamada ou % de vCPU por chamada).
- **Margem de segurança**: capacidade recomendada de produção com folga operacional sobre o limite observado, considerando CPU, RTP e memória.

## 5. Classificação

- `PASS`: sem erros de execução, sucesso SIP ≥ 99,5%, CAPS observado dentro de ±5% do alvo, concorrência média ≥ 90% do alvo, p99 INVITE→200 ≤ 200 ms, zero erros NG, zero perda RTP interna na amostra completa, drenagem NG limpa.
- `DEGRADED`: violação de um critério não fatal (CAPS/concorrência/latência) sem falha de estabelecimento ou perda RTP atribuível ao SBC.
- `FAIL`: falha de execução/processo, sucesso SIP < 99,5%, erros NG, perda RTP interna atribuível ao SBC, perna RTP sem tráfego, drenagem residual.
- Saturação de CPU do SBC ≥ 95% ou do gerador ≥ 90% (ou SIPp ≥ 95% de um núcleo) é registrada como causa provável de fronteira. A classificação final do limite separa `generator`, `sbc` e `external_or_none`.
- **Revisão 2026-12-22:** falha de teardown do SIPp (SIGSEGV/`rc≠0`) após a janela não é mais FAIL automático do SBC; com sucesso SIP ≥ 99,5% a rodada fica `DEGRADED` e a causa `generator` é registrada. Processo multithread do SBC acima de 100% de um núcleo não é tratado como saturação: a saturação exige ≥ 95% da alocação total de CPUs. Classificações históricas em `result.json` são preservadas.

## 6. Repetições e agregação

- Descoberta com janela curta para localizar a fronteira; patamares oficiais com ≥ 5 min; fronteira com 10–15 min; sustentado com ≥ 30 min.
- Mínimo de 3 repetições nos patamares relevantes (oficiais/fronteira), salvo indisponibilidade registrada.
- Agregação por grupo (`machine`, `mode`, `target_calls`, `window_s`) com contagem, classificação e média/mediana/mín/máx em `results/groups.csv`/`summary.json`, gerada por `scripts/summarize.py`.
- Gráficos obrigatórios gerados somente a partir de `result.json`/CSV reais.

## 7. Qualificação do gerador

- Validar CAPS efetivo (PCAP e SIPp), concorrência real, RTP nos quatro sentidos, perdas/jitter, CPU dos processos SIPp, memória, sockets e drenagem NG.
- Executar também verificação direta UAC→UAS (sem SBC) para estabelecer a capacidade máxima do próprio gerador; nenhum patamar do SBC será considerado válido acima do limite qualificado do gerador.
- Registrar o primeiro limite encontrado incluindo o gerador, conforme skill `sip-load-testing`.
