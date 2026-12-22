# Estabilidade de 24 horas — Hostinger

**NÃO EXECUTADA / NÃO HOMOLOGADA.**

Motivo: depende do cenário de tráfego misto validado (`HOSTINGER_MIXED_TRAFFIC_REPORT.md`), que ainda não é suportado pelo executor de benchmark. Não há janela de 24 h registrada nesta campanha.

## O que já existe como base
- Sustentados de 30 min com 3/3 repetições PASS na Hostinger: Bridge c2000, Standard c100, Luminor c100 e G.711 c500.
- Mecanismo de execução persistente e observador independente validado parcialmente (SSH caiu em rodadas longas e o processo remoto continuou).
- Plugin de fallback e supervisor de continuidade instalados (`D:\Projetos\opencode-continuity`).

## Critério para executar
1. Tráfego misto implementado e validado em 5 min.
2. Cenário equilibrado aprovado.
3. Carga de 70–80% da capacidade comercial validada.
4. Execução com observador independente, logs e checkpoint.
5. Relatório com CPU média/p95/máxima, steal, RSS e crescimento, descritores, sessões, latência, jitter, perda RTP, unidirecionais, reinícios e residuais.

Se a janela não for completada, registrar o tempo sustentado e a causa. Nenhuma aprovação de 24 h é declarada sem a janela completa.
