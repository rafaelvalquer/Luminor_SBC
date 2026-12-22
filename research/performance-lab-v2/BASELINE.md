# BASELINE.md — Baseline congelada do Luminor SBC

## 1. Commit da baseline

- Commit: `55daf2c190dffe94be1d90b7129c36ad043c922e`
- Assunto: `Comprova recuperação r2 com identidades distintas de serviço`
- A baseline foi determinada a partir do status da campanha
  `benchmark/capacity-cps10`, que registra: `base origin/main 55daf2c`.

## 2. Branches protegidas e seus commits atuais

| Branch | Commit |
| --- | --- |
| `main` | `2f6d866d96b34f7828786eb12a12d7c026e0e57b` |
| `feature/luminor-sbc-v0.1` | `1f9e42ff8bce572ff9709c2a98b2c0983d3226dd` |
| `integration/luminor-sbc-v0.1` | `615a2f00243ab98ab8f88b25e2d86498b906a692` |
| `benchmark/capacity-cps10` | `f1199856783d83824b46d8afa18bb8b3c331aa1c` |
| Baseline da pesquisa | `55daf2c190dffe94be1d90b7129c36ad043c922e` |

## 3. Worktrees existentes

Muitos worktrees já existiam antes desta pesquisa (lista completa em
`INTEGRITY_AUDIT.md`). Os novos worktrees desta linha de pesquisa são:

- Central: `D:\Projetos\Luminor_SBC_Performance_Lab` (branch `research/performance-lab-v2`)
- Experimental: `D:\Projetos\Luminor_SBC_RTP_Lab` (branch `research/perf-rtp-fastpath`)

## 4. Condições de congelação

- A pesquisa utiliza apenas a baseline congelada.
- Não é automática a atualização da baseline quando o desenvolvimento principal evoluir.
- Caso seja necessário atualizar a baseline, deve ser criada uma nova versão e a anterior
  permanece disponível.

## 5. Manifesto

O manifesto completo (hashes de commits, branches, worktrees e ambiente) está em
`BASELINE_MANIFEST.json`.
