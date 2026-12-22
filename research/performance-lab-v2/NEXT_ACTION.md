# NEXT_ACTION.md — Próximos passos imediatos

## Ordem imediata (ver `MASTER_RESEARCH_PLAN.md`)

1. Concluir a leitura da arquitetura atual do SBC na baseline (`ARCHITECTURE.md`) e dos
   benchmarks existentes (`benchmark/capacity-cps10`, branch protegida, apenas leitura).
2. Registrar no laboratório o inventário completo do Ryzen (topoologia CCDs, afinidade,
   contadores disponíveis) e do Hostinger (steal, PMU, XDP, módulos), quando em ambiente
   Linux autorizado.
3. Congelar a baseline reproduzível: validar que o checkout da baseline compila e roda os
   testes de qualificação existentes (se houver binário/build reproduzível).
4. Definir os experimentos EXP-RTP-001 a EXP-RTP-015 no registro (`EXPERIMENT_REGISTRY.md`)
   e começar por EXP-RTP-001 (kernel forwarding existente).
5. Executar profiling profundo antes de qualquer otimização estrutural (Parte IV da missão).
6. Construir o orçamento matemático de processamento (Parte IV).

## Dependências

- Nenhuma alteração em branches protegidas.
- Nenhum experimento avançará para XDP/AF_XDP/DPDK sem evidência de gargalo de rede na
  etapa de syscall/copy/queue.
