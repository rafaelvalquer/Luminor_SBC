# EXP-RTP-011 — AF_XDP

ID: EXP-RTP-011
Título: AF_XDP (UMEM, rings, zero-copy)
Hipótese: AF_XDP com UMEM, RX/TX rings e zero-copy melhora throughput apenas se a pilha de
rede for gargalo significativo; caso contrário REJECTED.
Fundamentação científica: AF_XDP requer suporte de driver e kernel; UMEM e zero-copy são
dependentes de hardware/driver; não assumir suporte a zero-copy.
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (16 núcleos/32 threads) e Hostinger (4 vCPUs, EPYC)
Configuração: UMEM, fill rings, completion rings, RX/TX rings, copy mode; distribuição por
fila e afinidade de CPU; medir compatibilidade com Ryzen, Linux virtualizado, Hostinger e
interfaces virtuais.
Afinidade: -
Versão do kernel: documentar no ambiente de execução
Versão do SBC: baseline 55daf2c
Metodologia: verificar suporte de driver e kernel; microbenchmark de throughput, latência,
PPS, ciclos por pacote; validar compatibilidade e segurança.
Resultados: PENDENTE
Ganho de CPU: PENDENTE
Ganho de capacidade: PENDENTE
Impacto na latência: PENDENTE
Impacto na qualidade: PENDENTE
Regressões: PENDENTE
Classificação: PENDING
Próxima ação: avançar somente se EXP-RTP-001/002/003/007 demonstrarem gargalo de rede.

## Local do experimento

- Diretório: `rtp-fastpath/af-xdp`
