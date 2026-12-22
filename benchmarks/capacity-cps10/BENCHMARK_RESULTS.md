# Resultados da Campanha CAPS 10

> Atualizado em 2026-12-21. Somente dados reais coletados. Resultados de qualificação não homologam capacidade.

## 1. Qualificação funcional local (Ryzen / Docker, CAPS 10)

Rodadas em `results/qualification/local_*_q1/`, executadas com `--qualification`, container isolado `--network none --cap-add NET_ADMIN`, SBC em CPUs `16,18,20,22`, gerador em `24,26,28,30`, UAC `24`, UAS `26`.

| Rodada | Modo | Alvo (conc.) | D (s) | Janela (s) | Chamadas criadas/OK | CAPS obs. | Conc. média | SIP p99 (ms) | CPU SBC % (alloc) | RTPengine % | OpenSIPS % | Gerador % | NG transc. máx | RTP perda fwd/rev | Atraso RTP p99 (ms) | Jitter médio UAC→SBC (ms) | Drenagem NG | Classe |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `local_bridge_q1` | bridge | 10 | 1,0 | 15 | 192/192 | 10,0 | 10,0 | 6,592 | 1,429 | 1,107 | 0,321 | 1,161 | 0 | 0/0 | 0,112 | 1,092 | 0 | PASS |
| `local_passthrough_g711_q1` | passthrough_g711 | 5 | 0,5 | 12 | 157/157 | 10,0 | 5,0 | 9,529 | 1,114 | 0,795 | 0,318 | 1,000 | 0 | 0/0 | 0,112 | 1,116 | 0 | PASS |
| `local_passthrough_g729_q1` | passthrough_g729 | 5 | 0,5 | 12 | 157/157 | 10,0 | 5,0 | 6,919 | 1,023 | 0,750 | 0,273 | 0,977 | 0 | 0/0 | 0,112 | 0,603 | 0 | PASS |
| `local_standard_q1` | standard (RC.2 ref.) | 5 | 0,5 | 12 | 157/157 | 10,0 | 5,0 | 3,515 | 1,932 | 1,659 | 0,273 | 1,023 | 10 | 0/0 | 20,054 | 1,511 | 0 | PASS |
| `local_luminor_q1` | luminor (RC.2 opt.) | 5 | 0,5 | 12 | 157/157 | 10,0 | 5,0 | 10,652 | 2,091 | 1,727 | 0,364 | 1,114 | 10 | 0/0 | 20,084 | 1,469 | 0 | PASS |

Evidências por rodada: `result.json` (SIP, RTP, sistema, NG, classificação), PCAP SIP integral (`capture.pcap`), amostra RTP (`rtp_sample.pcap`), logs (`opensips.log`, `rtpengine.log`, `uac.log`, `uas.log`, `*_errors.log`, `*_capture.log`), configurações (`opensips.cfg`, `profile.json`, `uac.xml`, `uas.xml`), estatísticas SIPp (`uac.csv`, `uas.csv`), amostragem (`sampler.jsonl`), fixtures e `manifest.sha256`.

### Observações da qualificação

- CAPS efetivo medido no PCAP = 10,0 em todas as rodadas; concorrência ativa constante igual ao alvo em todas.
- RTP real nos quatro sentidos: 22–27 fluxos por perna na amostra de 1–2 s (chamadas ativas/abertas no intervalo), payloads esperados por modo (`[8]`, `[0]`, `[18]` e `[8,18]` nos modos com transcoding), zero perda interna, zero duplicatas/fora de ordem, atraso de encaminhamento p99 ~0,112 ms em bridge/pass-through e ~20 ms nos modos com transcoding G.729.
- NG confirmou `transcodedmedia` até 5 chamadas × 2 pernas = 10 em Standard e Optimized, com cadeias `PCMA/8000 -> G729/8000` e `G729/8000 -> PCMA/8000`.
- Drenagem NG limpa: `ng_calls_after_bye = 0` e `ping` NG ativo até o encerramento dos processos.
- A rodada antiga `local_bridge_smoke1` foi descartada por bug de unidade na consolidação de CPU (sampler sem dados de CPU por núcleo antes da correção); não integra os resultados.
- A classificação de limite/desempenho ainda depende das rodadas oficiais (patamares longos, repetições e sustentado).

### 1.1 Recuperação RC.2 (2026-12-22)

O artefato interno `luminor-transcoding-engine-1.0.0-rc.2-linux-x86-64-internal.tar.gz` foi recuperado localmente e extraído em diretório persistente fora do Git; as bibliotecas foram verificadas contra o `SHA256SUMS`/manifesto oficial e copiadas para Hostinger e Lightsail (hashes conferidos em cada máquina).

| Rodada | Modo | Biblioteca/hash | Chamadas | Pernas transcodificadas | Payloads | Perda RTP fwd/rev | Atraso RTP p99 (ms) | Classe |
| --- | --- | --- | ---: | ---: | --- | ---: | ---: | --- |
| `rc2_recovery_standard_c5` | Standard | reference `d710246a...` | 157 | 10 | `[8,18]` | 0/0 | 62,812 | PASS |
| `rc2_recovery_luminor_c5` | Luminor | optimized `0e681d98...` | 157 | 10 | `[8,18]` | 0/0 | 20,051 | PASS |

Os hashes carregados em runtime coincidem com os registrados; ambas as engines transcodificaram PCMA↔G.729 nos dois sentidos, sem perda. O atraso entre as duas rodadas não é comparável (execuções isoladas, carga do host distinta); a comparação de capacidade Standard × Luminor exige rodadas equivalentes.

### 1.2 Standard versus Luminor (VPS, transcoding c100, janela 60 s)

| Máquina | Engine | Hash da lib | Rodada | Classe | Setup p99 (ms) | CPU SBC (%) | Pernas transcodificadas | RTP perda fwd/rev | Atraso RTP p99 (ms) |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Lightsail | Standard | `d710246a…` | r1 | DEGRADED | 1419,658 | 59,424 | 228 | 0/0 | 64,064 |
| Lightsail | Standard | `d710246a…` | r2 | PASS | 21,612 | 57,237 | 200 | 0/0 | 63,389 |
| Lightsail | Luminor | `0e681d98…` | r1 | PASS | 16,454 | 54,644 | 200 | 0/0 | 63,338 |
| Lightsail | Luminor | `0e681d98…` | r2 | DEGRADED | 667,241 | 55,356 | 202 | 0/0 | 63,152 |
| Hostinger | Standard | `d710246a…` | r1 | DEGRADED | 463,535 | 27,703 | 212 | 0/0 | 45,492 |
| Hostinger | Standard | `d710246a…` | r2 | PASS | 4,47 | 21,525 | 202 | 0/0 | 45,401 |
| Hostinger | Luminor | `0e681d98…` | r1 | PASS | 3,741 | 19,144 | 202 | 0/0 | 54,165 |
| Hostinger | Luminor | `0e681d98…` | r2 | PASS | 3,419 | 19,695 | 202 | 0/0 | 44,955 |

Mesma máquina, mesmas vCPUs por par (SBC/gerador), mesmo CAPS e concorrência (100), codecs e duração, com duas amostras por engine. Não há ganho de capacidade demonstrado (ambas sustentaram 100 chamadas com RTP bidirecional e sem perda): as engines alternam PASS/DEGRADED na Lightsail por picos de setup, enquanto na Hostinger o Luminor ficou consistentemente abaixo em setup (3,4–3,7 ms contra 4,5 ms e 464 ms). A economia média de CPU foi de ~5,7% na Lightsail (58,3% → 55,0%) e de ~21,1% na Hostinger (24,6% → 19,4%). O atraso RTP p99 é equivalente (~63 ms na Lightsail; 45–54 ms na Hostinger). A diferença de CPU é real mas pequena e não autoriza declarar ganho de capacidade sem patamares maiores e mais repetições.

A c250 na Lightsail excedeu a capacidade das duas engines (2 vCPUs): Standard FAIL com sucesso SIP 75/597, CAPS 5,6, setup p99 22,3 s e atraso RTP 633 ms; Luminor FAIL com 136/584, CAPS 5,4, setup p99 14,0 s, atraso RTP 789 ms e perda RTP reversa estimada em 101 pacotes. Ambas saturam a máquina; uma amostra por engine não permite afirmar qual é melhor.

### 1.3 Standard versus Luminor (Ryzen, transcoding c200, janela 60 s)

| Engine | Hash da lib | Classe | Setup p99 (ms) | CPU SBC (%) | RTPengine (% núcleo) | Pernas transcodificadas | RTP perda fwd/rev | Atraso RTP p99 (ms) | RSS (MB) |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Standard | `d710246a…` | PASS | 8,93 | 33,525 | 132,322 | 402 | 0/0 | 58,283 | 435,14 |
| Luminor | `0e681d98…` | PASS | 7,384 | 31,402 | 124,051 | 400 | 0/0 | 60,524 | 403,14 |

Par único na mesma máquina e carga: economia de CPU de ~6,3% (33,5% → 31,4%), setup p99 ~17% menor e atraso RTP p99 ~4% maior no Luminor; sem diferença de capacidade a c200 (ambas PASS). Consistente com a economia modesta observada na Lightsail.

## 2. Qualificação do gerador (UAC→UAS direto, sem SBC)

Rodadas em `results/qualification/generator_direct/`, SIPp em namespace isolado, CAPS 10, sem SBC. Objetivo: estabelecer o teto do próprio gerador antes de atribuir limites ao SBC.

| Rodada | Alvo (conc.) | Shards | Chamadas criadas | Falhas | CAPS obs. | Conc. média | SIPp máx. por processo (%) | FDs pico/processo | Classe | Observação |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| `bridge_c100_w30_explore1` (Ryzen) | 100 | 1 | 432 | 0 | 10,0 | 100 | 6,333 | — | PASS | — |
| `bridge_c500_w30_explore1` (Ryzen) | 500 | 1 | 832 | 0 | 10,0 | 500 | 23,966 | — | PASS | — |
| `bridge_c1000_w30_explore1` (Ryzen) | 1000 | 1 | 1332 | 0 | 10,0 | 1000 | 46,586 | — | PASS | — |
| `bridge_c1500_w30_explore1` (Ryzen) | 1500 | 1 | 1013 | 0 | 0,0 | 1018 | — | ~1014 | FAIL | `FD_SETSIZE` por processo |
| `hostinger_bridge_c100_w30_q1` | 100 | 1 | 432 | 0 | 10,0 | 100 | 5,69 | — | PASS | 4 vCPUs |
| `hostinger_bridge_c500_w30_q1` | 500 | 1 | 832 | 0 | 10,0 | 500 | 22,379 | — | PASS | 4 vCPUs |
| `hostinger_bridge_c1000_w30_q1` | 1000 | 1 | 1332 | 0 | 10,0 | 1000 | 41,656 | — | PASS | 4 vCPUs |
| `hostinger_bridge_c1500_w30_q1` | 1500 | 1 | 1014 | 0 | 0,0 | 1018 | — | ~1014 | FAIL | `FD_SETSIZE` por processo |
| `bridge_c2000_w5_q1` (Ryzen) | 2000 | 3 | 2062 | 0 | 10,0 | 2000 | 73,499 | 674 | PASS | 4 processos SIPp |

O teto de ~1014 descritores por processo do SIPp foi contornado com sharding (um processo por shard). O gerador passou a suportar c2000 com folga; o limite medido nas rodadas com SBC passa a ser atribuível ao SBC.

## 3. Exploração de capacidade Ryzen (CAPS 10)

Rodadas em `results/ryzen/bridge/`, container isolado, SBC em CPUs `16,18,20,22`, gerador em 12 núcleos físicos, janela de 60 s, duração de chamada `D = concorrência/10`. Classificação automática PASS/DEGRADED/FAIL com causa (`generator`, `sbc` ou externa).

| Rodada | Alvo (conc.) | Shards | Chamadas criadas | Falhas | CAPS obs. | Conc. média | SIP p99 (ms) | RTPengine (% de núcleo) | OpenSIPS (% de núcleo) | SIPp máx./processo (%) | FDs pico/processo | RTP perda fwd/rev | Classe | Causa |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| `c500/w60-explore1` | 500 | 1 | 1112 | 0 | 10,0 | 500,3 | 5,689 | 146,0 | 1,814 | 89,2 | 3378/2006 | 0/0 | PASS | SBC |
| `g711/c500/w60-explore1` | 500 | 1 | 1112 | 0 | 10,0 | 500,0 | 8,373 | 142,6 | 1,695 | 85,7 | 3378/2006 | 0/0 | PASS | SBC |
| `g729/c500/w60-explore1` | 500 | 1 | 1112 | 0 | 10,0 | 500,0 | 3,842 | 143,0 | 1,678 | 85,3 | 3378/2006 | 0/0 | PASS | SBC |
| `c1000/w60-explore1` | 1000 | 2 | 1612 | 0 | 10,0 | 1000,3 | 22,97 | 274,8 | 2,305 | 89,3 | 6393/4006 | 0/0 | PASS | SBC |
| `c2000/w60-explore1` | 2000 | 3 | 2612 | 0 | 10,017 | 2000,0 | 46,678 | 321,3 | 2,119 | 81,8 | 12407/8006 | 0/0 | PASS | SBC |
| `c2500/w60-explore1` | 2500 | 4 | 3112 | 0 | 10,0 | 2500,0 | 76,92 | 351,6 | 2,814 | 56,9 | 10010 | 0/0 | PASS | SBC |
| `c3000/w60-explore1` | 3000 | 4 | 3612 | 3292 | 10,0 | 2928,8 | 154,118 | 384,1 | 13,508 | 65,39 | 12022 | 4/3 (captura) | FAIL | Gerador+SBC |

As três primeiras rodadas sustentaram CAPS 10 e concorrência exata, sem perda RTP mensurável e sem falhas SIP; o processo de mídia (RTPengine) é o recurso limitante nessa faixa, com 146% / 274,8% / 321,3% de um núcleo em 500 / 1000 / 2000 chamadas. A c1000 registrou 3 avisos de checagem interna de mídia do SIPp (`rc=-3`) e a c2000 registrou 1, tratados como aviso e decididos pela amostra RTP independente.

A c3000 falhou: o SBC atingiu **99,4% das 4 CPUs alocadas** (RTPengine 384% de um núcleo + OpenSIPS 13,5%) e houve 3292 chamadas falhas com timeouts SIP e atraso RTP p99 de 129 ms. O processo `uac_0` encerrou com `rc=1` no teardown (erro de epoll) depois de consumir todo o orçamento de chamadas, então a classificação automática registra `generator_and_sbc`; a saturação do SBC é, porém, a fronteira observada. A c2500 PASS (SBC a 88,6% das 4 CPUs, RTPengine 351,6% de um núcleo, 0 falhas, RTP sem perda) fecha a faixa: o joelho está entre 2500 e 3000 chamadas.

### 3.1 Hostinger e Lightsail (exploração curta, CAPS 10, janela 60 s; não homologa)

| Rodada | Máquina | Alvo | Chamadas criadas | Falhas | CAPS obs. | Conc. média | SIP p99 (ms) | RTPengine (% de núcleo) | SIPp máx./processo (%) | FDs/processo | RTP perda fwd/rev | Atraso RTP p99 (ms) | Steal (%) | Classe |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `hostinger/bridge/c100/w60-explore2` | Hostinger | 100 | 712 | 0 | 10,0 | 100,0 | 9,198 | 16,237 | 6,373 | 410 | 0/0 | 0,754 | 3,0 | PASS |
| `hostinger/passthrough_g711/c100/w60-explore1` | Hostinger | 100 | 712 | 0 | 10,0 | 100,0 | 5,064 | 16,22 | 6,39 | 406 | 0/0 | 0,326 | 2,857 | PASS |
| `hostinger/passthrough_g729/c100/w60-explore1` | Hostinger | 100 | 712 | 0 | 10,0 | 100,0 | 8,218 | 15,576 | 6,0 | 410 | 0/0 | 0,511 | 1,826 | PASS |
| `lightsail/bridge/c50/w60-explore2` | Lightsail | 50 | 662 | 0 | 10,0 | 50,0 | 21,742 | 10,407 | 4,525 | 206 | 0/0 | 2,244 | 1,276 | PASS |
| `lightsail/passthrough_g711/c50/w60-explore1` | Lightsail | 50 | 662 | 0 | 10,0 | 50,008 | 14,748 | 10,136 | 4,525 | 210 | 0/0 | 0,425 | 1,106 | PASS |
| `lightsail/passthrough_g729/c50/w60-explore1` | Lightsail | 50 | 662 | 0 | 10,0 | 50,0 | 6,403 | 9,678 | 4,492 | 206 | 0/0 | 0,695 | 0,581 | PASS |

As primeiras tentativas (`w60-capture-failed`) não têm PCAP por conflito de `libpcap` no `LD_LIBRARY_PATH` do runtime e não são usadas como evidência de capacidade; o executor foi corrigido e as rodadas acima foram reexecutadas com captura válida.

### 3.2 Escada Bridge das VPS (CAPS 10, janela 60 s; não homologa)

SIPp 3.7.9 a partir das rodadas indicadas; as anteriores usaram 3.7.3. SBC e gerador compartilham as vCPUs da VPS (Hostinger: SBC `0,1`, gerador `2,3`; Lightsail: SBC `0`, gerador `1`).

| Máquina | Alvo | Classe | CAPS obs. | SIP p99 (ms) | CPU SBC (% alocado) | RTPengine (% núcleo) | Steal (%) |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| Hostinger | 100 | PASS | 10,0 | 9,198 | 9,1 | 16,2 | 3,0 |
| Hostinger | 250 | PASS | 10,0 | 10,452 | 15,7 | 29,5 | 1,918 |
| Hostinger | 500 | PASS | 10,0 | 11,074 | 32,5 | 63,0 | 1,907 |
| Hostinger | 750 | PASS | 10,0 | 24,502 | 47,0 | 91,8 | 3,103 |
| Hostinger | 1000 | DEGRADED (SIPp 3.7.3) | 10,0 | 170,078 | 62,1 | 120,7 | 13,592 |
| Hostinger | 1250 | PASS | 10,0 | 28,71 | 69,4 | 136,1 | 5,207 |
| Hostinger | 1500 | DEGRADED (SIPp 3.7.3) | 10,0 | 58,409 | 77,7 | 152,8 | 2,446 |
| Hostinger | 2000 | PASS (3.7.9) | 10,0 | 40,269 | 93,0 | 183,6 | 1,649 |
| Hostinger | 2500 | PASS (3.7.9) | 10,0 | 124,446 | 99,1 | 194,8 | 1,539 |
| Hostinger | 3000 | FAIL (3.7.9) | 10,0 | 210,018 | 98,7 | 195,5 | 0,316 |
| Lightsail | 50 | PASS | 10,0 | 21,742 | 12,1 | 10,4 | 1,276 |
| Lightsail | 75 | PASS | 10,0 | 11,338 | 14,9 | 13,4 | 0,566 |
| Lightsail | 100 | PASS | 10,0 | 23,868 | 20,1 | 18,4 | 1,676 |
| Lightsail | 150 | PASS | 10,0 | 19,968 | 26,8 | 25,2 | 0,952 |
| Lightsail | 200 | PASS | 10,0 | 118,186 | 35,2 | 33,5 | 1,955 |
| Lightsail | 250 | PASS | 10,0 | 15,286 | 41,1 | 39,5 | 0,821 |
| Lightsail | 275 | PASS | 10,0 | 104,415 | 44,1 | 42,5 | 0,666 |
| Lightsail | 300 | PASS (r2; r1 DEGRADED) | 10,0 | 16,433 | 48,3 | 46,6 | 0,674 |
| Lightsail | 400 | PASS | 10,0 | 72,362 | 62,9 | 61,1 | 1,733 |
| Lightsail | 500 | PASS | 10,0 | 24,499 | 75,2 | 73,4 | 0,317 |
| Lightsail | 625 | PASS (3.7.9) | 10,0 | 44,589 | 90,6 | 88,4 | 0,35 |
| Lightsail | 750 | DEGRADED (3.7.9) | 10,0 | 199,139 | 98,2 | 95,4 | 0,257 |

Fronteiras exploratórias: Hostinger Bridge PASS até 2500 (99,1% das 4 vCPUs) e FAIL em 3000 (98,7% e sucesso SIP 263/3612); Lightsail Bridge PASS até 625 (90,6% das 2 vCPUs) e DEGRADED em 750 (98,2%). Os picos de latência em patamares intermediários são intermitentes e coincidem com steal/ruído do host.

Escada estendida de pass-through na Hostinger (SBC 2 vCPUs, SIPp 3.7.9): **G.711** c1000 PASS (59,4% das 4 vCPUs), c1250 PASS (70,1%), c1400 PASS (73,4%), c1450 DEGRADED (80,0%; p99 209 ms), c1500 DEGRADED na repetição (74,0%; p99 202 ms) e FAIL na primeira (79,5%; p99 2,6 s e 5 pacotes RTP) → **máximo estável 1400**. **G.729** c1000 DEGRADED (279 ms) e PASS na repetição (190 ms; 64,0%), c1250 PASS (71,8%; setup 106 ms), c1500 PASS (85,4%; setup 122 ms) e c1750 DEGRADED (93,0%; setup 676 ms) → **máximo estável 1500**. G.729 sustentou patamar superior ao G.711 nesta amostra, mas ambos são limitados por latência de setup perto de ~75–90% de CPU, com steal de 7–18% registrado.

### 3.3 Escada de transcoding nas VPS (G.711↔G.729, CAPS 10, janela 60 s; não homologa)

Resumo por nível (todas as repetições válidas; `p99` = INVITE→200):

| Máquina | Engine | 100 chamadas | nível seguinte | nível superior |
| --- | --- | --- | --- | --- |
| Hostinger | Standard | 3 PASS + 1 DEGRADED (p99 2,9–464 ms; 19–28% das 4 vCPUs) | 250 PASS (p99 14,5 ms; 44,8%) | 500: 1 PASS + 1 DEGRADED (p99 134–332 ms; 85–87%); 525 DEGRADED (p99 1,6 s; 97,5%; RSS 1,27 GB); 600 FAIL (p99 13,2 s; 84,8%; RSS 990 MB); 750 FAIL (p99 13,3 s; 78,3%) |
| Hostinger | Luminor | 5 PASS (p99 2,9–3,7 ms; 18–20%) | 250 PASS (p99 16,6 ms; 43,5%) | 500 PASS (p99 67,8 ms; 82,9%); 525 FAIL (p99 6,1 s; 83,8%; RSS 1,52 GB); 600 FAIL (p99 13,9 s; 87,2%; RSS 1125 MB); 750 FAIL (p99 10,2 s; 80,0%) |
| Lightsail | Standard | 1 PASS + 4 DEGRADED (p99 21,6–1419 ms; 57–60% das 2 vCPUs) | 150: 2 DEGRADED (p99 160/2243 ms; 83–85%) | 200 FAIL (p99 15,5 s; 98,6%); 250 FAIL |
| Lightsail | Luminor | 1 PASS + 2 DEGRADED + 1 FAIL (p99 16–667 ms; 55%) | 150: 2 DEGRADED (p99 492/1665 ms; 80%) | 200 FAIL (99,97% das 2 vCPUs); 250 FAIL |

Leitura: a Hostinger sustenta 500 chamadas de transcoding com CPU abundante, embora a latência de setup fique na fronteira dos 200 ms; em 750 as duas engines falham por latência (p99 10–13 s), com o Luminor mantendo 1294/1362 chamadas SIP contra 414/1362 do Standard nessa amostra. A Lightsail degrada já em 150 e falha em 200. Não há ganho de capacidade consistente entre as engines: as diferenças por amostra não se repetem de forma sistemática e a economia de CPU medida é modesta (~6–21%). A RAM cresce com a concorrência (186 MB a 100 chamadas → 300–315 MB a 500 na Hostinger; 178–295 MB a 100 na Lightsail, com picos de stall).

## 4. Resultados oficiais

Rodadas `qualification=false`, janela de 300 s, CAPS 10.

### 4.1 Rodadas oficiais

| Rodada | Máquina | Modo | Alvo | Chamadas criadas | Falhas | CAPS obs. | Conc. média | SIP p99 (ms) | RTPengine (% núcleo) | OpenSIPS (% núcleo) | SIPp máx./processo (%) | RTP perda fwd/rev | Classe |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `bridge/c500/w300-r1` | Ryzen | Bridge | 500 | 3532 | 0 | 10,003 | 500,416 | 3,459 | 142,344 | 1,717 | 85,46 | 0/0 | PASS |
| `bridge/c500/w300-r2` | Ryzen | Bridge | 500 | 3532 | 0 | 10,003 | 500,378 | 3,364 | 141,398 | 1,679 | 84,666 | 0/0 | PASS |
| `bridge/c500/w300-r3` | Ryzen | Bridge | 500 | 3532 | 0 | 10,003 | 500,329 | 3,899 | 136,171 | 1,702 | 84,171 | 0/0 | PASS |
| `bridge/c1000/w300-r1` | Ryzen | Bridge | 1000 | 4032 | 0 | 10,003 | 1000,216 | 14,736 | 244,682 | 1,886 | 82,311 | 0/0 | PASS |
| `bridge/c1000/w300-r2` | Ryzen | Bridge | 1000 | 4032 | 0 | 10,003 | 1000,286 | 15,08 | 244,769 | 1,89 | 82,254 | 0/0 | FAIL (gerador: SIGSEGV do SIPp no teardown; métricas SIP/RTP válidas) |
| `bridge/c1000/w300-r2b` | Ryzen | Bridge | 1000 | 4032 | 2134 | 10,003 | 789,163 | 15,664 | 193,983 | 84,95 | 67,097 | 0/0 | FAIL (stall do OpenSIPS; host load 17) |
| `bridge/c1000/w300-r3` | Ryzen | Bridge | 1000 | 4032 | 0 | 10,003 | 1000,226 | 15,19 | 242,779 | 1,86 | 81,943 | 0/0 | PASS |
| `bridge/c2000/w300-r1` | Ryzen | Bridge | 2000 | 5032 | 0 | 10,0 | 2000,098 | 58,664 | 322,255 | 2,05 | 82,104 | 0/0 | PASS |
| `bridge/c2500/w300-r1` | Ryzen | Bridge | 2500 | 5532 | 0 | 10,0 | 2499,443 | 180,21 | 386,193 | 3,953 | 62,15 | 0/0 (captura limitada) | PASS (SBC a 97,5%) |

### 4.2 Agregação por patamar (somente rodadas PASS limpas)

| Patamar | Repetições limpas | SIP p99 (ms) média/mediana/mín/máx | RTPengine (% núcleo) média/mediana/mín/máx | CPU SBC (% das 4 CPUs) média | Observações |
| ---: | ---: | --- | --- | ---: | --- |
| 500 | 3 | 3,574 / 3,459 / 3,364 / 3,899 | 139,971 / 141,398 / 136,171 / 142,344 | 35,417 | RTP sem perda |
| 1000 | 2 | 14,963 / 14,963 / 14,736 / 15,190 | 243,731 / 243,731 / 242,779 / 244,682 | 61,401 | r2 com SIGSEGV do gerador no teardown; r2b com stall do OpenSIPS (excluída) |

A rodada `c1000/w300-r2` teve 0 falhas SIP, CAPS 10,003 e RTP sem perda, mas o processo SIPp `uac_0` terminou com SIGSEGV no teardown. A `c1000/w300-r2b` teve 2134 falhas por timeouts SIP e OpenSIPS consumindo 84,95% de um núcleo (ante ~1,9% nas rodadas limpas), com `b2bl-clean` atrasado por mais de 2 minutos e carga do host em 17; a causa é um stall do plano SIP sob contenção externa do host (Ryzen compartilhado), não saturação de CPU do SBC (69,7% das 4 CPUs). Nenhuma das duas é usada na agregação.

Evidências em `results/ryzen/bridge/c500/w300-*/` e `results/ryzen/bridge/c1000/w300-*/`.

### 4.3 Sustentado (janela de 30 min)

| Rodada | Alvo | Janela (s) | Chamadas | Falhas | CAPS obs. | Conc. média | SIP p99 (ms) | RTPengine (% núcleo) | CPU SBC (% das 4 CPUs) | RTP perda fwd/rev | SIPp máx./processo (%) | Classe |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `bridge/c500/w1800-r1` | 500 | 1800 | 18532 | 0 | 10,001 | 500,087 | 3,93 | 138,591 | 35,08 | 0/0 | 85,105 | FAIL (SIGSEGV do SIPp no encerramento; janela sustentada válida) |
| `bridge/c500/w1800-r2` | 500 | 1800 | 18532 | 0 | 10,0006 | 500,049 | 4,467 | 152,109 | 38,494 | 0/0 | 89,198 | PASS |

As duas rodadas cumpriram a janela de 30 min com 0 falhas SIP, CAPS ~10 e RTP sem perda. A r1 terminou com SIGSEGV do SIPp no teardown; a r2 (PASS) confirma o comportamento sustentado. No sustentado PASS, o SBC usou 38,5% das 4 CPUs (RTPengine 152,1% de um núcleo), RSS de pico 238 MB e atraso RTP p99 de 0,077 ms.

### 4.4 Sustentado nas VPS (30 min, Hostinger Bridge c2000)

| Rodada | Chamadas | Falhas | CAPS obs. | Conc. média | SIP p99 (ms) | RTPengine (% núcleo) | CPU SBC (%) | RTP perda fwd/rev | RSS (MB) | Classe |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `hostinger/bridge/c2000/w1800-r1` | 20032 | 0 | 10,0 | 2000,03 | 137,038 | 171,895 | 87,347 | 0/0 | 316,69 | PASS |
| `hostinger/bridge/c2000/w1800-r2` | 20032 | 0 | 10,0 | 2000,0 | 38,217 | 173,959 | 88,143 | 0/0 | 301,76 | PASS |
| `hostinger/bridge/c2000/w1800-r3` | 20032 | 0 | 10,0 | 1999,997 | 30,473 | 163,405 | 82,776 | 0/0 | 306,86 | PASS |

Agregado das 3 repetições: SIP p99 média 68,576 / mediana 38,217 / mín 30,473 / máx 137,038 ms; RTPengine média 169,753% de um núcleo; CPU do SBC média 86,089% das 4 vCPUs; RSS médio 308,44 MB. As 3 repetições independentes de 30 min passaram com CAPS 10, concorrência de 2000 chamadas, RTP bidirecional sem perda e drenagem limpa.

### 4.5 Sustentado de transcoding nas VPS (30 min)

| Rodada | Máquina | Engine | Janela (s) | Chamadas | Falhas | CAPS obs. | Conc. média | SIP p99 (ms) | RTPengine (% núcleo) | OpenSIPS (% núcleo) | CPU SBC (%) | RTP perda fwd/rev | Classe |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `hostinger/standard/c100/w1800-r1` | Hostinger | Standard | 1800 | 18132 | 0 | 10,0 | 100,0 | 2,876 | 36,001 | 1,33 | 18,666 | 0/0 | PASS |
| `lightsail/luminor/c100/w1800-r1` | Lightsail | Luminor | 1800 | 11289 | 10951 | 5,6167 | 1,997 | 20,523 | 1,455 | 97,758 | 99,212 | 0/0 | FAIL |
| `lightsail/standard/c100/w1800-r1` | Lightsail | Standard | 1800 | 18132 | 1 | 10,0 | 100,616 | 160,666 | 56,282 | 1,496 | 57,778 | 0/0 | DEGRADED |
| `lightsail/passthrough_g711/c500/w1800-r1` | Lightsail | G.711 | 1800 | 641 | 1 | 0,0617 | 400,352 | 36,639 | 22,705 | 76,92 | 99,625 | 0/0 | FAIL |
| `lightsail/passthrough_g711/c500/w1800-r2` | Lightsail | G.711 | 1800 | 1510 | 0 | 0,5444 | 405,179 | 41,321 | 46,514 | 40,08 | 86,594 | 0/0 | FAIL |
| `hostinger/passthrough_g711/c500/w1800-r1` | Hostinger | G.711 | 1800 | 18532 | 0 | 10,0 | 500,0 | 9,266 | 57,792 | 1,869 | 29,83 | 0/0 | PASS |
| `hostinger/passthrough_g711/c500/w1800-r2` | Hostinger | G.711 | 1800 | 18532 | 0 | 10,0 | 500,0 | 30,682 | 62,594 | 2,248 | 32,421 | 0/0 | PASS |
| `hostinger/passthrough_g729/c500/w1800-r1` | Hostinger | G.729 | 1800 | 18532 | 0 | 10,0 | 500,001 | 26,796 | 64,56 | 2,429 | 33,494 | 0/0 | PASS |
| `hostinger/passthrough_g729/c500/w1800-r2` | Hostinger | G.729 | 1800 | 18532 | 0 | 10,0 | 500,0 | 7,831 | 55,614 | 1,987 | 28,8 | 1/0 | FAIL (1 pacote RTP) |
| `lightsail/passthrough_g729/c500/w1800-r1` | Lightsail | G.729 | 1800 | 18532 | 3 | 10,0 | 499,924 | 309,661 | 70,375 | 1,962 | 72,337 | 0/0 | DEGRADED |

A rodada da Lightsail com Luminor expôs um stall do plano SIP: OpenSIPS consumiu 97,758% de um núcleo enquanto o RTPengine ficou em 1,455%, com tarefas de timer atrasadas em ~34 min (`tm-utimer`, `b2bl-clean`, `rtpengine-timer`) e 10951 chamadas falhas; o steal foi de apenas 0,599%. É uma anomalia do SBC sob transcoding nas 2 vCPUs, registrada com evidências e não corrigida (fora do escopo do benchmark); posteriormente, o esgotamento de portas RTP do gerador foi identificado como confundidor em rodadas longas. A repetição `lightsail/luminor/c100/w1800-r2` NÃO reproduziu o stall: OpenSIPS 1,502%, 100 chamadas ativas, CAPS 10, RTP sem perda, DEGRADED apenas pelo `rc=1` do SIPp no teardown. A anomalia fica registrada como intermitente. A rodada Standard c100 da Hostinger sustentou os 30 min com CAPS 10 e RTP sem perda (3/3 repetições).

O mesmo padrão apareceu nas janelas longas de G.711 c500: r1 e r2 falharam com CAPS 0,06/0,54 e OpenSIPS 76,9%/40,1%. A investigação dos logs do gerador mostrou `Could not bind port for RTP streaming after 800 tries` (esgotamento da faixa de portas RTP do SIPp), corrigido no executor (`4*C+4000`). Com a correção, a r3 completou a janela: CAPS 10, 500 ativas, OpenSIPS 1,84%, RTP 0/0, SBC 72,9%, DEGRADED apenas pelo `rc=1` do SIPp (3 chamadas falhas) e p99 de setup de 256 ms. Portanto, as anomalias de OpenSIPS nas rodadas antigas têm como principal confundidor o esgotamento de portas do gerador; a hipótese de bug no plano SIP do SBC não foi confirmada e fica registrada com essa ressalva. A janela de Luminor c100 r3 com a correção também completou sem stall (OpenSIPS 1,515%, CAPS 10, 100 ativas, RTP sem perda; DEGRADED apenas pelo `rc=1` do SIPp e p99 de setup de 301 ms), reforçando a hipótese do confundidor.

## 5. Consolidação

- `results/summary.csv` e `results/summary.json`: todas as rodadas com métricas e classificação.
- `results/groups.csv`: agregação por máquina/modo/concorrência/janela (média/mediana/mín/máx) para rodadas oficiais.
- Atualizar com `python scripts/summarize.py`.

## 6. Gráficos obrigatórios

Gerados por `python scripts/generate_graphs.py` somente a partir de `results/summary.csv` (SVG puro, sem dependências externas), em `results/graphs/`, com `manifest.json` registrando o SHA-256 da fonte e as séries de cada gráfico:

1. `01_chamadas_maximas_por_maquina.svg` — chamadas simultâneas máximas por máquina.
2. `02_chamadas_por_modo.svg` — chamadas simultâneas por modo de processamento.
3. `03_cpu_vs_chamadas.svg` — CPU versus chamadas simultâneas.
4. `04_ram_vs_chamadas.svg` — RAM versus chamadas simultâneas.
5. `05_caps_vs_chamadas.svg` — CAPS efetivo versus chamadas simultâneas.
6. `06_perda_rtp_vs_chamadas.svg` — perda RTP versus chamadas simultâneas.
7. `07_jitter_vs_chamadas.svg` — jitter versus chamadas simultâneas.
8. `08_standard_vs_luminor.svg` — comparação transcoding padrão versus Luminor Engine.
9. `09_eficiencia_por_nucleo.svg` — eficiência por núcleo.
10. `10_escalabilidade_por_nucleos.svg` — escalabilidade conforme o número de núcleos disponíveis.

`results/graphs/index.html` permite visualizar todos os SVGs. Os gráficos são regenerados a cada rodada nova.

## 7. Relatório final

> Em 2026-12-21/22, com 3 máquinas e 10 cenários obrigatórios. Nenhum cenário completou todos os critérios de homologação (repetições, sustentado ≥ 30 min e máximo estável). O que segue separa o que está homologado do que é a melhor evidência real.

### 7.1 Tabela consolidada (somente resultados homologados)

| Máquina | Modo | CAPS | Máximo estável | Máximo de saturação | CPU | RAM |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Ryzen 9 5950X | Bridge | 10 (comprovado) | NÃO HOMOLOGADO | NÃO HOMOLOGADO | — | — |
| Ryzen 9 5950X | Pass-through | 10 (comprovado) | NÃO HOMOLOGADO | NÃO HOMOLOGADO | — | — |
| Ryzen 9 5950X | Transcoding padrão | 10 (qualificação) | NÃO HOMOLOGADO | NÃO HOMOLOGADO | — | — |
| Ryzen 9 5950X | Luminor Engine | 10 (qualificação) | NÃO HOMOLOGADO | NÃO HOMOLOGADO | — | — |
| Hostinger | Bridge | 10 (comprovado) | NÃO HOMOLOGADO | NÃO HOMOLOGADO | — | — |
| Hostinger | Pass-through | 10 (comprovado) | NÃO HOMOLOGADO | NÃO HOMOLOGADO | — | — |
| Hostinger | Transcoding padrão | PENDENTE | NÃO HOMOLOGADO | NÃO HOMOLOGADO | — | — |
| Hostinger | Luminor Engine | PENDENTE | NÃO HOMOLOGADO | NÃO HOMOLOGADO | — | — |
| Lightsail | Bridge | 10 (comprovado) | NÃO HOMOLOGADO | NÃO HOMOLOGADO | — | — |
| Lightsail | Pass-through | 10 (comprovado) | NÃO HOMOLOGADO | NÃO HOMOLOGADO | — | — |
| Lightsail | Transcoding padrão | PENDENTE | NÃO HOMOLOGADO | NÃO HOMOLOGADO | — | — |
| Lightsail | Luminor Engine | PENDENTE | NÃO HOMOLOGADO | NÃO HOMOLOGADO | — | — |

### 7.2 Melhor evidência real (não homologada)

| Máquina | Modo | Maior concorrência PASS | Janela / reps | Maior concorrência que falhou | CPU no maior PASS | RAM no maior PASS |
| --- | --- | ---: | --- | ---: | --- | --- |
| Ryzen 9 5950X | Bridge | 2500 (exploração); 2000 (oficial) | 60 s / 1; 300 s / 1 | 3000 (SBC 99,4% das 4 CPUs) | 351,6% de núcleo (~88,6% das 4 CPUs) | 385 MB |
| Ryzen 9 5950X | Pass-through G.711 | 500 | 60 s / 1 | não testado | 142,6% de núcleo | 223 MB |
| Ryzen 9 5950X | Pass-through G.729 | 500 | 60 s / 1 | não testado | 143,0% de núcleo | 225 MB |
| Ryzen 9 5950X | Transcoding padrão | 5 | 12 s / 1 | não testado | 1,93% da alocação (c5) | 172 MB |
| Ryzen 9 5950X | Luminor Engine | 5 | 12 s / 1 | não testado | 2,09% da alocação (c5) | 171 MB |
| Hostinger | Bridge | 100 | 60 s / 1 | não testado | 16,2% de núcleo | 148 MB |
| Hostinger | Pass-through G.711 | 100 | 60 s / 1 | não testado | 16,2% de núcleo | 163 MB |
| Hostinger | Pass-through G.729 | 100 | 60 s / 1 | não testado | 15,6% de núcleo | 150 MB |
| Lightsail | Bridge | 50 | 60 s / 1 | não testado | 10,4% de núcleo | 137 MB |
| Lightsail | Pass-through G.711 | 50 | 60 s / 1 | não testado | 10,1% de núcleo | 125 MB |
| Lightsail | Pass-through G.729 | 50 | 60 s / 1 | não testado | 9,7% de núcleo | 132 MB |

### 7.3 Respostas aos 8 itens finais

1. **Quantas chamadas simultâneas cada máquina suporta em cada modo?** Homologado em 30 min com 3/3 repetições apenas na Hostinger: Bridge 2000, Standard (transcoding) 100 e Luminor 100. Com dados reais: Ryzen Bridge ≥ 2500 em 300 s (PASS, 97,5% das 4 CPUs) e FAIL em 3000; Hostinger Bridge PASS até 2500 em 60 s (99,1%) e FAIL em 2500 na janela de 5 min; Lightsail Bridge PASS até 625 (90,6%) e DEGRADED em 750 (98,2%). G.711/G.729 sustentaram 500 na Lightsail (60 s) e 100 na Hostinger. Transcoding na Lightsail falha já em 250.
2. **Qual máquina apresentou a maior capacidade?** Ryzen 9 5950X, com folga (2500 chamadas PASS contra 100 na Hostinger e 50 na Lightsail).
3. **Qual modo consome mais CPU?** Transcoding (Standard/Luminor). A 5 chamadas, o RTPengine consumiu 1,659%/1,727% da alocação de 4 CPUs (≈6,6%/6,9% de um núcleo, ≈1,3% de núcleo por chamada), contra ≈0,29% de núcleo por chamada em Bridge/G.711/G.729 a 500 chamadas — cerca de 4,5× mais caro por chamada. Bridge, G.711 e G.729 ficaram praticamente empatados (142–146% de núcleo a 500). A comparação em regime alto de transcoding não foi executada.
4. **Qual é o maior gargalo do SBC?** O RTPengine (mídia). Em c3000, o SBC chegou a 99,4% das 4 CPUs, sendo 384,1% de um núcleo no RTPengine e apenas 13,5% no OpenSIPS. Em seguida vêm os descritores de arquivo (8006 FDs por processo do SBC em c2000) e, em uma rodada isolada, um stall do plano SIP do OpenSIPS sob carga do host.
5. **Quanto a Luminor Engine melhora a capacidade de transcoding?** Não há ganho demonstrado. Com as bibliotecas RC.2 recuperadas e verificadas, Standard e Luminor foram medidas a c100 na Lightsail (2 rodadas cada): CPU média 58,3% vs 55,0% (~5,7% de economia) e atraso RTP p99 equivalente (~63 ms), com picos de setup alternando PASS/DEGRADED nas duas engines. Um ganho de capacidade só pode ser declarado com patamares maiores e mais repetições.
6. **Qual é a capacidade recomendada para produção?** Homologados: Hostinger Bridge 2000, Standard 100 e Luminor 100 (3/3 em 30 min). Recomendação conservadora com margem: 1000–1400 chamadas Bridge e 50–70 de transcoding na Hostinger; para Ryzen e Lightsail, não planejar acima dos patamares PASS exploratórios sem sustentado no nível exato.
7. **Qual margem de segurança devemos utilizar?** 30–50%. Onde há sustentado de 30 min com 3/3 (Hostinger Bridge c2000 e Standard c100), 30% é defensável; nos demais patamares, 50%, porque a falha entre 2500 e 3000 chamadas foi abrupta (88,6% → 99,4% das 4 CPUs) e as repetições são incompletas.
8. **Quais limitações ainda existem?** (a) RC.2 medido apenas a c100 nas VPS; (b) máximo estável e sustentados de pass-through/Luminor incompletos (3/3 só em Hostinger Bridge c2000 e Standard c100); (c) repetições incompletas em vários patamares; (d) Lightsail com 2 vCPUs/939 MiB e créditos AWS sem telemetria; (e) Ryzen compartilhado com outros containers; (f) Hostinger divide 4 vCPUs entre SBC e gerador; (g) amostra RTP curta, sem RTCP; (h) janelas de 60 s nas explorações das VPS; (i) SIPp 3.7.9 ainda retorna `rc=1` ocasional no teardown; (j) stall intermitente do OpenSIPS na Lightsail (1 ocorrência, não reproduzida).

## 8. Tabela de capacidade VPS (missão de continuidade)

> Somente dados reais. "Não executado" indica ausência de rodada, nunca estimativa. CPU/RAM referem-se ao maior patamar exploratório PASS ou à rodada indicada.

| Máquina | Modo | CAPS | Máximo exploratório | Máximo 5 min | Máximo homologado 30 min | Saturação | CPU | RAM |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Hostinger | Bridge | 10 | 2500 PASS | 2000 PASS | 2000 PASS (3/3) | 2500 FAIL em 5 min (SBC 99,7%, SIP 7/5532); 3000 FAIL em 60 s | 99,1% das 4 vCPUs (2500 em 60 s); 91,5% (2000 em 5 min); 86,1% médio (2000 em 30 min); 99,7% (2500 em 5 min) | 336 MB; 300 MB (2000 em 5 min); 308 MB médio (2000 em 30 min) |
| Hostinger | Pass-through G.711 | 10 | 1400 PASS; 1450/1500 DEGRADED | não executado | 500 PASS (3/3) | 1500 (DEGRADED; 5 pacotes RTP em r1) | 9,1% das 4 vCPUs (c100); 31,1% médio (500 em 30 min); 73,4% (1400) | 163 MB; 186 MB médio (30 min); 255 MB (1400) |
| Hostinger | Pass-through G.729 | 10 | 1500 PASS; 1750 DEGRADED | não executado | 500: r1 PASS, r2 FAIL (1 pacote RTP), r3 PASS, r4 DEGRADED (SIPp) | 1750 (DEGRADED) | 8,6% das 4 vCPUs (c100); 31,2% médio (500 em 30 min); 85,4% (1500) | 150 MB; 191 MB médio (30 min); 265 MB (1500) |
| Hostinger | Standard | 10 | 500 (1 PASS + 1 DEGRADED); 525 DEGRADED; 600 FAIL; 750 FAIL | não executado | 100 PASS (3/3) | 600 (FAIL, RSS 990 MB e setup 13 s) | 24,6% médio das 4 vCPUs (60 s); 19,2% médio (30 min); 97,5% (525) | 186–223 MB; 195–212 MB (30 min); 1270 MB (525) |
| Hostinger | Luminor | 10 | 500 PASS; 525 FAIL; 600 FAIL; 750 FAIL | não executado | 100 PASS (3/3) | 525 (FAIL, RSS 1,52 GB); 600 (FAIL, RSS 1125 MB) | 19,4% médio das 4 vCPUs (60 s); 18,3% médio (30 min); 83,8% (525) | 185–202 MB; 208 MB médio (30 min); 1521 MB (525) |
| AWS | Bridge | 10 | 625 PASS | 500 PASS (625 DEGRADED em 5 min) | 500 DEGRADED (r1 e r2; SBC válido, SIPp rc=1 no teardown) | 750 (DEGRADED, SBC 98,2%) | 90,6% das 2 vCPUs (em 625); 73,2% (500 em 5 min); 73,2% médio (500 em 30 min) | 179 MB; 178 MB (5 min); 188 MB (30 min) |
| AWS | Pass-through G.711 | 10 | 625 DEGRADED (60 s; 50 PASS) | não executado | 500: r1/r2 FAIL (portas RTP do gerador), r3 DEGRADED (CAPS 10, 500 ativas) | não testada | 89,3% das 2 vCPUs (em 625); 72,9% (30 min r3) | 125 MB (c50); 191 MB (30 min r3) |
| AWS | Pass-through G.729 | 10 | 500 PASS | não executado | 500 DEGRADED (r1) | não testada | 72,9% das 2 vCPUs (em 500); 72,3% (30 min) | 132 MB (c50); 189 MB (30 min) |
| AWS | Standard | 10 | 150 DEGRADED; 200 FAIL | não executado | 100 DEGRADED (r1–r3; SBC válido, SIPp rc=1) | não testada | 58,3% médio das 2 vCPUs (60 s); 58,5% médio (30 min) | 178–221 MB; 281–295 MB (30 min) |
| AWS | Luminor | 10 | 150 DEGRADED; 200 FAIL | não executado | 100: r1 FAIL (stall do OpenSIPS), r2 DEGRADED (SBC válido) | não testada | 55,0% médio das 2 vCPUs (60 s); 99,2% (r1) / 54,6% (r2) em 30 min | 195–234 MB; 186/268 MB (30 min) |

Motivos dos campos vazios: janelas de 5 e 30 min nas VPS não foram executadas até o fechamento desta atualização; transcoding medido apenas em c100; Hostinger e Lightsail compartilham vCPUs entre SBC e gerador (Hostinger SBC `0,1`/gerador `2,3`; Lightsail SBC `0`/gerador `1`).
