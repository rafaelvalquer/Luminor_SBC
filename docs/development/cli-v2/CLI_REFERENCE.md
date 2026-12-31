# Referência do luminorctl

Use `luminorctl --help` ou `luminorctl <comando> --help`. Coloque `--json` antes do comando e as opções de configuração antes do ID posicional. Use um arquivo regular de modo 0600, acessível ao usuário atual. Os comandos administrativos aceitam `--token-file ARQUIVO` ou `LUMINOR_TOKEN_FILE`. No Doctor, habilite os diagnósticos autenticados pelas opções explícitas `--token-file` e `--cdr-token-file`.

| Comando | Opções e comportamento |
| --- | --- |
| `version` | Versão do binário |
| `status`, `health` | Estado local das unidades e Health Intelligence. Health inclui ping NG e preserva o resultado dos checks P3 |
| `doctor [--token-file ARQUIVO] [--media-config ARQUIVO] [--postgres-database BANCO] [--cdr-token-file ARQUIVO] [--sip-ladder-counters] [--media-codecs]` | Diagnóstico local com verificações opcionais da revisão e dos certificados OpenSIPS, da fila de implantação, dos endereços declarados no RTPengine, do PostgreSQL, da fila CDR, dos contadores do SIP Ladder e das capacidades de codecs do binário RTPengine |
| `sip status` | Unidade OpenSIPS, uptime do processo principal, avaliação funcional do agente, contadores opcionais e sockets das portas SIP convencionais |
| `sip trunks --revision ID` | Perfil da revisão selecionada, com `config:read`. Disponibilidade e utilização em tempo real ficam nulas |
| `sip sessions [--limit N] [--cursor CURSOR] [--token-file ARQUIVO]` | Diálogos B2B ativos na engine com `siptrace:read`. Exibe a regra de roteamento e o próximo salto de egresso quando disponíveis. O limite padrão é 16 pernas, entre 1 e 32. Uma página vazia pode conter um próximo cursor. Siga os cursores até receber uma página sem próximo cursor. Se a engine invalidar o cursor, volte à primeira página. Requer pacote com o inventário habilitado |
| `media status [--rc2]` | RTPengine primário, modo, interfaces, pools, cadeias e inventário RC.2. A opção `--rc2` inclui as estatísticas NG verificadas de cada instância no namespace local |
| `media codecs [--session CALL-ID] [--revision ID]` | Bibliotecas verificadas e capacidades do binário Debian local. `--session` amostra o codec predominante por perna NG. Com `--revision` e `config:read`, inclui as preferências e a lista permitida por perfil |
| `media sessions` | Listagem NG de até 64 entradas e sinalização do limite. A quantidade listada pode ser parcial |
| `routing test --revision ID --inbound TRUNK --destination NÚMERO` | Simulador legado com `config:read`. Use `--source NÚMERO` para V2, `--at RFC3339` e `--call-id ID` quando necessário |
| `config versions [--before ID]` | Lista paginada via `config:read` |
| `config validate ID` | Validação de revisão registrada pela API com `config:write` |
| `config apply [--restart] [--expected-active ID] ID` | Solicitação de publicação com `config:deploy` |
| `config rollback [--restart] [--expected-active ID] ID` | Solicitação de rollback para revisão elegível com `config:deploy` |
| `config deployment ID` e `config deployment --current` | Consulta de operação ou estado ativo/mais recente com `config:read` |
| `network check [--revision ID --token-file ARQUIVO] [--media-config ARQUIVO]` | Rede local, sockets de uma revisão com `config:read` e cotejo das interfaces RTPengine declaradas com inventário local e NG |
| `security status [--certificate PEM] [--token-file ARQUIVO]` | Binding, permissões dos arquivos, inventário nftables, período de um PEM público e projeção opcional da política compilada da revisão aplicada |
| `security status --roles-token-file ARQUIVO` | Consulta o catálogo administrativo usando uma sessão com `users:manage`. Emite `administrative_policy` com papéis e permissões observados ou com o estado da recusa |
| `backup`, `restore`, `upgrade` sem opções | Código 1 e dependência de executor operacional homologado |
| `backup --archive-root ABS --output ABS [--include-alpha]` | Captura o snapshot pela rotina empacotada para Debian 13 QEMU isolado. Use os volumes e a sequência do manual de recuperação |
| `restore --check --backup-dir DIR --manifest-sha256 HEX --target-revision COMMIT` | Confere o manifesto do conjunto de recuperação Debian 13 e compara a revisão do backup com a revisão Alpha de destino informada. Código 1 para divergência ou falha e 2 para argumentos inválidos |
| `restore --apply --backup-dir ABS --manifest-sha256 HEX --archive-root ABS` | Aplica o snapshot autenticado no ambiente de recuperação Debian 13 QEMU conforme o manual |
| `restore --recover` | Reverte a restauração interrompida no mesmo destino, com os serviços parados e o marcador pendente |
| `upgrade --check --release-dir DIR --manifest-sha256 HEX` | Verifica somente a integridade dos arquivos manifestados do bundle oficial. Informa versão da CLI, plataforma Linux observada e disponibilidade do executor |
| `upgrade --apply --alpha-only --release-dir ABS --manifest-sha256 HEX` | Atualiza o plano administrativo em Debian 13. Exige o trio instalado e as migrações compatíveis com o destino |
| `logs --service NOME [--lines N] [--hours N] [--priority N]` | Eventos do journal local, 1–200 linhas, 1–24 horas e prioridade máxima de 0 a 7 |
| `support-bundle [--output-dir DIR] [--journal] [--token-file ARQUIVO]` | Tar gzip local no diretório do operador. Inclui contagens sanitizadas de rede e mídia. Com `config:read` e integridade confirmada, inclui IDs da revisão e da implantação aplicadas |
| `banner [--mode full\|simple\|logo] [--ascii] [--no-color]` | Apresentação textual. `--login` ativa as guardas de login e respeita a configuração do host |

Exemplos para um operador em Debian headless.

```bash
luminorctl --json doctor
luminorctl --json doctor --token-file "$LUMINOR_TOKEN_FILE"
luminorctl sip trunks --revision 12 --token-file "$LUMINOR_TOKEN_FILE"
luminorctl routing test --revision 12 --inbound pbx --source 6000 --destination 7000
luminorctl config apply --expected-active 7 --restart 12
luminorctl config deployment --current
luminorctl logs --service opensips --lines 25 --hours 2 --priority 4
luminorctl support-bundle --output-dir "$HOME" --journal
luminorctl banner --mode logo --ascii --no-color
```

A API decide se a mudança exige `--restart`. `--expected-active 0` exige ausência de implantação ativa. A aceitação HTTP 202 identifica um pedido em `pending`. Consulte o ID para acompanhar `applying`, `applied`, `failed` ou `recovery_required`. O código 0 de `config deployment ID` confirma a consulta. O estado da operação vem no campo `status`.

O código 0 significa sucesso da execução, 1 indica falha operacional e 2 indica uso inválido. Diagnósticos com resultados parciais podem emitir JSON e retornar 1. Rejeições sem dados escrevem em stderr. A opção JSON legada mantém os campos de versão, unidades, saúde, sessões e configuração. Relatórios novos têm `schema_version: 1`. Campos indisponíveis usam `null`, estado explícito ou a lista de verificações indisponíveis. ANSI é exclusivo do banner em TTY elegível. O comando banner usa saída textual.

Em `sip status`, `sip.process_uptime_seconds` mostra o tempo do processo principal ativo do OpenSIPS, medido desde o início da execução que o systemd registrou no relógio monotônico. `host.uptime_seconds` continua representando o host. Um processo parado ou uma leitura indisponível resulta em `null` no JSON e Unknown no texto. A avaliação funcional e o horário da amostra vêm do Health Intelligence já usado em `health`. [Propriedades do processo no systemd](https://www.freedesktop.org/software/systemd/man/258/org.freedesktop.systemd1.html)
Em `media status`, `media.runtime` é uma projeção da mesma resposta NG `statistics` usada para os agregados. `processing_mode` descreve os fluxos observados na amostra e pode ser `idle`, `userspace`, `kernel`, `mixed` ou `unknown`. O estado `idle` significa que os contadores de fluxos estavam em zero na amostra. Esses contadores são atualizados pelo temporizador da engine. `kernel_forwarding_observed` indica a presença de fluxos no kernel ou mistos. O valor `null` indica falta de evidência suficiente. A disponibilidade do Fast Path para uma chamada depende do ambiente e do fluxo. Cada pool descreve o intervalo e o uso atual de portas RTP. [Definição dos contadores em RTPengine 12.5.1.31](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/statistics.c)

Em `network check`, `media_bindings` associa o nome lógico e o endereço local que o RTPengine reportou. `in_local_inventory` indica se esse endereço está presente no inventário do namespace consultado. O valor `null` mantém explícita a ausência do inventário. Os endereços anunciados via NAT requerem validação própria.

Na verificação de upgrade, forneça o SHA-256 do manifesto raiz recebido em canal confiável. O código 0 confirma a integridade dos arquivos listados. O JSON usa `scope: manifest_integrity` e informa separadamente `executor: unavailable`. A plataforma é derivada de `/etc/os-release` e da arquitetura de execução da CLI. [Procedimento e cobertura](INTEGRATION_PLAN.md#verificação-local-de-integridade-para-upgrade)

Os modos de execução exigem root e os executores Debian empacotados. Em JSON, confira `status` e `executor_exit_code` quando registrado. Prepare os volumes antes do backup ou da restauração e faça a atualização em uma janela de manutenção. [Recuperação pela CLI](../../installation/restored-clean-debian13.md#executar-pela-cli-de-recuperação) · [Atualização do Alpha](../../installation/unified-debian13.md#atualização-do-plano-administrativo)

Use `luminorctl --json security status --tls-target IP:PORTA --tls-name NOME --tls-ca CA.pem` para registrar uma negociação TLS com um listener do próprio host. A opção `--tls-client-pem` aceita um PEM protegido que reúne o certificado e a chave do cliente. O campo `local_tls` informa o estado e, em caso de sucesso, a versão, a cifra, o período de validade e o SHA-256 do DER público do certificado apresentado pelo servidor.

A prévia de cabeçalhos requer uma mensagem SIP em UTF-8 no arquivo indicado por `--message-file`, com até 65.535 bytes. Para um INVITE inicial, informe a revisão e o trunk. Para uma resposta ao INVITE, acrescente `--destination` com o destino original e, quando exigido pelo perfil V2, `--source` com a origem. `--call-id` pode ser informado na prévia de resposta. O instante em `--at` aceita fusos RFC3339 e é enviado ao simulador em UTC com segundos inteiros.

```bash
luminorctl --json routing test --revision 12 --inbound pbx --message-file invite.sip
luminorctl --json routing test --revision 12 --inbound pbx --message-file resposta.sip --destination 7000 --source 6000
```

A saída da prévia contém a mensagem original e a resultante, além das alterações e hashes da revisão informados pela API. Trate essa saída de acordo com a sensibilidade da mensagem fornecida.
