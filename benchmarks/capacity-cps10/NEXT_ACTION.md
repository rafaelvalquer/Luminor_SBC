# Próxima ação (checkpoint persistente)

> Atualize este documento após cada rodada. Se a sessão for reiniciada, ler este arquivo + `BENCHMARK_STATUS.md` + `BENCHMARK_RESULTS.md` deve bastar para continuar.

**Atualizado em:** 2026-12-22 (UTC)

- **Último commit publicado:** `a120cc4` (Hostinger c2000 janela 300 s PASS).
- **Última rodada concluída:** `hostinger/bridge/c2000/w300-r1` PASS (91,5% das 4 vCPUs, setup p99 137,9 ms, RTP sem perda); `lightsail/bridge/c500/w300-r1` PASS (73,2% das 2 vCPUs); `lightsail/bridge/c625/w300-r1` DEGRADED (90,9% das 2 vCPUs, setup p99 383 ms).
- **Rodada em andamento:** `hostinger/bridge/c2500/w300-r1` (janela oficial de 5 min).
- **Máquina atual:** Hostinger (janela oficial), com Lightsail já consolidada.
- **Modo atual:** Bridge PCMA.
- **Maior patamar PASS:** Ryzen Bridge 2500 (oficial 300 s, 97,5% das 4 CPUs) e sustentado de 30 min em c500 PASS (r2). Hostinger 2000 em 5 min (91,5%). Lightsail 500 em 5 min (73,2%).
- **Primeiro patamar DEGRADED/FAIL:** Hostinger c3000 FAIL (98,7% + SIP 263/3612); Lightsail c750 DEGRADED (98,2%).
- **Próximo teste exato:** concluir `hostinger/bridge/c2500/w300-r1`; depois executar a janela oficial de 30 min (Nível C) no maior patamar estável da Hostinger e repetir nas VPS conforme capacidade.
- **Comando reproduzível:** `scripts/hostinger_experiment.sh` / `scripts/lightsail_experiment.sh`; SIPp 3.7.9 em `D:\Projetos\Luminor_SIPp_Runtime\sipp-3.7.9` (sha256 `d903da29…`); RC.2 em `D:\Projetos\Luminor_RC2_Runtime`.
- **Processos em andamento:** SSH de rodada Hostinger c2500 w300.
- **Bloqueios:** créditos/throttling AWS sem telemetria; Lightsail 2 vCPUs/939 MiB; Ryzen compartilhado.
- **Pendências:** sustentados de 30 min com 3 repetições, repetições dos patamares oficiais das VPS, atualização final dos gráficos/relatório.
- **Critérios de conclusão restantes:** seção 17 da missão de continuidade.
