# Matriz de verificação 3.0

| Caso | Estado | Evidência |
| --- | --- | --- |
| P0.1 argumentos | Unidades PASS | Canário 3.0 na fila. O piloto anterior confirmou quatro pollers e quatro epolls. |
| P0.2 replay | PASS diagnóstico | Três estimativas reproduzidas; A2b INCONCLUSIVE. |
| P0.3 atribuição e memória | Unidades PASS | PID reciclado, descendentes e cgroup cobertos em fixtures. |
| P0.4 RTP | PASS amostral | Piloto com 25.209 pares PCMA de payload idêntico. Continuidade integral pendente. |
| P0.5 classificação | Unidade PASS | Configuração, gerador, ambiente e medição têm estados distintos. |
| P1.1 | Em execução | Dois blocos completos, 20/20 rodadas elegíveis. Terceiro bloco em execução. |
| P1.2–P1.3 | Pendente | Perf, tamanho de poller e afinidade dependem da triagem. |
| P2 c350 | Stall intermitente, causa em investigação | 388/1.002 e 351 NG na primeira rodada. Reteste 1.002/1.002 e zero NG, cinco coletas passivas e cauda RTP acima de 5 ms. Série por identidades iniciada. |
| P3 kernel | Fila em execução | Guest Debian previsto após a matriz, runtime Hostinger sem módulo. |
| P4 | Planejamento e fixtures PASS | Orçamento de CPUs e portas disjuntos. Affinity no ciclo SIP ainda exige prova integrada. |
| P5 | Fixtures PASS | 10 testes de contadores por interface/netns e CPU, com resets e mudanças de escopo. Enlace externo e métricas de NIC pendentes. |
| P6 | Fixtures PASS | Protótipo corrigido, integridade por sessão e perna validada. Comparação UDP e teste integrado pendentes. |
| P7 | REJECTED para c500 testado | Canário funcional com rings. c500 abortou duas vezes na fila de submissão; 0/3 blocos elegíveis. |
| P8 | ABI e accounting PASS | Ambas as bibliotecas mapeadas no SBC e contadores por direção PCMA ↔ G.729. PCMU e áudio integral pendentes. |
| RC.1 | Pendente | Ver os critérios em ../performance-lab-v2/COMPLETION_CRITERIA.md. |
