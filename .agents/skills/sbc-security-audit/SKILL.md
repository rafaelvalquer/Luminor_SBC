---
name: sbc-security-audit
description: "Faça revisão defensiva de autorização SIP, open relay, TLS, SRTP, ACLs ou exposição administrativa."
---

# sbc-security-audit

## Procedimento

Mapeie origens, destinos, interfaces e limites de confiança. Revise segredos, logs, falhas de autorização, permissões de serviço e comportamento diante de tráfego rejeitado. Use casos de regressão existentes em laboratório isolado.

## Aceitação

Para cada achado, cite configuração ou código, impacto, teste defensivo e mitigação. Confirme que a proteção preserva o fluxo permitido.

## Restrições

Restrinja verificações ativas a cenários defensivos autorizados. Preserve rede, credenciais e serviços do host.

Use esta skill para revisão defensiva convencional. Quando o escopo exigir uma auditoria especializada autorizada, registre separadamente o serviço, os pré-requisitos e a evidência esperada. Preserve o resultado `BLOCKED` do controle obrigatório enquanto faltar autorização ou evidência. Continue a revisão independente permitida e aplique os [gates Quality First](../../../docs/development/quality-first.md#ferramentas-e-autorizações).
