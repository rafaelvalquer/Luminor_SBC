---
name: regression-testing
description: "Escolha e execute regressões do plano P0–P9 quando houver mudanças em código, perfil ou pacote."
---

# regression-testing

## Procedimento

Relacione a mudança a `TEST_MATRIX.md`. Rode verificações offline e testes de contêiner ou VM adequados ao risco. Inclua fluxos existentes e uma negativa relacionada. Registre o comando, a build e a causa de testes pulados ou falhos.

Use os gates em docs/development/quality-first.md. Em testes de propriedade ou fuzzing de parsing e compilação, defina um invariante, delimite as entradas e preserve semente e caso reduzido. Mantenha separadas as evidências de CI, chamadas reais, estabilidade e performance.

## Aceitação

Marque PASS somente após verificar todas as asserções daquele caso e preserve as pendências da fase.

## Restrições

Separe testes de capacidade dos funcionais. Agende suíte na AWS pela fila exclusiva.
