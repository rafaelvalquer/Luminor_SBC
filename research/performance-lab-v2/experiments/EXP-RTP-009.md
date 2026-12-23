# EXP-RTP-009 — io_uring

ID: EXP-RTP-009
Título: io_uring (multishot receive, provided buffers, buffer rings, completion queues)
Hipótese: io_uring oferece redução real de syscalls para o perfil UDP/RTP sem sacrificar
latência/jitter; a abordagem deve ser descartada se não houver ganho mensurável.
Fundamentação científica: io_uring permite multishot e provided buffers, reduzindo syscalls;
mas o ganho depende do padrão de chegada de pacotes e da versão do kernel.
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (16 núcleos/32 threads) e Hostinger (4 vCPUs, EPYC, kernel 6.12)
Configuração: multishot, provided buffers, buffer rings, completion queues; comparar com
epoll e recvmmsg/sendmmsg; medir syscalls por pacote, PPS, latência p99, jitter.
Afinidade: -
Versão do kernel: 6.12.118+deb13-amd64 (Hostinger); validar suporte no kernel de execução
Versão do SBC: baseline 55daf2c
Metodologia: microbenchmark de syscalls por pacote; benchmark integrado; validar latência e
qualidade.
Resultados: PENDENTE
Ganho de CPU: PENDENTE
Ganho de capacidade: PENDENTE
Impacto na latência: PENDENTE
Impacto na qualidade: PENDENTE
Regressões: PENDENTE
Classificação: PENDING
Próxima ação: implementar variante io_uring (IORING_OP_RECV com anéis SQ/CQ) e comparar com recvmmsg/sendmmsg no mesmo harness; avançar somente se houver ganho mensurável.

## Resultados (2026-12-22)

Microbenchmark `uring_udp_bench.c` (container com `seccomp=unconfined`, Ryzen 9 5950X,
8 senders, forwarder em 1 núcleo, 5 repetições de 3 s, medianas de pps):
recvmmsg 16 = 168.888; recvmmsg 32 = 176.769; io_uring K=16 = 205.161 (+21% vs 16);
io_uring K=32 = 215.309 (+22% vs 32); io_uring K=64 = 216.445.
- Ganho de CPU: ns/pacote 5.921 (mmsg 16) → 4.873 (uring 16); 5.657 → 4.540 (lote 32).
- Ganho de capacidade: +21 a +22% em pps no harness de recepção+encaminhamento.
- Impacto na latência: não medido (limitação).
- Impacto na qualidade: não aplicável ao microbenchmark.
- Regressões: nenhuma observada após corrigir duas falhas do protótipo (corrida de
  reuso de buffer e vazamento de recv pendentes entre repetições).
- Limitações: execução exige seccomp desativado; repetições não randomizadas (ordem
  fixa mmsg→uring); sem PMU; números absolutos incluem o caminho de envio real.
- Classificação: PROMISING
- Próxima ação: repetir com ordem ABBA e medir latência; avaliar em ambiente de
  implantação (io_uring exige seccomp permissivo).

Dados brutos: `results/io-uring/uring_udp_bench_raw.csv`.

## A/B no SBC real (2026-12-22/23) — FP-E integrado

Build próprio do RTPengine mr12.5.1.31 **com liburing** em Debian 13 (mesmo runtime),
montado sobre `/assets/bin`; mesmo binário nos dois braços:

| Braço | Config | Classe | RTPengine (% de 1 núcleo) | p99 SIP | Jitter médio | Perda RTP |
| --- | --- | --- | ---: | ---: | ---: | --- |
| B0 | sem io_uring | PASS | 261,0% | 15,0 ms | 7,3 ms | 0 |
| B1 | `--io-uring-buffers=16384` | **FAIL** | 277,9% | 109,9 ms | 28,9 ms | 3+3 pkt |

- Resultado: io_uring **piorou** CPU (+6,5%), latência (7×), jitter (4×) e introduziu perda.
- Classificação integrada: **REJECTED** neste ambiente (WSL2/Docker).
- Ressalva: virtualização WSL2 pode distorcer custos de io_uring; revalidar na Hostinger
  antes de rejeição definitiva. O ganho sintético (+21-22%) não se transferiu ao SBC.

### Revalidação em KVM (Hostinger, 2026-12-23)

Mesmo binário com liburing, runtime copiado em `/tmp/luminor-research/runtime`:

| Braço | Config | Classe | RTPengine | p99 SIP | Jitter | Perda RTP |
| --- | --- | --- | ---: | ---: | ---: | --- |
| B0 | sem io_uring | DEGRADED (amostra RTP indisponível) | 102,0% | 29,2 ms | n/a | não verificada |
| B1 | `--io-uring-buffers=16384` | PASS | 118,5% | 51,4 ms | 10,2 ms | 0 |

- Em KVM o io_uring também consumiu **mais** CPU (+16%) e elevou o p99 SIP.
- Com os dois ambientes (WSL2 e KVM) apontando na mesma direção, FP-E é
  **REJECTED** para o RTPengine mr12.5.1.31 nesta configuração. O ganho do microbenchmark
  isolado não se transferiu ao SBC.

## Observação de ambiente (2026-12-22)

- Kernel do host (WSL2 6.6.87.2) com io_uring habilitado (`/proc/sys/kernel/io_uring_disabled` = 0).
- No container Docker, `io_uring_setup` retorna EPERM com o perfil seccomp padrão; com
  `--security-opt seccomp=unconfined` a sonda obteve `io_uring_setup OK`
  (sq_entries=8, cq_entries=16). Ver `rtp-fastpath/io-uring/bench/probe.c`.
- Implicação: experimentos io_uring exigem container com seccomp desativado; registrar essa
  exigência ao avaliar implantação em produção.

## Local do experimento

- Diretório: `rtp-fastpath/io-uring`
