# Status da frente CLI

L0 em `23607c93`. Worktree e branch exclusivas criadas com checkout principal limpo. Em Go 1.26.12 linux/amd64, `go test ./apps/luminorctl/...` compilou a CLI sem testes e `go test ./...` passou no contêiner local. Não foi configurado DSN de integração. Próxima etapa L1.

Escopo A, engenharia convencional, com controles B para sessões, coleta, permissões e artefatos.

- L1. Prepara ajuda, cancelamento e cliente administrativo limitado. Testes e vet da CLI passaram em Linux amd64 com Go 1.26.12.

- L2. Adiciona Doctor local e estado observado de saúde. Testes e vet da CLI passaram em Linux amd64 com Go 1.26.12.

- L3. Integra consultas SIP, mídia e simulação por revisão. Testes e vet da CLI passaram em Linux amd64 com Go 1.26.12.

- L4. Consolida revisão ativa e verificações defensivas de rede. Testes e vet da CLI passaram em Linux amd64 com Go 1.26.12.

- L5. Entrega journal por metadados e pacote de suporte protegido. Testes e vet da CLI passaram em Linux amd64 com Go 1.26.12.

- L6. Entrega welcome de terminal e regressões determinísticas. Testes e vet da CLI passaram em Linux amd64 com Go 1.26.12.
