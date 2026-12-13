# Quality First no Luminor SBC

A integração prioriza qualidade do código, correção, segurança, estabilidade, desempenho e manutenção. O plano mestre continua definindo o escopo e a homologação. A evidência de uma mudança deve distinguir o que foi comprovado no compilador, no contêiner, na VM e na bancada de capacidade.

## Revisão e integração

Antes de implementar uma mudança crítica, identifique o contrato, os invariantes, os caminhos de erro e a alternativa nativa ou upstream. Registre os gates aplicáveis e o teste que pode refutar cada hipótese. Peça revisão de arquitetura antes de alterar fronteiras, ownership ou ciclo de vida. Use um ADR quando a escolha tiver consequências duráveis. Registre contexto, alternativas, decisão, consequências, riscos e critério de revisão futura.

Após implementar, rode o fluxo normal, negativos relevantes e regressões. Para estados concorrentes, inclua interleavings, falhas parciais e teardown. Peça revisão independente e uma passagem adversarial antes da integração crítica. O Lead decide conflitos de arquitetura, registra as evidências e resolve achados bloqueantes. Uma tarefa trivial pode usar uma revisão direta com os gates proporcionais ao risco.

| Gate | Evidência esperada quando aplicável |
| --- | --- |
| QG1 · Arquitetura | Contrato, responsabilidades e alternativas avaliados. ADR quando houver decisão durável. |
| QG2 · Correção | Entrada, resultado e pós-condições validados nos caminhos normal e de erro. |
| QG3 · SIP, SDP e RTP | Sinalização por perna, negociação, RTP e áudio, e limpeza de sessões conforme o efeito da mudança. |
| QG4 · Memória | Ownership explícito de locks, refs e buffers. Ferramenta compatível com a build e falhas rastreadas. |
| QG5 · Concorrência | Paralelismo de chamadas, rollback e concorrência no ciclo de vida com invariantes verificáveis. |
| QG6 · Segurança | Autorização, isolamento, limites, segredos e rejeições conferidos nas fronteiras alteradas. |
| QG7 · Desempenho | Hipótese mensurável e baseline comparável quando houver mudança no caminho crítico. |
| QG8 · Regressões | Cobertura proporcional ao impacto, com controles negativos e comportamento anterior preservado. |
| QG9 · Manutenção | Diff legível, dependências justificadas e menor divergência upstream viável. |
| QG10 · Integração | Revisão independente, artefato identificado, evidências vinculadas e branch validada. |

Use `PASS`, `FAIL`, `N/A` ou `BLOCKED` para os gates da mudança. Justifique `N/A` e identifique o pré-requisito de `BLOCKED`. Registre versão, comando, ambiente, resultado e referência à evidência. Falha bloqueante ou verificação obrigatória pendente mantém a alteração fora da homologação. O [registro de dívida técnica](technical-debt.md) reúne riscos que atravessam mais de uma etapa.

## Ferramentas e autorizações

Classifique o escopo conforme o [workflow do projeto](codex-workflow.md#classificação-das-atividades). Use o Codex padrão, revisão humana ou independente, ferramentas do repositório e ambientes autorizados para as atividades A e B. Avalie cada resultado pela cobertura e pela evidência exigida em QG1–QG10. O QG6 pode exigir inspeção de código, análise de dependências e regressões defensivas de autorização, isolamento e proteção de dados. O `govulncheck` requer acesso ao catálogo para a análise vigente. Os requisitos locais de evidência continuam aplicáveis quando o catálogo ou a infraestrutura de teste está indisponível.

Daybreak e Codex Security são serviços opcionais para atividades especializadas. Se uma obrigação explícita exigir uma auditoria especializada, registre sua origem, escopo, responsável, autorização, dependência externa e evidência esperada. Preserve os resultados convencionais no mesmo checkpoint. Se a autorização, a infraestrutura ou a evidência obrigatória faltar, mantenha a auditoria no backlog com `BLOCKED` e o motivo. Continue as frentes independentes autorizadas. Uma revisão local pode aprovar os controles que ela efetivamente verificou. A aprovação da auditoria exige a evidência prevista no seu próprio escopo.

Se a plataforma interromper uma atividade, registre o aviso sanitizado e o último artefato verificável. Evite repetir a solicitação de acesso e preserve as restrições do ambiente. [Diagnóstico e continuidade](codex-workflow.md#serviços-opcionais-e-continuidade)

## Verificações por componente

- **Go e PostgreSQL:** `go test ./...`, `go vet ./...` e `go test -race ./...` em Linux com CGo quando aplicáveis. Execute `govulncheck` com catálogo acessível e registre a data e os resultados. Teste cancelamento, timeout, RBAC, idempotência e falha transacional nos fluxos alterados. Use benchmark ou pprof quando houver hipótese de custo ou contenção.
- **Compilador e configuração:** valide campos e limites, compare bytes e hashes dos perfis anteriores e confirme a mesma decisão no simulador, no OpenSIPS e nas capturas. Use casos de fronteira e, quando detectar combinações que um conjunto fixo deixa escapar, avalie testes de propriedade com semente reproduzível. Preserve o ponto de entrada do compilador.
- **C e engines:** use ASan/UBSan para memória e comportamento indefinido quando a build suportar. Avalie TSan e Valgrind de acordo com o modelo de processos e locks. Use Clang Static Analyzer ou Cppcheck e GDB conforme a falha investigada. Mantenha builds instrumentadas separadas dos pacotes de produção e rode em bancada dimensionada. Valide patches contra a versão upstream fixada e documente quando poderão ser retirados.
- **Console:** verifique tipagem, acessibilidade e estados de autorização, carregamento, erro e sucesso no Playwright. Fixtures verificam o comportamento do navegador. Valide o contrato de atualização com API e PostgreSQL reais antes de registrar homologação da GUI.
- **Telefonia e capacidade:** verifique áudio, negociação e encerramento nas duas pernas. Use a fila exclusiva para testes funcionais na Lightsail. Reserve carga, soak de 24/72 h, análise de CPU por pacote ou por sessão e comparação de latência para bancada apropriada. Compare builds e topologias equivalentes.

## Checkpoint de continuidade

Atualize o status e a matriz com o commit integrado, o artefato relevante, a última verificação concluída, o próximo passo dependente e eventuais bloqueios. Para execução em curso, preserve identificador e comando de consulta. Um novo chat pode retomar a etapa com esses itens e com o diff, sem percorrer todo o histórico. Use referências aos logs e capturas em vez de repetir saídas bem-sucedidas.

## Checkpoint inicial

A CLI Codex 0.171.0-alpha.13.2 reconheceu os 12 perfis, as 16 skills de projeto e o Lead GPT-6.2 Sol Medium com teto de quatro subagentes. O limite operacional é de dois por padrão. A troca de modelo padrão vale para novas sessões. Terra e Luna estão disponíveis no catálogo local para tarefas delimitadas.

A base Go 1.24.13 passou em `go test ./...`, `go vet ./...` e `go test -race ./...` em contêiner Linux. A suíte transacional exige um PostgreSQL configurado por `LUMINOR_LAB_DEPLOY_DSN`. A sintaxe Bash passou, assim como os nove testes Python e os três testes Playwright com fixtures. O teste de regressão do compilador compara o artefato SIP legado ao hash de `01ef57f`. Essas verificações locais são independentes das execuções do GitHub Actions e da fila Lightsail.

O `govulncheck@v1.1.4` retornou código 3 com 33 ocorrências alcançáveis na base Go 1.24.13, `pgx/v5` 5.7.6 e `x/text` 0.24.0. O resultado reprova QG6 para essa base. Os alvos de correção identificados são Go 1.26.11, `pgx/v5` 5.9.2 e `x/text` 0.41.0. [Download oficial do Go](https://go.dev/dl/) · [Documentação do govulncheck](https://go.dev/doc/security/vuln)

## Correção da base Go

A revisão `67fd446` usa Go 1.26.11, `pgx/v5` 5.9.2, `x/crypto` 0.59.0 e `x/text` 0.44.0, além de Goose 3.30.2 para o binário de migração. Integridade e consistência dos módulos, testes, vet e detector de corridas passaram em Linux amd64. O `govulncheck@v1.10.0` com catálogo de 24/11/2026 15:56 UTC retornou zero avisos na análise com testes e no modo binário para os cinco executáveis Luminor e o Goose. O workflow passou a executar a análise de código com os testes incluídos.

O SHA-256 do bundle é `e28dec0554832e174b2e53537ba8d2335613255e3a74347f72d045849bca67cb`. Em contêiner sem rede externa, o manifesto foi validado e o Goose aplicou as sete migrações no PostgreSQL 17.12. Na segunda execução o banco permaneceu na versão 7. `TestDeploymentTransitions` confirmou exclusividade da reivindicação concorrente e persistência após reconexão. `lab/verify-alpha-control-plane.sh` passou com Node Agent, API e frontend compilado, incluindo autorização do inventário para administrador, recusa do viewer, status, revisões e revogação no logout.

Em `6eb0aec`, o gate de segurança acusou GO-2026-7052, GO-2026-7051 e GO-2026-7049 na biblioteca padrão do Go 1.26.11. Console e laboratório offline passaram nos dois workflows. O módulo, o CI e o empacotador Alpha passaram a exigir Go 1.26.12, versão que contém as três correções. [Release oficial](https://go.dev/doc/devel/release#go1.26.12) · [Execução 264](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49044421683) · [Execução 265](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49044421693)

Em Linux amd64 com Go 1.26.12 passaram `go test ./...`, `go vet ./...`, `go test -race ./...` e `CGO_ENABLED=0 go run golang.org/x/vuln/cmd/govulncheck@v1.10.0 -test ./...`. O scanner retornou `No vulnerabilities found.`.

O CI de `be8cb88` passou nas duas branches. O empacotador Alpha compilou o console e os seis executáveis em Linux amd64. O manifesto conferiu e o `govulncheck` em modo binário retornou zero avisos nos seis executáveis. O bundle local de `be8cb88` tem SHA-256 `4c96459cfdfd5300fc971af811a62b00b2517dcdfbe962139ee8a4ee0e847ec`. [Execução 266](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49044847700) · [Execução 267](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49044847759)
