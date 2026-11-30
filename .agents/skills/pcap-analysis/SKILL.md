---
name: pcap-analysis
description: "Analise PCAPs SIP, SDP, RTP, SRTP ou NG para localizar desvios e produzir evidência por perna."
---

# pcap-analysis

## Procedimento

Combine filtros por dispositivo, endereço, transporte, Call-ID e direção. Use `lab/sipp/check-sip-dialogs.py`, `extract-pcma.py` e `check-rfc4733.py` quando correspondentes ao cenário. Delimite mudanças de oferta por transação e quadro.

## Aceitação

Entregue filtros, quadros de referência, contagens, direção, base de comparação e hash do PCAP.

## Restrições

Mantenha capturas que carregam credenciais, chaves SDES ou tráfego sensível em armazenamento restrito.
