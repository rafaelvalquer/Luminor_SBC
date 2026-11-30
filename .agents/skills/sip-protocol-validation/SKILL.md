---
name: sip-protocol-validation
description: "Valide transações SIP e negociação SDP em chamadas, REGISTER, ACK, BYE e re-INVITE quando houver mudança de protocolo ou diálogo."
---

# sip-protocol-validation

## Procedimento

Selecione o cenário de `lab/sipp/` e consulte `docs/development/trunks-p1.md`. Correlacione as pernas por Call-ID, tags, CSeq, direção e transporte. Compare oferta e resposta de cada negociação e inclua o caso de rejeição previsto.

## Aceitação

Capture as transações completas em ambas as pernas, incluindo a resposta final e o encerramento. Confirme preservação da sessão original quando a renegociação for rejeitada.

## Restrições

Use os endereços isolados e credenciais temporárias da bancada.
