# Revisão defensiva da integração

A revisão pré-diff verificou os limites entre o console de mesma origem, API em loopback, nó administrado por socket local, PostgreSQL por socket Unix e engines de telefonia. A revisão independente do empacotamento identificou compatibilidade de reconstrução do Alpha e a exigência de configuração do executor. A build mantém o caminho de revisão e aprovação do Core e desabilita a publicação no frontend distribuído.

| Controle | Evidência e limite |
| --- | --- |
| RBAC, revogação e sessão | As recusas, a revogação, a configuração TOTP e o login condicionado ao OTP foram observados com API e PostgreSQL reais. O reuso do código foi recusado. A interface exercitou expiração e TOTP em Playwright. |
| Privilégios e exposição | A configuração preserva os usuários e os sockets previstos pelo Core. A validação da instalação deve conferir portas, permissões, systemd e rede do guest. |
| Integridade do bundle | SHA-256 externo autentica o tar e os pacotes. O instalador verifica o manifesto administrativo antes da instalação de pacotes. O helper valida também o inventário V2 e o seletor de frontend. |
| Administração | Config Deploy exige operação autorizada, credencial separada e confirmação para mudanças com reinício. O instalador coloca as unidades sem iniciá-las. |
| CLI | O ensaio com systemd verificou a projeção allowlist do Support Bundle, os logs por permissão e as recusas de credenciais. Diagnóstico do Ladder aceita apenas o contador novo validado. |
| SIP | A configuração permanece restrita pelo perfil de origens e destinos. A regressão completa de TLS, SRTP, firewall, limites e recuperação consta na matriz. |
| Catálogo Go | A execução CI da baseline e o scan com testes no candidato `e270175` passaram. O catálogo consultado retornou zero ocorrências. |
| Catálogo npm | `npm audit --audit-level=high` retornou zero ocorrências no lockfile compartilhado. |

Logs privados, capturas, dumps, chaves e tokens pertencem exclusivamente ao ambiente de prova. Os arquivos compartilháveis são a matriz, as versões e os hashes.
