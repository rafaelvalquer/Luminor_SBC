# Luminor CLI & Diagnostics

A frente cobre a seção 35 do plano mestre, as operações aplicáveis de P3, P4, P8 e P9 e a apresentação terminal da seção 29 do adendo. Baseline `23607c93ea07e87cc304cb52302a78a7d91e04ad` de `origin/feature/luminor-sbc-v0.1`. Desenvolvimento em `feature/luminor-sbc-cli-v2`.

| Etapa | Gate |
| --- | --- |
| L0 | Isolamento, inventário, regressão da baseline |
| L1 | Ajuda, formatos, argumentos e códigos compatíveis |
| L2 | Diagnóstico local, Health Intelligence e degradação isolada |
| L3 | Contratos SIP, mídia e simulação |
| L4 | Revisões, rede, segurança e dependências operacionais |
| L5 | Logs e pacote protegido |
| L6 | Suítes, candidato e welcome interativo |
| L7 | Comparação de branches, revisão, empacotamento e rollback |

QG1, QG2, QG5, QG6, QG8, QG9 e QG10 se aplicam às fronteiras da CLI. QG3 e QG4 não se aplicam a alterações de código da CLI que não tocam as engines. QG7 mede duração e custo do diagnóstico e do login isoladamente. A homologação operacional exige Debian com os serviços reais e validação dos fluxos de login e transferência.
