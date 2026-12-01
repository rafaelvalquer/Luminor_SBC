---
name: configuration-contract-validation
description: Valide contratos de configuração entre console, Go, PostgreSQL, Node Agent, OpenSIPS e RTPengine, incluindo revisão histórica, publicação e rollback.
---

# Validação do contrato de configuração

Use o perfil e o artefato de uma revisão persistida como referência. Registre os dois hashes. Recompile com a candidata, confira os bytes, valide com `opensips -C` ou o parser da engine e use a mesma entrada, horário e Call-ID na simulação e no ensaio SIP. Trate diferença de hash como mudança de contrato. Preserve a revisão existente e revise a compatibilidade antes de integrar.

Nas fronteiras Go, verifique validação, RBAC, cancelamento, timeout, limites, auditoria e falhas do agente. Mudanças de publicação e rollback exigem o caminho PostgreSQL, a unidade systemd e as compensações reais. Use `lab/verify-alpha-control-plane.sh` para um caminho isolado com API, agente e banco. Os testes de integração que usam `LUMINOR_LAB_DEPLOY_DSN` exigem PostgreSQL descartável.

No console, verifique tipos, validação, teclado, autorização, carregamento, erro e sucesso com Playwright. Registre a cobertura das fixtures e a cobertura separada do navegador com API e banco reais. A fila exclusiva da Lightsail permanece com um executor remoto.
