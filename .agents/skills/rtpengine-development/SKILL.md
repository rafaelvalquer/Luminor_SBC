---
name: rtpengine-development
description: "Altere o RTPengine, controle NG, negociação de mídia ou tratamento de payloads por perna."
---

# rtpengine-development

## Procedimento

Consulte `docs/development/media-p2.md`, `installer/rtpengine-runtime.py` e `lab/rtpengine_ng.py`. Compare oferta, resposta, query e delete com as capturas. Teste o candidato com `lab/build-p2-rtpengine-candidate.sh` se houver alteração no daemon.

## Aceitação

Comprove mídia negociada bidirecional, tratamento dos payloads fora do perfil, encerramento e contadores do modo informado.

## Restrições

Use uma tabela exclusiva e regra já provisionada no namespace de teste quando avaliar o kernel.
