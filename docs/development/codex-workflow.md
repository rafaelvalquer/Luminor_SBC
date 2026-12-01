# Desenvolvimento com Codex

A configuração em [`.codex/config.toml`](../../.codex/config.toml) define Sol Medium para o Lead e como padrão para subagentes, com teto de quatro subagentes por sessão. Trabalhe normalmente com até dois. Amplie a concorrência quando frentes independentes ou revisões especializadas justificarem. Se a sessão aplicar um limite menor, execute revisões excedentes em sequência. Use worktrees para edições paralelas e defina um responsável por arquivo. O Lead integra conforme os gates do [Quality First](quality-first.md).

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

## Fila da Lightsail

O Lead designa um executor por vez para o host `luminor-sbc-lab`. Cada suíte remota usa a mesma trava durante toda a execução. O exemplo assume um script já transferido, que abre seus próprios namespaces e ainda não adquire a trava internamente.

```powershell
ssh -o BatchMode=yes luminor-sbc-lab 'flock -n "$HOME/luminor-lab/aws-suite.lock" bash "$HOME/luminor-lab/packages/suite.sh"'
```

Se a trava estiver ocupada, aguarde a execução atual. Separe evidências de contêiner, VM e capacidade. Para desempenho, registre baseline, build, ambiente, hipótese e efeito medido. Para patches de engine, registre reprodução, alternativa nativa, estado upstream, menor alteração necessária e regressão.
