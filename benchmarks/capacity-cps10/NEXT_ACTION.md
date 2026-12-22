# Próxima ação (checkpoint persistente)

> Atualize este documento após cada rodada. Se a sessão for reiniciada, ler este arquivo + `BENCHMARK_STATUS.md` + `BENCHMARK_RESULTS.md` deve bastar para continuar.

**Atualizado em:** 2026-12-22 (UTC)

- **Último commit publicado:** `c273eb9` (Luminor c600 FAIL e consolidação das escadas de pass-through).
- **Últimas rodadas concluídas:** Hostinger G.711 c1450 DEGRADED; G.729 c1500 PASS e c1750 DEGRADED; Standard c600 FAIL; Luminor c600 FAIL.
- **Rodadas em andamento:** nenhuma. A rodada Standard c550 abortou na partida (health-check do socket RC.2 não utilizado) e foi descartada sem `result.json`.
- **Máximos estáveis identificados (Hostinger, SBC 2 vCPUs):** G.711 1400; G.729 1500; transcoding Standard/Luminor 500 (600 FAIL nas duas, RSS ~1 GB).
- **Homologados (30 min, 3/3 PASS):** Hostinger Bridge c2000, Standard c100, Luminor c100 e G.711 c500.
- **Maior patamar PASS:** Ryzen Bridge 2500 (300 s, 97,5% das 4 CPUs); Hostinger G.729 1500 e Bridge 2500 (60 s).
- **Primeiro patamar DEGRADED/FAIL:** Hostinger G.711 1450 DEGRADED; G.729 1750 DEGRADED; transcoding 600 FAIL; Bridge 3000 FAIL.
- **Próximo teste exato:** corrigir o health-check RC.2 (iniciar as duas instâncias ou socket único), repetir Standard/Luminor 550 e concluir o ABBA em 600; depois homologar 5 min e 30 min no maior patamar estável de pass-through.
- **Comando reproduzível:** `scripts/hostinger_experiment.sh`; SIPp 3.7.9 em `D:\Projetos\Luminor_SIPp_Runtime\sipp-3.7.9` (`d903da29…`); RC.2 em `D:\Projetos\Luminor_RC2_Runtime` e `/root/luminor-rc2` na Hostinger.
- **Automação de continuidade:** plugin `@azumag/opencode-rate-limit-fallback@2.2.0` carregado; supervisor em `D:\Projetos\opencode-continuity` (selftest PASS).
- **Bloqueios:** créditos/throttling AWS sem telemetria; Lightsail 2 vCPUs/939 MiB; Ryzen compartilhado; SSH das VPS cai antes do fim das rodadas longas (usar observador ou `nohup`).
- **Pendências:** ABBA de transcoding, janelas de 5/30 min nos máximos de pass-through, cenário de 4 vCPUs com gerador externo (não validado), gráficos/relatório finais.
- **Critérios de conclusão restantes:** seção 19 da missão prioritária da Hostinger.
