# Matriz de verificação 3.0

| Caso | Estado | Evidência |
| --- | --- | --- |
| P0.1 argumentos | Unidades PASS | Canário 3.0 na fila. O piloto anterior confirmou quatro pollers e quatro epolls. |
| P0.2 replay | PASS diagnóstico | Três estimativas reproduzidas; A2b INCONCLUSIVE. |
| P0.3 atribuição e memória | Unidades PASS | PID reciclado, descendentes e cgroup cobertos em fixtures. |
| P0.4 RTP | PASS amostral | Piloto com 25.209 pares PCMA de payload idêntico. Continuidade integral pendente. |
| P0.5 classificação | Unidade PASS | Configuração, gerador, ambiente e medição têm estados distintos. |
| P1.1 | Em execução | Primeiro controle e cinco configurações elegíveis no checkpoint. |
| P1.2–P1.3 | Pendente | Perf, tamanho de poller e afinidade dependem da triagem. |
| P2 c350 | FAIL de carga, causa em investigação | Repetição Luminor c350 concluiu 388/1.002 chamadas e deixou 351 sessões NG. Nova coleta passiva iniciada após corrigir pacote do observador. |
| P3 kernel | Fila em execução | Guest Debian previsto após a matriz, runtime Hostinger sem módulo. |
| P4–P6 | Pendente | Duas instâncias e escala histórica recuperadas. Protótipo sob revisão. |
| P7 | REJECTED para c500 testado | Canário funcional com rings. c500 abortou duas vezes na fila de submissão; 0/3 blocos elegíveis. |
| P8 | ABI e accounting PASS | Ambas as bibliotecas mapeadas no SBC e contadores por direção PCMA ↔ G.729. PCMU e áudio integral pendentes. |
| RC.1 | Pendente | Ver os critérios em ../performance-lab-v2/COMPLETION_CRITERIA.md. |
