# Matriz de verificação 3.0

| Caso | Estado | Evidência |
| --- | --- | --- |
| P0.1 argumentos | Unidades e canário PASS | Canário 3.0 Ryzen confirmou quatro pollers, quatro epolls e 380/380 chamadas. |
| P0.2 replay | PASS diagnóstico | Três estimativas reproduzidas; A2b INCONCLUSIVE. |
| P0.3 atribuição e memória | Unidades PASS | PID reciclado, descendentes e cgroup cobertos em fixtures. |
| P0.4 RTP | PASS amostral | Piloto com 25.209 pares PCMA de payload idêntico. Continuidade integral pendente. |
| P0.5 classificação | Unidade PASS | Configuração, gerador, ambiente e medição têm estados distintos. |
| P1.1 | Triagem concluída | 30/30 rodadas elegíveis para CPU. G, 8 pollers e 8 epolls, −10,28% na triagem e p99 RTP até 1,264 ms. ABBA pendente. |
| P1.2–P1.3 | Pendente | Perf, tamanho de poller e afinidade dependem da triagem. |
| P2 c350 | Hipótese de inversão de locks | Série verificada em PCAP. O perfil simbolizado durante o stall mostra espera por locks B2BL e B2BE em dois workers. Comparação recovery em execução. |
| P3 kernel | Prova funcional PASS | PCMA, PCMU e G.729 em tabelas 43/44 e RTCP bidirecional em fio. Teardown completo. Capacidade e híbrido pendentes. |
| P4 | Planejamento e fixtures PASS | Orçamento de CPUs e portas disjuntos. Affinity no ciclo SIP ainda exige prova integrada. |
| P5 | Fixtures e canário Linux PASS | Dez testes e quatro grupos de contadores comparados em netns isolada. Enlace externo e métricas de NIC pendentes. |
| P6 | Fixtures PASS | Protótipo corrigido, integridade por sessão e perna validada. Comparação UDP e teste integrado pendentes. |
| P7 | REJECTED para c500 testado | Canário funcional com rings. c500 abortou duas vezes na fila de submissão; 0/3 blocos elegíveis. |
| P8 | ABI e accounting PASS | Ambas as bibliotecas mapeadas no SBC e contadores por direção PCMA ↔ G.729. PCMU e áudio integral pendentes. |
| RC.1 | Pendente | Ver os critérios em ../performance-lab-v2/COMPLETION_CRITERIA.md. |
