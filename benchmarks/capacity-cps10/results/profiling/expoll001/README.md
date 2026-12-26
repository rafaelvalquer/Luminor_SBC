# EXP-EPOLL-001 — Matriz de threads e pollers (Ryzen, Bridge, CAPS 10)

Matriz de dimensionamento de threads/pollers do RTPengine (evento loop), com 3 repetições por cenário.

## Metodologia

- Máquina: Ryzen 9 5950X; container `luminor-sbc-lab:candidate-20261129`; runtime `/assets` (volume `luminar-ngfix-assets`).
- Cenário: Bridge, CAPS 10, concorrência alvo 1000, janela de medição 120 s (modo exploratório).
- CPUs: SBC 16,18,20,22; gerador 24,26,28,30; UAC 24; UAS 26; rede sem rota padrão (`--network none`).
- Flags de thread/pollers via `LUMINOR_RTPENGINE_EXTRA_ARGS`:
  - Cenários control/a/b/c/d: `--num-threads N` (1 epoll).
  - Cenários e/f/g/h/i: `--num-threads N --poller-per-thread`.
  - N por cenário: control=32, a=16, b=8, c=4, d=2, e=32, f=16, g=8, h=4, i=2.
- Arquivos de evidência: subdiretórios `control-r1` … `i-r3` (cada um com `result.json`, logs e amostras).

## Resultados

| Cenário | Threads | Pollers | Classificação | sbc CPU média | rtpengine CPU média | Ativa (média) | CPS (média) | Perda RTP total |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| control | 32 | 1 | PASS | 64.81% | 64.33% | 1000.145 | 10.00 | 0 |
| a | 16 | 1 | PASS | 60.29% | 59.86% | 1000.040 | 10.00 | 0 |
| b | 8 | 1 | PASS | 63.28% | 62.82% | 1000.212 | 10.01 | 0 |
| c | 4 | 1 | PASS | 64.25% | 63.76% | 1000.209 | 10.01 | 0 |
| d | 2 | 1 | PASS | 63.45% | 62.98% | 1000.180 | 10.00 | 0 |
| e | 32 | 32 | PASS | 65.38% | 64.88% | 1000.082 | 10.00 | 0 |
| f | 16 | 16 | PASS | 64.12% | 63.64% | 1000.127 | 10.00 | 1 |
| g | 8 | 8 | PASS | 61.72% | 61.29% | 1000.144 | 10.01 | 0 |
| h | 4 | 4 | PASS | 59.76% | 59.33% | 1000.051 | 10.00 | 0 |
| i | 2 | 2 | PASS | 56.79% | 56.39% | 1000.084 | 10.00 | 0 |

## Notas

- Todas as 30 rodadas classificaram PASS (2252 chamadas criadas, 2252 bem-sucedidas, 0 falhas; ~1000 chamadas ativas e CAPS 10).
- A única perda de RTP estimada ocorreu em `f-r2` (1 pacote); os demais rodam tiveram 0.
- Os percentuais de CPU variam entre as repetições (sem padrão monotônico entre cenários), consistente com a variância observada na bancada.
- A contagem efetiva de threads/pollers (nomes de thread `poller`) não está registrada nos artefatos; os parâmetros foram aplicados via `LUMINOR_RTPENGINE_EXTRA_ARGS`.
