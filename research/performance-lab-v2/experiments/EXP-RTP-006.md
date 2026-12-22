# EXP-RTP-006 — Session sharding

ID: EXP-RTP-006
Título: Session sharding (distribuição determinística de sessões entre workers)
Hipótese: Sharding determinístico por sessão (hash de Call-ID, identidade de fluxo, 5-tuple)
reduz migração de sessões, contenção, locks compartilhados e melhor localidade de cache,
sem perda de estado ou reordenação de mídia; renegociações, alterações de endereço, NAT e
encerramentos continuam corretos.
Fundamentação científica: Distribuição por identidade permite afinidade e localidade; sem
sharding, sessões podem migrar entre workers e causar false sharing e contenção.
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (16 núcleos/32 threads) e Hostinger (4 vCPUs, EPYC)
Configuração: hash de sessão; distribuição por socket/5-tuple; afinidade por CPU.
Afinidade: -
Versão do kernel: documentar no ambiente de execução
Versão do SBC: baseline 55daf2c
Metodologia: comparar distribuição atual vs sharding; medir migração de sessões, contenção,
latência, PPS, ciclos por pacote e validar regressões (re-INVITE, renegociação, NAT,
encerramento).
Resultados: teste de correção/balanceamento executado em 2026-12-22 (1 M de chamadas
sintéticas, duas pernas por chamada): shard por 5-tuple de cada pacote (naive) separa as
pernas da mesma chamada em 50,0% (W=2), 75,0% (W=4), 87,5% (W=8) e 93,7% (W=16) das
chamadas (≈ 1 - 1/W, consistente com hashes independentes). Shard por identidade de sessão
(Call-ID) tem 0% de separação por construção, com max/média ≤ 1,007 e chi² abaixo do valor
crítico a 95% para W-1 graus de liberdade (splitmix64 e fnv1a64). Dados em
`results/session-sharding/shard_bench_raw.csv`.
Ganho de CPU: PENDENTE (benchmark integrado).
Ganho de capacidade: PENDENTE (benchmark integrado).
Impacto na latência: PENDENTE.
Impacto na qualidade: PENDENTE.
Regressões: Nenhuma observada no teste de correção.
Classificação: WINNER (decisão de arquitetura: shard sempre por identidade de sessão;
capacidade integrada pendente)
Próxima ação: implementar sharding por Call-ID no worker de mídia e validar renegociação,
NAT e encerramento no benchmark integrado.

## Local do experimento

- Diretório: `rtp-fastpath/session-sharding`
