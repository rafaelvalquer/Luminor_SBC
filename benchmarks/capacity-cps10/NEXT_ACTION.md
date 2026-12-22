# Próxima ação (checkpoint persistente)

> Atualize este documento após cada rodada. Se a sessão for reiniciada, ler este arquivo + `BENCHMARK_STATUS.md` + `BENCHMARK_RESULTS.md` deve bastar para continuar.

**Atualizado em:** 2026-12-22 (UTC)

- **Último commit publicado:** `cecc6a1` (Lightsail Bridge c400/c500 PASS).
- **Última rodada concluída:** `lightsail/bridge/c500/w60-explore1` PASS; `hostinger/bridge/c1500/w60-explore1` DEGRADED (SIGSEGV do SIPp 3.7.3 no teardown, métricas válidas).
- **Rodadas em andamento:** `hostinger/bridge/c2000/w60-explore1` (já com SIPp 3.7.9); `lightsail/bridge/c750/w60-explore1` (SIPp 3.7.3 até a troca).
- **Máquina atual:** Hostinger e Lightsail (prioridade da missão).
- **Modo atual:** Bridge PCMA.
- **Maior patamar PASS:** Ryzen Bridge 2500 (oficial 300 s, PASS com 97,5% das 4 CPUs). Hostinger Bridge 1250 (c1500 DEGRADED). Lightsail Bridge 500.
- **Primeiro patamar FAIL:** Ryzen Bridge 3000 (SBC 99,4% das 4 CPUs e falhas SIP).
- **Próximo teste exato:** ao concluir c2000 na Hostinger, rodar RC.2 Standard c50 (`--rc2-lib /root/luminor-rc2/reference/lib/libbcg729.so.0`) e Luminor c50 (`/root/luminor-rc2/optimized/...`). Na Lightsail, ao concluir c750, trocar o SIPp do bundle para 3.7.9 e continuar a escada até o limite, depois RC.2 (`/home/admin/luminor-rc2/...`).
- **Comando reproduzível:** `scripts/hostinger_experiment.sh` / `scripts/lightsail_experiment.sh`; SIPp 3.7.9 em `D:\Projetos\Luminor_SIPp_Runtime\sipp-3.7.9` (sha256 `d903da29…`); RC.2 em `D:\Projetos\Luminor_RC2_Runtime`.
- **Processos em andamento:** dois SSH de rodada (Hostinger c2000, Lightsail c750).
- **Bloqueios:** créditos/throttling AWS sem telemetria; Lightsail 2 vCPUs/939 MiB; Ryzen compartilhado.
- **Pendências:** escada até o limite nas VPS; transcoding nas VPS; sustentados de 30 min com 3 repetições; atualizar gráficos e relatório.
- **Critérios de conclusão restantes:** seção 17 da missão de continuidade.
