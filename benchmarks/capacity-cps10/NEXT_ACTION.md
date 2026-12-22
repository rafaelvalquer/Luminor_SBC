# Próxima ação (checkpoint persistente)

> Atualize este documento após cada rodada. Se a sessão for reiniciada, ler este arquivo + `BENCHMARK_STATUS.md` + `BENCHMARK_RESULTS.md` deve bastar para continuar.

**Atualizado em:** 2026-12-22 (UTC)

- **Último commit publicado:** `fb7541f` (Standard c500 Hostinger repetido) + consolidação da escada de transcoding.
- **Últimas rodadas concluídas:** Lightsail Luminor c150 r2 DEGRADED; Hostinger Standard c500 r2 PASS; Hostinger Luminor c500 PASS; Lightsail Standard c150 r2 DEGRADED.
- **Rodadas em andamento:** `hostinger/standard/c750/w60-explore1`.
- **Homologados (30 min, 3/3 repetições PASS, Hostinger):** Bridge c2000 (86,1% médio das 4 vCPUs), Standard c100 (19,2%) e Luminor c100 (18,3%).
- **Maior patamar PASS:** Ryzen Bridge 2500 em 300 s (97,5% das 4 CPUs); Hostinger Bridge 2500 em 60 s (99,1%); Lightsail Bridge 625 em 60 s (90,6%).
- **Primeiro patamar DEGRADED/FAIL:** Hostinger Bridge 2500 em 5 min (99,7%, SIP 7/5532); Lightsail Bridge 750 em 60 s (98,2%); Lightsail transcoding 200 FAIL nas duas engines.
- **Anomalia registrada:** stall do OpenSIPS (97,8% de um núcleo, timers ~34 min atrasados) na Lightsail Luminor 30 min r1; não reproduzido na r2 (1,5%).
- **Próximo teste exato:** concluir Hostinger Standard c750; depois Luminor c750 na Hostinger e consolidar as escadas de transcoding.
- **Comando reproduzível:** `scripts/hostinger_experiment.sh` / `scripts/lightsail_experiment.sh`; SIPp 3.7.9 em `D:\Projetos\Luminor_SIPp_Runtime\sipp-3.7.9` (sha256 `d903da29…`); RC.2 em `D:\Projetos\Luminor_RC2_Runtime` (Hostinger `/root/luminor-rc2`, Lightsail `/home/admin/luminor-rc2`).
- **Automação de continuidade:** plugin `@azumag/opencode-rate-limit-fallback@2.2.0` carregado; supervisor em `D:\Projetos\opencode-continuity` (config `config.luminor.json`, selftest PASS).
- **Bloqueios:** créditos/throttling AWS sem telemetria; Lightsail 2 vCPUs/939 MiB; Ryzen compartilhado.
- **Pendências:** pass-through sustentado, repetições dos DEGRADED/FAIL, gráficos/relatório finais.
- **Critérios de conclusão restantes:** seção 17 da missão de continuidade.
