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
Próxima ação: medir disponibilidade de io_uring no kernel de execução; descartar se sem
ganho mensurável ou incompatibilidade com o ambiente de implantação.

## Local do experimento

- Diretório: `rtp-fastpath/io-uring`
