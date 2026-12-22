# Próxima ação (checkpoint persistente)

> Atualize este documento após cada rodada. Se a sessão for reiniciada, ler este arquivo + `BENCHMARK_STATUS.md` + `BENCHMARK_RESULTS.md` deve bastar para continuar.

**Atualizado em:** 2026-12-22 (UTC)

- **Último commit publicado:** `d944e4a` (Hostinger c2500 em 5 min FAIL por saturação do SBC) + `5912842` (checkpoint).
- **Última rodada concluída:** `hostinger/bridge/c2500/w300-r1` FAIL (SBC 99,7% das 4 vCPUs, SIP 7/5532).
- **Rodadas em andamento:** `hostinger/bridge/c2000/w1800-r1` e `lightsail/bridge/c500/w1800-r1` (homologação sustentada de 30 min).
- **Máquina atual:** Hostinger e Lightsail.
- **Modo atual:** Bridge PCMA.
- **Maior patamar PASS:** Ryzen Bridge 2500 (300 s, 97,5% das 4 CPUs) e 30 min sustentado em c500 (r2). Hostinger 2000 em 5 min (91,5%). Lightsail 500 em 5 min (73,2%).
- **Primeiro patamar DEGRADED/FAIL:** Hostinger c2500 em 5 min (99,7%, SIP 7/5532); Lightsail c750 DEGRADED em 60 s (98,2%).
- **Próximo teste exato:** concluir os dois sustentados de 30 min; se PASS, registrar como Nível C r1 e repetir para 3 repetições; se FAIL, reduzir a concorrência e repetir.
- **Comando reproduzível:** `scripts/hostinger_experiment.sh` / `scripts/lightsail_experiment.sh`; SIPp 3.7.9 em `D:\Projetos\Luminor_SIPp_Runtime\sipp-3.7.9` (sha256 `d903da29…`); RC.2 em `D:\Projetos\Luminor_RC2_Runtime`.
- **Automação de continuidade:** plugin `@azumag/opencode-rate-limit-fallback@2.2.0` carregado no OpenCode; supervisor reutilizável em `D:\Projetos\opencode-continuity` (config `config.luminor.json`, selftest PASS).
- **Processos em andamento:** dois SSH de rodada (Hostinger e Lightsail, 30 min).
- **Bloqueios:** créditos/throttling AWS sem telemetria; Lightsail 2 vCPUs/939 MiB; Ryzen compartilhado.
- **Pendências:** 3 repetições dos sustentados, repetições dos patamares das VPS, atualização final dos gráficos/relatório.
- **Critérios de conclusão restantes:** seção 17 da missão de continuidade.
