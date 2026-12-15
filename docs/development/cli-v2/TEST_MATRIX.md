# Matriz de verificação da CLI & Diagnostics

Os resultados de fixture e contêiner abaixo registram o que foi observado naquele ambiente. A homologação operacional requer o ambiente Debian com as unidades instaladas, chamadas e clientes previstos.

| Casos do plano | Ambiente e controle | Estado |
| --- | --- | --- |
| L0 | `go test ./apps/luminorctl/...` e `go test ./...` em Go 1.26.12 linux/amd64 na baseline | PASS |
| 1–6, 34–35 | TestCLIArguments, regressões globais, build ELF amd64, verificação do SHA-256 e execução no Debian 13.7. Compatibilidade de argumentos, códigos, JSON, texto sem ANSI e esquema legado | PASS em fixture e smoke |
| 7–8 | OpenSIPS e unidades reais em ambos os estados com a candidata | BLOCKED sem SBC com systemd |
| 9–10 | RTPengine 12.5.1.31-1 real em loopback, NG pong e lista vazia com limite 64. Após parar a engine, a CLI retorna 1. Estado processo ativo sem NG real requer teste de serviço dedicado | PASS para NG disponível e indisponível. BLOCKED para processo ativo sem NG |
| 11–12 | Engines RC.2 reais e suas indisponibilidades | BLOCKED sem duas instâncias instaladas |
| 13–17 | Ausência do Agent no contêiner, servidor Unix de teste com timeout, API 503, renderização de amostra vencida e diagnóstico parcial | PASS em fixture e contêiner |
| 18 | Contrato legado da listagem, limite 64 e regressão existente em `internal/media`. Lista vazia via NG real | PASS no contrato. Ensaio com chamadas pendente |
| 19–21 | Requisições autorizadas e respostas HTTP 401/403. Postgres 17, API e Node Agent reais em Debian 13.7. Login admin e operator, consultas permitidas, recusa de alterações pelo operator, sessão inválida e token revogado no logout. Modo 0600 e recusa de link em fixture | PASS |
| 22–26 | Revisão persistida, trunks projetados, simulador legado selecionando operator_a, validação no OpenSIPS stock, precondição obsoleta recusada e pedido HTTP 202 persistido como pending. Fixture cobre respostas vazias ou incoerentes | PASS para API e fila. Execução, rollback e validação de perfis inconsistentes no fluxo instalado pendentes |
| 27–33 | Metadados do journal, marcadores sintéticos em campos excluídos, checksums, limite, link, falha de diretório, cancelamento e quatro gravações concorrentes | PASS em fixture. Bundle real também gerado no Debian |
| 29.9/1, 11–12 | OpenSSH 10.0p1 em Debian 13.7. Login com TTY, comando sem TTY, comando remoto com TTY, SCP legado, SFTP e rsync | PASS em loopback |
| 29.9/2 | Perfil Bash em pseudo-TTY no Debian 13.7 | PASS para perfil. Console virtual com getty pendente |
| 29.9/3–6 | SGR ANSI, Unicode Block, fallback ASCII, 80 colunas, TERM=dumb e NO_COLOR | PASS em fixture e pseudo-TTY |
| 29.9/7–10 | Status Unknown, amostra vencida e timeout Unix de 180 ms. Login funcional sem agente | PASS em fixture e contêiner |
| 29.9/13–15 | Desativação, ausência de dados do nó no pré-login, guardas em non-TTY e uso do socket condicionado à permissão existente | PASS em fixture e OpenSSH. Revisão do cliente gráfico pendente |
| PuTTY, Windows Terminal e console virtual | Requer clientes e um host de login dedicado com acesso ao console | BLOCKED |
| Carga operacional | Comparação de CPU/latência com chamadas em andamento em bancada dedicada | BLOCKED |
| Semântica do journal real | Eventos de unidades instaladas com usuário autorizado e sem permissão | BLOCKED sem journal do SBC |

## Gates

| Gate | Registro |
| --- | --- |
| QG1, QG9 | PASS. Revisão arquitetural pré-diff e revisão independente dos contratos após L6. Uso de systemd, NG, APIs e coletores do repositório |
| QG2, QG5, QG8 | PASS para a suíte Go, vet e detector de corridas. Testes da CLI cobrem argumentos e formatos, isolamento de saída, limites e concorrência de armazenamento |
| QG3, QG4 | N/A para alterações da CLI. Aceite operacional das chamadas e da mídia permanece pendente |
| QG6 | PASS nos controles de código e fixtures executados. Auditoria passiva de dependências no código com testes e no binário via govulncheck. Privilégios do ambiente integrado ainda precisam de evidência |
| QG7 | Timeout de 180 ms na consulta de login verificado. Em 30 execuções sem Agent, mediana/máximo de 38,0/57,5 ms para banner completo e 35,6/52,3 ms para version, incluindo spawn no contêiner. Custo com tráfego, estabilidade e comparação com baseline em bancada permanecem BLOCKED |
| QG10 | Build, manifesto, docs e revisão concluídos para o candidato. Homologação e integração ficam BLOCKED até a matriz operacional e decisão do responsável |

O ensaio de contratos pode ser repetido com [verify-contracts.sh](verify-contracts.sh) em imagem Debian 13 descartável com PostgreSQL 17, OpenSIPS 3.6, iproute2, Python 3 e binários Go da mesma revisão para Management API, Node Agent e bootstrap. Ele exige rede Docker desativada e cria banco e usuários exclusivos do ensaio. O executável `config-deploy` e os módulos Luminor de produção não participam dessa verificação.