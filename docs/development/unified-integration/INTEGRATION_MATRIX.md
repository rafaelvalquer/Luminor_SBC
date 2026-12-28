# Matriz de integração

| Origem | HEAD remoto observado em I0 | Base comum com o Core |
| --- | --- | --- |
| `main` | `dd1216c51883d25af4cbd831d2d6e975ba76f6e3` | Baseline |
| `feature/luminor-sbc-v0.1` | `dd1216c51883d25af4cbd831d2d6e975ba76f6e3` | Baseline |
| `feature/luminor-sbc-cli-v2` | `0e8d43dfeec7f81fd9d6536fa0e408c3a88f5139` | `23607c93ea07e87cc304cb52302a78a7d91e04ad` |
| `feature/luminor-sbc-console-v2` | `fd79fea1f37c68c56ead03939c9921eda5736aba` | `5d2efb193b502278b2d5cd307f29be90225a5dab` |

A base comum CLI/Console é `5d2efb193b502278b2d5cd307f29be90225a5dab`. A baseline usa o mesmo commit confirmado nas duas origens do Core. A comparação de arquivos alterados desde cada merge base encontrou interseções vazias entre os conjuntos de alterações do Core e de cada frente. Os consumidores e contratos compartilhados continuam sujeitos a regressão. A CLI tem 54 commits exclusivos e o Console 10. O Core está 45 commits à frente da base da CLI e 48 à frente da base do Console.

| Área | Classificação I0 | Escopo |
| --- | --- | --- |
| CLI, `internal/media`, `internal/system` | Compatível na comparação de fontes | Rever contrato NG, systemd e consumidores de API e Agent no commit integrado. |
| Console 2.0 e Alpha | Requer adaptação | V2 reutiliza módulos React Alpha e o lockfile. O Core evoluiu em Call Intelligence, Health Intelligence e SIP Ladder. |
| PostgreSQL | Compatível na composição de migrações | As duas frentes preservam o schema. O Core contém as migrações 13–15 para tentativa de roteamento, admissão e metadados diagnósticos. Exercitar os papéis reais. |
| Instalação | Requer adaptação | Seleção do frontend versionado, binário CLI no caminho operacional e integração do executor sob seus pré-requisitos. |
| Métricas globais e atualização/restauração automática | Dependência futura | Conservar a indisponibilidade prevista pelos contratos dos clientes. |
| Capacidade e soak | Bloqueador de homologação operacional | Exige bancada dedicada e comparação da composição final com a baseline. |

## Fronteiras compartilhadas

- A CLI modifica `internal/media/ng.go` e acrescenta observações consultivas em `internal/media/` e `internal/system/`. API e Node Agent continuam usando as leituras agregadas. A extensão de requisição NG mantém o limite, o endereço local e o formato dos comandos anteriores.
- O Console reutiliza `routing-v2-manager.tsx` e `routing-v2-review.tsx`, com projeção de artefato opcional. Call Intelligence, SIP Ladder e Health Intelligence são importados dos módulos compartilhados da revisão atual do Core.
- A CLI e o Console preservam `go.mod`, `go.sum`, `apps/web-console/package-lock.json` e as migrações do Core. A evolução de replay mudou o spool e a manutenção do pacote de configuração após a baseline. A composição recompila esses artefatos e preserva os pacotes-base das engines.
- O avanço `053fd03bf7350b15e83f1be8a0a6db728b0acdda` também alterou `installer/install-v0.1.sh`. A revisão dos dois pais confirmou a preservação da verificação do tar, da seleção do frontend e da localização da CLI. A composição conserva o gate de prontidão do spool e do arquivo ativo. O tar administrativo, o spool CDR e o pacote de configuração precisam ser promovidos juntos.
