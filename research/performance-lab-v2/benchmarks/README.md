# benchmarks/

Reuso da infraestrutura de benchmark existente (`benchmark/capacity-cps10`), sem modificá-la.

## Leituras da campanha existente

- Branch de referência: `benchmark/capacity-cps10`.
- Baseline registrada: `55daf2c190dffe94be1d90b7129c36ad043c922e` (ver `BASELINE.md`).
- Status da campanha (`BENCHMARK_STATUS.md` na branch) registra base `origin/main 55daf2c`;
  HEAD da campanha publicada: `29b9801`.
- Modos executados: Bridge, Pass-through G.711, Pass-through G.729, Transcoding Standard,
  Transcoding Luminant (engine RC.2).
- CAPS da campanha: 10 CAPS para isolar o custo de mídia; testes de sinalização adicionais
  (10, 25, 50, 100, 200 CAPS) conforme `TEST_MATRIX.md`.
- Evidências de resultados, gráficos e reprodução permanecem na branch `benchmark/capacity-cps10`
  (não modificada por esta pesquisa).

## Metodologia de comparação

- Baseline original, candidato experimental, mesma máquina, mesma afinidade, mesmo perfil
  de chamadas, mesmo CAPS, mesmo codec, mesmo packetization.
- Metodologia ABBA ou ordem experimental randomizada e balanceada.
- Mesmos critérios de aprovação; repetições suficientes para separar variação ambiental.

## Limitações

- A pesquisa não alterou a branch histórica; os scripts de benchmark foram importados ou
  adaptados apenas em cópia isolada.
