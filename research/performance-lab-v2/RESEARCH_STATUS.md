# RESEARCH_STATUS.md — Status do Luminor SBC Performance Lab 2.0

Data: 2026-12-25

## Estado geral

A primeira linha tecnológica (**Luminor Media Fast Path — High Performance RTP Dataplane**)
está em P1, com experimentos sintéticos concluídos e triagem do SBC real em execução.

## Concluído

- Auditoria do repositório (branches, worktrees, alterações locais).
- Congelamento da baseline em `55daf2c190dffe94be1d90b7129c36ad043c922e`.
- Criação da branch central `research/performance-lab-v2` (worktree
  `D:\Projetos\Luminor_SBC_Performance_Lab`).
- Criação da branch experimental `research/perf-rtp-fastpath` (worktree
  `D:\Projetos\Luminor_SBC_RTP_Lab`).
- Criação da estrutura do laboratório em `research/performance-lab-v2/`.
- Inventário do Ryzen (Ryzen 9 5950X, 16 núcleos / 32 threads, Zen 3, AVX2, SMT em pares
  consecutivos) e da Hostinger (4 vCPUs, EPYC 9355P, AVX2/AVX-512, steal 1-7%).
- Microbenchmarks: batching, filas, pools, hot/cold, sharding, io_uring, cópias.
- Profiling do SBC real: ~83% do custo do RTPengine no kernel (epoll_wait 44%,
  sendmsg 24%); IPC 0,31; branch-misses 12,6%.
- **Dona do `__mutex_lock_slowpath` identificada (2026-12-25)**: `perf record -g`
  (743.626 amostras, dentro da janela, rodada `bridge_c1000_w120_mutexcallers2` PASS)
  mostrou a cadeia `do_epoll_wait → mutex_lock → __mutex_lock_slowpath` (22,02% do
  processo; irmão `queued_write_lock_slowpath` 14,49%). Pela fonte do kernel 6.6
  (`fs/eventpoll.c`) o lock é o **`ep->mtx`** do epoll (em `ep_send_events`), tomado
  em um epoll único compartilhado por **32 threads `poller`** (default
  `num_cpu_cores(4)` = 32 no Ryzen; pinados em 4 CPUs). Contender (irmãos poller vs
  `epoll_ctl`) é hipótese não medida — ver `FP-A_SOURCE_ANALYSIS.md` §4.1/§5 e
  `results/profiling/mutex-callers/`.
- **Matriz EXP-EPOLL-001 concluída (2026-12-25)**: 30 rodadas (10 cenários × 3 repetições: Controle 32 threads/1 epoll, A 16/1, B 8/1, C 4/1, D 2/1, E 32/32, F 16/16, G 8/8, H 4/4, I 2/2), Bridge c1000, CAPS 10, janela 120 s; todas PASS (2252 chamadas criadas, 2252 bem-sucedidas, 0 falhas; ~1000 chamadas ativas); única perda de RTP estimada em f-r2 (1 pacote). Evidências em `benchmarks/capacity-cps10/results/profiling/expoll001/`.
- Benchmark integrado no SBC real: qualificações (Bridge/G.711/G.729), escada Bridge
  (c500/c1000/c2000/c2500) nas duas máquinas, CAPS 25.
- RC.2 recuperada e comparada (ABBA c100): Luminor ~3,1% menos CPU que Standard.
- MultiSocket RTP Benchmark (EXP-RTP-016): batching por socket sem ganho a 50 pps.
- Análise upstream mr12.5.1.31: io_uring e kernel module já existem; runtime sem liburing.
- Registro de limites do ambiente (profiling Linux nativo bloqueado no host; suporte
  via método "inside" a partir de 2026-12-25).

## Em andamento

- Leitura da arquitetura atual do SBC e dos benchmarks existentes.
- Definição dos experimentos EXP-RTP-001 a EXP-RTP-015 e do registro
  (`EXPERIMENT_REGISTRY.md`).

## Bloqueios conhecidos

- WSL2 sem distro Linux no host de desenvolvimento: profiling Linux nativo (perf,
  bpftrace, valgrind) continua indisponível no host; o método "inside" (container
  Linux com perf, usado em 2026-12-25) é o suporte disponível.
- XDP, AF_XDP, DPDK e eBPF: avaliar apenas se os experimentos anteriores demonstrarem
  gargalo de rede; caso contrário, classificar como BLOCKED/INCONCLUSIVE.
- Hostinger acessível via SSH; não há evidência de contagem de créditos de processamento.

## Próximo passo

Ver `NEXT_ACTION.md`.

## Checkpoints

| Data | Checkpoint | Commit | Próximo passo | Evidências |
| --- | --- | --- | --- | --- |
| 2026-12-22 | Auditoria do repositório, baseline congelada em `55daf2c`, branches e worktrees de pesquisa criados | baseline `55daf2c` | Concluir leitura da arquitetura e dos benchmarks | `INTEGRITY_AUDIT.md`, `BASELINE.md`, `BASELINE_MANIFEST.json` |
| 2026-12-22 | Estrutura do laboratório criada em `research/performance-lab-v2/` (AGENTS, MASTER_RESEARCH_PLAN, BASELINE, EXPERIMENT_REGISTRY, RESEARCH_REFERENCES, TEST_MATRIX, INTEGRITY_AUDIT, 15 experimentos EXP-RTP-001..015, diretórios profiling/mathematical-models/rtp-fastpath/tools/benchmarks/experiments/results/flamegraphs/reports/regression-tests/integration) | ver `BASELINE_MANIFEST.json` | Execução dos experimentos | 46 arquivos, 1211 linhas |
| 2026-12-22 | EXP-RTP-002: microbenchmark de batching de syscalls UDP no Ryzen (container Linux; 5 repetições × 7 lotes; 4 e 8 senders) | ver `rtp-fastpath/syscall-batching/RESULTS.md` | Lotes adaptativos (EXP-RTP-014) e benchmark integrado | CSVs em `results/syscall-batching/` |
| 2026-12-23 | FP-A (event loop RTPengine): A1 descartada (upstream), A3-config NEUTRAL, A2 INCONCLUSIVE (238,0/251,5 vs 261,0% de núcleo) | `23ce7b3`, `3154319` | 3-5 repetições pareadas A2/controle (Docker indisponível no host) | `FP-A_SOURCE_ANALYSIS.md`, `results/exploration/fa2_c1000*` |
| 2026-12-23 | FP-A2b na Hostinger c2000: 4 pares A/B (4 válidos), critério de redução ≥ 5% com IC95 inteiro abaixo de 0 atendido (delta médio −7,59%, IC95 [−11,31%, −3,87%], 4/4 a favor) | ver `FP-A_SOURCE_ANALYSIS.md` §3.6 | Repetição pareada com mais pares; adoção pendente da bancada Ryzen | `results/hostinger/fp-a2b-runs-c2000/` |
| 2026-12-24 | FP-A2b na Ryzen local (Docker, c1000, n=3): INCONCLUSIVE (delta médio −0,41%, IC95 [−2,62%, +1,79%]); 1 perda reversa estimada no par 1 do A2b | ver `FP-A_SOURCE_ANALYSIS.md` §3.7 | Mais repetições pareadas na bancada Ryzen; adoção permanece INCONCLUSIVE | `results/ryzen/fp-a2b-runs/` |
| 2026-12-24 | Re-teste do par 1 do A2b na Ryzen (`fa?-c1000-p1r2`): perda reversa não se reproduziu (PASS 0/0 nos dois lados) — confirmada como flaky; análise n=4 INCONCLUSIVE (delta médio −0,01%, IC95 [−1,73%, +1,70%]) | ver `results/ryzen/fp-a2b-runs/ANALYSIS.txt` | `perf record -g` para identificar o dono de `__mutex_lock_slowpath`; decidir A2b | `results/ryzen/fp-a2b-runs/` (par 4), `results/exploration/fa?-c1000-p1r2/` |
| 2026-12-25 | Dono de `__mutex_lock_slowpath` identificado: `ep->mtx` do epoll (`do_epoll_wait → ep_send_events`), disputado em um epoll único por 32 threads `poller` (4 CPUs); rwlock irmão `ep->lock` 14,61%; contender (pollers vs `epoll_ctl`) é hipótese não medida | ver `results/profiling/mutex-callers/README.md` | Discriminar o contendente: perfil com `--poller-per-thread` + contagem de `sys_enter_epoll_ctl`; depois decidir A2b | `results/profiling/mutex-callers/` (full-report.txt, mutex-subtree.txt), `PROFILING_RESULTS.md` §5 |


## Retomada Codex

Pesquisa em P1, com protocolo corrigido e matriz em execução serial no Ryzen. A recuperação encontrou 30 rodadas agrupadas com flags ignoradas pelo gerador. A nova qualificação confirmou quatro pollers e quatro epolls de mídia em execução. **Nenhum candidato homologado.** [Transferência](CODEX_HANDOVER.md) · [Estado persistente](EXECUTION_STATE.json)

