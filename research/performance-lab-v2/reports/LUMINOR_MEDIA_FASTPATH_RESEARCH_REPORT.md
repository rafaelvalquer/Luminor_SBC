# LUMINOR MEDIA FASTPATH RESEARCH REPORT

Linha: **Luminor SBC Performance Lab 2.0** — Luminor Media Fast Path (RTP dataplane)
Baseline congelada: `55daf2c190dffe94be1d90b7129c36ad043c922e`
Branches: `research/performance-lab-v2` e `research/perf-rtp-fastpath`
Data: 2026-12-22

## 1. Sumário executivo

A pesquisa investigou o custo computacional do dataplane de mídia do SBC com
microbenchmarks isolados e benchmark integrado no SBC real. Conclusões principais:

1. **Sharding sempre por identidade de sessão (Call-ID)**, nunca por 5-tuple de pacote:
   a estratégia ingênua separa as duas pernas da mesma chamada em 50% (2 workers) a 93,7%
   (16 workers) dos casos. Esta é uma regra de arquitetura validada quantitativamente.
2. **Filas SPSC por worker** superam mutex em ~5× (1P/1C) e MPMC lock-free não é
   automaticamente melhor: sob alta contenção o MPMC CAS perde para mutex.
3. **Pool de buffers por worker** é 2,1× mais rápido que malloc/free e escala com threads;
   pool compartilhado com lock é antipadrão (30-70× pior em 4 threads).
4. **Layout hot/cold da tabela de sessões** reduz 37% do custo por pacote com 64K sessões
   (L2/L3) e 20% com 1M sessões; SoA não supera hot/cold.
5. **Batching de syscalls** reduz custo por pacote com joelho no lote 8; batching
   adaptativo (AIMD) converge ao lote máximo sob saturação e reduz para ~16 em 50k pps.
6. **io_uring** supera recvmmsg em +21-22% de pps no mesmo harness, mas exige seccomp
   permissivo.
7. **Cópias de memória** custam 2,4-5 ns cada: não são o gargalo dominante.
8. **Integrado no SBC real** (Bridge, 4 vCPUs, CAPS 10): ~0,045% das 4 CPUs por chamada,
   saturação extrapolada em ~2.200-2.400 chamadas, consistente com o joelho histórico.

## 2. Baseline

| Item | Valor |
| --- | --- |
| Commit | `55daf2c` (base declarada da campanha `benchmark/capacity-cps10`) |
| Bridge sustentado histórico (Hostinger, 2 vCPUs) | 2.000 chamadas, 3 rodadas de 30 min |
| Bridge máximo exploratório histórico | 2.500 (Hostinger), 2.500 (Ryzen 4 CPUs) |
| Pass-through G.711/G.729 históricos | 1.400 / 1.500 (Hostinger) |
| Transcoding Standard/Luminor históricos | 500 / 500 (Hostinger) |

## 3. Experimentos e classificações

| ID | Título | Classificação |
| --- | --- | --- |
| EXP-RTP-001 | Kernel forwarding existente | BLOCKED (sem ambiente RTPengine na Hostinger; módulo não verificado) |
| EXP-RTP-002 | Redução de chamadas de sistema | PROMISING (recepção; correção metodológica registrada) |
| EXP-RTP-003 | Redução de cópias de memória | NEUTRAL (~2,4-5 ns por cópia) |
| EXP-RTP-004 | Memory pools especializados | PROMISING (pool/thread 2,1× malloc; compartilhado não escala) |
| EXP-RTP-005 | Cache-aware RTP processing | PROMISING (hot/cold -37% em 64K sessões) |
| EXP-RTP-006 | Session sharding | **WINNER** (decisão: shard por Call-ID) |
| EXP-RTP-007 | Arquitetura de filas | PROMISING (SPSC 5× mutex; MPMC CAS perde 4P/4C) |
| EXP-RTP-008 | Afinidade e topologia | NEUTRAL (SMT emparelhado não supera núcleos distintos) |
| EXP-RTP-009 | io_uring | PROMISING (+21-22% pps; exige seccomp permissivo) |
| EXP-RTP-010 | eBPF/XDP Fast Path | BLOCKED (sem evidência de gargalo de rede; ambiente sem clang/libbpf) |
| EXP-RTP-011 | AF_XDP | BLOCKED (condicionado ao EXP-RTP-010) |
| EXP-RTP-012 | DPDK | BLOCKED (alto risco/custo; condicionado) |
| EXP-RTP-013 | Especialização por arquitetura | NEUTRAL (LTO/PGO sem ganho no microbenchmark) |
| EXP-RTP-014 | Batching adaptativo | PROMISING (orçamento de latência; p99 pendente de NIC real) |
| EXP-RTP-015 | Luminor Hybrid Media Dataplane | PENDING (depende do benchmark integrado dos vencedores) |

## 4. Resultados quantitativos (microbenchmarks)

- **Syscall batching (UDP):** 550.813 pps (lote 1) → 1.401.657 (16) → 1.473.309 (64);
  ns/pacote 1.815 → 713 (−61%). Joelho no lote 8. Correção: harness inicial media só recepção.
- **Filas:** SPSC 150,53 Mops/s, mutex 29,99, MPMC CAS 57,86 (1P/1C); mutex 14,15 e MPMC
  11,77 (4P/4C). Ping-pong p50 442 (SPSC) vs 1.530 ciclos (mutex); p99 578 vs 3.808.
- **Cópias:** 0/1/2/3 cópias = 0,51/2,94/6,58/11,63 ns por pacote de 172 B.
- **Pools:** malloc 7,76, pool/thread 3,62, mutex 11,00, atômico 3,54 ns/op (1 thread);
  2,08 / 0,92 / 58,95 / 68,45 (4 threads).
- **Sessões (64K):** AoS 7,14, hot/cold 4,47, SoA 4,69 ns/pacote; (1M) 16,51 / 13,19 / 15,01.
- **Sharding:** mismatch 50/75/87,5/93,7% (naive, W=2..16) vs 0% (Call-ID); max/média
  ≤ 1,007; chi² abaixo do crítico a 95%.
- **io_uring vs recvmmsg (recepção+envio real):** 205.161 vs 168.888 pps (K=16);
  215.309 vs 176.769 (K=32).

## 5. Benchmark integrado no SBC real

### Ryzen (Docker/WSL2, 4 vCPUs, CAPS 10, 60 s)

| Chamadas | Classe | RTPengine (% de 1 núcleo) | SBC total (4 CPUs) | RSS | Jitter | Perda RTP |
| ---: | --- | ---: | ---: | ---: | ---: | --- |
| 500 | PASS | 129,7% | 32,9% | 223,6 MB | 5,1 ms | 0 |
| 1000 (r1) | PASS | 251,7% | 63,4% | 265,4 MB | 13,8 ms | 0 |
| 1000 (r2) | PASS | 283,4% | 71,6% | 263,4 MB | 13,6 ms | 0 |
| 2000 | FAIL estrito | 336,9% | 84,8% | 345,3 MB | 19,0 ms | 2 pkt (reverso) |

Qualificações funcionais (CAPS 10): Bridge 192/192, G.711 157/157, G.729 157/157, todas
PASS com 0 perda e p99 de atraso de encaminhamento ≤ 0,3 ms.

### Hostinger (EPYC 9355P, 4 vCPUs; SBC em 2 vCPUs, CAPS 10, 60 s)

| Modo | Chamadas | Classe | RTPengine (% de 1 núcleo) | Steal | Perda RTP |
| --- | ---: | --- | ---: | ---: | --- |
| Bridge | 500 | PASS | 66,7% | 6,77% | 0 |
| Bridge | 1000 (r1) | FAIL estrito | 103,2% | 5,95% | 1 pkt |
| Bridge | 1000 (r2) | PASS | 115,4% | 6,07% | 0 |
| G.711 | 500 | PASS | 62,7% | 4,35% | 0 |
| G.729 | 500 | PASS | 65,0% | 7,15% | 0 |

A VPS opera com o SBC em ~1 núcleo mesmo em c1000, sem saturação; o único FAIL foi
fronteira de amostragem (1 pacote), refutada pela repetição.

### FP-A2b (event loop RTPengine) — Hostinger (c1000/c2000)

A/B pareado no SBC real (EPYC 9355P, 4 vCPUs; SBC 0,1 / gerador 2,3), controle e A2b
compilados na mesma máquina (sha256 `3fedb790…` / `82f99f5f…`, runtime original
`702e6f7f…`), Bridge c1000 (12 pares, 11 válidos) e c2000 (4 pares, todos válidos).

- c1000: delta médio de CPU do RTPengine −3,87% (mediana −2,97%), IC95 [−10,31%, +2,58%],
  7/11 pares a favor → INCONCLUSIVE (ruído da VPS compartilhada domina).
- c2000: delta médio −7,59% (mediana −8,53%), IC95 [−11,31%, −3,87%] (inteiramente
  abaixo de 0), 4/4 pares a favor → critério de redução ≥ 5% atendido (n=4; decisão de
  adoção pendente da bancada Ryzen).
- Sem crash, sem perda RTP (0/0 em todos os pares) e sem dupla entrega (A2b revalida
  `pdata[fd] == it` antes de cada callback).
- Ryzen local (Docker, c1000, n=4): delta médio −0,01% (mediana −0,10%, IC95
  [−1,73%, +1,70%], cruzando zero) → INCONCLUSIVE; a 1 perda reversa do par 1 do A2b
  (FAIL 0/1) não se reproduziu no re-teste (PASS 0/0) e foi confirmada como flaky.
  O efeito do c2000 não se reproduziu na bancada Ryzen dedicada; a adoção permanece
  pendente.

### Transcoding RC.2 (Ryzen, c100, 60 s): Standard vs Luminor

| Engine | Amostras de RTPengine (% de 1 núcleo) | Média (mediana) |
| --- | --- | --- |
| Standard (reference) | 60,75 · 61,37 · 64,81 | 62,31 (61,37) |
| Luminor (optimized) | 59,72 · 59,49 · 59,22 | **59,48 (59,49)** |

Com n=3 por engine, as 6 comparações pareadas favorecem a Luminor (separação completa;
teste de postos p≈0,1 bicaudal): evidência consistente de ~3-4,5% menos CPU, ainda sem
p<0,05. Todas PASS (752/752, ~200 fluxos transcodificados, 0 perda RTP, p99 24-47 ms).

Variância entre repetições do mesmo patamar: ~12% (c1000: 251,7% vs 283,4% no Ryzen),
devida ao host compartilhado. Intervalos de confiança exigem mais repetições.

## 6. Tabela final (formato da missão)

| Máquina | Modo | CPUs | Baseline | Nova tecnologia | Ganho | Qualidade |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Ryzen | Bridge | 4 | c1000 PASS (histórico) | c1000 PASS medido | 0% (confirmado) | 0 perda |
| Ryzen | G.711 | 4 | ≥500 (histórico) | qualificado CAPS 10 | n/a | 0 perda |
| Ryzen | G.729 | 4 | ≥500 (histórico) | qualificado CAPS 10 | n/a | 0 perda |
| Ryzen | Standard | 4 | ≥200 (histórico) | qualificado funcionalmente (1 lib disponível) | n/a | 0 perda (157/157) |
| Ryzen | Luminor | 4 | ≥200 (histórico) | qualificado funcionalmente (1 lib disponível) | n/a | 0 perda (157/157) |
| Hostinger | Bridge | 2 (SBC) | 2.000 sustentado (histórico) | c500 PASS / c1000 PASS (r2; r1 na fronteira) | n/a (validação) | 0 perda |
| Hostinger | G.711 | 2 (SBC) | 1.400 (histórico) | c500 PASS medido | n/a (validação) | 0 perda |
| Hostinger | G.729 | 2 (SBC) | 1.500 (histórico) | c500 PASS medido | n/a (validação) | 0 perda |
| Hostinger | Standard | 2 (SBC) | 500 (histórico) | qualificado funcionalmente no Ryzen (1 lib) | n/a | 0 perda |
| Hostinger | Luminor | 2 (SBC) | 500 (histórico) | qualificado funcionalmente no Ryzen (1 lib) | n/a | 0 perda |

Valores são exploratórios, não capacidade comercial homologada. O transcoding foi
qualificado funcionalmente no Ryzen usando a única `libbcg729.so.0` disponível
(`ng_transcoded=10`, 157/157 chamadas, 0 perda em ambos os modos, atraso fwd p99 ~20-24 ms);
a comparação Standard vs Luminor permanece bloqueada porque o par de bibliotecas RC.2
(reference/optimized) não está no ambiente.

## 7. Limitações

- Sem PMU (perf_event_paranoid=2; perf ausente da imagem); métricas de CPU por cgroup/proc.
- Host compartilhado: variância de ~12% entre repetições.
- Loopback virtualizado nos microbenchmarks; TSC como proxy de ciclos.
- Hostinger não executou SBC nesta linha (sem pacotes instalados; fila exclusiva não usada).
- Transcoding não qualificável localmente (falta par reference/optimized de libbcg729).
- XDP/AF_XDP/DPDK não avançados por falta de evidência de gargalo de rede.

## 8. Recomendações de integração

1. Sharding por Call-ID no worker de mídia (regra validada).
2. Filas SPSC por par de fluxos; evitar MPMC compartilhado.
3. Pool de buffers por worker com backpressure.
4. Tabela de sessões hot/cold quando a base exceder L2.
5. Batching adaptativo com orçamento de latência (validar p99 em NIC real).
6. io_uring somente se o ambiente de implantação permitir seccomp permissivo.
7. Nenhuma integração automática: RC.1 experimental depende de aprovação manual.

## 9. Próximos passos

- Repetições (3×) por patamar para intervalo de confiança.
- Validação em Hostinger com a fila exclusiva e SBC instalado.
- Profiling com perf em ambiente que permita contadores.
- Qualificação de transcoding com as bibliotecas RC.2.
- Reavaliação de XDP/AF_XDP/DPDK somente com evidência de gargalo de rede.
