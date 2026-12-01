# Desenvolvimento com Codex

A configuração em [`.codex/config.toml`](../../.codex/config.toml) permite até quatro subagentes simultâneos por sessão, além do Lead Architect. O Lead identifica dependências, delega investigações independentes e define quem altera cada arquivo. Use worktrees diferentes quando houver edições paralelas. Depois da revisão independente, o Lead integra, roda as regressões, atualiza a matriz e o status e publica nas branches previstas em [AGENTS.md](../../AGENTS.md).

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

O Codex carrega os perfis de [`.codex/agents/`](../../.codex/agents/) e as skills de [`.agents/skills/`](../../.agents/skills/) em um projeto confiável. Para pedir uma skill explicitamente, use o nome com `$`, por exemplo `$pcap-analysis`. Abra uma nova sessão no projeto para carregar a configuração de subagentes após a atualização. [Subagentes personalizados](https://learn.chatgpt.com/docs/agent-configuration/subagents#custom-agents) · [Descoberta de skills](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills)

Na validação com `codex-cli 0.171.0-alpha.13.2` no Windows, `codex debug prompt-input` incluiu os 12 perfis no contexto inicial. O app-server retornou as 14 skills locais em `skills/list` e o limite efetivo de quatro subagentes em `config/read`. O catálogo de `codex debug models` confirmou que `gpt-6.2-astra` oferece esforço `high`, usado pelos perfis de SIP, mídia, kernel e segurança.

## Fila da Lightsail

O Lead designa um executor por vez para o host `luminor-sbc-lab`. Cada suíte remota usa a mesma trava durante toda a execução. O exemplo assume um script já transferido, que abre seus próprios namespaces e ainda não adquire a trava internamente.

```powershell
ssh -o BatchMode=yes luminor-sbc-lab 'flock -n "$HOME/luminor-lab/aws-suite.lock" bash "$HOME/luminor-lab/packages/suite.sh"'
```

Se a trava estiver ocupada, aguarde a execução atual. Separe evidências de contêiner, VM e capacidade. Para desempenho, registre baseline, build, ambiente, hipótese e efeito medido. Para patches de engine, registre reprodução, alternativa nativa, estado upstream, menor alteração necessária e regressão.
