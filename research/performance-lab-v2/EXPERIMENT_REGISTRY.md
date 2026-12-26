# EXPERIMENT_REGISTRY.md — Registro dos experimentos

Cada experimento deve conter, no mínimo: ID, Título, Hipótese, Fundamentação científica,
Commit baseline, Commit candidato, Hardware, Configuração, Afinidade, Versão do kernel,
Versão do SBC, Metodologia, Resultados, Ganho de CPU, Ganho de capacidade, Impacto na
latência, Impacto na qualidade, Regressões, Classificação e Próxima ação.

## Registro

| ID | Título | Hipótese resumida | Classificação |
| --- | --- | --- | --- |
| EXP-RTP-001 | Kernel forwarding existente | O encaminhamento RTP via kernel (rtpengine) reduz custos de syscall/cópia em relação ao userspace puro. | BLOCKED (sem RTPengine/binários no ambiente; Hostinger sem SBC instalado) |
| EXP-RTP-002 | Redução de chamadas de sistema | Batch de syscalls (recvmmsg/sendmmsg/batching adaptativo) reduz syscalls por pacote e por sessão. | PROMISING (microbenchmark: +154,5% pps no lote 16; integrado pendente) |
| EXP-RTP-003 | Redução de cópias de memória | Eliminação de cópias kernel/userspace e cópias intermediárias aumenta IPC e reduz cache misses. | NEUTRAL (~2,4-5 ns por cópia; não é o gargalo) |
| EXP-RTP-004 | Memory pools especializados | Pools por worker reduzem custo de malloc/free no caminho crítico. | PROMISING (pool/thread 2,1× malloc; compartilhado não escala) |
| EXP-RTP-005 | Cache-aware RTP processing | Hot/cold separation, SoA/AoS e alinhamento de cache lines reduzem misses por pacote. | PROMISING (hot/cold -37% vs AoS em 64K sessões; SoA não supera) |
| EXP-RTP-006 | Session sharding | Sharding determinístico por sessão reduz migração, contenção e locks compartilhados. | WINNER (decisão: shard por Call-ID; naive separa pernas em 1-1/W; capacidade integrada pendente) |
| EXP-RTP-007 | Arquitetura de filas | SPSC/MPSC/MPMC e ring buffers com baixa contenção melhoram latência/throughput. | PROMISING (SPSC 5× mutex 1P/1C; MPMC CAS perde para mutex em 4P/4C) |
| EXP-RTP-008 | Afinidade e topologia do processador | Pinning e distribuição por CCD/threads SMT melhoram escalabilidade e eficiência por vCPU. | NEUTRAL (SMT emparelhado não supera núcleos distintos; p50 8% menor dentro da variância) |
| EXP-RTP-009 | io_uring | Multishot/provided buffers e completion queues reduzem syscalls sem sacrificar latência. | PROMISING (micro: +21-22%) / **REJECTED** no SBC real (WSL2 +6,5% CPU; KVM +16%) |
| EXP-RTP-010 | eBPF/XDP Fast Path | Encaminhamento de fluxos elegíveis antes da pilha tradicional (com validação de origem/destino e fallback). | BLOCKED (sem evidência de gargalo de rede; falta ambiente Linux com headers/clang) |
| EXP-RTP-011 | AF_XDP | UMEM, rings e zero-copy melhoram throughput só se a rede for gargalo; caso contrário REJECTED. | BLOCKED (condicionado ao EXP-RTP-010) |
| EXP-RTP-012 | DPDK | Comparar custo de reserva de núcleos e ganho por vCPU; tratar como alto risco/custo. | BLOCKED (condicionado; alto risco/custo) |
| EXP-RTP-013 | Especialização por arquitetura de CPU | PGO/LTO/inlining/SIMD específicos para Zen 3 e EPYC; fallback genérico obrigatório. | NEUTRAL (LTO/PGO sem ganho no microbenchmark) |
| EXP-RTP-014 | Batching adaptativo inteligente | Algoritmo próprio de tamanho de lote baseado em PPS, ocupação, latência e jitter. | PROMISING (v2 com orçamento de latência: lote médio 16 a 50k pps vs 32 saturado; throughput equivalente ao fixo 16) |
| EXP-RTP-015 | Luminor Hybrid Media Dataplane | Seleção de caminho (kernel/userspace/convenção) por sessão conforme exigências da sessão. | WINNER (protótipo integrado: 2,8-7,9× vs ingênuo; SBC real pendente) |
| EXP-RTP-016 | MultiSocket RTP Benchmark | Com milhares de sockets de baixa taxa, o batching por socket não ajuda; o custo é o despacho de eventos. | NEUTRAL (mmsg sem ganho a 50 pps/socket; +1,9% só no saturado) |

## FP-A (event loop do RTPengine)

| ID | Título | Hipótese resumida | Classificação |
| --- | --- | --- | --- |
| A1 | Drenar lote por evento | O loop já drena o socket até EAGAIN por evento. | DESCARTADA (upstream) |
| A2 | Reduzir churn de lock no `poller_poll` (batch-hold) | Menos lock/unlock por evento e contenção. | INCONCLUSIVE (n=2; risco de dupla entrega) |
| A2b | Revalidação atômica `pdata[fd] == it` | Evita dupla entrega de itens removidos do laço de callbacks. | c1000 INCONCLUSIVE (11/12 pares); c2000 critério atendido (4/4, delta médio −7,59%, IC95 [−11,31%, −3,87%], n=4); Ryzen local INCONCLUSIVE (n=4, IC95 [−1,73%, +1,70%]; perda reversa do par 1 flaky, não reproduzida no re-teste) |
| A3-config | `--poller-per-thread` | Isolar epoll/lock por thread de poller. | NEUTRAL |

## Decisões

Classificações permitidas: WINNER, PROMISING, NEUTRAL, REGRESSION, REJECTED, BLOCKED, INCONCLUSIVE.
Nenhum experimento é aprovado sem evidência reproduzível e preservação da qualidade de áudio.

| EXP-EPOLL-001 | Dimensionamento de pollers no SBC real | Flags aplicadas e verificação em execução, CPU sustentada e ordem randomizada | CONCLUÍDA (30 rodadas, 10 cenários, mínimo de 3 repetições) |

A conclusão histórica de A3-config e a rejeição integrada de io_uring ficam INCONCLUSIVE após a auditoria do gerador. A decisão sintética de cada microbenchmark mantém seu escopo.
