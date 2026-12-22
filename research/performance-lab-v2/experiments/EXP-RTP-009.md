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

## Observação de ambiente (2026-12-22)

- Kernel do host (WSL2 6.6.87.2) com io_uring habilitado (`/proc/sys/kernel/io_uring_disabled` = 0).
- No container Docker, `io_uring_setup` retorna EPERM com o perfil seccomp padrão; com
  `--security-opt seccomp=unconfined` a sonda obteve `io_uring_setup OK`
  (sq_entries=8, cq_entries=16). Ver `rtp-fastpath/io-uring/bench/probe.c`.
- Implicação: experimentos io_uring exigem container com seccomp desativado; registrar essa
  exigência ao avaliar implantação em produção.

## Local do experimento

- Diretório: `rtp-fastpath/io-uring`
