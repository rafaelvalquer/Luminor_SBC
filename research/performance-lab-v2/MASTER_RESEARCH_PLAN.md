# MASTER_RESEARCH_PLAN.md — Luminor SBC Performance Lab 2.0

## 1. Objetivo

Desenvolver a primeira linha tecnológica da Performance Lab 2.0:

**Luminor Media Fast Path — High Performance RTP Dataplane**

Objetivos técnicos:

- Aumentar a capacidade de chamadas simultâneas.
- Reduzir o consumo de CPU por chamada.
- Reduzir o custo computacional por pacote RTP.
- Melhorar a escalabilidade multicore.
- Reduzir a latência de processamento.
- Reduzir jitter introduzido pelo SBC.
- Preservar integralmente a qualidade de áudio e todas as funcionalidades do SBC.

## 2. Restrições inegociáveis

- Nenhuma alteração em `main`, `feature/luminor-sbc-v0.1`, `benchmark/capacity-cps10` ou
  `integration/luminor-sbc-v0.1`.
- Nenhum merge automático para a main; nenhum force push.
- A pesquisa deve usar a baseline congelada (`55daf2c190dffe94be1d90b7129c36ad043c922e`),
  registrada em `BASELINE.md` e `BASELINE_MANIFEST.json`.
- Fluxos não elegíveis permanecem no caminho convencional; o Fast Path recebe somente fluxos
  explicitamente autorizados.
- Qualidade de áudio, segurança (anti open relay), NAT traversal, SDP, DTMF, RTCP, renegociação,
  fallback, retry e encerramento corretos são restrições absolutas.

## 3. Ordem de execução (próximos passos imediatos)

1. Auditoria do repositório e congelação da baseline — concluída.
2. Criação das branches e worktrees isolados — concluída
   (`research/performance-lab-v2` e `research/perf-rtp-fastpath`).
3. Leitura da arquitetura atual do SBC — em andamento.
4. Leitura dos benchmarks existentes (`benchmark/capacity-cps10`).
5. Inventário Ryzen e Hostinger — parcialmente concluído; WSL2 sem distro Linux.
6. Criação do laboratório (esta estrutura) — concluída.
7. Pesquisa científica do estado da arte — em andamento.
8. Profiling completo — pendente (ambiente Linux necessário).
9. Orçamento matemático de processamento — pendente.
10. Avaliação do kernel forwarding existente (EXP-RTP-001).
11. EXP-RTP-002 a EXP-RTP-010 (ordem conforme priorização científica).
12. Seleção dos vencedores e consolidação (branch `research/perf-consolidation`).
13. Homologação dos candidatos vencedores.

## 4. Classificação de tarefa

- Atividade classificada como **A · engenharia convencional** (desenvolvimento de pesquisa
  científica de alto nível sobre otimização de dataplane RTP).
- Controles de segurança (anti open relay, validação de origem/destino no Fast Path) são
  obrigatórios em cada experimento.
