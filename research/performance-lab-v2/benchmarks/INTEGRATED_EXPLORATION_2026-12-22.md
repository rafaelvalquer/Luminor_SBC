# INTEGRATED_EXPLORATION_2026-12-22.md — Escada de carga no SBC real

Ambiente: container `luminor-sbc-lab:candidate-20261129` + runtime `/assets`
(OpenSIPS 3.6.10, RTPengine 12.5.1.31), 4 vCPUs dedicadas ao SBC (16,18,20,22),
gerador em 24,26,28,30; CAPS 10; window 60 s; 1 repetição por patamar.
Host AMD Ryzen 9 5950X (WSL2/Docker, host compartilhado).

## Bridge

| Chamadas | Classe | SIP | RTPengine (de 4 CPUs) | SBC total | RSS | Jitter médio | Atraso fwd p99 | Perda RTP |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| 500 | PASS | 1152/1152 | 129,7% | 32,9% | 223,6 MB | 5,1 ms | 0,332 ms | 0 |
| 1000 | PASS | 1652/1652 | 251,7% | 63,4% | 265,4 MB | 13,8 ms | 0,337 ms | 0 |
| 2000 | FAIL (estrito) | 2652/2652 | 336,9% | 84,8% | 345,3 MB | 19,0 ms | 0,241 ms | 2 pkt (reverso, estimado) |

## Pass-through (500 chamadas, 60 s)

| Modo | Classe | SIP | RTPengine (de 4 CPUs) | SBC total | RSS | Jitter médio | Perda RTP |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| G.711 | PASS | 1152/1152 | 147,2% | 37,3% | 226,6 MB | 4,7 ms | 0 |
| G.729 | PASS | 1152/1152 | 135,5% | 34,4% | 225,4 MB | 6,2 ms | 0 |

## Observações

- Escalabilidade quase linear: ~0,045% das 4 CPUs por chamada Bridge (10 CAPS,
  50 ms ptime G.711). RTPengine responde por ~99% do CPU do SBC.
- Extrapolação: as 4 vCPUs saturam por volta de 2.200-2.400 chamadas, consistente com o
  joelho histórico da campanha (2500 PASS / 3000 FAIL no Ryzen com 4 CPUs).
- Em c2000 a sinalização permaneceu íntegra (0 retransmissões, p99 18,4 ms), mas a perda
  RTP reversa estimada (2 pacotes) reprovou o critério estrito: o SBC está na fronteira.
- Jitter cresce com a carga (5 → 14 → 19 ms), indicando fila no encaminhamento perto do
  joelho.
- Memória cresce ~0,06 MB por chamada (223 MB em 500 → 345 MB em 2000).

## Limitações

- Host compartilhado (sem steal relevante registrado: 0%).
- Sem PMU; CPU por cgroup/proc.
- 1 repetição por patamar; valores são exploratórios, não capacidade comercial.
- Transcoding não qualificável (falta o par de libs RC.2).

## Custo de sinalização por CAPS (Bridge c1000, 60 s)

| CAPS | Chamadas criadas | OpenSIPS (% de 1 núcleo) | RTPengine (% de 1 núcleo) | p99 SIP | Classe |
| ---: | ---: | ---: | ---: | ---: | --- |
| 10 | 1.652 | ~2,0% | 251,7-283,4% | 16,6-47,0 ms | PASS |
| 25 | 2.627 | 4,49% | 263,4% | 14,7 ms | PASS |

- Chamadas criadas crescem 2,5× (razão do CAPS): a duração da chamada é
  `chamadas-alvo / CAPS`.
- OpenSIPS cresce proporcionalmente ao CAPS (~4,5% de um núcleo em 25 CAPS), enquanto
  o custo de mídia do RTPengine depende das chamadas simultâneas e permanece ~estável.
- Sinalização segue barata frente à mídia nesta escala.
