# Próxima ação (checkpoint persistente)

> Atualize este documento após cada rodada. Se a sessão for reiniciada, ler este arquivo + `BENCHMARK_STATUS.md` + `BENCHMARK_RESULTS.md` deve bastar para continuar.

**Atualizado em:** 2026-12-22 (UTC)

- **Último commit publicado:** `171337e` (checkpoint; antes `878ee86`: RC2 recuperado, revisão do teardown do SIPp, Hostinger c250 e Lightsail c75).
- **Última rodada concluída:** `hostinger/bridge/c250/w60-explore1` PASS; `lightsail/bridge/c75/w60-explore1` PASS.
- **Rodadas em andamento:** `ryzen/bridge/c2500/w300-r1` (oficial 300 s); `hostinger/bridge/c500/w60-explore1`; `lightsail/bridge/c100/w60-explore1`.
- **Máquina atual:** Hostinger e Lightsail (prioridade da missão), com Ryzen apenas na rodada já iniciada.
- **Modo atual:** Bridge PCMA.
- **Maior patamar PASS:** Ryzen Bridge 2500 (60 s) / 2000 (300 s oficial, 1 rep) / 500 (30 min sustentado PASS). Hostinger Bridge 250. Lightsail Bridge 75.
- **Primeiro patamar FAIL:** Bridge 3000 no Ryzen (SBC 99,4% das 4 CPUs e falhas SIP).
- **Próximo teste exato:** ao concluir c500 na Hostinger, testar c750; ao concluir c100 na Lightsail, testar c150. Depois executar RC.2 Standard e Luminor nas VPS com `--rc2-lib`.
- **Comando reproduzível:** `scripts/hostinger_experiment.sh` e `scripts/lightsail_experiment.sh` (ver `BENCHMARK_INFRASTRUCTURE.md`), SBC `0,1` (Hostinger) / `0` (Lightsail), gerador nas CPUs restantes.
- **Processos em andamento:** três containers/SSH de rodada (um por máquina).
- **Bloqueios:** créditos/throttling AWS sem telemetria (`AnswerDetails`); Lightsail 2 vCPUs/939 MiB; Ryzen compartilhado com outros containers. RC.2 recuperado em `D:\Projetos\Luminor_RC2_Runtime` e copiado para Hostinger (`/root/luminor-rc2`) e Lightsail (`/home/admin/luminor-rc2`), hashes verificados.
- **Pendências:** SIGSEGV/erros de epoll do SIPp (mitigados por classificação DEGRADED, causa raiz ainda observável); escadas acima dos patamares atuais; transcoding nas VPS; sustentados de 30 min com 3 repetições.
- **Critérios de conclusão restantes:** seção 17 da missão de continuidade.
