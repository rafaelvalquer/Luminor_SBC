# PROFILING_RESULTS.md — Profiling do SBC real (2026-12-22)

Ambiente: container `sbcprof` (`luminor-sbc-lab:candidate-20261129` + `/assets`),
Bridge, 1.000 chamadas, janela de 120 s, 4 vCPUs no SBC (16,18,20,22), CAPS 10.
Ferramenta: `perf` (imagem `luminor-transcoding-lab:debian13`) em container anexado ao
namespace de PID do SBC (`--pid=container:sbcprof`, `--cap-add SYS_ADMIN --cap-add SYSLOG`).
Kernel: WSL2 `6.6.87.2-microsoft-standard-WSL2`. Host compartilhado.

## 1. Contadores PMU (perf stat, 10 s, processo rtpengine)

| Contador | Valor |
| --- | ---: |
| cycles | 64.792.982.469 |
| instructions | 20.031.825.267 |
| IPC | **0,31** |
| branches | 4.797.430.591 |
| branch-misses | 604.509.449 (**12,60%**) |
| cache-references | 1.992.494.398 |
| cache-misses | 417.460.368 (**20,95%**) |
| L1-dcache-load-misses | 330.429.690 |
| LLC-load-misses | não suportado (virtualização) |
| dTLB-load-misses | 13.846.814 |

## 2. Hotspots no contexto do processo rtpengine (perf top, símbolos de kernel)

| Amostra | Símbolo |
| ---: | --- |
| 80,6% | `entry_SYSCALL_64_after_hwframe` (entrada de syscall) |
| 44,0% | `__x64_sys_epoll_wait` / `do_epoll_wait` |
| 24,0% | `__x64_sys_sendmsg` → `udp_sendmsg` (21,1%) → `ip_output` |
| 19,2% | `__mutex_lock.constprop.0` / `__mutex_lock_slowpath` |
| ~17-20% | userspace (símbolos não resolvidos) |

OpenSIPS: perfil separado em `pertop-opensips.txt` (sinalização; <3% do CPU do SBC em Bridge).

## 3. Interpretação

- Em Bridge, o custo do processo de mídia é dominado pelo **kernel**: entrada de syscall
  (~81%), com `epoll_wait` (~44%) e `sendmsg`/UDP (~24%) como maiores componentes. O
  userspace do engine responde por ~17-20%.
- IPC de 0,31 com 12,6% de branch-misses e 21% de cache-misses indica execução limitada
  por memória e por branches difíceis de prever (dispatch de pacotes, lookups).
- Consequência para a engine: priorizar redução de syscalls por pacote (batching,
  io_uring, event loop), sharding por sessão (menos locks - o mutex de kernel aparece com
  ~19%) e estruturas de dados compactas (menos misses), não apenas otimizações de cópia.
- Consistente com os microbenchmarks: batching +21-155%, io_uring +21-22%, hot/cold -37%,
  SPSC 5× mutex, cópias NEUTRAL.

## 4. Limitações

- `perf record` falhou no kernel WSL2 (eventos BPF incompatíveis); foi usado `perf top --stdio`.
- Símbolos de userspace não resolvidos no relatório: o binário do RTPengine **não** está
  stripped (tem `.symtab` e seções `.debug_*`); as entradas `[unknown]` decorrem do
  mapeamento de DSOs (libc do container do SBC ausente no container de profiling), não da
  ausência de símbolos. Próximo passo: executar o perf dentro da própria imagem do SBC.
- `LLC-load-misses` não suportado em virtude da virtualização; demais contadores com
  multiplexação (~75% de tempo habilitado).
- 1 execução, host compartilhado; valores indicativos, não capacidade.

## 4.1 Rodada de profiling (Bridge c1000, janela 120 s)

Classificação do harness: **PASS** (`run_id ryzen-bridge-c1000-w120-r1-82116bc8`):
1.000 chamadas ativas, 0 perda RTP estimada nos dois sentidos, jitter médio 16 ms,
  atraso de encaminhamento p99 0,495 ms, RTPengine a 302,9% de um núcleo.
  O profiling do perf foi executado dentro dessa janela.

## 5. Próximos passos

1. Obter build do RTPengine com símbolos para nomear as funções de userspace.
2. Repetir o perfil para pass-through G.711/G.729 e transcoding (quando as libs RC.2
   estiverem disponíveis).
3. Usar os hotspots para priorizar o Fast Path (event loop/io_uring, sharding, tabela
   compacta) e validar no benchmark integrado.

Arquivos: `pertop-rtpengine.txt`, `pertop-opensips.txt`, `perfstat-rtpengine.txt`,
`perfstat-opensips.txt` e `symbols2/` (com símbolos de kernel).
