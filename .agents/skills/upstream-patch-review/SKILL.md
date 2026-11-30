---
name: upstream-patch-review
description: "Revise manutenção de patches OpenSIPS e RTPengine antes de adicionar, portar, atualizar ou retirar alterações próprias."
---

# upstream-patch-review

## Procedimento

Reproduza o comportamento, consulte documentação e código da versão fixada e verifique solução nativa ou correção posterior. Compare alternativas de configuração. Se o patch ainda for preciso, fundamente o menor diff e revise memória, concorrência, segurança e erros.

## Aceitação

Registre versão, origem, licença, alternativa avaliada, baseline e regressão que falha sem a correção. Documente a condição para retirar o patch.

## Restrições

Preserve arquivos do fornecedor e mantenha os módulos ou binários modificados nos pacotes Luminor.
