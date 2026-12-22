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
Resultados: PENDENTE
Ganho de CPU: PENDENTE
Ganho de capacidade: PENDENTE
Impacto na latência: PENDENTE
Impacto na qualidade: PENDENTE
Regressões: PENDENTE
Classificação: PENDING
Próxima ação: validar hash e distribuição; garantir associação correta entre as duas pernas de
cada chamada; fallback seguro.

## Local do experimento

- Diretório: `rtp-fastpath/session-sharding`
