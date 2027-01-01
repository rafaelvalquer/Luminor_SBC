# Consolidação das branches do Luminor SBC

A branch `develop` partiu de `d9fafd6297eed009a1f0582e1089f3b3f08bb2d7` na integração remota. A verificação de ancestralidade no histórico completo mostrou 41 commits exclusivamente no lado de `c48f5bc64e6dac1e4f8b30943c18eb07d49fcbbb`. O avanço por fast-forward trouxe a composição integrada, sem conflitos ou reescrita. [Fluxo das branches](codex-workflow.md#branches-permanentes)

## Frentes consolidadas

| Referência anterior | Checkpoint remoto | Situação comercial |
| --- | --- | --- |
| `integration/luminor-sbc-v0.1` | `d9fafd62` | Base da consolidação |
| `codex/v010-runtime-audit` | `d9fafd62` | Mesmo checkpoint da integração |
| `codex/v010-composition` | `7c165510` | Ancestral da integração |
| `codex/diagnostics-postgresql-cluster` | `df962301` | Correções de diagnóstico e PostgreSQL integradas |
| `feature/luminor-sbc-v0.1` | `2f214018` | Console, API e evidências operacionais no histórico integrado |
| `feature/luminor-sbc-cli-v2` | `0e8d43df` | CLI e diagnóstico no histórico integrado |
| `feature/luminor-sbc-console-v2` | `fd79fea1` | Console 2.0 no histórico integrado |
| `codex/console-v2-integrado` | `c48f5bc6` | Login HTTPS sem código, troca obrigatória, suporte SSH, banner, instalador e documentação |

As versões de segurança e o processamento Standard/W2 permaneceram no histórico comercial. Os checkpoints locais de CDR, métricas, inventário SIP, retomada de rascunhos, roteamento, captura e fixação de dependências foram comparados com os arquivos da composição. O conteúdo já incorporado por commits diferentes foi mantido na revisão atual. Provas locais de bancada, protótipos e alterações ainda sem validação comercial foram preservados em suas referências e worktrees. O registro local do escopo da P5 permanece histórico e o resultado técnico continua bloqueado.

O GitHub confirmou `main` como branch padrão e preservou seu commit `75b6585c0b30cb7c4b7fb76e9a214fb224ec1814`. A pesquisa V3 ficou em `d9d9178049682e9618100394df42783ba7702195`, fora da ancestralidade da composição comercial.

## Evidências

- O pacote `b303def` manteve o trio de pacotes Debian e as engines da composição anterior. SHA-256 do arquivo de distribuição `e04256aee22b94b7dd9d4bf88c162218b9b86b7281a738dd80ba346bcd539fa9`. SHA-256 do manifesto `41009f4c5255a310c95b8bdf686db2a70e2dbe6bc1c339a68508ef5fe911726d`.
- Na instalação limpa em Debian 13 QEMU, um cliente em rede isolada confirmou HTTPS na porta 8080, troca obrigatória, revogação da sessão inicial e ausência do arquivo de código. O retorno a um Alpha legado sem a configuração anterior foi recusado. Com a configuração legada presente, o retorno passou. SHA-256 do índice da VM `487ec06c7f6475fd56c182ccecae543af20d419816070fdead712b5e97fdc016`.
- O executor da CLI legada falhou na atualização de retorno da bancada. O auxiliar autenticado da candidata concluiu a troca, preservou o hash e o estado da conta e abriu o primeiro login de uma conta pendente sem código. O SHA-256 de seu índice é `6a3f474430466d28aef774ef255e85ba5e617a870785f235109075b832b576f1`. [Caminho de migração verificado](../installation/unified-debian13.md#executar-a-instalação)
- O ensaio com PostgreSQL 17 manteve a senha e o estado do administrador ao restaurar o banco. A API em TLS real aceitou o primeiro acesso sem código e houve um único vencedor em duas tentativas concorrentes de troca.

- Na develop, passaram a compilação dos dois consoles, a tipagem e 38 testes Playwright. Dois casos condicionados ao ambiente ficaram pulados. Em Debian passaram os testes Go, o vet e a revisão de sintaxe dos scripts do instalador. A primeira execução concorrente do detector de corridas registrou um timeout na admissão CDR durante a regressão RTCP W2. O caso passou três vezes isoladamente e a suíte com execução sequencial passou.

## Arquivamento

As 51 branches remotas antigas tiveram o mesmo commit confirmado nas tags Git `archive/branches/<nome>`. O SHA-256 do inventário de correspondência é `49a4505cb5ffd8af80412493465ade17cefe22de28e72c6ba37eae2d2d0812fa`. Os checkpoints de pesquisa seguem acessíveis por essas tags e pela branch permanente V3.

O repositório local do D: registrava 149 worktrees. A auditoria encontrou 92 limpos, 55 com mudanças e dois caminhos ausentes. As alterações rastreadas, os arquivos novos e os 11 itens no índice de `routing-v2-editor` foram preservados. Os oito arquivos alterados no worktree antigo do Console têm o mesmo conteúdo do commit `219cc857` já integrado.

Os 127 checkpoints de branches locais do D: também foram arquivados em tags privadas archive/local-d e conferidos em um bundle local restaurável. SHA-256 do bundle 7c27bcd6d1f45e24691953c3c57a81435603920570309e1aa5085d4e938cd136.

Depois da conferência, foram removidas 51 branches remotas numa única operação atômica, sem force push. Permaneceram exatamente `main`, `develop` e `research/luminor-sbc-performance-v3`. [Tags do repositório](https://github.com/rafaelvalquer/Luminor_SBC/tags)

No D:, foram removidas 13 referências locais sem worktree ativo, após verificar os commits e preservar os reflogs. A branch `codex/p7-sip-ladder` só foi removida depois de salvar seus cinco commits de reflog em tags privadas e num segundo bundle, com SHA-256 `08e38106b70eaae7d01a00ce4b342903b12701438a47c3e8b9d1f22805895a90`. As 112 branches antigas associadas a worktrees no D: e a cópia local anterior do Console no C: permanecem disponíveis para proteger trabalho em andamento. O `main` local no D: avançou até o commit estável `75b6585c`. O ponteiro local da pesquisa V3 no D:, em `b728e40f`, foi preservado e é ancestral do checkpoint remoto.
