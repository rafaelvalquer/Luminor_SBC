# Relatório executivo da CLI e dos diagnósticos

**Validação funcional do candidato Linux amd64. Homologação operacional pendente.** A branch `feature/luminor-sbc-cli-v2` entrega a CLI Debian headless, os procedimentos de integração e rollback e as evidências reproduzíveis. O binário da revisão `e4018062ab1d9831f972e294c068b0fcb8a99094` usa Go 1.26.12 e tem SHA-256 `cc86950065c9313c5c7fa665171ce460451b0f7f683f049ac24015099140007e`. Os hashes nas seções históricas identificam os candidatos de cada ensaio. [Artefato Linux amd64](artifacts/luminorctl-linux-amd64) · [Checksum](artifacts/SHA256SUMS)

## Recursos entregues e contratos reutilizados

| Superfície | Entrega e fonte |
| --- | --- |
| Compatibilidade e automação | `version`, `status`, `health`, argumentos, ajuda, códigos de saída e JSON. Usa systemd, NG local e Health Intelligence |
| Doctor | Processo e disponibilidade funcional, métricas de mídia, rede, integridade da configuração, certificados declarados, consulta PostgreSQL, fila CDR, fila de implantação e contadores SIP Ladder. Usa as fontes locais, a Management API autorizada e o journal da execução ativa |
| SIP e mídia | `sip status`, `sip trunks`, `media status`, `media codecs` e `media sessions`. Trunks vêm da revisão, sessões RTP vêm do NG e as estatísticas RC.2 são atribuídas a cada execução observada |
| Roteamento e administração | `routing test`, `config validate`, `config versions`, `config deployment`, `config apply` e `config rollback`. Reutilizam as simulações numéricas, a prévia de cabeçalhos, as permissões, a geração administrativa, as validações e a fila existente |
| Rede e segurança | `network check` e `security status`. Leem interfaces, rotas, sockets, permissões, inventário nftables, declarações da revisão, catálogo administrativo autorizado e evidência da negociação de um listener TLS local |
| Suporte | `logs` com horário e prioridade, e `support-bundle` com armazenamento local protegido, política de exclusão, limites e manifesto SHA-256 |
| Welcome | `banner`, arquivos Linux opt-in e exemplos de pré-login. Preserva a operação de OpenSSH interativo, comandos remotos, SCP, SFTP, rsync e JSON |

As listagens e opções por comando estão na [referência](CLI_REFERENCE.md). As fontes operacionais e os controles de acesso estão no [guia de diagnóstico](DIAGNOSTICS.md), na [documentação de segurança](SECURITY.md) e no [relatório de dependências](API_DEPENDENCIES.md).

## Conferência dos entregáveis e do aceite

| Entregáveis do plano | Localização e estado |
| --- | --- |
| 1–3. Código, binário e comandos administrativos | [Código da CLI](../../../apps/luminorctl), [binário Linux amd64](artifacts/luminorctl-linux-amd64) e [referência dos comandos](CLI_REFERENCE.md). Consultas e solicitações usam os contratos existentes |
| 4–6. Doctor, Support Bundle e testes | [Guia de diagnóstico](DIAGNOSTICS.md) e [matriz de testes](TEST_MATRIX.md). A matriz registra as provas funcionais e a limpeza dos dados de suporte |
| 7–11. Referência, diagnóstico, segurança, testes e dependências | [Referência](CLI_REFERENCE.md), [diagnóstico](DIAGNOSTICS.md), [segurança](SECURITY.md), [matriz](TEST_MATRIX.md) e [contratos e dependências](API_DEPENDENCIES.md) |
| 12–15. Checksums, integração, rollback e relatório | [Manifesto](artifacts/SHA256SUMS), [plano com ativação reversível e rollback](INTEGRATION_PLAN.md) e este relatório |

| Critérios da seção 26 | Estado |
| --- | --- |
| Comandos, Doctor, Support Bundle e dependências | Implementações e dependências externas identificadas. Os testes verificaram diagnóstico, manifesto, limites e exclusão de dados sensíveis |
| Compatibilidade, JSON e permissões | Comparativo legado validado em QEMU, formatos e códigos verificados e permissões confirmadas em API, journal e nftables |
| Continuidade das chamadas | Áudio, drenagem e janelas diagnósticas confirmados em VM. Capacidade e estabilidade em bancada dedicada seguem pendentes |
| Build e testes | Binário Linux amd64 reproduzível e regressões locais aprovadas. Inspeção visual dos dois clientes Windows nativos pendente |
| Documentação, integração e isolamento | Procedimento de integração e rollback preparado. Referências principais consultadas em modo leitura e série publicada apenas na branch exclusiva. Aplicação ao instalador depende da decisão do responsável |

A campanha P7 na revisão `f4639a0` alternou publicação EVI individual e em lote. Para esta frente, a comparação exigida alterna com e sem diagnósticos do `luminorctl` e usa gerador em outro host. [Registro P7](https://github.com/rafaelvalquer/Luminor_SBC/blob/f4639a0cf49a8b17a38a402c99dd11d9744b44b8/docs/development/call-health-intelligence.md) · [Evidência do candidato](TEST_MATRIX.md#aceite-do-candidato-na-composição-f4639a0)

## Evidências históricas de validação

| Ambiente | Evidência observada |
| --- | --- |
| Go em Linux amd64 | Suíte do monorepo, vet, detector de corridas para CLI, mídia e sistema. O verificador do binário registrou zero vulnerabilidades conhecidas detectadas na execução de auditoria |
| Debian 13.7 em QEMU sem rede externa | OpenSIPS 3.6.10-1 e RTPengine 12.5.1.31-1 em systemd real. Chamadas PCMA de referência e com diagnósticos entregaram 200 pacotes por perna e áudio bilateral. A VM verificou limite de 64 sessões, indisponibilidade de NG, consoles virtuais e bundle no journal real |
| Kernel, transcodificação e NAT | PCMA em userspace e kernel com fluxo atribuído ao modo certo. PCMA ↔ G.729 com áudio bilateral. As instâncias RC.2 mantiveram contadores isolados. O ensaio NAT IPv4 confirmou 60 pacotes por direção nos lados interno e anunciado |
| Administração e diagnósticos | PostgreSQL 17, API, Node Agent e executor reais. RBAC, simulação, publicação, rollback por hash, bloqueio de novo pedido no slot ocupado e recuperação foram observados. O listener mTLS da fixture apresentou o mesmo certificado da revisão. A fila CDR saturou e voltou a zero após replay. O SIP Ladder persistiu dois metadados, descartou seis por fila cheia e isolou as amostras após reinício |
| Clientes de terminal | OpenSSH, SCP, SFTP, rsync, Debian agetty e PuTTY 0.83 GTK/X11 em Linux. A regressão cobriu ANSI, Unicode, fallback ASCII, 80 colunas, pré-login institucional e a presença do banner após o login |

As linhas da [matriz de testes](TEST_MATRIX.md) cobrem os 35 casos da seção 24 e os 15 itens de welcome, com o tipo de evidência de cada caso. Os clientes Windows nativos e a bancada dedicada têm verificações próprias pendentes.

## Dependências abertas

| Área | Estado e evidência necessária |
| --- | --- |
| `sip sessions` | Leitura paginada e autorizada de diálogos e pernas ativas aprovada em bancada, com regra de roteamento e próximo salto confirmados no failover. Teste instalado pendente |
| `backup`, `restore` e `upgrade` | A execução depende de interfaces homologadas com autorização, manifesto e transições observáveis. `restore --check` valida a integridade e a igualdade da revisão informada. `upgrade --check` confere a integridade do bundle. Sem opções, os comandos informam a dependência operacional |
| Exposição e segurança em operação | Verificar ACLs e autenticação SIP efetivas, políticas RBAC e MFA da instalação, limites CPS e quotas, firewall efetivo, certificado apresentado e NAT nos ambientes de destino |
| Detalhes de mídia e coletores | Disponibilidade por trunk, negociação completa, workers, quotas, latência e deadlines RC.2 e ocupação instantânea SIP Ladder exigem fontes próprias |
| Welcome para Windows | Falta inspeção visual nos clientes nativos Windows Terminal e PuTTY para Windows. A automação deste host veda controlar emuladores de terminal. A prova em PuTTY GTK/X11 cobre Linux |
| Capacidade e estabilidade | Falta bancada dedicada para comparar throughput, CPU, latência e estabilidade com e sem diagnóstico. QEMU comprovou comportamento funcional nas chamadas descritas |

A integração e o empacotamento aguardam a decisão do responsável e os gates aplicáveis do projeto. O [plano de integração](INTEGRATION_PLAN.md) define o caminho Debian, a ativação reversível do welcome e o rollback.

## Arquivos e histórico

O diff desde `23607c93ea07e87cc304cb52302a78a7d91e04ad` está concentrado em `apps/luminorctl/`, nos auxiliares consultivos em `internal/media/` e `internal/system/` e neste diretório de documentação. O código do instalador, das engines, da Management API, do Node Agent e as migrações ficam nas branches de origem. A série tem 53 commits até e401806. Os 25 commits abaixo registram o recorte histórico do inventário inicial ao candidato SIP Ladder.

| Etapa | Commits |
| --- | --- |
| L0 a L3 | `38c3a9a`, `92ef168`, `d167371`, `805fbcf` |
| L4 a L7 | `9b9a4b1`, `4ceddc3`, `8e44135`, `4ac2625` |
| Provas systemd, terminal, sinalização e mídia | `5457316`, `a4348d1`, `7624a94`, `9251dbc`, `3985c40`, `c798c17`, `ee90980`, `f0f9a35` |
| Transcodificação, rede e NAT | `be8da87`, `54573b9`, `b492b81`, `423d8f4` |
| PostgreSQL, TLS, CDR, implantação e SIP Ladder | `7807c4d`, `83d434d`, `70e8a37`, `64c74f8`, `fb00b28` |

A consulta remota de 15/12/2026 registrou `main` e `feature/luminor-sbc-v0.1` em `78e6dd617ac8a3a2562507a533c22741913a91e3`. O diff dessas referências e o da CLI abrangem caminhos distintos. Uma aplicação de teste da série em uma exportação descartável dessa revisão passou pela suíte global, vet e detector de corridas. O binário combinado foi idêntico byte a byte ao candidato publicado. A Management API, o Node Agent e o PostgreSQL reais do ensaio de contratos também passaram com os componentes construídos dessa exportação e rede Docker desativada. As referências do projeto foram consultadas em modo leitura e a publicação da frente se limita à sua branch exclusiva.

O binário de `fb00b28` encerrou com `CLI_VM_RESULT=0` em duas execuções QEMU. A primeira usou `--tls --cdr --ladder`. A segunda usou `--kernel --g729 --nat --tls --cdr`. Em ambas, o verificador autenticou o SHA-256 antes de iniciar o guest. A matriz registra os diferentes recortes exercitados.

A conferência remota após a primeira publicação do relatório encontrou as duas branches principais em `4dc935c59d1f43db75599292d97b534c91d33850`. O diff desde a referência ensaiada alterou somente três documentos da frente P7. A nova medição P7 registrou 7.200 chamadas e 7.200 recusas em duas matrizes seriais de Routing Trace. Seu escopo é o custo do Routing Trace com spool e PostgreSQL, com QG7 ainda parcial. A comparação de capacidade com e sem diagnósticos da CLI permanece pendente. [Matriz P7 na revisão consultada](https://github.com/rafaelvalquer/Luminor_SBC/blob/4dc935c59d1f43db75599292d97b534c91d33850/TEST_MATRIX.md)

Uma repetição funcional do mesmo candidato com `--parallel --kernel --g729` acrescentou dois diálogos PCMA sobrepostos em cada condição, com e sem diagnósticos, e confirmou 200 pacotes e áudio íntegro em cada uma das quatro pernas. O resultado de capacidade continua pendente do ensaio com geradores externos. [Prova concorrente](TEST_MATRIX.md#continuidade-com-duas-chamadas-sobrepostas)

A revisão de segurança compilada acrescentou ao security status a projeção autorizada de declarações de ingresso, limites CAPS e quotas e períodos dos certificados da revisão aplicada. A VM confirmou os limites compilados de 18 CAPS globais e 7 CAPS de ingresso, além de rejeitar a projeção quando o artefato local divergiu. [Prova de segurança](TEST_MATRIX.md#política-de-segurança-compilada-da-revisão-aplicada)

O ensaio de segurança com lab26 autenticado confirmou recusa 403 por origem, 503 por limite do trunk, preservação da primeira tentativa, limpeza pós-CANCEL e nova admissão. O controle com módulos Debian reteve uma sessão na janela de checagem da limpeza. A capacidade sob carga segue aberta. [Prova de fio](TEST_MATRIX.md#acl-e-limite-de-ingresso-no-fio)

Na repetição com dois trunks e 2 CAPS globais, o lab26 confirmou a recusa global 503, preservou as duas sessões já admitidas e voltou a admitir após cancelamento e drenagem. A evidência é funcional no QEMU. [Prova do limite global](TEST_MATRIX.md#limite-global-de-ingresso-no-fio)

Com uma vaga por trunk, a VM confirmou `503 Trunk Session Capacity Unavailable` enquanto a sessão original seguia pendente. O cancelamento liberou a vaga e o mesmo trunk voltou a admitir. A execução autenticou o lab26 e encerrou com `CLI_VM_RESULT=0`. [Prova da quota](TEST_MATRIX.md#quota-de-sessões-por-trunk-no-fio)

A VM com lab26 também confirmou que a resposta `486 Busy Here` liberou a sessão NG e que o mesmo trunk voltou a admitir. O resultado cobre uma chamada pendente no perfil ensaiado. [Prova da liberação após 486](TEST_MATRIX.md#liberação-de-sessão-após-486)

A revisão `918ed7a` do projeto contém alterações no spool CDR. A série da CLI aplicada a uma exportação dessa revisão reproduziu o candidato publicado byte a byte. Os testes Go, vet e o detector de corridas passaram. A VM verificou o Doctor com os serviços recompilados, incluindo saturação do spool CDR, replay em PostgreSQL e indisponibilidade da origem. [Prova de integração](TEST_MATRIX.md#revalidação-da-composição-com-o-spool-cdr)

O cliente OpenSSH nativo do Windows verificou os bytes do banner, a chave de host, o login e a operação de SCP e SFTP com o mesmo candidato. A inspeção gráfica em Windows Terminal e PuTTY para Windows continua como gate próprio. [Prova do OpenSSH para Windows](TEST_MATRIX.md#openssh-nativo-do-windows)

O welcome em pseudo-TTY exibiu para um usuário comum a parada e a recuperação reais do RTPengine. A leitura obedeceu ao grupo do socket do Node Agent e o banner continuou a aparecer quando o Agent foi desligado. [Prova de disponibilidade do banner](TEST_MATRIX.md#disponibilidade-e-permissões-no-banner)

A prova de cor pré-login confirmou azul e reset no console agetty. OpenSSH para Windows, OpenSSH Debian e PuTTY gráfico para Linux trataram os controles da amostra de modos distintos. [Resultados do pré-login](TEST_MATRIX.md#cores-antes-da-autenticação)

A VM com encaminhamento em kernel confirmou o diagnóstico consultivo do nftables. A CLI respeitou a permissão de leitura, omitiu nomes da tabela e da cadeia e os snapshots do ruleset estático conferiram. [Prova de inventário](TEST_MATRIX.md#inventário-autorizado-do-nftables)

O ensaio lado a lado com `23607c9` revelou uma regressão textual em `media sessions`. O candidato corrigido restaurou a linha legada e passou pela comparação dos campos JSON, códigos de saída, limite NG e consultas autorizadas de configuração. [Comparação com a baseline](TEST_MATRIX.md#comparação-com-a-cli-da-baseline)

O pacote de suporte inclui contagens sanitizadas de rede e mídia. A consulta opcional da revisão aplicada publica apenas os IDs confirmados por uma sessão autorizada. A VM conferiu o conteúdo do tar e a autorização na API real. [Prova do pacote de suporte](TEST_MATRIX.md#projeção-sanitizada-do-pacote-de-suporte)

O Doctor pode verificar as capacidades de codecs do binário Debian com `--media-codecs`. A VM confirmou a equivalência com o inventário existente e a resposta `UNKNOWN` quando a consulta ao binário falha com o NG saudável. [Prova de codecs no Doctor](TEST_MATRIX.md#capacidades-do-binário-no-doctor)

O Doctor verifica a resposta HTTP local da Management API. A VM confirmou a recusa 401 da rota protegida sem credencial e `UNKNOWN` após desligar a API, com o ping NG saudável. [Prova da resposta HTTP](TEST_MATRIX.md#resposta-http-da-management-api-no-doctor)

A [auditoria Go do candidato a1637d8](TEST_MATRIX.md#auditoria-go-do-candidato-a1637d8) passou no modo binário e na análise de fonte com testes. A suíte Go, o vet e o detector de corridas de todo o monorepo passaram sobre a exportação da mesma revisão.

`upgrade --check` valida localmente a cadeia de hashes do bundle unificado com um digest de referência, identifica a plataforma observada e informa a dependência do executor. [Prova de integridade do bundle](TEST_MATRIX.md#integridade-local-do-bundle-de-upgrade)

`restore --check` confere os hashes do conjunto privado de recuperação exercitado no Debian e compara o commit do backup com o commit de destino fornecido. A prova usou um dump PostgreSQL 17 de dados sintéticos. [Evidência de recuperação](TEST_MATRIX.md#integridade-local-do-conjunto-de-recuperação)

`security status --roles-token-file` mostra o catálogo de papéis e permissões reconhecidas a partir de uma sessão com `users:manage`. A prova real em Debian confirmou a leitura administrativa e a recusa para operador e sessão inválida. [Evidência do catálogo administrativo](TEST_MATRIX.md#catálogo-administrativo-de-papéis)

`security status` pode consultar a negociação TLS de um único listener do host com CA e nome explícitos. O ensaio Debian conferiu o hash do certificado servido em OpenSIPS e os controles negativos de confiança, nome e permissões. [Evidência do listener TLS](TEST_MATRIX.md#negociação-tls-de-um-listener-local)

O comando `routing test --message-file` passou nas prévias de INVITE e resposta, vinculadas à revisão e protegidas por `config:read`. As simulações numéricas legada e V2 também foram verificadas no backend real. [Evidência de roteamento](TEST_MATRIX.md#prévia-de-cabeçalhos-sip-pelo-simulador)
