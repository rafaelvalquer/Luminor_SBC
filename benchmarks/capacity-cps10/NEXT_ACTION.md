# Próxima ação (checkpoint persistente)

> Atualize este documento após cada rodada. Se a sessão for reiniciada, ler este arquivo + `BENCHMARK_STATUS.md` + `BENCHMARK_RESULTS.md` deve bastar para continuar.

**Atualizado em:** 2026-12-22 (UTC)

- **Último commit publicado:** `7fac716` (Standard c100 3/3 na Hostinger e 30 min válido na Lightsail).
- **Últimas rodadas concluídas:** `hostinger/standard/c100/w1800-r3` PASS; `lightsail/standard/c100/w1800-r1` DEGRADED (SBC válido, OpenSIPS 1,5%, SIPp rc=1).
- **Rodadas em andamento:** `lightsail/luminor/c100/w1800-r2` (repetição do stall do OpenSIPS) e `hostinger/luminor/c100/w1800-r1`.
- **Máquina atual:** Hostinger e Lightsail.
- **Modo atual:** transcoding G.711↔G.729 (Luminor RC.2).
- **Homologados (Nível C, 30 min, 3/3):** Hostinger Bridge c2000 e Hostinger Standard c100.
- **Maior patamar PASS:** Ryzen Bridge 2500 em 300 s (97,5% das 4 CPUs); Hostinger Bridge 2500 em 60 s (99,1%); Lightsail Bridge 625 em 60 s (90,6%).
- **Primeiro patamar DEGRADED/FAIL:** Hostinger Bridge 2500 em 5 min (99,7%, SIP 7/5532); Lightsail Bridge 750 em 60 s (98,2%); Lightsail transcoding c250 FAIL nas duas engines.
- **Próximo teste exato:** concluir os dois sustentados de Luminor; depois sustentados de pass-through (G.711/G.729) e repetições do que falhar.
- **Comando reproduzível:** `scripts/hostinger_experiment.sh` / `scripts/lightsail_experiment.sh`; SIPp 3.7.9 em `D:\Projetos\Luminor_SIPp_Runtime\sipp-3.7.9` (sha256 `d903da29…`); RC.2 em `D:\Projetos\Luminor_RC2_Runtime` (Hostinger `/root/luminor-rc2`, Lightsail `/home/admin/luminor-rc2`).
- **Automação de continuidade:** plugin `@azumag/opencode-rate-limit-fallback@2.2.0` carregado; supervisor em `D:\Projetos\opencode-continuity` (config `config.luminor.json`, selftest PASS).
- **Processos em andamento:** dois SSH de rodada (30 min cada).
- **Bloqueios:** créditos/throttling AWS sem telemetria; Lightsail 2 vCPUs/939 MiB; Ryzen compartilhado.
- **Pendências:** sustentados de pass-through, repetições dos DEGRADED/FAIL, atualização final dos gráficos/relatório.
- **Critérios de conclusão restantes:** seção 17 da missão de continuidade.
