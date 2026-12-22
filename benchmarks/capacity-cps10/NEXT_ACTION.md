# Próxima ação (checkpoint persistente)

> Atualize este documento após cada rodada. Se a sessão for reiniciada, ler este arquivo + `BENCHMARK_STATUS.md` + `BENCHMARK_RESULTS.md` deve bastar para continuar.

**Atualizado em:** 2026-12-22 (UTC)

- **Último commit publicado:** `4d48e0e` (Luminor c525 FAIL; fronteira de transcoding em ~500).
- **Últimas rodadas concluídas:** Standard c525 DEGRADED (RSS 1,27 GB); Luminor c525 FAIL (RSS 1,52 GB); health-check RC.2 corrigido e validado (Standard c50 PASS).
- **Rodada em andamento:** `hostinger/passthrough_g711/c1000/w1800-r1` (homologação comercial de 30 min).
- **Máquina atual:** Hostinger (SBC `0,1`, gerador `2,3`; 4 vCPUs EPYC 9355P sem SMT).
- **Homologados (30 min, 3/3 PASS):** Bridge c2000, Standard c100, Luminor c100 e G.711 c500.
- **Máximos estáveis (60 s):** Bridge 2500; G.711 1400; G.729 1500; Standard/Luminor 500 (525 já satura).
- **Primeiro patamar DEGRADED/FAIL:** Bridge 2500 em 5 min; G.711 1450; G.729 1750; Standard c525; Luminor c525; Bridge 3000.
- **Próximo teste exato:** concluir G.711 c1000 30 min r1; depois G.729 c1000 e Standard/Luminor c350 (30 min), e a campanha de CAPS variável.
- **Comando reproduzível:** `scripts/hostinger_experiment.sh`; SIPp 3.7.9 (`D:\Projetos\Luminor_SIPp_Runtime\sipp-3.7.9`, `d903da29…`); RC.2 (`D:\Projetos\Luminor_RC2_Runtime`; Hostinger `/root/luminor-rc2`).
- **Automação de continuidade:** plugin `@azumag/opencode-rate-limit-fallback@2.2.0` carregado; supervisor em `D:\Projetos\opencode-continuity` (selftest PASS).
- **Bloqueios:** 4 vCPUs dedicadas exigem gerador externo com rede qualificada (não validado); tráfego misto não é suportado pelo executor atual; 24 h depende do misto; créditos AWS sem telemetria (fora do foco Hostinger).
- **Pendências:** homologação comercial de G.711/G.729 em 1000, Standard/Luminor em 350, CAPS, misto e 24 h.
- **Critérios de conclusão restantes:** seção 27 da missão final da Hostinger.
