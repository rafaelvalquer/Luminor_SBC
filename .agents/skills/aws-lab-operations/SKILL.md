---
name: aws-lab-operations
description: "Prepare a Lightsail luminor-sbc-lab ou execute nela uma suíte funcional exclusiva."
---

# aws-lab-operations

## Procedimento

O Lead designa um executor. No diretório remoto `~/luminor-lab`, use a mesma trava para todas as suítes: `flock -n ~/luminor-lab/aws-suite.lock bash <script-da-suite>`. Valide SSH em BatchMode, confira hashes dos pacotes transferidos e execute em namespaces sem rota padrão. Em caso de disputa, aguarde o executor atual.

## Aceitação

Guarde resultados e confirme a integridade da rota principal, ausência de novos listeners SIP/RTP e limpeza dos namespaces.

## Restrições

Use o alias SSH local, sem ler ou copiar chaves. Preserve firewall e interfaces, priorize artefatos pré-compilados e processe testes em série.
