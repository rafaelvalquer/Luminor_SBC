# EXP-RTP-012 — DPDK

ID: EXP-RTP-012
Título: DPDK (poll mode drivers, huge pages, mempools, rings)
Hipótese: DPDK pode melhorar throughput, mas o custo de reservar núcleos exclusivamente
para polling e a complexidade operacional podem superar o ganho; comparar também chamadas
por watt, por vCPU e consumo em baixa carga.
Fundamentação científica: DPDK exige isolamento de núcleos e huge pages; não substituir a
arquitetura sem benefício substancial e comprovado.
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (16 núcleos/32 threads) e Hostinger (4 vCPUs, EPYC)
Configuração: poll mode, huge pages, mempools, rings, burst processing; medir CPU em idle,
throughput, latência, NUMA e compatibilidade com VPS.
Afinidade: -
Versão do kernel: documentar no ambiente de execução
Versão do SBC: baseline 55daf2c
Metodologia: investigar disponibilidade de huge pages e módulos; microbenchmarks; benchmark
integrado; comparar eficiência por vCPU e por watt quando mensurável.
Resultados: PENDENTE
Ganho de CPU: PENDENTE
Ganho de capacidade: PENDENTE
Impacto na latência: PENDENTE
Impacto na qualidade: PENDENTE
Regressões: PENDENTE
Classificação: PENDING
Próxima ação: tratar como pesquisa de alto risco e custo; avançar somente após os experimentos
de menor complexidade.

## Local do experimento

- Diretório: `rtp-fastpath/dpdk`
