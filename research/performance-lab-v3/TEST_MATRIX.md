# Matriz de verificação 3.0

| Caso | Estado | Evidência |
| --- | --- | --- |
| P0.1 argumentos | Unidades e canário PASS | Canário 3.0 Ryzen confirmou quatro pollers, quatro epolls e 380/380 chamadas. |
| P0.2 replay | PASS diagnóstico | Três estimativas reproduzidas; A2b INCONCLUSIVE. |
| P0.3 atribuição e memória | Unidades PASS | PID reciclado, descendentes e cgroup cobertos em fixtures. |
| P0.4 RTP | PASS amostral | O replay de oito amostras verificou os pares PCMA e separou lacunas interiores, pacotes fora do trecho pareado e SSRCs sem pares. Continuidade integral pendente. [Resultados](capacity/README.md#auditoria-pcma-dos-trechos-capturados) |
| P0.5 classificação | Unidade PASS | Configuração, gerador, ambiente e medição têm estados distintos. |
| P1.1 | Triagem concluída, F NO_CONFIRMED_GAIN | 30/30 na triagem. G teve 1/6 pares elegíveis e +17,358% de CPU nesse par. F teve 6/6 pares elegíveis no WSL2 com média de −2,40% e IC95% [−33,51%, +28,71%]. [F](results/EXP-EPOLL-001-RYZEN.md#resultado-dos-seis-pares) · [G](results/P1-EPOLL-ABBA-G.md) |
| P1.2–P1.3 | Observador funcional, sobrecarga INCONCLUSIVE | Bloco c128 com 4/4 rodadas elegíveis a 128 eventos, cobertura de 32 pollers e 1.920 chamadas e DELETEs NG. Deltas de CPU de +7,06% e −5,16%, com deriva de +8,18% entre controles. A triagem c128 passou nos cinco tamanhos com 2.880 chamadas e DELETEs nos braços instrumentados. Somente o limite de 16 foi atingido. Em c1000, 16 e 128 tiveram 33.056 e dois lotes cheios, respectivamente, com 1.652 encerramentos por braço. Primeiro bloco sem observador elegível, média de CPU −7,55%, p99 RTP +1,502 ms no par inverso e variação de −5,53% entre controles. Faltam dois blocos para confirmação. Windows reporta dois domínios L3, e o WSL2 expõe um. Afinidade física e capacidade pendentes. [Observador](profiling/epoll-observer/README.md) |
| P2 c350 | Hipótese de inversão, mitigação INCONCLUSIVE | Dois perfis confirmam espera B2BL/B2BE durante stall. O ABBA recovery teve 1/3 blocos elegíveis. |
| P2 reconciliação NG | Fixture no fio PASS | Duas provas WSL2 com um DELETE direcionado por rodada, replay idempotente e 160 pacotes PCMA íntegros da sobrevivente. BYEs reais e comportamento sob carga pendentes. [Prova](multi-instance/NG_DEFERRED_CLEANUP_WIRE.md) |
| P3 kernel | Prova funcional PASS | PCMA, PCMU e G.729 em tabelas 43/44 e RTCP bidirecional em fio. Reoferta PCMA comprovou kernel → userspace → kernel. Capacidade e AUTO de produção pendentes. |
| P4 | Bridge funcional PASS | 1×4, 2×2 e 4×1 passaram com quatro diálogos e o mesmo perfil. Após o primeiro DELETE confirmado, cada braço preservou pelo menos 2.398 pares PCMA nas seis direções sobreviventes, inclusive chamadas no mesmo daemon. Controles 403/404 e teardown passaram. Capacidade pendente. [Prova](results/P4-BRIDGE-DUAL.md) |
| P5 | Fixtures e canário Linux PASS | Dez testes e quatro grupos de contadores comparados em netns isolada. Enlace externo e métricas de NIC pendentes. |
| P6 | Fixtures PASS | Protótipo corrigido, integridade por sessão e perna validada. Comparação UDP e teste integrado pendentes. |
| P7 | REJECTED para c500 testado | Canário funcional com rings. c500 abortou duas vezes na fila de submissão; 0/3 blocos elegíveis. |
| P8 | ABI e accounting PASS, coortes históricas auditadas | 32 ensaios PCMA/PCMU por direção. Todos passaram a c10/c14 e excederam o gate SIP interno a c15/c25. Ryzen 3.0 passou 8/8 coortes c10, p99 SIP interno 1,446–1,941 ms. Hostinger 3.0 pendente. |
| P9.1 | Chegadas medidas | 12 amostras íntegras analisadas. A comparação causal das fases da carga segue pendente. |
| P10 | c1000 PASS exploratório, c1250 FAIL na drenagem | c1000 com 1.652/1.652 e 10 CAPS. Replay c1250 confirmou BYE/200 nas duas pernas dos 674 diálogos sem DELETE recebido na falha. A repetição instrumentada recebeu os 1.902 deletes. c1125 inválido para comparação. [Fronteira Bridge](capacity/README.md) |
| P10 c16 WSL2 | Capturas SIP/NG válidas, GENERATOR_LIMITED | 46/46 chamadas e deletes em cada configuração, zero resíduos e zero descartes. Reserva agregada em 99,998% no compartilhado e processo SIPp em 100,999% de uma CPU no split. [Canário](capacity/README.md#janela-de-desativação-e-preparo-da-captura) |
| P10 c16 WSL2 `-nostdin` | PASS funcional e CPU no canário | Direto e Bridge 46/46 com maior SIPp em 1,750% de uma CPU. Bridge com 46 deletes respondidos e zero resíduos. [Diagnóstico](capacity/README.md#entrada-interativa-do-sipp-no-wsl2) |
| P10 c128 WSL2 `-nostdin` | PASS diagnóstico | Direto e Bridge 380/380 a 10 CAPS. Bridge com zero resíduos e p99 RTP interno de 0,287/0,283 ms na amostra. c1250 e capacidade pendentes. [Prova](capacity/README.md#c128-com-captura-simultânea-no-wsl2) |
| P10 c1250 WSL2 `-nostdin` | Dois PASS exploratórios Bridge | 1.902/1.902 a 10 CAPS, 1.902 DELETEs e zero resíduos em cada rodada. P99 SIP até 7,530 ms e RTP interno até 2,092 ms nas amostras. CPU do RTPengine variou 24,76% com a mesma configuração. [Prova](capacity/README.md#diagnóstico-c1250-no-wsl2) |
| RC.1 | Pendente | Ver os critérios em ../performance-lab-v2/COMPLETION_CRITERIA.md. |
