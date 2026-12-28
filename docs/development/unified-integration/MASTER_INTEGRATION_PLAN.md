# Plano mestre da integração unificada

A integração reúne Core, CLI e Console 2.0 na branch `integration/luminor-sbc-v0.1`. A worktree exclusiva é `.worktrees/unified-integration`. O escopo é engenharia convencional (A), com revisão defensiva (B) das interfaces e artefatos. O plano mestre do Core continua a definir as metas P0–P9, a telefonia e os critérios de homologação.

| Etapa | Saída verificável |
| --- | --- |
| I0 | Confirmar os quatro SHAs, bases comuns, qualidade da baseline e contratos compartilhados. |
| I1 | Incorporar a história da CLI e verificar consumidores de `internal/media` e `internal/system`. Compilar o executável Linux amd64 integrado. |
| I2 | Incorporar a história do Console 2.0, verificar as duas interfaces com os contratos atuais e manter a publicação sob o gate existente. |
| I3–I4 | Montar o bundle autenticado, selecionar o frontend versionado, instalar a CLI e verificar o banner com os clientes de terminal previstos. |
| I5–I7 | Exercitar telefonia, administração, observabilidade, carga, privilégios e rollback em ambientes autorizados. |
| I8–I9 | Reconfirmar as origens, repetir os testes afetados, verificar hashes e preparar o PR para revisão. |

O laboratório funcional usa Debian 13 amd64 isolado, com systemd e serviços reais. Use a fila exclusiva para Lightsail e mantenha capacidade e duração em bancada dedicada. O teste de 72 h do Core mantém sua própria infraestrutura e evidência. A integração definitiva na main depende de aprovação explícita.
