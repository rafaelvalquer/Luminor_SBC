# AGENTS.md — Luminor SBC Performance Lab 2.0

## Escopo

Esta é a linha de pesquisa **Luminor SBC Performance Lab 2.0**, primeira linha tecnológica
**Luminor Media Fast Path — High Performance RTP Dataplane**.

O laboratório é isolado por design:

- `main`, `feature/luminor-sbc-v0.1`, `benchmark/capacity-cps10`, `integration/luminor-sbc-v0.1`
  e demais branches de desenvolvimento/integração permanecem intactos.
- Nenhum merge automático é feito para a main.
- Nenhum force push é permitido.
- Nenhuma alteração experimental é integrada ao produto sem autorização explícita.

## Regras de ouro

1. Documente em português brasileiro.
2. Preserve a ordem de dependências P0–P9 para integração e homologação.
3. Nunca reivindique tecnologias existentes (kernel forwarding, XDP, AF_XDP, DPDK, io_uring) como
   inovação própria; registre o que foi adaptado/copiado e a fonte/licença de cada uma.
4. Não invente resultados de hardware. Registre limites de ambiente (WSL2, virtualização, contadores PMU).
5. Cada experimento deve seguir a metodologia científica: Observação, Hipótese, Fundamentação,
   Modelo matemático, Métricas, Implementação, Validação funcional, Microbenchmark, Benchmark
   integrado, Análise estatística, Investigação de regressões, Decisão e Documentação reproduzível.
6. Classifique cada experimento como WINNER, PROMISING, NEUTRAL, REGRESSION, REJECTED, BLOCKED ou
   INCONCLUSIVE.
7. Após cada incremento, atualize `RESEARCH_STATUS.md`, `NEXT_ACTION.md`, o registro de
   experimentos e preserve as evidências em `results/`, `flamegraphs/` e `reports/`.
8. Faça commit pequeno na branch experimental e publique na branch de trabalho quando
   disponível; nunca reescreva o histórico.

## Estrutura

```
research/performance-lab-v2/
├── AGENTS.md
├── MASTER_RESEARCH_PLAN.md
├── RESEARCH_STATUS.md
├── BASELINE.md
├── BASELINE_MANIFEST.json
├── EXPERIMENT_REGISTRY.md
├── RESEARCH_REFERENCES.md
├── TEST_MATRIX.md
├── NEXT_ACTION.md
├── ARCHITECTURE.md
├── INTEGRITY_AUDIT.md
├── profiling/
├── mathematical-models/
├── rtp-fastpath/
│   ├── kernel-forwarding/
│   ├── syscall-batching/
│   ├── memory-pools/
│   ├── cache-aware/
│   ├── session-sharding/
│   ├── queues/
│   ├── io-uring/
│   ├── xdp/
│   ├── af-xdp/
│   ├── dpdk/
│   └── hybrid-dataplane/
├── tools/
├── benchmarks/
├── experiments/
├── results/
├── flamegraphs/
├── reports/
├── regression-tests/
└── integration/
```
