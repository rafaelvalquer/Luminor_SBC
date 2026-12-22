# Tráfego misto e estabilidade de 24 h — Hostinger

## 1. Tráfego misto

**NÃO EXECUTADO.** O executor atual (`generator/experiment.py`) monta cenários SIPp para **um modo por rodada** (Bridge, pass-through G.711, pass-through G.729, Standard ou Luminor), com um par UAC/UAS por shard. Os cenários mistos ponderados da missão exigem vários tipos de chamada simultâneos na mesma janela e um analisador capaz de separá-los por perna.

Para executar sem alterar o produto seria necessário implementar no benchmark:
1. geração de múltiplos cenários UAC (um por modo) no mesmo run;
2. distribuição de CAPS entre eles;
3. identificação por Call-ID/perna para atribuir falhas e RTP a cada classe;
4. métricas por classe no sumarizador.

Isso é uma evolução do gerador de benchmark, permitida, mas não implementada nesta campanha. Nenhum cenário misto foi medido; nenhuma extrapolação é apresentada.

## 2. Estabilidade de 24 h

**NÃO EXECUTADA.** Depende do tráfego misto validado. O mecanismo previsto já existe parcialmente:
- execução persistente no host remoto com logs;
- observador independente (usado nesta campanha quando o SSH caiu);
- checkpoint em `NEXT_ACTION.md` e no `rate-limit-fallback`/supervisor de continuidade.

Método planejado: cenário equilibrado aprovado com 70–80% da capacidade comercial validada, janela de 24 h, coleta de CPU média/p95/máxima, steal, RSS e crescimento, descritores, sessões SIP/RTP, latência, jitter, perda RTP, chamadas unidirecionais, reinícios e residuais. Em caso de falha, registrar o tempo efetivamente sustentado e a causa, sem declarar aprovação.

## 3. Sustentados de 30 min já executados (base para o 24 h)

- Bridge c2000 na Hostinger: 3/3 PASS (86,1% médio das 4 vCPUs).
- G.711 c500: 3/3 PASS (31,1%).
- Standard c100 e Luminor c100: 3/3 PASS cada (19,2% / 18,3%).
- Lightsail c500: janelas de 30 min DEGRADED (SIPp `rc=1`), com métricas do SBC válidas.
