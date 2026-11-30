---
name: opensips-development
description: "Altere o compilador de trunks, as rotas ou os módulos OpenSIPS 3.6 usados no B2BUA."
---

# opensips-development

## Procedimento

Rastreie a regra em `engines/opensips/compile-trunks.py`, nos templates e nos módulos ativos. Gere a configuração com o perfil real, valide com `opensips -C` e exercite o caminho em `lab/`. Para um patch, aplique `$upstream-patch-review`.

## Aceitação

Configuração válida, fluxo SIP e SDP comprovado e sessões e branches limpos nas falhas relevantes.

## Restrições

Mantenha a sinalização no OpenSIPS e a mídia no RTPengine, sem depender do plano administrativo.
