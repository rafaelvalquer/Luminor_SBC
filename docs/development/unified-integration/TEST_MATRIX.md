# Matriz de testes da integração

| Caso | Revisão/ambiente | Resultado |
| --- | --- | --- |
| I0-CI Quality First, incluindo Go, vet, race, govulncheck, Bash, Python e Alpha | `dd1216c51883d25af4cbd831d2d6e975ba76f6e3`, GitHub Actions | PASS. [Run 557](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49510491991) · [Run 556](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49510491711) |
| I0-LAB-OFFLINE `bash -n`, unittest e contrato POSIX | Mesmo SHA, Docker Linux amd64 sem rede, Python 3.11.2 | PASS. 78 testes de lab, cinco de SIPp e quatro de contrato POSIX. Sintaxe concluída. |
| I1–I9 | Composição integrada | PENDENTE. Use os resultados por SHA do candidato. |

O aceite anterior da CLI sobre `f4639a0` e a revalidação do Console 2.0 sobre as composições de sua frente são evidências históricas. [CLI](../cli-v2/TEST_MATRIX.md) · [Console](../console-v2/TEST_MATRIX.md)
