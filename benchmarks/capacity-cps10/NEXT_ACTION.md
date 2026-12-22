# Próxima ação (checkpoint persistente)

> Atualize este documento após cada rodada. Se a sessão for reiniciada, ler este arquivo + `BENCHMARK_STATUS.md` + `BENCHMARK_RESULTS.md` deve bastar para continuar.

**Atualizado em:** 2026-12-22 (UTC)

- **Último commit publicado:** `76c3f02` (G.729 c500 r4 DEGRADED; 2/4 PASS na Hostinger).
- **Últimas rodadas concluídas:** Hostinger G.729 c500 w1800 r4 DEGRADED; Hostinger G.711 c500 w1800 r3 PASS; Hostinger G.729 c500 w1800 r3 PASS; Hostinger G.711 c500 w1800 r1/r2 PASS.
- **Rodadas em andamento:** nenhuma.
- **Homologados (30 min, 3/3 repetições PASS, Hostinger):** Bridge c2000, Standard c100, Luminor c100 e Pass-through G.711 c500.
- **Quase homologado:** Pass-through G.729 c500 (r1 PASS, r2 FAIL por 1 pacote RTP, r3 PASS, r4 DEGRADED).
- **Maior patamar PASS:** Ryzen Bridge 2500 em 300 s (97,5% das 4 CPUs); Hostinger Bridge 2500 em 60 s (99,1%); Lightsail Bridge 625 em 60 s (90,6%).
- **Primeiro patamar DEGRADED/FAIL:** Hostinger Bridge 2500 em 5 min (99,7%, SIP 7/5532); Hostinger transcoding 750 FAIL; Lightsail Bridge 750 DEGRADED; Lightsail transcoding 200 FAIL.
- **Confundidor corrigido:** faixa de portas RTP do gerador ampliada (`4*C+4000`); as janelas longas da Lightsail passaram a completar sem o “stall” de OpenSIPS atribuído anteriormente ao SBC.
- **Próximo teste exato:** repetir G.729 c500 w1800 na Hostinger para obter 3 PASS limpos; depois sustentados de 30 min para Standard/Luminor na Lightsail.
- **Comando reproduzível:** `scripts/hostinger_experiment.sh` / `scripts/lightsail_experiment.sh`; SIPp 3.7.9 em `D:\Projetos\Luminor_SIPp_Runtime\sipp-3.7.9` (sha256 `d903da29…`); RC.2 em `D:\Projetos\Luminor_RC2_Runtime` (Hostinger `/root/luminor-rc2`, Lightsail `/home/admin/luminor-rc2`).
- **Automação de continuidade:** plugin `@azumag/opencode-rate-limit-fallback@2.2.0` carregado; supervisor em `D:\Projetos\opencode-continuity` (config `config.luminor.json`, selftest PASS).
- **Bloqueios:** créditos/throttling AWS sem telemetria; Lightsail 2 vCPUs/939 MiB; Ryzen compartilhado.
- **Pendências:** G.729 3/3, sustentados de transcoding na Lightsail, repetições dos DEGRADED/FAIL, gráficos/relatório finais.
- **Critérios de conclusão restantes:** seção 17 da missão de continuidade.
