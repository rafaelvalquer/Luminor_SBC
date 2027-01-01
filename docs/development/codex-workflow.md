# Desenvolvimento com Codex

A configuração em [`.codex/config.toml`](../../.codex/config.toml) define Sol Medium para o Lead e como padrão para subagentes, com teto de quatro subagentes por sessão. Trabalhe normalmente com até dois. Amplie a concorrência quando frentes independentes ou revisões especializadas justificarem. Se a sessão aplicar um limite menor, execute revisões excedentes em sequência. Use worktrees para edições paralelas e defina um responsável por arquivo. O Lead integra conforme os gates do [Quality First](quality-first.md).

## Branches permanentes

| Branch | Responsabilidade |
| --- | --- |
| `develop` | Base oficial do trabalho comercial. Integra e valida Console, API, CLI, instalador, segurança, documentação, linhas de correção e melhorias do produto. |
| `main` | Referência estável. Recebe a composição de `develop` após os gates de promoção e a homologação da versão. |
| `research/luminor-sbc-performance-v3` | Laboratório de capacidade, paralelismo, W2, EXP-113, SIMD, AVX2 e transcoding experimental. Propostas comprovadas passam por revisão seletiva antes de entrar no produto. |

Sincronize `origin/develop` e use-a como origem de cada mudança comercial. Se precisar trabalhar em paralelo, crie uma branch temporária e um worktree separado. Execute regressões, registre evidências, faça commits e publique em `develop` ou integre nela o trabalho temporário validado. O CI de qualidade roda em pushes para `develop` e `main` e nas solicitações de integração.

Antes da promoção, verifique o histórico, os artefatos e todos os gates obrigatórios. A integração em `main` deve preservar o histórico. Para retirar uma branch antiga, confira se o conteúdo está na linha oficial ou em uma referência histórica, audite worktrees e índices e obtenha a autorização explícita do proprietário. Para branches remotas, publique e verifique a tag `archive/branches/<branch>` no mesmo commit antes da exclusão. Preserve em arquivo local os commits ainda não publicados. Use o [registro da consolidação](branch-consolidation.md).

## Especialistas e skills

| Especialista | Quando delegar | Skills relacionadas |
| --- | --- | --- |
| `sip-engineer` | Transações, SDP, B2BUA ou diálogos | `sip-protocol-validation`, `opensips-development` |
| `media-engineer` | RTP, SRTP, DTMF, DSP e transcoding | `rtpengine-development`, `codec-optimization` |
| `kernel-performance` | Datapath, concorrência, profiling ou CPU por pacote | `linux-performance-profiling`, `codec-optimization` |
| `network-engineer` | NAT, sockets, firewall, interfaces e rotas | `nat-traversal-testing`, `pcap-analysis` |
| `routing-engineer` | Roteamento, LCR, CAC e failover | `opensips-development`, `sip-protocol-validation` |
| `backend-engineer` | Go, PostgreSQL, Management API ou Node Agent | `regression-testing` |
| `frontend-engineer` | Console React e TypeScript na fase prevista | `regression-testing` |
| `qa-engineer` | SIPp, análise de captura e regressões | `pcap-analysis`, `regression-testing`, `sip-load-testing`, `test-evidence-management` |
| `security-reviewer` | Revisão independente de segurança e criptografia | `sbc-security-audit` |
| `code-reviewer` | Correção, concorrência, compatibilidade, desempenho e cobertura | `regression-testing`, `upstream-patch-review` |
| `release-engineer` | Debian, systemd, CI/CD e regressões empacotadas | `debian-packaging`, `aws-lab-operations` |
| `protocol-researcher` | RFCs e comportamento upstream por versão | `sip-protocol-validation`, `upstream-patch-review` |

Os papéis de arquitetura e manutenção ficam com o `code-reviewer`. O `qa-engineer` cobre automação e revisão adversarial, com `security-reviewer` nas fronteiras de confiança e `kernel-performance` em memória e concorrência. O `backend-engineer` coordena o contrato de configuração com roteamento e frontend, e conduz observabilidade P7 com o apoio desses especialistas. Use `quality-first-review` e `configuration-contract-validation` para esses trabalhos.

SIP core em C, mídia, kernel e revisão de segurança usam Astra High. Tarefas convencionais usam Sol Medium. Pesquisa delimitada e release rotineiro usam Sol Low. O catálogo local também lista Terra e Luna com esforço `low`. Use-os em tarefas delimitadas quando o catálogo da sessão os disponibilizar e passe a um modelo mais capaz se houver inconsistência ou retrabalho. O esforço de revisão acompanha o risco.

O Codex carrega os perfis de [`.codex/agents/`](../../.codex/agents/) e as skills de [`.agents/skills/`](../../.agents/skills/) em um projeto confiável. Para pedir uma skill explicitamente, use o nome com `$`, por exemplo `$pcap-analysis`. Abra uma nova sessão no projeto para carregar a configuração de subagentes após a atualização. [Subagentes personalizados](https://learn.chatgpt.com/docs/agent-configuration/subagents#custom-agents) · [Descoberta de skills](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills)

Para conferir a descoberta, use `codex debug prompt-input` para os perfis, `codex debug models` para modelos e esforços e `skills/list` e `config/read` no app-server para skills locais e configuração efetiva. Resuma a saída em nomes, contagens e níveis, pois o contexto completo pode conter informações privadas. Encerre cada atribuição após a entrega e preserve só o checkpoint necessário para continuidade.

## Classificação das atividades

Classifique o trabalho antes de iniciar. Separe as entregas de uma tarefa mista por escopo e vincule a classificação aos gates aplicáveis.

| Classe | Escopo | Execução |
| --- | --- | --- |
| A · Engenharia convencional | Funcionalidades, correções, refatoração, SIP, SDP, RTP, B2BUA, sessões, transcoding, memória, concorrência, desempenho, testes e revisão de código | Use o Codex padrão e execute as verificações autorizadas do projeto. |
| B · Segurança defensiva convencional | Mitigação de problemas conhecidos, permissões, dependências, hardening, análise estática e regressões defensivas | Use os controles e ferramentas adequados no ambiente autorizado. Registre a cobertura de QG6 e dos demais gates aplicáveis. |
| C · Cibersegurança especializada | Pesquisa especializada de vulnerabilidades exploráveis, simulação ofensiva, validação de exploração ou outros controles que exijam acesso especializado | Registre o requisito de autorização e a evidência exigida. Caso a autorização ou a capacidade necessária esteja indisponível, registre `BLOCKED` para o controle e avance pelas tarefas independentes permitidas. Respeite todas as proteções da plataforma. |

## Serviços opcionais e continuidade

O projeto usa o Codex padrão para desenvolvimento convencional autorizado. Os perfis de agentes, as skills locais e o CI não habilitam nem exigem Daybreak ou Codex Security. A presença de um plugin no catálogo não concede autorização para uma atividade. O Lead mantém auditorias especializadas no backlog com o pré-requisito correspondente quando exigidas pelo escopo. [Ferramentas, autorizações e gates](quality-first.md#ferramentas-e-autorizações)

Em 13/12/2026, a auditoria verificou `AGENTS.md`, a ausência de `AGENTS.override.md` nos locais consultados, os TOMLs do projeto e globais, 12 perfis, 16 skills, os workflows e os textos dos gates. A CLI `0.177.3` listou `cua_repl` e `node_repl` ativos e `codex_app` desativado. Não foi localizada configuração de Daybreak ou Codex Security nesses arquivos ou no MCP listado. O aviso relatado nos dois clientes é compatível com os controles automatizados descritos pela plataforma. A avaliação interna daquela solicitação e o estado de autenticação da conta não estavam visíveis à auditoria. Não há mudança global de conta ou credencial prevista neste procedimento. [Verificações automatizadas e relato ao suporte](https://help.openai.com/en/articles/20001326)

Em caso de interrupção, anote a atividade, a evidência já obtida, o aviso, o que falta e a ação independente seguinte. Registre uma auditoria especializada como `BLOCKED` somente quando o controle exigir autorização ou serviço indisponível. Use o procedimento de suporte da plataforma para um aviso recorrente em trabalho autorizado. Guarde o texto exato do aviso, horário com fuso, modelo e identificador da solicitação ou da conversa quando disponível. Remova dados sensíveis do relato.

## Fila da Lightsail

O Lead designa um executor por vez para o host `luminor-sbc-lab`. Cada suíte remota usa a mesma trava durante toda a execução. O exemplo assume um script já transferido, que abre seus próprios namespaces e ainda não adquire a trava internamente.

```powershell
ssh -o BatchMode=yes luminor-sbc-lab 'flock -n "$HOME/luminor-lab/aws-suite.lock" bash "$HOME/luminor-lab/packages/suite.sh"'
```

Se a trava estiver ocupada, aguarde a execução atual. Separe evidências de contêiner, VM e capacidade. Para desempenho, registre baseline, build, ambiente, hipótese e efeito medido. Para patches de engine, registre reprodução, alternativa nativa, estado upstream, menor alteração necessária e regressão.
