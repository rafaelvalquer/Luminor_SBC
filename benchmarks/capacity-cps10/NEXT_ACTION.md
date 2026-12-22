# Próxima ação (checkpoint persistente)

> Atualize este documento após cada rodada. Se a sessão for reiniciada, ler este arquivo + `BENCHMARK_STATUS.md` + `BENCHMARK_RESULTS.md` deve bastar para continuar.

**Atualizado em:** 2026-12-22 (UTC)

- **Último commit publicado:** `7b78cc3` (Hostinger Bridge c2000 homologado 30 min com 3/3 PASS) + `41239e6` (Lightsail G.729 c500 PASS).
- **Última rodada concluída:** `hostinger/bridge/c2000/w1800-r3` PASS; `lightsail/passthrough_g729/c500/w60-explore1` PASS.
- **Rodadas em andamento:** `hostinger/standard/c100/w1800-r1` (30 min, Standard RC.2) e `lightsail/luminor/c100/w1800-r1` (30 min, Luminor RC.2).
- **Máquina atual:** Hostinger e Lightsail.
- **Modo atual:** transcoding G.711↔G.729 (Standard na Hostinger, Luminor na Lightsail).
- **Maior patamar homologado:** Hostinger Bridge c2000 em 30 min, 3/3 repetições PASS (CAPS 10, RTP sem perda, 86,1% médio das 4 vCPUs, 308 MB de RSS médio).
- **Maior patamar PASS:** Ryzen Bridge 2500 em 300 s (97,5% das 4 CPUs); Hostinger Bridge 2500 em 60 s (99,1%); Lightsail Bridge 625 em 60 s (90,6%).
- **Primeiro patamar DEGRADED/FAIL:** Hostinger Bridge 2500 em 5 min (99,7%, SIP 7/5532); Lightsail Bridge 750 em 60 s (98,2%); Lightsail transcoding c250 FAIL nas duas engines.
- **Próximo teste exato:** concluir os dois sustentados de transcoding; se PASS, repetir para 3 repetições; se FAIL, reduzir a concorrência e repetir. Depois executar sustentados de pass-through.
- **Comando reproduzível:** `scripts/hostinger_experiment.sh` / `scripts/lightsail_experiment.sh`; SIPp 3.7.9 em `D:\Projetos\Luminor_SIPp_Runtime\sipp-3.7.9` (sha256 `d903da29…`); RC.2 em `D:\Projetos\Luminor_RC2_Runtime` (Hostinger `/root/luminor-rc2`, Lightsail `/home/admin/luminor-rc2`).
- **Automação de continuidade:** plugin `@azumag/opencode-rate-limit-fallback@2.2.0` carregado; supervisor em `D:\Projetos\opencode-continuity` (config `config.luminor.json`, selftest PASS).
- **Processos em andamento:** dois SSH de rodada (30 min cada).
- **Bloqueios:** créditos/throttling AWS sem telemetria; Lightsail 2 vCPUs/939 MiB; Ryzen compartilhado.
- **Pendências:** sustentados de pass-through e transcoding com 3 repetições, patamares oficiais restantes das VPS, atualização final dos gráficos/relatório.
- **Critérios de conclusão restantes:** seção 17 da missão de continuidade.
