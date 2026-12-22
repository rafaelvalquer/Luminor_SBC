# EXP-RTP-013 — Especialização por arquitetura de CPU

ID: EXP-RTP-013
Título: Especialização por arquitetura de CPU (PGO, LTO, ThinLTO, inlining, branch
prediction, layout de funções/dados, SIMD)
Hipótese: Otimizações de compilação específicas para Zen 3 e EPYC (PGO, LTO, ThinLTO,
inlining, layout) reduzem ciclos por pacote; deve haver seleção de caminhos otimizados em
runtime com fallback genérico, e nenhuma instrução incompatível com CPUs de clientes.
Fundamentação científica: PGO/LTO ajustam otimizações baseadas em perfil; layout de dados
afeta cache; SIMD é específico da arquitetura.
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (16 núcleos/32 threads, Zen 3) e Hostinger (4 vCPUs, EPYC)
Configuração: PGO, LTO, ThinLTO, inlining, layout; fallback genérico; seleção runtime.
Afinidade: -
Versão do kernel: documentar no ambiente de execução
Versão do SBC: baseline 55daf2c
Metodologia: comparar builds com diferentes flags em microbenchmarks e benchmarks; validar
portabilidade (fallback genérico) e regressões.
Resultados: PENDENTE
Ganho de CPU: PENDENTE
Ganho de capacidade: PENDENTE
Impacto na latência: PENDENTE
Impacto na qualidade: PENDENTE
Regressões: PENDENTE
Classificação: PENDING
Próxima ação: medir ganho de PGO/LTO em microbenchmarks; manter fallback genérico.

## Local do experimento

- Diretório: `rtp-fastpath/hybrid-dataplane`
