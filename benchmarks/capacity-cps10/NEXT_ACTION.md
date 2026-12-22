# Próxima ação (checkpoint persistente)

> Atualize este documento após cada rodada. Se a sessão for reiniciada, ler este arquivo + `BENCHMARK_STATUS.md` + `BENCHMARK_RESULTS.md` deve bastar para continuar.

**Atualizado em:** 2026-12-22 (UTC)

- **Último commit publicado:** `eb3f397` (sustentado 30 min Bridge c500 PASS r2) + commits de G.729 remoto e relatório final.
- **Última rodada concluída:** `ryzen/bridge/c500/w1800-r2` — PASS (30 min, CAPS 10,0006, RTP sem perda).
- **Rodada em andamento:** `ryzen/bridge/c2500/w300-r1`; `hostinger/bridge/c500/w60-explore1`; `lightsail/bridge/c100/w60-explore1`.
- **Máquina atual:** Ryzen (Windows/Docker Desktop).
- **Modo atual:** Bridge PCMA.
- **Maior patamar PASS:** Bridge 2500 (60 s, exploratório) / 2000 (300 s, oficial, 1 rep) / 500 (30 min sustentado PASS).
- **Primeiro patamar FAIL:** Bridge 3000 (60 s exploratório; SBC 99,4% das 4 CPUs e falhas SIP).
- **Próximo teste exato:** concluir c2500/w300-r1; depois priorizar Hostinger e Lightsail conforme a nova missão. RC.2: rodada funcional Standard e Luminor local usando `D:\Projetos\Luminor_RC2_Runtime`.
- **Comando reproduzível (c2500 oficial):** ver `results/ryzen/bridge/c2500/w300-r1/profile.json` e o harness `scripts/local_experiment.sh` com SBC `16,18,20,22`, gerador `0,2,4,6,8,10,12,14,24,26,28,30`, janela 300 s.
- **Processos em andamento:** container Docker `luminor-sbc-lab:candidate-20261129` da rodada c2500.
- **Bloqueios:** créditos/throttling AWS sem telemetria (`AccessDeniedException`); Lightsail com 2 vCPUs/939 MiB; Ryzen compartilhado com outros containers (stall do OpenSIPS já observado). RC.2 recuperado e verificado (fora do Git).
- **Pendências:** SIPp com SIGSEGV/erros de epoll no teardown; escadas de capacidade Hostinger/Lightsail acima dos patamares exploratórios; transcoding Standard/Luminor nas VPS; homologação sustentada de 30 min com 3 repetições.
- **Critérios de conclusão restantes:** seção 17 da missão de continuidade (SIPp validado, RC.2 recuperado, 5 modos × 2 VPS, comparação Standard × Luminor, limites identificados, sustentados, relatórios e gráficos publicados).
