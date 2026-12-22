# EXP-RTP-008 — Afinidade e topologia do processador

ID: EXP-RTP-008
Título: Afinidade e topologia do processador (pinning, separação OpenSIPS/RTPengine,
distribuição por CCD, SMT)
Hipótese: Pinning de threads, separação de processos e distribuição de workers por CCD/threads
SMT melhoram escalabilidade e eficiência por vCPU; na Hostinger usar apenas mecanismos
disponíveis e comprovados.
Fundamentação científica: Afinidade e topologia (CCD, domínios de cache L3, SMT) afetam
interferência, migração, contenção e latência.
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (16 núcleos/32 threads, Zen 3) e Hostinger (4 vCPUs, EPYC)
Configuração: perfis experimentais reproduzíveis de afinidade (mesmo CCD, CCDs separados,
núcleos físicos exclusivos, SMT habilitado/desabilitado logicamente).
Afinidade: -
Versão do kernel: documentar no ambiente de execução
Versão do SBC: baseline 55daf2c
Metodologia: comparar perfis de afinidade com microbenchmarks e benchmarks; medir
migração de threads, contexto, RSS, PPS, latência e eficiência por vCPU.
Resultados: PENDENTE
Ganho de CPU: PENDENTE
Ganho de capacidade: PENDENTE
Impacto na latência: PENDENTE
Impacto na qualidade: PENDENTE
Regressões: PENDENTE
Classificação: PENDING
Próxima ação: medir afinidade atual; criar perfis reproduzíveis; comparar Zen 3 e EPYC.

## Local do experimento

- Diretório: `rtp-fastpath/hybrid-dataplane`
