# EXP-RTP-014 — Batching adaptativo inteligente

ID: EXP-RTP-014
Título: Batching adaptativo inteligente (algoritmo próprio)
Hipótese: O tamanho ideal dos lotes varia conforme PPS, ocupação das filas, CPU disponível,
latência observada e jitter; um algoritmo determinístico de baixo custo pode reduzir
custo computacional por pacote sem aumentar latência p99 ou jitter.
Fundamentação científica: Batching tem custo de atraso (latência) e benefício de redução de
syscalls/custo por pacote; o tamanho ideal é função do load e deve respeitar um orçamento
máximo de latência.
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (16 núcleos/32 threads) e Hostinger (4 vCPUs, EPYC)
Configuração: modelo matemático simples e determinístico; orçamento máximo de latência.
Afinidade: -
Versão do kernel: documentar no ambiente de execução
Versão do SBC: baseline 55daf2c
Metodologia: comparar tamanhos fixos (1, 2, 4, 8, 16, 32, 64) com o algoritmo adaptativo;
medir ciclos por pacote, syscalls por pacote, PPS, latência p50/p95/p99, jitter.
Resultados: microbenchmark executado em 2026-12-22 (Ryzen 9 5950X, container Linux, 8
senders, 5 repetições de 3 s, medianas de pps): fixo 8 = 1.216.107; fixo 16 = 1.356.970;
fixo 32 = 1.354.617; adaptativo AIMD 1..32 = 1.392.053; adaptativo AIMD 8..32 =
1.434.686. O adaptativo convergiu para o lote máximo (média 32) sob saturação (backlog
persistente), como previsto pelo algoritmo. As diferenças vs. lotes fixos 16/32 ficam
dentro da variância entre execuções (±10%); o ganho frente ao fixo 8 é consistente
(+18% no adaptativo 8..32). Dados brutos em
`results/syscall-batching/udp_syscall_bench_adaptive_raw.csv`.
Ganho de CPU: PENDENTE (ns/pacote ~650–750 em todos os casos com lote efetivo ≥ 16).
Ganho de capacidade: +18% vs lote fixo 8 (microbenchmark); +5,7% vs lote 16 (dentro da
variância).
Impacto na latência: PENDENTE — o orçamento de latência ainda não foi imposto no protótipo;
sob carga baixa o algoritmo reduz o lote (a validar com teste de latência).
Impacto na qualidade: PENDENTE.
Regressões: Nenhuma observada no microbenchmark.
Classificação: PROMISING
Próxima ação: implementar o orçamento máximo de latência (reduzir lote quando o tempo
entre lotes exceder o alvo) e medir latência p99 em carga baixa/média; comparar com lote
fixo 16 no benchmark integrado.

## v2 (2026-12-22) — orçamento de latência

O algoritmo agora reduz o lote quando a espera do recvmmsg excede `--lat-target-us`
(padrão 200 us) e aumenta quando há backlog sem espera.

- Carga saturada (8 senders) e 1 sender (≈300k pps, quase saturação do forwarder):
  lote médio convergiu a 32; throughput equivalente ao lote fixo 16 (mediana 1.365.048
  vs 1.444.499 pps, dentro da variância). O orçamento não chegou a atuar.
- Carga baixa real (1 sender limitado a 50k pps): lote médio ≈ 16,05 (vs 32 sob
  saturação), evidenciando adaptação à carga; throughput iguais ao fixo 16
  (50k pps oferecidos).
- Limitação: o atraso de batching por pacote (tempo chegada→envio) não é medido
  diretamente; p99 exige timestamp por pacote no harness.
- Classificação v2: PROMISING (mecanismo responde à carga); ganho de throughput não
  comprovado.
- Próxima ação: instrumentar timestamp por pacote para medir p99 do atraso de batching e
  repetir em ordem ABBA.

## v3 (2026-12-22) — atraso por pacote com SO_TIMESTAMPNS

Instrumentado o harness com timestamp de chegada do kernel (`SO_TIMESTAMPNS`) e histograma
de 1 µs. Resultado: p50 e p99 ≈ 1 µs tanto em 50k pps quanto saturado (fixo 16 e
adaptativo), ou seja, o atraso pós-timestamp é desprezível.
- Ressalva metodológica: com fila saturada, o atraso de enfileiramento deveria aparecer no
  p99 se o timestamp fosse da chegada; o resultado sugere que, no loopback, o kernel
  carimba o pacote na dequeue. Portanto **não é possível concluir** que o atraso de
  batching/fila foi medido: INCONCLUSIVO para essa questão até validar a semântica do
  timestamp em NIC real.
- Classificação do experimento: PROMISING mantida pela evidência de lote médio (16 a
  50k pps vs 32 saturado); a medição p99 fica pendente de NIC real.

Dados: `results/syscall-batching/udp_syscall_bench_latency_raw.csv` (bucket 10 µs) e
`udp_syscall_bench_latency_1us_raw.csv` (bucket 1 µs).

Dados: `results/syscall-batching/udp_syscall_bench_adaptive_v2_raw.csv` e
`udp_syscall_bench_adaptive_v2b_raw.csv`.

## Local do experimento

- Diretório: `rtp-fastpath/queues`
