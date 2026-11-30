---
name: test-evidence-management
description: "Registre resultados verificáveis no status e na matriz do Luminor SBC após testes ou homologação."
---

# test-evidence-management

## Procedimento

Registre commit ou hash do pacote, ambiente, versões, comando, caso, resultado esperado e observado. Separe evidências offline, contêiner, VM, kernel, systemd e carga. Publique referências a resumos e hashes em `PROJECT_STATUS.md` e `TEST_MATRIX.md`.

## Aceitação

Cada PASS aponta para artefato real e cada impedimento informa o critério pendente. A fase só recebe homologação quando todos os critérios são atendidos.

## Restrições

Mantenha capturas sensíveis, chaves de teste ou registros com credenciais fora do Git.
