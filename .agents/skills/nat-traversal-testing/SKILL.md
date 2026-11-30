---
name: nat-traversal-testing
description: "Valide SIP e mídia através de NAT IPv4, RTP simétrico ou continuidade de um fluxo TLS autenticado."
---

# nat-traversal-testing

## Procedimento

Parta de `lab/run-p2-nat-isolated.sh` e dos casos de `docs/development/media-p2.md`. Compare capturas dos lados interno e externo, endereços anunciados e observados. Exercite mídia nos dois sentidos e mudança ou perda de fluxo se o cenário exigir.

## Aceitação

Comprove mídia pela âncora, ausência de RTP direto, encerramento e descarte da sessão. Registre o efeito de NAT sobre o fluxo autenticado.

## Restrições

Aplique SNAT e rotas exclusivamente nos namespaces criados para o ensaio.
