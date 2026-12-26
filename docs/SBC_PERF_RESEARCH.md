# SBC_PERF_RESEARCH.md

Estado corrente da pesquisa de performance do SBC. Este arquivo é a memória de continuidade:
deve ser lido antes de cada iteração (inclusive após troca automática de modelo) e atualizado
ao final dela.

## Checkpoint Codex

Hipótese atual: o custo de Bridge c1000 decorre em parte da disputa do epoll de mídia compartilhado. Teste atômico: concluir o bloco randomizado do EXP-EPOLL-001 na Ryzen e comparar com o controle do bloco usando CPU sustentada. Confirmar os finalistas em ABBA e perf com o mesmo binário.

O retorno prematuro de rtpengine_extra_args impediu a aplicação das flags de threads, A3 e io_uring em campanhas históricas. O perfil do controle em 187e042 e os microbenchmarks independentes continuam válidos em seus respectivos escopos. Aplique a classificação INCONCLUSIVE às comparações integradas afetadas.

Baseline de observação Ryzen: Bridge c1000, 10 CAPS, quatro CPUs lógicas do SBC. Controle recuperado (topologia das flags não verificada) registrou CPU sustentada 246,874–268,840% de um núcleo. As 30 rodadas recuperadas registraram SIP setup p99 9,931–25,403 ms, RSS pico 265,14–270,64 MiB, jitter médio amostral por direção de egresso com máximos por rodada entre 6,593 e 18,201 ms, zero sessões residuais. Esses valores caracterizam as execuções agrupadas durante a falha do gerador. A qualificação H c128 corrigida passou com quatro pollers, 10 CAPS, p99 SIP 24,525 ms, CPU RTPengine 37,143% de um núcleo e 129,64 MiB de RSS pico.

Estado atual: consulte research/performance-lab-v2/EXECUTION_STATE.json e CODEX_HANDOVER.md. O histórico abaixo registra as conclusões anteriores à auditoria.

## Hipótese atual

O dataplane RTP se beneficia de: batching de syscalls (joelho no lote 8), filas SPSC por
worker em vez de MPMC compartilhado, lote adaptativo com orçamento de latência, separação
hot/cold na tabela de sessões e io_uring para recepção. Evidência de microbenchmark obtida;
benchmark integrado pendente.

**Atualização 2026-12-22 (profiling real):** em Bridge, ~83% das amostras do processo
RTPengine estão no kernel (epoll_wait ~44%, sendmsg/UDP ~24%, mutex de kernel ~19%),
com IPC 0,31, 12,6% de branch-misses e 21% de cache-misses. O gargalo é o caminho de
syscall/rede e memória, não cópias. Detalhes em
`research/performance-lab-v2/results/profiling/PROFILING_RESULTS.md` (commit `d71a57b`).

**Atualização 2026-12-23 (FP-A):** a contenção de ~19% no mutex do kernel **não** é o
lock do poller do RTPengine: `--poller-per-thread` não reduziu CPU (NEUTRAL). Um patch
que reduz o churn de lock no `poller_poll` mediu ~6% menos CPU em média (238,0/251,5 vs
261,0% de um núcleo), ainda INCONCLUSIVO com n=2. O custo dominante segue sendo
recv/send UDP no kernel.

**Atualização 2026-12-23 (FP-A2b, c2000):** na Hostinger, o A/B pareado no SBC real
(Bridge c2000, 4 pares, todos válidos) atendeu o critério de redução ≥ 5% com IC95
inteiro abaixo de 0: delta médio de CPU do RTPengine −7,59% (IC95 [−11,31%, −3,87%]),
4/4 pares a favor, 0 perda RTP e sem crash; no entanto n=4 e a VPS compartilhada
(steal ~15-34%) dominam o ruído. Na bancada Ryzen dedicada (rodada local, n=4 —
3 pares iniciais + re-teste do par 1) o critério não se reproduziu (delta médio
−0,01%, IC95 [−1,73%, +1,70%], cruzando zero) e a 1 perda reversa do par 1 não se
repetiu no re-teste (flaky); a adoção permanece pendente/INCONCLUSIVE.

**Atualização 2026-12-25 (mutex do kernel — dono IDENTIFICADO):** `perf record -g`
(60 s dentro da janela, rodada `bridge_c1000_w120_mutexcallers2` PASS, 743.626 amostras,
método inside) mostrou a cadeia `do_epoll_wait → mutex_lock → __mutex_lock_slowpath`
(22,02% do processo) + rwlock irmão `queued_write_lock_slowpath` (14,49%). Pela fonte do
kernel 6.6 (`fs/eventpoll.c`) o lock é o **`ep->mtx`** do epoll, tomado em
`ep_send_events` — ou seja, **não** é o lock do poller nem sk_lock/timers/futex
(descartados: sem frame na árvore). Topologia: **1 epoll único compartilhado por 32
threads `poller`** (default `num_cpu_cores(4)` = 32 núcleos online no Ryzen, não 4),
pinadas em 4 CPUs — o oversubscription amplifica o spin (`mutex_spin_on_owner` 11,99%).
Contender (irmãos poller vs `epoll_ctl` de outras threads) é **hipótese não medida**;
nenhum frame `epoll_ctl` no relatório e fds estáveis (4006) durante o record pesam para
disputa entre os irmãos poller. **Tensão:** o A3-config (`--poller-per-thread`, NEUTRAL)
deveria ter reduzido CPU se a disputa fosse entre irmãos — reavaliar com n≥3 ou
repetir o perfil com a flag. Consequência: A2/A2b atacam `p->lock` (userspace), **lock
distinto** — não endereçam os ~22% + 14,6% do kernel. Evidências em
`research/performance-lab-v2/results/profiling/mutex-callers/` (RTP_Lab, commit
`187e042`); ver `PROFILING_RESULTS.md` §5 e `FP-A_SOURCE_ANALYSIS.md` §4.1/§5.

## Baseline

| Item | Valor |
| --- | --- |
| Commit baseline | `55daf2c190dffe94be1d90b7129c36ad043c922e` |
| Bridge sustentado (Hostinger, 2 vCPUs SBC) | 2.000 chamadas, 3 rodadas de 30 min aprovadas (histórico) |
| Bridge máximo exploratório (Hostinger) | 2.500, com ressalvas de captura (histórico) |
| Pass-through G.711 (Hostinger) | 1.400 exploratório; 1.000 homologado (3 × 30 min, 52,4% médio das 4 vCPUs) |
| Pass-through G.729 (Hostinger) | 1.500 exploratório; 1.000 em 30 min com r1 DEGRADED, r2 FAIL (5 pacotes RTP) e r3/r4 PASS (r5 em execução) |
| Transcoding Standard (Hostinger) | 500 marginal; 525 DEGRADED (RSS 1,27 GB) |
| Transcoding Luminor (Hostinger) | 500 PASS; 525 FAIL (RSS 1,52 GB) |
| Ryzen Bridge (4 CPUs lógicas) | 2.500 aprovadas em exploração (histórico) |
| Fwd UDP loopback recepção-só, lote 1 | 550.813 pps / 1.815 ns por pacote (medido) |
| Fwd UDP loopback recepção-só, lote 16 | 1.401.657 pps / 713 ns por pacote (medido) |
| Fwd UDP loopback recepção-só, lote 64 | 1.473.309 pps / 679 ns por pacote (medido) |
| Fwd UDP loopback recepção-só, lote 64 | 1.473.309 pps / 679 ns por pacote (medido) |
| Fila SPSC 1P/1C | 150,53 Mops/s; p50 442 / p99 578 ciclos (medido) |
| Fila MPMC CAS 1P/1C | 57,86 Mops/s (medido) |
| Fila mutex 1P/1C | 29,99 Mops/s; p50 1.530 / p99 3.808 ciclos (medido) |
| Fila mutex 4P/4C | 14,15 Mops/s (medido) |
| Fila MPMC CAS 4P/4C | 11,77 Mops/s (medido) |
| Sessões AoS 64K | 7,14 ns/pacote (medido) |
| Sessões hot/cold 64K | 4,47 ns/pacote (medido) |
| Sessões SoA 64K | 4,69 ns/pacote (medido) |
| Sessões AoS 1M | 16,51 ns/pacote (medido) |
| Sessões hot/cold 1M | 13,19 ns/pacote (medido) |
| Sessões SoA 1M | 15,01 ns/pacote (medido) |
| Recepção+envio real, recvmmsg 16 | 168.888 pps (medido) |
| Recepção+envio real, recvmmsg 32 | 176.769 pps (medido) |
| Recepção+envio real, io_uring K=16 | 205.161 pps (medido) |
| Recepção+envio real, io_uring K=32 | 215.309 pps (medido) |
| Recepção+envio real, io_uring K=64 | 216.445 pps (medido) |
| Latência / jitter / CPU / RAM do SBC | A medir no benchmark integrado |

Os valores históricos vêm da campanha `benchmark/capacity-cps10` e da missão de pesquisa;
não substituem a reprodução da baseline no SBC real. Os valores de microbenchmark vêm de
`research/performance-lab-v2/results/` (branches de pesquisa publicadas em origin).

## Testes realizados

- EXP-RTP-002 (2026-12-22, `6ee286a`): microbenchmark de batching UDP; PROMISING,
  +154,5% pps no lote 16 vs 1; joelho no lote 8. **Correção (2026-12-22):** o envio de
  egresso do harness original falhava silenciosamente; os números são de recepção apenas.
- EXP-RTP-007 (2026-12-22, `358d556`): filas; PROMISING. SPSC ~5× mutex em 1P/1C e p99
  6,6× menor; MPMC CAS perde para mutex em 4P/4C (não adotar lock-free automaticamente).
- EXP-RTP-014 (2026-12-22, `283f30b`): batching adaptativo AIMD; PROMISING. Converge ao
  máximo sob saturação; +18% vs fixo 8; orçamento de latência ainda não imposto.
- EXP-RTP-005 (2026-12-22, `525e63a`): layouts de sessão; PROMISING. Hot/cold -37% vs AoS
  em 64K sessões e -20% em 1M; SoA não supera hot/cold; AoS suficiente quando cabe em L2.
- EXP-RTP-009 (2026-12-22, `bf07d7f`): io_uring vs recvmmsg; PROMISING. +21% (K=16 vs 16)
  e +22% (K=32 vs 32) em recepção+envio real; exige seccomp permissivo no container.
- EXP-RTP-008 (2026-12-22, `5a2074b`): afinidade; NEUTRAL. SPSC 154,97 Mops/s em núcleos
  distintos vs 158,47 em irmãos SMT; p50 de latência 442 vs 408 ciclos (dentro da variância).
  Não emparelhar threads quentes de mídia no mesmo núcleo SMT.
- EXP-RTP-013 (2026-12-22, `f06f50e`): PGO/LTO; NEUTRAL. Base 159,48 Mops/s vs LTO 142,27
  e PGO 144,77: sem ganho reproduzível.
- EXP-RTP-014 v2 (2026-12-22, `fa2bb0c`): batching adaptativo com orçamento de latência
  (200 us). Lote médio ≈16,05 a 50k pps vs 32 saturado; throughput equivalente ao fixo 16.
- EXP-RTP-014 v3 (2026-12-22, `47b49b2`): atraso por pacote com `SO_TIMESTAMPNS`.
  p50/p99 ≈ 1 µs em todos os cenários; como a fila saturada deveria elevar o p99 se o
  timestamp fosse de chegada, a semântica do timestamp no loopback é incerta (provável
  dequeue) → **INCONCLUSIVO** para atraso de batching; exige NIC real.
- EXP-RTP-006 (2026-12-22, `7da657b`): sharding; **WINNER** de arquitetura. Shard por
  5-tuple por pacote separa as duas pernas da mesma chamada em 50% (W=2) a 93,7% (W=16);
  shard por Call-ID: 0% e balanceamento max/média ≤ 1,007 (chi² abaixo do crítico).
  Regra: nunca shardar por pacote; sempre por identidade de sessão.
- EXP-RTP-003 (2026-12-22, `6734ee3`): cópias de memória; NEUTRAL. 0,51 ns/pacote sem cópia,
  2,94 com 1, 6,58 com 2, 11,63 com 3: cada cópia custa ~2,4-5 ns, muito abaixo do custo de
  syscall (~700-2.000 ns). Cópias não são o gargalo dominante.
- EXP-RTP-004 (2026-12-22, `6734ee3`): pools; PROMISING. Pool por thread 3,62 ns/op vs
  malloc 7,76 (1 thread) e escala a 0,92 ns/op com 4 threads; pools compartilhados com
  mutex/atômico não escalam (59-68 ns/op). False sharing da instrumentação detectado e
  corrigido (thread-local).
- FP-A (2026-12-23, `23ce7b3`, `3154319`): otimização do event loop do RTPengine
  mr12.5.1.31. A1 (drenar lote por evento) descartada: `stream_fd_readable` já drena até
  EAGAIN upstream. A3-config (`--poller-per-thread`) NEUTRAL: 266,7% de um núcleo vs
  261,0% (não reduz CPU; a contenção de 19% no slowpath não é do lock do poller). A2
  (patch do churn de lock no `poller_poll`) INCONCLUSIVE/PROMISING: r1 238,0%, r2 251,5%
  vs controle 261,0/255,4% (~5% menor em média, mas sobreposição de faixa com n=2).
- FP-A2b na Hostinger (2026-12-23): A/B pareado de 12 pares (11 válidos) no SBC real
  (EPYC, 4 vCPUs), controle e A2b compilados na mesma máquina, hash verificado por rodada:
  delta médio de CPU do RTPengine −3,87% (mediana −2,97%), IC95 [−10,31%, +2,58%],
  7/11 pares a favor. **INCONCLUSIVO**: a VPS compartilhada (steal 15-40%) tem ruído
  (±10%) maior que o efeito. Evidências em
  `research/performance-lab-v2/results/hostinger/fp-a2b-runs/`.
- FP-A2b na Hostinger (c2000, 2026-12-23): A/B pareado de 4 pares (4 válidos) no SBC
  real (EPYC, 4 vCPUs), mesma configuração (CALLS=2000), controle e A2b compilados na
  mesma máquina, hash verificado por rodada: delta médio de CPU do RTPengine −7,59%
  (mediana −8,53%), IC95 [−11,31%, −3,87%], 4/4 pares a favor, 0 perda RTP em todos.
  O critério de redução ≥ 5% com IC95 inteiro abaixo de 0 foi atendido; porém n=4 e a
  VPS compartilhada dominam o ruído, a decisão de adoção permanece pendente da bancada
  Ryzen. Evidências em
  `research/performance-lab-v2/results/hostinger/fp-a2b-runs-c2000/`.
- FP-A2b na Ryzen local (Docker, c1000, n=4): delta médio −0,01% (mediana −0,10%,
  IC95 [−1,73%, +1,70%], cruzando zero) → INCONCLUSIVE; a 1 perda reversa do par 1
  do A2b (FAIL 0/1) não se reproduziu no re-teste (`fa?-c1000-p1r2`, PASS 0/0 nos
  dois lados) e foi confirmada como flaky. O efeito do c2000 não se reproduziu na
  bancada Ryzen dedicada. Evidências em
  `research/performance-lab-v2/results/ryzen/fp-a2b-runs/` (commit `96824cc`).
- FP-A — dono do mutex do kernel identificado (2026-12-25): `perf record -g` na rodada
  `bridge_c1000_w120_mutexcallers2` (PASS) com 743.626 amostras (dwarf, 999 Hz, 60 s
  dentro da janela) + fonte do kernel 6.6 → `__mutex_lock_slowpath` (22,02%) é o
  **`ep->mtx`** do epoll em `ep_send_events`; rwlock irmão `ep->lock` 14,61%. Topologia
  real: 32 threads `poller` (default `num_cpu_cores(4)`) em 1 epoll, 4 CPUs. Contender
  hipótese não medida (nenhum frame `epoll_ctl` no relatório); A3-config NEUTRAL criou
  tension a resolver (reavaliar A3 com n≥3). Evidências em
  `research/performance-lab-v2/results/profiling/mutex-callers/` (commit `187e042`).
- Ambiente: WSL2 sem distro Linux nativa; Docker Desktop restaurado em 24/dez (as
  execuções locais voltaram a funcionar após o bloqueio HTTP 500 de 23/dez); Hostinger
  via SSH (4 vCPUs, Debian 13, kernel 6.12.118). Profiling com perf na imagem derivada
  `luminor-sbc-prof:local` (linux-perf instalado por `profiling/install-perf.sh`).

## Próximo passo atômico

Quadro dos 15 experimentos: com dados/decididos 002, 003, 004, 005, 006, 007, 008, 009,
013 e 014 (10); bloqueados por ambiente 001, 010, 011 e 012 (exigem RTPengine real,
gargalo de rede comprovado ou headers/privilegios de XDP/AF_XDP/DPDK); 015 depende dos
vencedores e do benchmark integrado.

**Kernel forwarding (EXP-RTP-001) — BLOCKED (evidência 2026-12-22):** o runtime do
laboratório não inclui o módulo de kernel do RTPengine nem seu código-fonte; o kernel WSL2
não permite módulos; na Hostinger `modprobe -n xt_RTPENGINE` falha (módulo ausente) e não há
headers em `/lib/modules/6.12.118+deb13-amd64/build`. Carregar módulo em máquina
compartilhada exigiria autorização explícita.

**RC.2 recuperada (2026-12-22):** runtime completo com as engines reference
(`d710246a…`) e optimized (`0e681d98…`) em `D:\Projetos\Luminor_RC2_Runtime` e
`/root/luminor-rc2` da Hostinger; hashes verificados. ABBA fechado a c100 (Ryzen, % de 1
núcleo do RTPengine): Standard 60,75/61,37/64,81 (mediana 61,37) vs Luminor
59,72/59,49/59,22 (mediana 59,49) → Luminor ~3,1% menor na mediana, com separação
completa das 6 comparações pareadas (p≈0,1 bicaudal); requer mais amostras para p<0,05.

**Marco 2026-12-22:** o SBC real rodou localmente (container `luminor-sbc-lab` + volume
`luminor-ngfix-assets`), permitindo o benchmark integrado. Qualificações PASS no SBC real:
Bridge (192/192 chamadas, 0 perda, p99 0,176 ms, 1,77% CPU), Pass-through G.711 (157/157,
0 perda, p99 0,296 ms, 1,25% CPU) e G.729 (157/157, 0 perda, p99 0,283 ms, 1,25% CPU).
Commits `f66064c` e `4f61870` na branch experimental. `perf_event_paranoid=2` limita
contadores PMU no container (perf indisponível na imagem).

**Escada integrada Bridge (4 vCPUs, CAPS 10, 60 s)** (`8114814`, análise em
`research/performance-lab-v2/benchmarks/INTEGRATED_EXPLORATION_2026-12-22.md`): c500 PASS
(32,9% das 4 CPUs; RTPengine 129,7%), c1000 PASS (63,4%; 251,7%), c2000 FAIL estrito
(84,8%; 336,9%) por 2 pacotes de perda reversa estimada, com SIP 100% e 0 retransmissões.
Escala ~0,045% das 4 CPUs por chamada; saturação extrapolada em ~2.200-2.400 chamadas,
consistente com o joelho histórico (2500/3000).

**Pass-through c500 no SBC real** (`5933203`): G.711 PASS (RTPengine 147,2%; jitter 4,7 ms)
e G.729 PASS (135,5%; jitter 6,2 ms), ambos com 0 perda RTP.

**Hostinger (2026-12-22):** primeira rodada da linha de pesquisa na VPS comercial
(`ed6e116`): Bridge c500 → **PASS** (EPYC 9355P, 4 vCPUs; 1.152/1.152 chamadas, 0 perda
RTP, RTPengine 66,7% de 1 núcleo, SBC 34,6% das 4 vCPUs, steal 6,8%, jitter 10,5 ms,
p99 SIP 60,7 ms, RSS 1.096 MB). Patamar c1000 (`f76da7f`): SIP 100% (1.652/1.652, 0
retransmissões) mas **FAIL estrito** por 1 pacote de perda estimada (RTPengine 103,2% de 1
núcleo; steal 5,9%). Análise em
`research/performance-lab-v2/results/hostinger/HOSTINGER_RESEARCH_2026-12-22.md`.
Execuções feitas com a máquina ociosa, sem benchmark concorrente.

1. Qualificar Pass-through G.711 e G.729 no SBC real (transcoding bloqueado: apenas uma
   variante de libbcg729 disponível).
2. Profiling do SBC real (perf) durante carga; se o container permitir contadores.
3. Benchmark integrado com escada de carga e comparação baseline vs candidatos.
4. EXP-RTP-015 (híbrido) somente após evidência integrada.

## Registro de iterações

| Data | Iteração | Resultado | Próximo passo |
| --- | --- | --- | --- |
| 2026-12-22 | Configuração do OpenCode (plugin de fallback de modelos) e criação deste arquivo | Concluída | Executar profiling da baseline quando houver Linux |
| 2026-12-22 | EXP-RTP-002: microbenchmark de batching de syscalls UDP (`6ee286a`) | PROMISING (recepção); correção metodológica registrada | Refazer com envio real |
| 2026-12-22 | EXP-RTP-007: filas SPSC/MPMC/mutex (`358d556`) | PROMISING: SPSC 5× mutex; MPMC CAS perde em 4P/4C | Priorizar sharding/SPSC |
| 2026-12-22 | EXP-RTP-014: batching adaptativo AIMD (`283f30b`) | PROMISING: +18% vs fixo 8; converge ao máximo sob saturação | Impor orçamento de latência |
| 2026-12-22 | EXP-RTP-005: layouts de sessão (`525e63a`) | PROMISING: hot/cold -37% vs AoS em 64K | Validar no benchmark integrado |
| 2026-12-22 | EXP-RTP-009: sonda io_uring (`833bfff`) | Disponível só com seccomp unconfined | Implementar bench comparativo |
| 2026-12-22 | EXP-RTP-009: io_uring vs recvmmsg (`bf07d7f`) | PROMISING: +21-22% pps | ABBA + latência |
| 2026-12-22 | EXP-RTP-008: afinidade/SMT (`5a2074b`) | NEUTRAL: SMT não supera núcleos distintos | Evitar SMT para threads quentes |
| 2026-12-22 | EXP-RTP-013: PGO/LTO (`f06f50e`) | NEUTRAL: sem ganho | Repetir em workload real |
| 2026-12-22 | EXP-RTP-014 v2: orçamento de latência (`fa2bb0c`) | PROMISING: lote médio 16 a 50k pps vs 32 saturado | Instrumentar p99 por pacote |
| 2026-12-22 | SBC real local: qualificação Bridge/G.711/G.729 (`f66064c`, `4f61870`) | 3× PASS, 0 perda | Escada de carga |
| 2026-12-22 | Escada integrada Bridge c500/c1000/c2000 (`8114814`) | c500/c1000 PASS; c2000 FAIL estrito (84,8% das 4 CPUs) | Repetição c1000 r2 PASS (`db28834`); relatório final publicado |
| 2026-12-22 | Relatório final `LUMINOR_MEDIA_FASTPATH_RESEARCH_REPORT.md` (`db28834`) | Linha documentada; não homologada (falta Hostinger e RC.1) | Próximos passos da seção 9 |
| 2026-12-23 | FP-A event loop RTPengine: A3-config NEUTRAL (`23ce7b3`), A2 INCONCLUSIVE 238,0/251,5 vs 261,0/255,4% (`3154319`, `a13a1be`) | ~5% menos CPU em média, não significativo com n=2 | Revisão estática achou risco de dupla entrega no A2; A2b (revalidação) pronto em `61fa374`/`59b3693` |
| 2026-12-23 | Docker/WSL do host travado (HTTP 500 no engine; wsl.exe pendurado) | Ambiente de benchmark indisponível | Bloqueio persiste mesmo após reiniciar Docker Desktop/WSL/serviço: exige reboot do Windows |
| 2026-12-23 | FP-A2b na Hostinger: 12 pares A/B no SBC real (11 válidos) | INCONCLUSIVO: −3,87% médio, IC95 [−10,3%, +2,6%], 7/11 a favor | Repetir na bancada Ryzen quando o Docker voltar; VPS não resolve ~5% |
| 2026-12-23 | FP-A2b na Hostinger (c2000): 4 pares A/B (4 válidos) | Critério de redução ≥ 5% com IC95 inteiro abaixo de 0 atendido (delta médio −7,59%, IC95 [−11,31%, −3,87%]); n=4 | Repetição pareada com mais pares; adoção pendente da bancada Ryzen |
| 2026-12-24 | FP-A2b na Ryzen local (Docker, c1000, n=3) | INCONCLUSIVE: delta médio −0,41%, IC95 [−2,62%, +1,79%]; 1 perda reversa estimada em 1 par | Mais repetições pareadas na bancada Ryzen; adoção permanece INCONCLUSIVE |
| 2026-12-24 | Re-teste do par 1 do A2b na Ryzen (`fa?-c1000-p1r2`, `96824cc`) | PASS 0/0 nos dois lados → perda reversa era flaky; análise n=4 INCONCLUSIVE (−0,01%, IC95 [−1,73%, +1,70%]) | `perf record -g` para identificar o dono de `__mutex_lock_slowpath` |
| 2026-12-25 | Perf record -g do mutex (rodada `bridge_c1000_w120_mutexcallers2` PASS, 743.626 amostras, `187e042`) | Dono IDENTIFICADO: `ep->mtx` do epoll (`ep_send_events`), 1 epoll com 32 threads `poller` em 4 CPUs; contender = hipótese não medida | Discriminar contender: perfil com `--poller-per-thread` + contagem de `sys_enter_epoll_ctl`; reavaliar A3 com n≥3 |

## Checkpoint da continuação 3.0

A matriz Bridge c1000 corrigida está no contêiner luminor-expoll-codex-matrix. O primeiro controle sustentou 249,305% de um núcleo no RTPengine a 10 CAPS. As observações pareadas iniciais com dois pollers foram 151,915% e 151,746%, cada qual com um único par. A duração, SIP p99, RSS e hashes estão em research/performance-lab-v3/results/exp-epoll-001-primeiro-controle.md. O valor de jitter e perda vem de amostras curtas. A confirmação ABBA e a atribuição da contenção esperam a matriz completa.

O executável de qualificação 3.0 e a VM Debian foram preparados no checkpoint 62a27f23. A fila local aguarda a liberação do Ryzen e usa a mesma trava de exclusividade. Consulte research/performance-lab-v3/EXECUTION_STATE.json.

## Canário 3.0 validado

O reteste funcional na Hostinger passou com Bridge c64, dois pollers, três amostras RTP íntegras no recorte de pacotes pareados, 316/316 chamadas e zero sessões residuais. A matriz de desempenho no Ryzen permanece separada. O Docker local não expõe /dev/kvm. O guest Debian planejado usa TCG para comprovar offload e qualidade funcional.

## Repetição do stall OpenSIPS

Hostinger Luminor c350 a 10 CAPS e janela de 60 s concluiu 388/1.002 chamadas, p99 de setup de 87,393 ms entre estabelecimentos, steal médio de 1,712% e 351 sessões NG após drenagem. O replay por identidade marcou stall suspeito aos 90,001 s. A hipótese de bloqueio de workers B2BUA segue em investigação. O pacote da primeira coleta estava incompleto e o observador falhou antes da janela. Próximo passo é correlacionar as novas coletas por PID com o sampler e os contadores NG. No Ryzen, a configuração D repetiu a redução exploratória de CPU em dois blocos, com delta médio de −40,70% e p99 RTP amostral de 2,910 e 1,240 ms. A matriz e a fila da VM continuam ativas.

O reteste c350 concluiu 1.002/1.002, zero NG, p99 SIP de 20,923 ms e cinco coletas de pilhas kernel dos processos OpenSIPS. A falha foi intermitente. A janela com stall apresentou 2.115 erros de recepção UDP a partir de 81 s, frente a zero no reteste. A série P2.1 verificou From, ordem e captura SIP sem descartes em cinco ensaios. Uma e dez origens tiveram stalls e 351 NG residuais. Cem e 1.024 origens sequenciais drenaram tudo, com p99 SIP de 13,770 e 161,190 ms. A permutação de cem origens ficou ENVIRONMENT_LIMITED. O próximo passo é correlacionar pilhas de userspace com NG e SIP durante um stall. O perf Debian 6.12.122 está em diretório temporário e o coletor roda no namespace privado de PIDs da carga.

O canário P5 comparou contadores reais UDP, lo, softirq e softnet no WSL2, sem mídia de teste. A correção P0.5 para falhas comprovadas de engine passou 11 testes no worktree perf-v3-verdict (2d431d8f). A fila Ryzen continua apontando para os arquivos congelados em 5bdf3376.

O perfil nativo P2 cobriu 2.218 amostras, zero descartes do perf e 288/1.002 chamadas com 351 sessões NG residuais. Durante o episódio, 1.081 amostras de um worker passaram por ctx_search_tuple e 1.052 do outro por _b2b_send_reply. A revisão estática sustenta hipótese de inversão entre os locks B2BL e B2BE. O novo perfil de pilha mais profunda já coletou 2.937 amostras em um segundo stall e precisa de simbolização. A rodada de comparação com o conjunto recovery 25375d02 está em execução. No Ryzen, a terceira amostra de D teve p99 interno de 27,407 ms e ficou acima do gate de 5 ms apesar da CPU de 147,424% de um núcleo. O próximo passo em P1 é fechar a comparação com o controle e ranquear as topologias elegíveis para confirmação.

A matriz de triagem Ryzen terminou com 30/30 rodadas elegíveis para CPU. O controle ficou em 236,096% de um núcleo na média, p99 SIP entre 10,694 e 14,822 ms, p99 interno RTP entre 1,018 e 2,713 ms e RSS de pico do SBC de até 263,14 MiB. G teve 211,582% de um núcleo, −10,28% de delta médio pareado e p99 RTP entre 0,791 e 1,264 ms. O próximo passo é completar a prova QEMU e executar a confirmação ABBA com G e controle em bancada exclusiva.

A prova QEMU TCG Debian 13 passou com duas instâncias, PCMA, PCMU, pass-through G.729 e RTCP. A extensão confirmou 260 pacotes por fluxo para PCMU e G.729, mais 20 por fluxo após excluir a outra instância, zero sessões residuais e 58 hashes. Testes de capacidade kernel e transições híbridas permanecem pendentes. O Ryzen iniciou ABBA de G no contêiner luminor-v3-epoll-abba-g-20261225-233603, quatro CPUs para SBC, 10 CAPS e três amostras RTP. O próximo passo atômico é verificar o primeiro par e a integridade de cada captura.
O ABBA OpenSIPS c350 encerrou 12 rodadas. Dois controles deixaram 351 sessões residuais. Apenas 1/3 dos blocos cumpriu os gates de ambiente e nenhum braço estagnou nesse bloco. A eficácia do recovery de 25375d02 segue INCONCLUSIVE. O próximo passo atômico é repetir a comparação em Linux dedicado, com perf por PID e amostragem NG nos blocos em que o controle reproduzir o stall.

O primeiro par da confirmação Ryzen falhou nos gates de qualidade. O controle completou a carga, mas o p99 RTP interno chegou a 6,78 ms. G estabeleceu 911/1.652 chamadas e contabilizou 741 respostas inesperadas 503 após timeouts NG. O segundo ensaio de G cumpriu os gates e consumiu 230,797% de um núcleo. A diferença de CPU só será estimada entre rodadas elegíveis com carga comparável.

P8 conferiu os hashes das capturas e o áudio de 32 coortes históricas na Hostinger. As latências SIP internas de PCMA e PCMU por direção passaram em c10/c14 e excederam 5 ms em c15/c25. O próximo passo é o canário direcional c1 com o runtime 3.0 verificado antes de oito coortes c10.

O primeiro ABBA encerrou após quatro rodadas e um par elegível. G consumiu 230,797% de um núcleo frente a 196,661% do controle, +17,358% no segundo par. A primeira rodada G estabeleceu 911 chamadas e completou 908. O controle inicial atingiu 6,776 ms de p99 RTP interno. O próximo passo atômico em P1 é correlacionar os timeouts com filas e descartes por socket no loopback. G fica fora da adoção.

O observador NG passou no Ryzen c128, com 380/380 chamadas, 10 CAPS, CPU do RTPengine de 31,684% de um núcleo, RSS SBC de 136,39 MiB, SIP p99 de 19,414 ms e p99 RTP interno de 0,209 ms na primeira amostra. O PCAP tem 2.408 datagramas, zero descartes de captura e 380 offers, answers e deletes com resposta OK. Os dois pings sem resposta coincidiram com dois NoPorts no agregado da netns. Nenhum socket NG observado acumulou descartes. O diagnóstico c1000 está em andamento sob a mesma instrumentação.

Na primeira prova Bridge P4, ambos os braços chegaram a zero NG e os quatro SIPp saíram 0. A captura de cada braço terminou antes do segundo BYE e de seu delete. A prova continua pendente. A captura imediata com marcador UDP pós-drenagem passou 17 fixtures e a repetição aguarda o término da rodada c1000 no Ryzen.

A rodada G diagnóstica c1000 completou 1.652/1.652, sem 503 e com zero sessões NG residuais. Os 1.652 offers, answers e deletes receberam OK. O p99 NG de offer ficou em 2,986 ms. A fila NG do RTPengine chegou a 896 bytes em uma amostra, com zero descartes observados. A CPU do RTPengine foi 211,507% de um núcleo, RSS SBC 207,14 MiB e RTP interno p99 até 3,981 ms. O próximo passo de P1 é observar um controle c1000 com a mesma sonda antes de eventual repetição focal de G.

P4 concluiu PASS funcional 1×4 e 2×2 com armazenamento da captura em /tmp do contêiner. Cada braço abriu duas chamadas, comprovou o ciclo NG na instância prevista e deixou zero processos e sessões. Um par de oito segundos de mídia sobreviveu ao encerramento da outra chamada durante a prova. Em P9, as 12 amostras da confirmação passaram na checagem SHA-256. No par elegível com cerca de 100 pacotes/ms em média, p99 de chegada do controle entre 346 e 365 pacotes/ms e de G entre 206 e 227. Causalidade e capacidade continuam em ensaios próprios.

P10 tem executor de patamares c1000, c1250 e c1500 a 10 CAPS com gate exploratório por captura e controle de CPU. Em replay, o controle c1000 de 196,661% de um núcleo passou com p99 RTP de até 4,790 ms por direção. O controle com p99 de até 6,776 ms no agregado foi excluído. P3.2 tem sonda de reoferta PCMA com troca das portas de RTP e RTCP aprovada offline, sem execução suficiente para declarar a transição. As primeiras solicitações locais P3.2, P8 e P10 expiraram na revisão do sandbox. O próximo passo é executar a repetição c1000 assim que a revisão permitir.

P10 c1000 com o controle 32/1 passou exploratoriamente, 1.652/1.652 e 10 CAPS. RTPengine consumiu 241,593% de um núcleo e o SBC atingiu 263,64 MiB de RSS. O p99 SIP foi 17,450 ms e o p99 RTP interno chegou a 4,994 ms no pior sentido. O próximo degrau é c1250 com a mesma reserva. A auditoria P0 reproduziu 84.469 pares RTP de payload idêntico no canário c128, com sete pacotes só no ingresso e sete só no egresso.

A reoferta P3.2 passou no guest Debian. O mesmo Call-ID PCMA encaminhou 20 pacotes por perna no kernel, mudou o endpoint RTP/RTCP, passou 40 pacotes por userspace em uma janela verificada de 0,523 s e voltou a registrar 20 pacotes por perna no kernel após o reaprendizado. RTCP passou antes e após a mudança e o teardown deixou zero sessões e fluxos. O canário local P8 de encoder PCMA→G.729 passou com 200 pacotes em cada lado e 440 Hz em 20/20 janelas. O próximo passo atômico é concluir c1250 e verificar as coortes c10 no Ryzen.

P8 encerrou 8/8 coortes locais c10, 80/80 chamadas. Cada coorte comprovou 2.000 pacotes na entrada e na saída da direção testada e zero sessões residuais. P99 SIP interno 1,446–1,941 ms. P10 c1250 sustentou 1.249,843 chamadas em média e 10 CAPS, p99 SIP 150,607 ms, p99 RTP interno até 4,516 ms por direção, CPU RTPengine 261,187% e RSS SBC de 283,14 MiB. Ao final, 674 sessões NG permaneceram. O replay da classificação corrigida marcou FAIL com causa unresolved. O próximo passo atômico é observar as filas e o PCAP NG da repetição c1250.

A repetição c1250 passou com 1.902/1.902 chamadas, zero sessões NG, SIP p99 49,926 ms e RTP p99 interno até 3,073 ms. RTPengine em 278,424% de um núcleo e RSS SBC 280,89 MiB. O PCAP NG tem 12.068 datagramas, 1.902 deletes confirmados e nenhum descarte de captura. P99 do delete de 63,296 ms e máximo de 389,642 ms. A falha original segue intermitente. O próximo passo atômico é colher c1125, que está sob a mesma reserva local, e definir uma fixture isolada de recuperação dos deletes.

Em c1125, 1.777/1.777 chamadas, 10 CAPS e zero NG residuais. CPU de RTPengine 205,661% de um núcleo e RSS SBC 274,14 MiB. O SIP p99 ficou em 415,429 ms e a primeira captura RTP não atingiu prontidão. Executor INVALID_MEASUREMENT. A triagem P1.2 parou no primeiro tamanho de lote por erro de I/O no sampler e EOF do Docker. O erro de recuperação cita desmontagem de docker_data.vhdx. C: com 1,86 GiB livres. O próximo passo atômico é verificar a saúde do daemon e executar novamente em diretório novo após recuperar o armazenamento.

O Docker Desktop voltou após um reinício do aplicativo. O backend retomou o armazenamento e outros serviços locais subiram automaticamente. A unidade C: chegou a 0,02 GiB livres depois dessa retomada. O disco virtual de dados mede 625,89 GiB e D: tem 45,72 GiB livres. As novas cargas locais aguardam espaço e janela dedicada. A auditoria offline de c1250 reproduziu 674 IDs com answer e sem delete registrado, total compatível com list e statistics. A fixture mockada passou 9 controles, executou um delete total e preservou a sessão sobrevivente. A suíte multi-instance completa passou 26 testes.

O replay P9 registrou 99.998,6–100.017,0 pps em c1000 e 124.983,8–125.016,1 pps em c1250, em janelas com 59 s de CPU atribuível ao RTPengine. O custo de CPU por pacote foi 19,666–24,155 µs em c1000 e 20,892–22,277 µs em c1250. O c1250 de 20,892 µs reprovou a drenagem. A série exige controle de instrumentação e carga para estimar o custo marginal. O Windows passou a recusar a abertura de processos locais com 0x80070070. A retomada depende de espaço no volume do sistema.

O rascunho do observador epoll fica em perf-v3-multi-instance/.work/p1-epoll-observer-draft. A tentativa unitária Linux com temporários em RAM foi interrompida antes de emitir laudo. A revisão automática do inventário Docker posterior expirou duas vezes. O rascunho para reconciliação em daemon próprio fica em perf-v3-dev/.work/p2-ng-real-draft e passou a revisão estrutural e o adaptador em memória. Sua execução real segue pendente. O último inventário do volume C: mostrou cerca de 576 MiB livres. A publicação verificável desta etapa é 536abc38 na branch de pesquisa.

Na retomada seguinte, o auditor Bridge foi corrigido para localizar as capturas por trechos da janela e emitir JSON legível em PowerShell. O replay c1125 identificou o primeiro terço como ausente e preservou a medição inválida e o p99 SIP de 415,429 ms. O c1000 conservou o PASS exploratório. O inventário Docker iniciou, ficou sem resposta e foi interrompido sem emitir lista. C: permaneceu perto de 575 MiB livres. A próxima ação é recuperar a bancada e validar os rascunhos Linux antes de retomar carga.

A auditoria NG confirmou a cobertura dos comandos nos dois ensaios c1250. A falha teve 1.228 deletes e 674 sessões residuais. A repetição instrumentada teve 1.902 deletes e drenagem completa. A fixture no fio foi integrada com 29 testes locais aprovados na suíte multi-instance e sete respostas NG históricas conferidas. O Docker local continua indisponível para a prova Linux. A Hostinger respondeu com compilador e sem ensaios SIP ou RTP ativos na consulta. A revisão automática recusou a transferência dos três arquivos do teste epoll e a execução remota aguarda autorização específica. A próxima ação é compilar e executar o unitário epoll em ambiente Linux autorizado e validar a fixture P2 em daemon descartável.

O replay P3.2 verificou 77 hashes do ensaio QEMU, a mesma geração NG nas seis consultas e o percurso kernel → userspace → kernel. Os deltas de kernel foram de 20 pacotes por perna antes e após a reoferta. A janela de aprendizado registrou 40 pacotes em userspace em 0,523 s. O controle negativo recusou um delta alterado mesmo com o hash do arquivo recalculado. A evidência de mídia no fio vem do ensaio original. Não foi localizado um hipervisor alternativo no PATH local e C: mostrou cerca de 526 MiB livres. A próxima validação Linux permanece vinculada à recuperação da bancada ou à autorização do ambiente remoto.

P0.4 verificou SHA-256 e payload de 936.197 pares PCMA em oito amostras do canário c128, P10 c1000 e P10 c1125. Zero pacotes sem par nos trechos interiores observados. Fora desses trechos ou em SSRCs sem pares, ficaram 14 ocorrências no canário, 1.159 no c1000 e 276 no c1125, com continuidade indeterminada. O c1125 segue inválido para comparação por captura ausente e p99 SIP de 415,429 ms. A próxima ação permanece validar em Linux o observador epoll e a fixture NG, com a bancada recuperada ou autorização para a alternativa remota.

O Debian local já ativo no WSL2 passou o unitário P1.2 do observador epoll com temporários em RAM. A revisão identificou uma escrita possível após publicar um slot TLS. O teste corrigido cobre destrutor tardio, cancelamento e worker ativo na saída e rejeitou o rascunho anterior. O binário de bancada importa epoll_wait. O WSL também criou namespace privado com apenas lo, ainda desativado. O próximo passo é o canário local no RTPengine e a medição da sobrecarga. A fixture P2 preserva o requisito de contêiner isolado e segue pendente. O Docker estava parado na consulta e C: tinha cerca de 509 MiB livres.

O canário RTPengine P1.2 completou 24 pings NG em cada braço no namespace privado. O cpoller retornou 24 lotes de um evento e o relatório cobriu os cinco TIDs esperados com zero slots omitidos ou descartados. A primeira tentativa teve 0/24 no controle e causa indeterminada. O próximo passo atômico é confirmar retornos dos pollers de mídia com RTP bidirecional. A sonda NG não é medição de capacidade ou de sobrecarga.

O canário PCMA P1.2 comprovou 160 datagramas idênticos por braço no Debian WSL2. O braço observado teve cinco TIDs relatados, um poller de mídia com 160 eventos em 83 retornos positivos e 17 eventos no cpoller. Ambos os daemons saíram 0. A revisão separou os contadores de prontidão da prova de mídia. Foram corrigidos dois impedimentos do backend partilhado com P2 e passaram 32 regressões multi-instance. O próximo passo é a reconciliação P2 no fio em daemon privado e, em bancada dedicada, a comparação da sobrecarga P1.2.

A fixture P2 passou duas vezes no Debian WSL2 com namespaces privados. Cada rodada comprovou um DELETE NG bem-sucedido para A, replay idempotente, 160 datagramas PCMA íntegros de B e teardown sem processos filhos nem listener. A fixture simula os BYEs. A próxima ação para a falha c1250 é correlacionar sinalização real, comandos NG e inventário em uma nova reprodução instrumentada. Os testes de capacidade e a comparação de sobrecarga P1.2 aguardam a bancada.

O replay de P10 correlacionou as duas pernas SIP a 1.902 IDs NG únicos em cada c1250 por SDP e confirmação do peer. Todos os 674 IDs sem DELETE recebido na falha tinham BYE/200 nas duas pernas, 82 durante a lacuna NG e 592 após. A repetição teve 1.902 DELETEs e zero residuais. O próximo passo atômico é capturar NG e SIP numa nova falha desde antes do timeout para identificar onde o comando ou sua resposta deixa de progredir.

O último BYE na falha c1250 ocorreu cerca de 58–59 s após o log de desativação. O default de 60 s na cópia local do fonte é compatível com o intervalo, com confirmação histórica do módulo indisponível. O canário c16 no Debian WSL2 identificou o módulo mapeado e verificou captura SIP/NG simultânea, 46/46 chamadas, 46 deletes e zero residuais. A CPU do gerador atingiu 99,998% da reserva de um núcleo e o executor marcou GENERATOR_LIMITED. As autorizações automáticas da repetição com afinidades separadas expiraram duas vezes. O próximo passo é qualificar o gerador nessa topologia antes da reprodução c1250.

O c16 split encerrou 46/46 chamadas em duas rodadas, 4 CAPS e zero resíduos. A reserva de quatro CPUs ficou em 50,499–50,501%, mas o maior SIPp consumiu 100,999–101,001% de uma CPU e a classificação permaneceu GENERATOR_LIMITED. Em 4 s, cada thread líder usou cerca de uma CPU e cada auxiliar menos de 1%. Na falha histórica c1250, a lacuna NG coberta pelo sampler teve 43,755% do pool SIPp e máximo médio por processo de 44,279%. Próximo passo atômico é perfilar os líderes no c16 diagnóstico e comparar gerador direto antes de usar a bancada local para capacidade.

O c16 direto no WSL2 reproduziu a ocupação de 100,754% de uma CPU em cada SIPp. Com `-nostdin`, o maior SIPp usou 1,750% tanto no direto quanto no Bridge, com 46/46 chamadas e zero resíduos no Bridge. O strace diagnóstico confirmou a redução de 209.665/215.306 chamadas a epoll_wait para 13.483/14.015 em UAC/UAS. O p99 SIP no Bridge local foi 14,858 ms e o p99 RTP amostral 0,354 ms. O próximo passo atômico é c128 a 10 CAPS com `-nostdin` no direto e no Bridge.

O c128 a 10 CAPS com `-nostdin` passou no direto e no Bridge WSL2, 380/380 chamadas e 128 ativas na janela de 20 s. O maior SIPp consumiu 6,895% de uma CPU no direto e 7,632% no Bridge. O Bridge registrou p99 SIP de 14,859 ms, p99 RTP interno de 0,287/0,283 ms e RSS SBC de 123,11 MiB. Foram verificados 18.960 pares PCMA na amostra, 380 DELETEs e zero resíduos. Próximo passo atômico é preparar o executor c1250 com topologia histórica, deadline e cópia de parciais fora do namespace, antes de qualificar o gerador no patamar.

O c1250 com `-nostdin` completou 1.902/1.902 a 10 CAPS no direto e no Bridge WSL2, com afinidades históricas e 32 pollers em um epoll no Bridge. No Bridge, CPU RTPengine 198,933% de um núcleo, RSS SBC 270,41 MiB, p99 SIP 7,530 ms e p99 RTP interno de até 2,092 ms. A auditoria conferiu 12.071 datagramas NG, todos os 1.902 deletes e BYE/200 nas duas pernas, zero resíduos e 543.202 pares PCMA. O timeout histórico não apareceu nessa rodada. O passo atômico é repetir no mesmo ambiente para investigar intermitência e manter a comparação de eficiência restrita a controles pareados em reserva dedicada.

A repetição c1250 conferiu 1.902 DELETEs, BYE/200 de ambas as pernas, zero resíduos e 542.673 pares PCMA. O p99 SIP foi 6,723 ms, RTP interno até 1,071 ms e RSS SBC 270,66 MiB. A CPU RTPengine variou de 198,933% para 248,186% de um núcleo sem mudança de build, configuração ou parâmetros. O próximo passo atômico é preparar o runner para ABBA c1000, controle 32/1 contra F 16/16, e executar o primeiro par com a reserva dedicada verificada.

O primeiro par AB c1000 WSL2 passou nos gates exploratórios nos dois braços. Controle 32/1 e F 16/16 concluíram 1.652/1.652 a 10 CAPS, confirmaram 1.652 DELETEs e deixaram zero resíduos. A CPU do RTPengine foi de 203,305% e 179,694% de uma CPU, delta de −11,61%. O p99 RTP interno máximo foi 0,721/0,901 ms e o p99 SIP 4,215/3,721 ms. O replay confirmou 866.482 pares PCMA. A confirmação permanece INCONCLUSIVE. Próximo passo atômico é executar BA com `--pairs 2` na mesma campanha, após conferir reserva e espaço. D: encerrou com cerca de 3,54 GiB livres.

O primeiro bloco ABBA c1000 WSL2 encerrou com 2/6 pares elegíveis e média de −9,62% de CPU do RTPengine. No par BA, F 16/16 consumiu 198,898% de uma CPU e o controle 32/1 consumiu 215,322%, com p99 SIP de 2,227/2,032 ms e p99 RTP interno máximo de 0,729/0,459 ms. Cada braço concluiu 1.652/1.652 chamadas a 10 CAPS e confirmou todos os DELETEs NG, com zero resíduos. O replay conferiu 860.582 pares PCMA e encontrou em F um pacote de entrada sem par dentro de uma amostra. Uma partida anterior sem listener em 15 s foi arquivada antes da carga. A retomada mediu 0,1 s de prontidão em ambos os braços com prazo de 45 s. Após compressão NTFS dos PCAPs e verificação por hash, a medição seguinte registrou cerca de 2,12 GiB livres em D: e 337 MiB em C:. F permanece INCONCLUSIVE. Próximo passo atômico é iniciar o segundo bloco com `--pairs 3` após checar reserva e armazenamento.

O replay dos DELETEs NG do primeiro bloco ABBA conciliou 66.074.940 pacotes em cada lado, por direção, em 6.608 sessões PCMA. O SSRC com lacuna na terceira captura de F tinha 4.999 pacotes na entrada e na saída segundo os contadores internos. A primeira tentativa de controle do terceiro par completou 1.652/1.652 a 10 CAPS, SIP p99 de 2,631 ms, RTP interno p99 de até 0,679 ms, CPU RTPengine de 229,562% e RSS SBC de 254,41 MiB. O observador não selou o manifesto NG após a saída de um PID durante a leitura de `/proc`. A tentativa foi arquivada e excluída. O coletor passou a registrar essa saída sem interromper a coleta e a rodada deve ser repetida com o mesmo desenho. O próximo passo atômico é colher a nova execução de `--pairs 3` e verificar a produção do manifesto NG antes de avançar.

O terceiro par AB c1000 repetido passou nos gates exploratórios. Controle/F confirmaram 1.652/1.652 chamadas e DELETEs NG a 10 CAPS, zero resíduos, p99 SIP de 1,987/3,475 ms, p99 RTP interno de até 0,490/0,801 ms, CPU RTPengine de 215,085/198,729% de uma CPU e RSS SBC de 250,41/211,41 MiB. Foram verificados 869.550 pares PCMA, sem alteração de bytes ou lacunas internas. O novo observador selou os dois manifestos NG. A campanha tem 3/6 pares e 1/3 blocos elegíveis e segue INCONCLUSIVE. O próximo passo atômico é completar o segundo bloco com `--pairs 4` na ordem F e controle, após conferir armazenamento e reserva.

O segundo bloco ABBA c1000 WSL2 encerrou com −9,64% de CPU do RTPengine. No quarto par BA, F/controle mediram 180,305/204,119% de uma CPU, p99 SIP de 3,445/3,912 ms, p99 RTP interno de até 0,753/0,942 ms e pico de RSS SBC de 211,41/253,41 MiB. Cada braço concluiu 1.652/1.652 chamadas e confirmou todos os DELETEs NG a 10 CAPS, com zero resíduos. Foram verificados 869.527 pares PCMA, sem divergência ou lacuna interna. O teste do coletor em Linux passou nos três caminhos de leitura de /proc. Após compactação com verificação de hashes, D: tinha 1.810.296.832 bytes livres. A campanha segue INCONCLUSIVE com 4/6 pares e 2/3 blocos. O próximo passo atômico é executar os pares 5 e 6 com `--pairs 6` e revalidar os gates do terceiro bloco.

O terceiro bloco fechou a confirmação WSL2 c1000 com 6/6 pares elegíveis. F teve delta de +32,48% de CPU no par 5 e −8,35% no par 6. As médias de bloco foram −9,62%, −9,64% e +12,06%. O delta médio de −2,40% e o IC95% [−33,51%, +28,71%] resultaram em NO_CONFIRMED_GAIN. Foram 19.824 chamadas e DELETEs NG, zero resíduos, SIP p99 até 5,853 ms e p99 RTP interno até 3,488 ms. O replay verificou 5.208.695 pares PCMA, uma lacuna interna de entrada no par 2 e 198.224.456 pacotes conciliados por lado no NG. No controle do quinto par, a menor CPU coincidiu com mais espera em fila do SIPp e tráfego RTP praticamente igual. A causa não está isolada. 32/1 segue como referência, e F fica sem promoção. O próximo passo atômico é fechar o protocolo de sobrecarga do observador epoll P1.2 em mídia bidirecional PCMA com controle pareado e registrar os gates antes de escalar.

P1.2 confirmou suporte a poller-size no RTPengine 12.5.1.31. O bloco Bridge c128 a 10 CAPS e 128 eventos por espera passou em quatro janelas de 30 s, com 1.920 chamadas e DELETEs NG correlacionados, 225.170 pares PCMA idênticos e zero resíduos. O controle A usou 27,828% de uma CPU e o B 30,104%, com +8,18% de deriva. Os deltas de CPU da observação foram +7,06%/−5,16% e os de p99 RTP +0,004/−0,001 ms. SIP p99 entre 14,803 e 23,327 ms. O interpositor cobriu os 32 pollers, com pico de 45 eventos e dois retornos acima de 16 em cada braço observado. A perturbação de CPU segue inconclusiva. O próximo passo atômico é auditar o canário c128 a 16 eventos e completar a matriz conforme a disponibilidade da bancada.

O canário c128 a 16 eventos por espera concluiu 480/480 chamadas e DELETEs por identidade a 10 CAPS. Confirmou 56.458 pares PCMA, zero resíduos, CPU RTPengine de 30,003%, RSS SBC de 152,11 MiB, p99 SIP de 22,602 ms e p99 RTP interno de até 0,067 ms. Os 32 pollers retornaram 615.235 eventos em 587.148 esperas, com dois lotes cheios e pico de 16. Após compactação verificável de nove PCAPs, D: tinha 775.999.488 bytes livres. Próximo passo atômico é colher a triagem c128 dos tamanhos restantes na ordem 64, 32 e 256.

A triagem P1.2 c128 concluiu os limites 16, 32, 64, 128 e 256 em seis braços instrumentados a 10 CAPS com a mesma configuração, bibliotecas e reserva. Foram 2.880 chamadas e DELETEs por identidade, zero resíduos e 337.662 pares PCMA sem divergência ou lacuna interna. Os máximos de lote por tamanho foram 16, 15, 13, 45 e 19. Só o limite de 16 foi atingido, em duas esperas. CPU RTPengine de 28,552% a 30,586% de um núcleo e p99 RTP interno de 0,058 a 0,106 ms. Sem atribuição de ganho. Próximo passo atômico é preparar o canário c1000 a 16 eventos na mesma topologia 32/1 para medir lotes cheios sob a carga de referência.

O canário P1.2 c1000 32/1 a 16 eventos passou no Debian WSL2. Foram 1.652 chamadas e encerramentos SIP/NG a 10 CAPS, zero resíduos, p99 SIP de 4,248 ms e p99 RTP interno até 0,734 ms. CPU instrumentada de 212,237% de um núcleo e pico de RSS SBC de 255,66 MiB. As 10.201.819 esperas registraram 16.523.283 eventos e 33.056 lotes cheios. A auditoria PCMA verificou 433.344 pares. Das 6.079 observações de SSRC, 6.035 tinham pelo menos 20 pares e o maior p95 por SSRC foi 1,461 ms. A compactação preservou os três hashes e recuperou 143.560.704 bytes. O próximo passo atômico é colher e auditar o braço observado com limite 128 na mesma carga.

O braço observado c1000 de limite 128 passou com 1.652 chamadas e DELETEs por identidade a 10 CAPS, zero resíduos, CPU RTPengine de 228,966% de uma CPU, pico de RSS SBC de 252,91 MiB, p99 SIP de 3,091 ms e p99 RTP interno até 0,379 ms. Houve dois lotes cheios e 398 retornos acima de 16 em 11.491.270 esperas com eventos. O replay PCMA verificou 440.320 pares e p95 por SSRC até 0,523 ms entre 6.038 observações elegíveis. Ambos os braços têm a mesma proveniência, com o limite como diferença nos argumentos. O Windows reportou dois domínios L3 de 32 MiB, e o WSL2 expôs apenas um domínio de cache na topologia. O mapeamento físico das vCPUs segue pendente. A compactação de 15 PCAPs preservou os hashes e recuperou 686.796.800 bytes. Próximo passo atômico é colher a sessão 95143 do ABBA sem observador em 128 → 16 → 16 → 128 e auditar o primeiro bloco.

P4 confirmou Bridge 4×1 funcional no Debian WSL2, com quatro chamadas PCMA, sets 43–46 e afinidade nas CPUs lógicas 16, 18, 20 e 22. Foram verificados 4.760 pares de payload, incluindo 2.400 nas seis direções sobreviventes após o primeiro DELETE confirmado. A captura teve zero descartes, oito códigos de saída zero do SIPp, recusas 404/403/404 e teardown sem processos residuais. A prova usa quatro chamadas e mantém capacidade, falha ativa, CANCEL, renegociação e RTCP como etapas próprias.

O primeiro par c1000 sem observador passou nos dois braços, com 1.652 chamadas e DELETEs por identidade a 10 CAPS, zero resíduos e 873.590 pares PCMA sem alteração de payload ou lacuna interna. Controle 128 e braço 16 mediram 231,323% e 222,932% de um núcleo, p99 SIP de 2,433 e 3,315 ms e p99 RTP interno de 0,780 e 0,692 ms. A diferença inicial de CPU foi −3,63%. A primeira tentativa do terceiro braço foi bloqueada antes da carga por falta de espaço no destino. Compactação preservou os hashes de 100 arquivos de rodadas encerradas e recuperou 394.928.128 bytes. A retomada confirmou os hashes do par A e iniciou os braços 16 → 128. Próximo passo atômico é colher a sessão 10345 e auditar o bloco completo.

P4 executou o mesmo perfil de quatro chamadas em 1×4, 2×2 e 4×1. O inventário durante a sobreposição foi 4, 2+2 e 1+1+1+1. Após o primeiro DELETE, ficaram 3, 1+2 e 0+1+1+1. A auditoria verificou de 4.762 a 4.764 pares PCMA em cada braço e zero resíduos, com prova de mídia também para sobreviventes no mesmo daemon. O planejador confirmou 640 portas para c128 com a reserva do plano. O próximo passo de P4 é adaptar o executor de carga e o observador NG para quatro shards e contadores por daemon.

O primeiro bloco ABBA de lote c1000 sem observador concluiu com quatro braços elegíveis, 6.608 chamadas e DELETEs por identidade, zero resíduos e 1.750.129 pares PCMA verificados. O limite de 16 mediu −7,55% de CPU na média, com controles variando −5,53% e p99 RTP aumentando 1,502 ms no par B. A CPU dos quatro braços ficou entre 193,441% e 231,323% de uma CPU, e o p99 SIP entre 2,020 e 4,191 ms. A primeira tentativa do último controle foi bloqueada pelo armazenamento antes da carga e a réplica preservou os três braços anteriores. Faltam dois blocos para confirmar ganho. Próximo passo atômico independente é qualificar a coleta multiporta de NG que o c128 P4 exige.

P4 qualificou a coleta NG multiporta em quatro daemons RTPengine no Debian WSL2, com 24 datagramas conciliados, sete amostras por socket e zero descartes. O replay preservou o hash do relatório ABBA. As 75 regressões locais passaram. O ensaio usou ping e list, com carga SIP/RTP c128 pendente. Próximo passo atômico é integrar a reserva de 640 portas, quatro shards fixos, amostragem por daemon e drenagem auditada ao executor c128. [Evidência](../research/performance-lab-v3/network/README.md#observação-multiporta-do-protocolo-ng)

P4 qualificou CPU e RSS por porta NG, PID e start_ticks. Quatro daemons locais tiveram cinco amostras e quatro intervalos completos. Os deltas de CPU de 0,08/0,08/0,09/0,07 s somaram o agregado de 0,32 s em uma sequência de pings. O pico de RSS por daemon foi de 30,75 a 31,75 MiB. A regressão de identidade reutilizada invalidou a janela. Próximo passo atômico é ligar o plano e essa telemetria ao executor c128, com a mesma reserva de 640 portas e auditoria de encerramento e drenagem por porta. [Evidência](../research/performance-lab-v3/multi-instance/README.md#telemetria-por-daemon)

P4 integrou o executor c128 no Debian WSL2. A primeira série a 10 CAPS sustentou 128 chamadas durante 30 s nos três braços. Foram 1.440 chamadas, 2.880 pernas SIP com BYE/200, 4.320 operações NG confirmadas e 169.369 pares PCMA. A CPU RTPengine observada foi 28,897/21,000/14,724% de um núcleo. O SIP p99 foi 6,846/22,685/22,849 ms, o RTP p99 máximo 0,065/0,112/0,145 ms e o pico SBC RSS 120,91/152,44/219,94 MiB. O replay verificou as tuplas RTP nas nove capturas. A ordem fixa e o WSL2 limitam inferência de ganho. A revisão pediu controles sustentados de epoll, cobertura mínima de SSRC, tupla por daemon e distinção entre falha observada e falta de evidência. A repetição com esses controles está na sessão 1955. Próximo passo atômico é colher as três rodadas e verificar os gates na janela sustentada. [Evidência](../research/performance-lab-v3/results/P4-BRIDGE-C128.md)

A sessão 1955 terminou com 3/3 PASS exploratórios no c128 WSL2. O p99 SIP foi 6,432/14,460/19,410 ms, o p99 RTP máximo 0,089/0,142/0,184 ms, CPU RTPengine 28,827/18,310/14,793% de um núcleo e pico RSS SBC 120,66/148,94/217,69 MiB. O replay confirmou 170.000 pares PCMA por diálogo e o canário 4×1 da sessão 32395 repetiu 480/480 chamadas, zero resíduos e 56.455 pares por diálogo. O histórico registrou um aviso de RTPcheck em UAS. As três capturas independentes passaram. O agregado NG no replay conferiu 128 sessões e zero incremento de erros. Foram duas séries sequenciais em ordem fixa. O próximo passo atômico de P4 é definir um controle com a seleção nativa de sockets e a mesma reserva e preparar oito CPUs. Em paralelo, a revisão do launcher RC.2 localizou o limite de 100 portas no validador e confirmou que o estado nftables do daemon exige um gate adicional para verificar intervalo e tabela. [Triagem](../research/performance-lab-v3/results/P4-BRIDGE-C128.md#canário-do-pareamento-por-diálogo)

P4 RC.2 qualificou o preflight offline de duas faixas e a prova local de esgotamento em userspace. Reference ocupou 16 sockets de 31000–31015 em quatro ofertas G.729 simultâneas. A quinta recebeu Ran out of ports e ficou fora do inventário. Optimized alocou outra sessão em 31016–31031. Após DELETE Reference reutilizou seu pool, e as duas instâncias terminaram vazias. O baseline de desempenho do SBC segue sendo a triagem P4 c128. Próximo passo RC.2 é atestar a revisão comum, o pool legado e o ruleset efetivo em cada partida systemd isolada. [Prova](../research/performance-lab-v3/results/RC2-MEDIA-LAYOUT.md)

P4 comparou 2×2 por trunk e nativo em c128 a 10 CAPS. Cada shard do braço nativo fez 60 chamadas por socket com afinidade SIP/NG e zero resíduos. O CPU do RTPengine mediu 18,724/24,000% de um núcleo, p99 SIP 14,981/14,797 ms, p99 RTP 0,137/0,056 ms e RSS do SBC 149,08/144,55 MiB. O 1×8 passou com CPU 40,621%, p99 SIP 7,295 ms, RTP 0,098 ms e RSS SBC 127,02 MiB. O 8×1 teve um SSRC sem par a 0,057 ms do fim do segundo PCAP. O 2×4 foi interrompido por SIGBUS e I/O, e o WSL encerrou após falhar a cópia. Compactação verificável de 61 artefatos liberou 141.688.832 bytes em D:. A tentativa de inicialização do WSL retornou E_FAIL etapa 2. Próximo passo atômico é restabelecer um ambiente Linux estável com armazenamento suficiente e retomar 2×4, 4×2 e 8×1. [Resultados](../research/performance-lab-v3/results/P4-BRIDGE-NATIVE-AND-EIGHT.md)

O comparador RC.2 passou na validação offline do snapshot nftables. Três políticas do renderizador mantiveram os hashes anteriores, incluindo porta única, faixa e agregação de peers. As fixtures preservaram a revisão do layout sob alteração de contadores e recusaram cobertura parcial e regras ou peers divergentes. O baseline de CPS, latência, jitter, CPU e RAM segue sendo a triagem P4 c128 já registrada. A partida no WSL retornou ERROR_SHARING_VIOLATION até após o shutdown da infraestrutura. O Windows identificou um processo PowerShell com I/O ativo no VHDX e a leitura do cabeçalho confirmou a assinatura vhdxfile. O próximo passo atômico é verificar o Linux após liberação do arquivo e validar o JSON nftables em namespace isolado antes de iniciar nova carga. [Snapshots RC.2](../research/performance-lab-v3/results/RC2-MEDIA-LAYOUT.md#comparação-de-snapshot-nftables)

P4 preparou o canário de CANCEL inicial e re-INVITE em quatro trunks e integrou o auditor por SIP Call-ID, branch, CSeq, tags, SDP, socket NG e ACKs NG. A revisão levou aos gates de geração dos sobreviventes e de inventário transitório exato. As 56 regressões multi-instância passaram. As medições de referência de CPS, CPU, p99 SIP/RTP e RSS seguem registradas no c128 WSL2 e o jitter nas amostras RTP daquela triagem. Na última leitura, o PID PowerShell 17160 mantinha o VHDX em operação, com 57.616.412.227 bytes lidos e 34.878.863.158 bytes escritos. O próximo passo atômico é verificar a partida do Debian após a liberação, executar o snapshot nftables com UDP real e colher 2×2/4×1 do ciclo SIP. [Protocolo P4](../research/performance-lab-v3/results/P4-BRIDGE-DUAL.md#cancel-e-re-invite)

O VHDX foi liberado e o Debian WSL2 remontou / em leitura e escrita. nftables 1.1.3 confirmou um pacote recusado, entrega do peer permitido e SHA da revisão estável. A sonda RC.2 confirmou as faixas históricas em quatro processos reais, com start_ticks 31510/31561 e 31641/31685 em namespaces diferentes. KERNEL/AUTO passaram na matriz offline de argv. Próximo passo RC.2 é a prova de StatusText e restart sob systemd PID 1 com revisão efetiva. A pesquisa de desempenho continua com baseline c128 e a série de oito vCPUs na sessão 86928. [Evidências RC.2](../research/performance-lab-v3/results/RC2-MEDIA-LAYOUT.md#identidade-e-recursos-na-partida-histórica)

P4 concluiu CANCEL e re-INVITE ao vivo em 2×2 e 4×1, quatro trunks por braço. Foram 56 operações NG confirmadas, 896 pacotes PCMA, RTCP e zero resíduos. CANCEL até DELETE confirmado mediu 2,263–2,579 ms. A primeira partida pós-recuperação expirou antes do NG e o 4×1 inicial perdeu um pacote no coletor. A repetição com captura sem descarte passou. Próximo passo atômico é colher a sessão 86928 de 1×8, 2×4, 4×2 e 8×1 e conferir CPS, latência, jitter, CPU, RSS e mídia por topologia. [Ciclos SIP](../research/performance-lab-v3/results/P4-BRIDGE-DUAL.md#cancel-e-re-invite)

P4 encerrou a sessão 86928 com 4/4 PASS no c128 a 10 CAPS e oito vCPUs. Em 1×8/2×4/4×2/8×1, CPU RTPengine 43,862/30,621/20,414/16,965% de uma CPU, RSS SBC 130,27/161,02/228,55/360,86 MiB, SIP p99 6,775/14,784/22,481/19,346 ms, RTP p99 0,110/0,076/0,157/0,271 ms e jitter máximo por fluxo 4,153/4,062/3,660/3,545 ms. Foram 1.920 chamadas, 5.760 operações NG, zero resíduos e 225.805 pares PCMA. Os 271 arquivos conferiram. A compactação verificada liberou 91.279.360 bytes em D:. A ordem fixa limita atribuição causal. Próximo passo atômico é configurar o canário P5 com veth entre dois namespaces, NG em loopback e capturas com janela comum. [Matriz restaurada](../research/performance-lab-v3/results/P4-BRIDGE-NATIVE-AND-EIGHT.md#matriz-completa-após-recuperação-do-debian)

P5 passou o pré-flight veth com 100 datagramas UDP por sentido, 200 registros idênticos por ponta, zero descartes e estado do host conferido. A referência Bridge permanece a matriz c128 acima. Este pré-flight mediu pacotes e contadores da topologia. Próximo passo atômico é rodar o Bridge PCMA c10 a 2 CAPS por 60 s com capturas de mídia nas duas pontas, NG em loopback e janela comum. [Evidência P5](../research/performance-lab-v3/network/README.md#pré-flight-veth-no-debian-wsl2)

P5 Bridge PCMA c10 passou em veth no Debian WSL2. Foram 142/142 chamadas com 2 CAPS e média de 10 simultâneas, SIP p99 de 1,694 ms, RTP p99 de 0,103 ms, jitter máximo por fluxo de 3,95 ms, CPU RTPengine de 4,119% de uma CPU e RSS pico de 89,11 MiB. As duas pontas gravaram 143.114 datagramas cada, com 59.818 pares PCMA, zero descartes e NG drenado. A hipótese atual é que o veth mantém integridade após aumentar a carga com recursos de coleta suficientes. A auditoria de 45 arquivos, o replay e 149 regressões passaram. A compactação de 12 PCAPs preservou os SHA-256 e liberou 193.757.184 bytes em D:. Próximo passo atômico é dimensionar os PCAPs do patamar c128 a 10 CAPS, com NG em loopback e a mesma janela nas duas pontas. [Relatório P5](../research/performance-lab-v3/network/README.md#bridge-pcma-c10-em-veth)

P5 Bridge PCMA c128 a 10 CAPS passou duas vezes com 128 chamadas em média, 960 chamadas concluídas e 767.100 pares PCMA, com zero descartes e NG drenado. SIP p99 de 7,301/6,750 ms, RTP p99 de 0,089/0,084 ms, jitter máximo por fluxo de 4,824/5,490 ms, CPU RTPengine 35,345/38,931% de uma CPU e RSS SBC 116,89/118,89 MiB. Os 125 arquivos de evidência conferiram, os replays foram idênticos e as 149 regressões passaram. A hipótese de integridade do veth em c128 foi confirmada no WSL2; capacidade e efeito de NIC seguem abertos. O próximo passo atômico é qualificar virtio-net privado na VM local. [Relatório P5](../research/performance-lab-v3/network/README.md#bridge-pcma-c128-em-veth)

A VM Debian em QEMU TCG confirmou virtio_net no TAP privado, 100 ecos e 200 datagramas conciliados por ponta, zero perdas e RTT de eco p99 de 1,533 ms. A repetição separou a evidência em ttyS1 dos printk em ttyS0. O manifesto de 22 arquivos, o replay e 151 regressões passaram. A referência de Bridge preserva os números c128 acima. Hipótese seguinte é a integridade do Bridge PCMA c10 com uma perna na VM. Próximo passo atômico é montar o SIPp e o controle Bridge nas pontas do mesmo TAP, mantendo NG local e janelas auditáveis. [Pré-flight VirtIO](../research/performance-lab-v3/network/README.md#pré-flight-virtio-no-qemu)

P5 Bridge PCMA c10 em VirtIO TCG passou em uma repetição a 2 CAPS com 10 chamadas simultâneas em média, 142/142 chamadas concluídas, SIP p99 de 5,093 ms e RTP p99 de 0,116 ms. O máximo de jitter por fluxo foi 8,848 ms. O RTPengine usou 4,237% de uma CPU e o pico RSS SBC foi 94,14 MiB. Os PCAPs registraram 143.034 datagramas idênticos por ponta, zero descartes e 59.780 pares PCMA. O NG confirmou 142 ciclos por Call-ID e drenou. Os ensaios anteriores registraram descartes dos coletores, uma rajada de até 742 pacotes PCMA em 10 ms no TAP com 654 ingressos sem egresso antes da confirmação de DELETE, e um pacote sem egresso durante DELETE. A causa das rajadas permanece aberta. Próximo passo atômico é confirmar repetibilidade e instrumentar cadência RTP no guest antes de c128. [Relatório Bridge VirtIO](../research/performance-lab-v3/network/README.md#bridge-pcma-c10-em-virtio)

P5 VirtIO c10 passou em duas novas rodadas a 2 CAPS. A repetição em configuração original mediu SIP/RTP p99 de 5,503/0,142 ms, jitter máximo 11,002 ms, CPU RTPengine 4,763% de uma CPU e RSS SBC 92,39 MiB. A rodada integral em tmpfs mediu 4,200/0,108 ms, jitter 9,808 ms, CPU 4,102% e RSS 92,86 MiB, com 142 chamadas e 59.840 pares PCMA. O tar foi conferido e reproduzido com as capturas, e 160 regressões passaram. Dois PCAPs da repetição anterior ficaram indisponíveis após a compactação no volume cheio. Na falha histórica, 1.018 pacotes saíram do SBC em 9,999 ms após ingressarem ao longo de 2.958,606 ms. Houve ausência de egresso de 3.605,945 ms e ANSWER NG com resposta em 3.903,244 ms. A hipótese atual é pausa no atendimento de mídia e controle do SBC, com ponto de bloqueio aberto. Próximo passo atômico é medir espera e execução dos TIDs RTPengine durante c10 com sinais NG e PCAP no mesmo relógio. [Análise](../research/performance-lab-v3/network/README.md#repetição-e-origem-observada-da-rajada)

P5 VirtIO c10 com ftrace passou a 2 CAPS, com 142 chamadas, 59.778 pares PCMA e 209.863 eventos sem perda. SIP/RTP p99 de 3,743/0,128 ms, jitter máximo 10,623 ms, CPU RTPengine 4,407% de uma CPU e RSS SBC 91,36 MiB. A p99 de espera em fila dos quatro pollers foi 10–11 µs, com máximo de 1,480 ms. As duas primeiras trilhas foram descartadas, uma por identidade de TID e outra por perda de eventos. A hipótese de pausa comum ao atendimento RTP e NG segue aberta. Os manifestos, os três replays e 167 regressões passaram. Próximo passo atômico é repetir c10 com e sem o observador na mesma configuração, para medir sua interferência e correlacionar eventual pausa com escalonamento, NG e PCAP. [Evidência](../research/performance-lab-v3/network/README.md#escalonamento-dos-tids-do-rtpengine-no-c10)

P5 VirtIO c10 passou em ABBA a 2 CAPS no Debian WSL2 de recuperação, após erro de inicialização no Debian principal. Foram 568 chamadas, 239.127 pares PCMA, zero descartes, NG drenado e 417.341 eventos de escalonamento sem perda. SIP p99 2,780–4,895 ms, RTP p99 0,110–0,126 ms, jitter máximo por fluxo 9,043–10,212 ms, CPU RTPengine 4,203–4,746% de uma CPU e pico RSS SBC 92,11–94,36 MiB. O auditor reproduziu 3.605,945 ms de ausência de egresso no PCAP histórico. O máximo nos quatro braços novos foi 21,655 ms. A hipótese de interrupção comum a RTP e NG segue aberta. Os deltas de CPU nos pares foram +2,02% e −5,01%, com VM concorrente e deriva de 12,92% entre controles. Replays 4/4 e 170 regressões passaram. Próximo passo atômico é dimensionar o arquivo do guest VirtIO c128 e incluir o diagnóstico de pausa nos gates do executor. [Bloco VirtIO](../research/performance-lab-v3/network/README.md#comparação-pareada-com-rastreamento-de-escalonamento)

P5 VirtIO c128 a 10 CAPS sustentou média de 128,656–128,869 chamadas em três rodadas com 480 chamadas cada. O primeiro PCAP do guest perdeu 515 registros na cauda fora da janela. Com captura imediata, a paridade TAP/guest passou nas duas rodadas seguintes, os 960 ciclos NG foram confirmados e o maior intervalo sem egresso agregado com ingresso foi 9,720 ms. O gate de mídia reprovou quatro pacotes entre o pedido e a confirmação do DELETE, de 62 a 163 µs após o pedido. A hipótese atual é sobreposição do último quadro PCMA com a remoção da sessão. O corte interno no daemon ainda não foi medido. As referências de CPU, RSS, SIP/RTP p99 e jitter seguem sendo o c10 VirtIO e c128 veth registrados acima. Os manifestos das três rodadas, o replay c10 e 174 regressões conferiram. Próximo passo atômico é separar fim do RTP e DELETE num controle c128 que preserve a carga de mídia e o gate estrito. [Evidência](../research/performance-lab-v3/network/README.md#bridge-pcma-c128-em-virtio)

P5 c128-drain validou em QEMU TCG o intervalo entre mídia e DELETE. A tentativa de 80 ms nominais falhou em 16 direções. Com 160 ms e outra VM no pré-flight, 10 direções falharam. Quatro fluxos UAC apresentaram hiatos de aproximadamente 105 ms quase simultâneos já no PCAP do guest. A hipótese atual é atraso comum no envio de mídia, capaz de consumir a folga antes do DELETE. Sem outra VM observada, os dois braços tiveram 480 chamadas a 10 CAPS, 614.400 pares integrais e mínimo de 42,198/68,976 ms até o DELETE. O primeiro falhou por 0,440 ms no limite de duração e o segundo passou. SIP p99 15,822/14,730 ms, RTP p99 0,058/0,057 ms, jitter máximo 17,023/17,679 ms, CPU RTPengine 28,345/28,241% de um núcleo e pico RSS de 119,61 MiB. O replay c10 e 180 regressões passaram. O c128 original permanece reprovado. Próximo passo atômico é executar pares c128 com e sem intervalo na mesma janela de bancada. [Evidência](../research/performance-lab-v3/network/README.md#controle-de-fim-de-mídia-antes-do-delete)

P5 ABBA VirtIO c128 concluiu 1.920 chamadas a 10 CAPS em dois pares sem outra VM observada. Na janela sustentada, as referências tiveram 5/9 ingressos durante DELETE, com 3/8 sem egresso. Os controles tiveram zero ingressos nesse intervalo, 614.400 pares por braço e mínimo de 65,890/61,098 ms até o pedido. Ambos falharam em três direções no gate de duração. A maior diferença de ingressos por par foi +0,089%. SIP p99 de 15,220/15,167 ms, RTP p99 de 0,058/0,060 ms, CPU RTPengine de 28,172/28,897% de um núcleo e pico RSS SBC de 120,11/113,86 MiB nos controles. O maior hiato entre ingressos consecutivos foi 95,158 ms no guest e 95,523 ms no TAP; as referências de jitter seguem as rodadas anteriores. Os quatro replays, as fixtures e 182 regressões conferiram. A hipótese de atraso na cadência do gerador permanece aberta. Próximo passo atômico é reutilizar o plano veth de quatro shards no guest e provar as fases SIP, os pares e a janela antes da comparação de enlace. [Evidência](../research/performance-lab-v3/network/README.md#bloco-pareado-com-e-sem-intervalo-de-drenagem)

P5 VirtIO c128 de quatro shards qualificou o gerador no Debian de recuperação, em host compartilhado. Foram 120 diálogos SIP e ciclos NG por par, 74 coortes sustentadas, 128,574 chamadas simultâneas e 9,933 CAPS medidos. O p99 SIP foi de 14,407 ms. Os PCAPs tiveram 1.233.571 datagramas idênticos por ponta, zero descartes e pausas máximas de 9,372 ms no agregado e 27,326 ms por shard/direção. O PCMA reprovou quatro ingressos sem egresso entre pedido e confirmação do DELETE na janela. A hipótese de sobreposição do RTP com a remoção da sessão permanece consistente com o fio. O recorte veth histórico pela mesma âncora de primeiro INVITE deslocou a janela 421,834 ms. CPU, RSS, RTP p99 e jitter de referência permanecem os braços documentados acima. Os replays do perfil novo e dos legados c10/c128-drain e 187 regressões passaram. Próximo passo atômico é qualificar a drenagem no perfil de quatro shards, antes do par entre enlaces em janela reservada. [Evidência](../research/performance-lab-v3/network/README.md#qualificação-virtio-com-quatro-shards)

P5 VirtIO c128-shards-drain passou funcionalmente no Debian de recuperação com 480 chamadas, 74 coortes, 9,933 CAPS, 1.234.080 datagramas por ponta e 614.400 pares PCMA integrais em 960 direções. O intervalo mínimo até DELETE foi de 72,866 ms. SIP p99 de 13,017 ms, RTP p99 de 0,065 ms, jitter máximo de 16,297 ms, CPU RTPengine de 27,793% de um núcleo e pico RSS do SBC de 120,89 MiB. Outra VM esteve presente em 148 de 184 amostras. O resultado mantém a hipótese de que a separação entre fim de mídia e DELETE remove a exposição à transição. Manifestos, replays e 188 regressões passaram. Próximo passo atômico é qualificar o veth equivalente com os mesmos quatro shards, fixtures finitas, 160 ms antes de BYE e âncora no fio. [Evidência](../research/performance-lab-v3/network/README.md#drenagem-com-quatro-shards)

P5 veth c128-shards-drain passou com 480 chamadas, 74 coortes, 1.234.080 datagramas por ponta e 614.400 pares PCMA integrais. O mínimo antes do pedido DELETE foi de 70,471 ms. SIP p99 de 6,045 ms, RTP p99 de 0,135 ms, jitter máximo de 5,103 ms, CPU RTPengine de 36,380% de um núcleo e pico RSS SBC de 118,89 MiB. A primeira tentativa completou as chamadas, mas as capturas marcaram o mesmo INVITE com 10,014 µs de diferença. O replay passou após o executor usar o PCAP integral do SBC como fonte da janela. O controle VirtIO passou com os mesmos hashes de fixtures e engines, porém outra VM esteve ativa. Os replays veth novo e legado e 188 regressões passaram. A hipótese comparativa sobre o efeito do enlace na cadência segue aberta. Próximo passo atômico é medir o bloco veth/VirtIO reservado com os mesmos gates. [Evidência](../research/performance-lab-v3/network/README.md#controle-veth-com-drenagem)

P5 c128-shards-drain fechou o bloco veth → VirtIO TCG → VirtIO TCG → veth com 2/2 pares elegíveis. Cada braço concluiu 480 chamadas a 9,933 CAPS e 614.400 pares PCMA integrais. Na ordem do bloco, SIP p99 7,023/11,686/15,372/6,598 ms, RTP p99 local 0,197/0,060/0,060/0,111 ms, jitter máximo 6,380/15,702/15,782/4,994 ms, CPU RTPengine 37,276/27,414/28,310/36,138% de uma CPU e pico RSS SBC 115,14/119,64/120,08/120,39 MiB. Os equivalentes de carga e hashes conferiram. Foram 251 amostras sem atividade concorrente monitorada nos ciclos NG. Quatro replays, o legado c10 e 192 regressões passaram. A diferença de cadência e de custo foi observada nas duas topologias locais. Atribuição ao enlace físico exige bancada nativa com gerador externo e CPU total. [Evidência P5](../research/performance-lab-v3/network/README.md#comparação-pareada-veth-e-virtio)

P6 passou o TSan ampliado e 9/9 braços do pré-flight UDP no Debian WSL2. Os datagramas observados foram válidos, porém a oferta variou de 3.280.256 a 3.852.000 por braço e houve datagramas ausentes nos dois extremos. A referência do SBC para CAPS, p99, jitter, CPU e RSS permanece o bloco P5 acima. A hipótese atual é que a oferta controlada permita delimitar uma faixa UDP comparável com inventário íntegro. Próximo passo atômico é fixar cadência e volume por variante, conciliar a drenagem e balancear a precedência. O canário RTP real permanece pendente. [Evidência P6](../research/performance-lab-v3/results/P6-PROTOTIPO.md#pré-flight-udp)

P6 UDP controlado completou 18/18 braços elegíveis a 12.800 datagramas/s, com 230.400 datagramas entregues e atraso máximo de conclusão de lote de 485,636 µs frente ao limite de 1.250 µs. O estresse a 128.000 entregou 2.304.000 datagramas e falhou em cadência em 18/18 braços, com atrasos máximos de 343,814 a 1.693,631 µs ante 125 µs de limite. ASan/UBSan, o reteste TSan com layout fixado somente no processo, o UDP legado e 192 regressões passaram. Para CAPS, p99, jitter, CPU e RSS do SBC, a referência segue sendo o bloco P5. A hipótese atual é diferença de CPU por pacote e latência entre as três variantes sob oferta e inventário idênticos. Próximo passo atômico é medir ambos no degrau de 12.800 datagramas/s em janela reservada. O canário RTP real segue pendente. [Evidência P6](../research/performance-lab-v3/results/P6-PROTOTIPO.md#udp-com-oferta-controlada)

P6 udp-measure confirmou o pareamento de 9.216 timestamps por ordinal e os endpoints de CPU do processo em canário funcional a 6.400 datagramas/s. Em ambiente compartilhado com QEMU, controle e modo instrumentado passaram a cadência em 17/18 braços cada. Os sanitizadores da fixture, a recusa de sobrescrita, a falha de emissão do CSV e 195 regressões passaram. Os baselines de CAPS, p99, jitter, CPU e RSS do SBC permanecem os braços P5. A hipótese de diferença de CPU por datagrama e latência segue aberta. Próximo passo atômico é executar os dois blocos a 12.800 datagramas/s em janela reservada. Para a prova RTP integrada, o canário de fio deve preservar RTP PCMA por diálogo e perna e conciliar os quadros com o inventário da origem. [Evidência P6](../research/performance-lab-v3/results/P6-PROTOTIPO.md#cpu-e-latência-do-udp-controlado)

P6 confirmou a referência RTPengine a partir dos quatro braços P5. Os replays conciliados com a origem verificaram 1.920 chamadas, 3.840 direções, 2.457.600 pares PCMA e zero divergências de payload. O menor intervalo antes de DELETE foi de 63,394 ms. Os quatro relatórios de drenagem legados e 200 regressões passaram. A referência de CAPS, p99, jitter, CPU e RSS permanece o bloco P5 acima. Hipótese em aberto é manter o inventário de RTP por diálogo e perna no caminho candidato, inclusive quando outro diálogo encerra. Próximo passo atômico é um canário PCMA de duas chamadas com identidade RTP definida na origem, prova do caminho ativo e continuidade da chamada sobrevivente ao DELETE. [Evidência P6](../research/performance-lab-v3/results/P6-PROTOTIPO.md#referência-rtp-do-bridge-por-origem)

P6 mediu duas séries UDP a 12.800 datagramas/s com 921.600 observações conciliadas e zero dos quatro blocos elegíveis. Os dois controles tiveram 17/18 braços aprovados. A repetição teve QEMU concorrente e, em três dos quatro braços instrumentados reprovados, o atraso pré-envio já excedia 1.250 µs. Os limites inferiores nesses três braços variaram de 1.449,773 a 3.995,121 µs. Os baselines de CAPS, p99, jitter, CPU e RSS do SBC permanecem os braços P5. A hipótese atual é que o atraso de liberação do produtor invalida parte dos braços antes do socket. Próximo passo nessa linha é observar separadamente despertar, envio e conclusão em janela reservada. A prova integrada do candidato permanece a frente independente. [Evidência P6](../research/performance-lab-v3/results/P6-PROTOTIPO.md#cpu-e-latência-do-udp-controlado)

P6 passou o canário RTP externo em série com o RTPengine no controle direto, no candidato com shards e sob ASan/UBSan e TSan. Cada braço conciliou 248 registros RTP e entregou 60 quadros PCMA, incluindo 12 de B após DELETE de A e sem egresso das sondas de A. Replays e 202 regressões passaram. Para CAPS, p99, jitter, CPU e RSS, a referência do SBC segue o bloco P5. A hipótese atual é preservar a mesma identidade de sessão e mídia no caminho opt-in dentro do RTPengine. Próximo passo atômico é revisar ownership nesse ponto de integração e executar controle ligado/desligado com NG e SIP reais. A comparação UDP reservada segue independente. [Canário RTP](../research/performance-lab-v3/results/P6-PROTOTIPO.md#canário-rtp-do-relay-externo-em-série-com-rtpengine)

P6 passou com recepção recvmmsg dentro do RTPengine 12.5.1.31 opt-in. Em NG, cada modo entregou 60 quadros PCMA e preservou 12 de B após DELETE de A. O trace vinculado às portas negociadas observou dez lotes de seis e dez tentativas residuais de um com EAGAIN. O Bridge SIP c10 completou 142 chamadas por braço com 59.876/59.811 pares PCMA e 205 regressões passaram. A referência de CAPS, p99, jitter, CPU e RSS do SBC permanece o bloco P5. Hipótese atual é preservar a geração efetiva sob DELETE com lote ainda pendente e reoferta durante a leitura. Próximo passo atômico é provar o encerramento e reoferta nessas condições e qualificar memória antes dos pares de capacidade do modo nativo. [Recepção nativa](../research/performance-lab-v3/results/P6-PROTOTIPO.md#recepção-em-lote-dentro-do-rtpengine)

Na retomada, `c5ca53a5` coincidiu com o upstream local. A auditoria preservou um diff rastreado, 9.333 caminhos não rastreados e os scripts locais em `E:/Luminor-SBC-evidence/P6-resume-audit-20261226-164754-582`. O controle encaminhou cinco quadros antigos ao novo destino após a reoferta. A revisão por chamada eliminou esse egresso. DELETE e reoferta convencional passaram com ASan/UBSan e preservaram a chamada B. NG, Bridge c10 e 205 regressões passaram no executável normal. A 2 CAPS, desligado/ligado, o canário observou SIP p99 de 2,068/1,682 ms, maior p99 do p95 por SSRC de 0,106/0,120 ms, maior jitter por fluxo de 12,443/4,520 ms, CPU média do RTPengine de 0,992/1,047% e pico RSS de 96,61/99,11 MiB. As referências de carga comparável continuam no bloco P5. A hipótese de redução de CPU com recepção em lote exige pares em bancada reservada. Próximo passo atômico é qualificar a cadência do gerador na mesma janela dos pares. [Ensaio de ciclo de vida](../research/performance-lab-v3/results/P6-PROTOTIPO.md#ciclo-de-vida-com-lote-pendente)

P6 qualificou a cadência de 12.800 datagramas/s com 54/54 braços, 14.400 lotes instrumentados e 2/2 blocos elegíveis. Nenhum lote instrumentado ultrapassou 1.250 µs do prazo ao fim do envio. ASan/UBSan, TSan e 206 regressões passaram. Os deltas medianos do relay sintético foram de +541/+299 ns por datagrama em mmsg e +1.653/+1.899 ns em io_uring. Os indicadores de CAPS, latência, jitter, CPU e RSS do candidato nativo continuam nos canários Bridge anteriores até a leitura dos pares c128. A hipótese atual é que a distribuição de rajadas por socket determine a utilidade do lote dentro do RTPengine. Próximo passo atômico é conciliar a oferta, o áudio e o custo nos pares c128. [Cadência observada](../research/performance-lab-v3/results/P6-PROTOTIPO.md#cadência-observada-por-lote)

O Bridge c128 P6 passou nos três braços concluídos, com 9,9333–9,9667 CAPS observados e 614.400 pares PCMA por braço. SIP p99 de 1,779–2,001 ms, RTP p99 de 0,074–0,076 ms, jitter máximo por fluxo de 4,719–12,589 ms, CPU RTPengine de 35,719–38,448% de um núcleo e pico RSS SBC de 123,64–132,89 MiB. Houve concorrência e o QEMU impediu o quarto braço. O intervalo observado descreve a série funcional incompleta. A hipótese sobre rajadas por socket permanece aberta. Próximo passo atômico é reservar uma janela para o ABBA completo. [Bridge c128](../research/performance-lab-v3/results/P6-PROTOTIPO.md#bridge-c128-com-recepção-nativa)

O replay de 1.152.070 quadros c128 confirmou medianas de 20–22 µs no enlace e 20,481–20,485 ms por tupla local. Intervalos de até 1 ms na mesma porta representaram 2,21%, 9,54% e 1,92% dos três braços. Todos corresponderam a quadros adjacentes da mesma origem. As referências de CAPS, p99, jitter, CPU e RSS permanecem as da série parcial. A hipótese agora distingue cadência de chegada por porta e acúmulo na fila do leitor. A calibração em socket Unix confirmou a contagem de retornos 2 e `-EAGAIN` pelo TID do kernel. Próximo passo atômico é validar a contagem dos threads do RTPengine contra o canário NG. O ABBA aguarda janela reservada. [Cadência por porta](../research/performance-lab-v3/results/P6-PROTOTIPO.md#cadência-de-ingresso-por-porta-local)

O canário NG validou a contagem tracefs em todos os TIDs mapeados do RTPengine. Ligado, tracefs e strace concordaram em dez retornos de seis quadros e dez `EAGAIN`. Desligado, ambos registraram zero chamadas. Passaram também o canário sem tracefs e as 206 regressões. A tentativa c128 seguinte reprovou o gate de fases SIPp no primeiro braço e detectou QEMU antes do segundo. O baseline de CAPS, p99, jitter, CPU e RSS segue sendo a série funcional anterior. A hipótese sobre acúmulo por socket no c128 permanece aberta. Próximo passo atômico é obter o histograma em um Bridge c128 diagnóstico. [Histograma e evidências](../research/performance-lab-v3/results/P6-PROTOTIPO.md#histograma-do-rtpengine-no-canário-ng)

O diagnóstico c128 passou com 480 chamadas, 9,9667 CAPS observados e 614.400 pares PCMA. SIP p99 de 1,761 ms, RTP p99 de 0,087 ms, jitter máximo por fluxo de 6,250 ms, CPU RTPengine de 39,862% de um núcleo e pico RSS SBC de 135,39 MiB descrevem o braço instrumentado. Tracefs registrou 614.362 retornos positivos e 75 dos 614.400 datagramas em lotes com mais de um item. A hipótese atual é de pouca amortização da recepção nesse perfil. Próximo passo atômico é avaliar o ABBA sem observação e decidir a prioridade do lote nativo no c128. [Histograma c128](../research/performance-lab-v3/results/P6-PROTOTIPO.md#histograma-do-bridge-c128)

No par c128 sem observador, ambos os braços observaram 9,9333 CAPS. Desligado/ligado, SIP p99 de 2,387/1,741 ms, RTP p99 de 0,076/0,075 ms, jitter máximo de 5,305/5,571 ms, CPU RTPengine de 36,069/37,035% de um núcleo e pico RSS SBC de 125,39/131,64 MiB. O custo observado por quadro passou de 28,18 para 28,93 µs. QEMU apareceu após a confirmação NG final do segundo braço e impediu o par inverso. Os dados exploratórios e o histograma sustentam baixa prioridade do lote nesse perfil. Próximo passo atômico é confirmar a diferença com ordem inversa em janela reservada ou medir primeiro um perfil com rajadas por porta. [Par c128 sem observador](../research/performance-lab-v3/results/P6-PROTOTIPO.md#par-c128-sem-observador)

P10 conciliou 1.652 diálogos c1000 e 1.777 c1125 em PCAP SIP e log NG. A 10 CAPS, o SIP p99 completo foi 17,450/415,429 ms e o p99 sustentado 17,450/446,410 ms. No c1125, 39 das 41 chamadas acima de 200 ms tiveram o maior intervalo antes do INVITE de saída. A pior levou 1.304,110 ms e o primeiro SIP 100 apareceu aos 1.293,259 ms. O RTP p99 de 9,075 e 4,907 ms do c1125 cobre as duas amostras presentes. CPU RTPengine de 205,661% de um núcleo e RSS SBC de 274,14 MiB mantêm a referência original. Jitter e continuidade integral da rodada seguem indeterminados. A hipótese separa atraso antes do OFFER e esperas registradas no próprio OFFER. Próximo passo atômico é observar espera de escalonamento, SIP/NG e prontidão da captura na mesma janela. [Decomposição SIP](../research/performance-lab-v3/capacity/README.md#decomposição-do-setup-sip)

O replay do sampler histórico encontrou 95 ticks em um processo OpenSIPS e 100% de ocupação da CPU 16 em um segundo contido na maior espera pelo SIP 100. O c16 verificou o coletor das duas engines sem perdas. O c1125 diagnóstico a 10 CAPS completou 1.777 chamadas, drenou e obteve três amostras RTP. SIP p99 de 7,153 ms, RTP p99 amostral de 2,807 ms, jitter máximo amostral de 9,736 ms, CPU RTPengine de 163,763% de um núcleo e RSS SBC de 265,16 MiB. A cauda SIP histórica ficou ausente neste braço. Houve cerca de 25,3 milhões de sobrescritas no tracefs. A hipótese sobre o caminho do processo OpenSIPS segue aberta. Próximo passo atômico é qualificar coleta de escalonamento sem sobrescrita em janelas curtas ou com drenagem contínua. [Repetição diagnóstica](../research/performance-lab-v3/capacity/README.md#repetição-diagnóstica-c1125)

O recorte tracefs do c16 iniciou 0,144 ms após o alvo de dois segundos e completou três segundos com 5.009 eventos sem perda. O auditor rejeita recortes truncados e sinaliza quando a espera SIP observada fica fora da cobertura. As 211 regressões passaram. CAPS, latência, jitter, CPU e RSS de referência permanecem os do último c1125 diagnóstico. A hipótese de espera antes do primeiro SIP 100 será testada no recorte de 109 a 116 s após o início do SIPp, que contém a posição da pior espera histórica. Próximo passo atômico é executar esse c1125 em uma janela de bancada reservada. [Recorte de escalonamento](../research/performance-lab-v3/capacity/README.md#recorte-de-escalonamento-relativo-ao-sipp)

O auditor P10 agora exclui rodadas tracefs da fronteira de capacidade. O replay c1000 sem observador preservou PASS_EXPLORATORIO. O c1125 instrumentado preservou 1.777 chamadas e os indicadores de CAPS, p99 SIP/RTP, jitter, CPU e RSS do diagnóstico anterior. As 211 regressões passaram. A fila do c1125 de janela curta encerrou após 37 observações do mesmo QEMU. A hipótese sobre a espera antes do SIP 100 e o próximo ensaio de 109 a 116 s continuam abertos. [Elegibilidade](../research/performance-lab-v3/capacity/README.md#elegibilidade-do-controle)

No c1125 histórico, as 41 chamadas acima de 200 ms começaram após o primeiro DELETE. Esse DELETE levou 1.381,232 ms e respondeu 0,531 ms antes do SIP 100 da pior chamada. Dois pedidos `statistics` receberam resposta durante a espera. O c1000 respondeu ao primeiro DELETE em 0,225 ms. CAPS, p99 SIP/RTP, jitter, CPU e RSS do c1125 ainda usam como referência a rodada diagnóstica anterior. A hipótese de trabalho é atraso de setup associado à espera no teardown síncrono. Próximo passo atômico é conciliar o recorte tracefs com BYE/DELETE, com atenção ao trecho após as estatísticas finais da chamada. [Drenagem e setup](../research/performance-lab-v3/capacity/README.md#início-da-drenagem-e-espera-de-setup)

P10 validou o novo recorte c1125 com 1.943.441 eventos sem perdas. A 10 CAPS, foram 1.777/1.777 chamadas, SIP p99 de 2,943 ms, maior p99 direcional RTP de 0,527 ms nas três capturas, jitter máximo amostral de 9,321 ms, CPU média do RTPengine de 251,068% de um núcleo e RSS SBC de 265,41 MiB. O recorte incluiu o primeiro DELETE de 0,124 ms e a rodada não reproduziu setups acima de 200 ms. As 214 regressões passaram. A hipótese de espera no teardown síncrono segue em aberto para a cauda histórica. Próximo passo atômico é autorizar o par c1000/c1125 sem observador pelo pré-teste de espaço e reserva do Ryzen. Na última verificação, C: tinha cerca de 97 MiB livres. [Recorte validado](../research/performance-lab-v3/capacity/README.md#recorte-de-escalonamento-relativo-ao-sipp)

P10 conciliou o primeiro DELETE com as duas pernas SIP em c1000 e dois c1125. Nos três braços, o diálogo já tinha recebido os dois SIP 200 do BYE antes de o RTPengine registrar o DELETE. No braço com cauda, 1.082,767 ms decorreram após a última linha de estatísticas de porta, ante menos de 0,040 ms nos controles. A referência mais recente de CAPS, p99 SIP/RTP, jitter, CPU e RSS continua sendo o c1125 acima. As 216 regressões passaram. A hipótese é que o atraso do primeiro DELETE se concentre depois das estatísticas de mídia e que a espera nessa transação coincida com o atraso no atendimento dos INVITEs subsequentes. Próximo passo atômico é repetir c1000/c1125 sem observador após liberar espaço e reservar o Ryzen. O pré-teste encontrou cerca de 96 MiB livres em C: e um QEMU ativo. [Replay por diálogo](../research/performance-lab-v3/capacity/README.md#primeiro-delete-e-as-duas-pernas-sip)

P10 validou o gate do par c1000/c1125 em replay offline. As duas combinações históricas foram rejeitadas e uma fixture com proveniência e intervalos coerentes passou. Foram 217 regressões, incluindo argumentos efetivos divergentes e execução sobreposta. CAPS, p99 SIP/RTP, jitter, CPU e RSS mantêm a referência do c1125 com recorte acima. A hipótese sobre a espera após as estatísticas finais segue aberta. O próximo passo é executar ambos os patamares sem observador e submeter o par ao gate. O pré-teste registrou QEMU ativo e cerca de 94 MiB livres no volume do sistema. [Gate do par](../research/performance-lab-v3/capacity/README.md#comparação-entre-dois-patamares)

O primeiro par P10 sem observador concluiu c1000 e c1125 a 10 CAPS. O c1000 registrou p99 SIP de 16,367 ms, p99 RTP direcional amostral de 3,474 ms, jitter máximo de 8,138 ms, CPU média RTPengine de 207,424% de um núcleo e RSS pico de 254,41 MiB. O c1125 registrou 14,298 ms, 2,169 ms, 9,175 ms, 243,322% e 263,91 MiB. O c1125 sem observador também não reproduziu a cauda acima de 200 ms e respondeu ao primeiro DELETE em 0,224 ms. A hipótese da espera após as estatísticas finais continua aberta. O gate de comparação rejeitou diferenças de memória compartilhada, portas e timeouts. O executor foi ajustado para aplicar o dimensionamento de c1125 a ambos os braços e as 217 regressões passaram. Próximo passo atômico é repetir o par quando o volume C: recuperar margem. Ele tinha cerca de 57 MiB livres após o replay, ante 91 MiB na partida. [Execução e evidência](../research/performance-lab-v3/capacity/README.md#execução-local-do-par)

P10 obteve `PAR_EXPLORATORIO` com c1000/c1125 usando recursos iguais, 3.429/3.429 chamadas a 10 CAPS, seis capturas RTP e zero resíduos. Os p99 SIP foram de 6,987/3,203 ms, os maiores p99 direcionais RTP de 0,911/0,968 ms e os jitter máximos de 8,033/13,427 ms. A CPU média do RTPengine foi de 222,559/253,859% de um núcleo e os picos de RSS SBC foram de 250,66/265,91 MiB. Nenhum setup passou de 200 ms. A hipótese histórica sobre o primeiro DELETE segue aberta. Próximo passo atômico é repetir a comparação e avaliar c1250 após recuperar espaço e reservar o Ryzen. O volume do sistema tinha zero bytes livres na verificação final e o erro `0x80070070` voltou durante a carga. [Par aprovado](../research/performance-lab-v3/capacity/README.md#resultado-com-recursos-iguais)

O replay offline P10 confirmou 923.149 pares PCMA idênticos, zero pacotes sem par dentro dos trechos pareados e 3.429 DELETEs respondidos sem retransmissão. O p99 NG do DELETE foi 0,685/1,081 ms. CAPS, p99 SIP/RTP, jitter, CPU e RSS mantêm a referência do par acima. No c1125, o primeiro DELETE durou 0,139 ms no log e o p99 SIP sustentado foi 2,600 ms. As 217 regressões passaram. A hipótese de espera após as estatísticas finais segue em aberto para a cauda histórica. Próximo passo atômico é repetir o par e medir c1250 quando o volume do sistema recuperar espaço. C: seguia com zero bytes livres no replay. [Integridade PCMA e NG](../research/performance-lab-v3/capacity/README.md#integridade-pcma-e-controle-ng-do-par)

P10 preparou c1125/c1250 nas duas ordens, dimensionando os recursos dos dois braços para c1250. Oito cenários de orquestração e 217 regressões passaram offline. CAPS, p99 SIP/RTP, jitter, CPU e RSS continuam referenciados pelo par c1000/c1125 aprovado. A hipótese de atraso no primeiro DELETE histórico segue aberta. Próximo passo atômico é medir c1125/c1250 em bancada reservada após recuperar espaço em C:. O pré-teste real retornou `VOLUME_SISTEMA_CHEIO`, com zero bytes livres e sem iniciar carga. [Extensão c1250](../research/performance-lab-v3/capacity/README.md#extensão-até-c1250)

O replay P9/P10 alinhou os contadores NG com a CPU em 60 amostras por braço do par c1000/c1125. O RTPengine registrou 22,258/22,560 µs de CPU por pacote e os processos do SBC somaram 22,444/22,723 µs. A 10 CAPS, p99 SIP/RTP, jitter, CPU e RSS permanecem os do par aprovado. A hipótese de atraso histórico no primeiro DELETE segue aberta. A hipótese de custo por pacote semelhante entre patamares exige repetição em ordem inversa e extensão a c1250. Próximo passo atômico é executar a série com espaço recuperado em C: e aplicar o mesmo replay. C: tinha zero bytes livres no início desta análise. [Orçamento de mídia](../research/performance-lab-v3/mathematical-models/MODEL.md#referência-do-par-c1000c1125-com-recursos-iguais)

P10 aprovou o primeiro par c1125/c1250 com recursos iguais, 3.679/3.679 chamadas a 10 CAPS, 1.043.722 pares PCMA íntegros e zero sessões residuais. Os p99 SIP foram 15,270/6,547 ms, os p99 RTP amostrais máximos foram 2,763/2,055 ms e o jitter atingiu 9,667/9,873 ms. A CPU do RTPengine foi de 204,983/248,598% de um núcleo e o RSS pico do SBC de 260,41/272,16 MiB. O custo por pacote foi de 18,223/19,897 µs de CPU no RTPengine. Nenhum setup passou de 200 ms. A hipótese histórica do primeiro DELETE segue em aberto, assim como a repetibilidade do aumento observado no custo por pacote. Próximo passo atômico é repetir em ordem inversa com os mesmos recursos. [Primeiro par c1250](../research/performance-lab-v3/capacity/README.md#primeiro-par-com-c1250)

P10 completou a ordem inversa c1250/c1125, com 3.679/3.679 chamadas a 10 CAPS e 1.034.238 pares PCMA idênticos. O c1250 individual encerrou antes do QEMU e registrou p99 SIP de 2,474 ms, p99 RTP máximo amostral de 1,140 ms, jitter de 9,463 ms, CPU RTPengine de 241,357% de um núcleo e 19,312 µs por pacote. Os referenciais pareados permanecem os da primeira ordem. A hipótese de diferença repetível de custo por pacote segue em aberto devido à concorrência durante c1125. Próximo passo atômico é repetir a ordem inversa em janela reservada durante os dois braços. [Repetição com concorrência](../research/performance-lab-v3/capacity/README.md#repetição-em-ordem-inversa)

P10 aprovou a ordem c1250/c1125 lançada em fila, com 3.679/3.679 chamadas a 10 CAPS, zero resíduos e 1.036.244 pares PCMA idênticos. Em c1250/c1125, os p99 SIP foram 5,850/2,830 ms, os p99 RTP amostrais máximos 0,976/1,043 ms, jitter máximo 8,278/8,581 ms, CPU RTPengine 231,881/220,237% de um núcleo e RSS pico SBC 269,41/265,66 MiB. O c1250 custou 18,553 µs/pacote ante 19,578 µs do c1125 na ordem inversa. A variação de custo foi +9,19% na ordem direta e −5,24% na inversa sob a mesma proveniência. A hipótese de aumento repetível do custo por pacote não se confirmou nas duas ordens. Próximo passo atômico é repetir blocos com ordens alternadas para medir a variabilidade e retomar a comparação do candidato P6 em bancada reservada. [Comparação](../research/performance-lab-v3/mathematical-models/MODEL.md#comparação-em-ambas-as-ordens)

P6 completou o ABBA Bridge c128 a 9,9333 CAPS em 2/2 pares elegíveis. Os quatro braços totalizaram 1.920 chamadas e 2.457.600 pares PCMA íntegros. Os p99 SIP variaram de 1,664 a 2,227 ms, p99 RTP de 0,078 a 0,220 ms, jitter de 5,133 a 11,728 ms, CPU média RTPengine de 29,827% a 40,414% de um núcleo e RSS SBC de 123,64 a 131,89 MiB. A CPU por pacote NG aumentou em 35,51% e 2,39% com lote ligado. As 217 regressões passaram. A hipótese de economia por agrupamento não se confirmou nesse perfil. Próximo passo nesta frente é qualificar uma oferta com rajadas na mesma tupla antes de voltar a comparar o lote. [Bloco ABBA completo](../research/performance-lab-v3/results/P6-PROTOTIPO.md#bloco-abba-c128-completo-sem-observador)

P3.3 verificou 16 sessões PCMA simultâneas e 8.640 RTP/96 RTCP íntegros num guest Debian 13 sem NIC. A exclusão seletiva preservou oito sessões com contadores em kernel nas duas tabelas. Zero resíduos e 112 hashes verificados. CAPS, p99 SIP/RTP, jitter, CPU e RSS mantêm a referência P10 de userspace acima. A hipótese de redução de CPU com offload ainda exige um par em hardware nativo. Próximo passo atômico nesta frente é qualificar o mesmo binário e módulo com gerador e interface isolados no host Linux da comparação. O Docker Desktop não respondeu ao servidor Linux e a prova usou QEMU TCG no WSL2. [Prova P3.3](../research/performance-lab-v3/results/P3-KERNEL-QEMU.md#sessões-simultâneas-e-exclusão-seletiva)
