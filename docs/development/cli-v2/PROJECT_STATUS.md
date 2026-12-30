# Status da frente CLI

Classificação A, engenharia convencional, com controles B para autenticação, processos, coleta, armazenamento e exposição em login. O checkout exclusivo partiu da revisão `23607c93ea07e87cc304cb52302a78a7d91e04ad`.

| Etapa | Commit | Evidência |
| --- | --- | --- |
| L0 | `38c3a9a` | Inventário da seção 35 e regressão da baseline no contêiner |
| L1 | `92ef168` | Ajuda, cancelamento e cliente HTTP limitado |
| L2 | `d167371` | Doctor e Health Intelligence |
| L3 | `805fbcf` | SIP, mídia e simulação sobre os contratos da API |
| L4 | `9b9a4b1` | Configuração ativa, rede e política defensiva |
| L5 | `4ceddc3` | Journal por metadados e bundle com verificação de armazenamento |
| L6 | `8e44135` | Banner, testes CLI e detector de corridas |
| L7 | `4ac2625` | Revisão independente, arquivo Linux amd64 e checksum, validações Debian e plano de integração |

O candidato Linux amd64 e seus SHA-256 estão em [artifacts](artifacts). O build e o smoke Debian foram verificados localmente. A integração em loopback verificou API, Node Agent, PostgreSQL, RBAC, simulador e fila persistida. O terminal foi verificado em pseudo-TTY, OpenSSH, SCP, SFTP e rsync. Os comandos de configuração reutilizam a API e sua fila. As novas superfícies incluem Doctor, inventário e simulação, rede, segurança, eventos de journal, pacote de suporte e welcome interativo. Os controles de armazenamento e autenticação passaram por revisão independente, com correções no ciclo de gravação do pacote, no certificado e na validação de resposta administrativa.

O escopo da branch inclui a CLI, os auxiliares consultivos em `internal/media` e `internal/system` e esta documentação exclusiva, com o binário e o hash do candidato. A atualização de referências confirmou o avanço de `origin/main` e da branch de desenvolvimento para `678c8bce`, sem sobreposição de arquivos. A [validação local em QEMU](TEST_MATRIX.md#evidência-da-vm-local) confirmou as engines e o journal no systemd real, os estados RC.2, o limite de listagem, duas chamadas PCMA com e sem diagnóstico, o console virtual pós-login e a publicação com rollback no executor existente. O hash do binário original permanece no registro histórico do checkpoint L7. A verificação seguinte confirmou o aviso pré-login em getty e a renderização gráfica em PuTTY 0.83 para Linux. Homologação permanece pendente para a prova visual nos clientes Windows nativos e as medições de carga em bancada dedicada. O responsável pelo projeto decide a integração.

A revisão complementar de `sip status` adicionou o uptime do processo principal do OpenSIPS e a exibição da avaliação funcional existente. O novo candidato amd64 foi verificado por SHA-256, regressões Go, auditoria de dependências do binário, suíte Debian integrada e clientes SSH da bancada. Consulte a [evidência desta revisão](TEST_MATRIX.md#revisão-de-sip-status).

A revisão complementar de mídia passou a exibir interfaces, portas e modo observado em `media status` e a conferir os endereços em `network check`. A mesma consulta NG alimenta a projeção opcional e as métricas já usadas pela CLI. A VM confirmou repouso, processamento em userspace durante PCMA, indisponibilidade parcial e continuidade das chamadas. A [matriz da revisão](TEST_MATRIX.md#revisão-dos-diagnósticos-de-mídia) registra o candidato verificado. Permanecem pendentes os ensaios nos clientes Windows nativos e a capacidade em bancada dedicada.

O Doctor passou a mostrar sessões, ocupação de portas e encaminhamento a partir das estatísticas locais do RTPengine. A [evidência do candidato](TEST_MATRIX.md#diagnóstico-de-mídia-no-doctor) cobre a chamada PCMA e o caso de NG indisponível. As próximas verificações de ambiente incluem clientes nativos Windows e medidas comparáveis na bancada de capacidade.

A [prova funcional em kernel](TEST_MATRIX.md#encaminhamento-em-kernel-na-vm) confirmou o modo reportado pela CLI com contadores PCMA positivos nas duas pernas. As quatro chamadas em userspace e kernel preservaram o áudio e a limpeza. A prova usou o candidato já publicado e o verificador opcional na VM isolada.

A [conferência de configuração do Doctor](TEST_MATRIX.md#integridade-da-configuração-no-doctor) usa `--token-file` com `config:read` para comparar o arquivo OpenSIPS e a revisão aplicada. A VM verificou divergência de bytes, sessão inválida e retorno à igualdade depois de restaurar a cópia de teste. Continuam pendentes os clientes Windows nativos e a bancada dedicada. As dependências de diagnóstico e administração estão registradas na [matriz de contratos](API_DEPENDENCIES.md).

A revisão de `media codecs` passou a mostrar capacidades do binário Debian instalado e codec RTP predominante da sessão local com `--session`. A [prova em Debian](TEST_MATRIX.md#capacidades-e-codec-de-sessão) confirmou PCMA observado nas duas pernas em userspace e kernel, preservação do inventário com sessão indisponível e as regressões de áudio. O relatório conserva explícitas as fontes de negociação e capacidade por instância ainda pendentes.

A [prova de transcodificação do NG primário](TEST_MATRIX.md#conversão-pcma-e-g729) confirmou PCMA ↔ G.729 em userspace. A CLI apresentou os dois contextos ativos, seus contadores e a liberação após o BYE. A captura confirmou SDP, RTP e áudio nos dois destinos. Clientes Windows nativos e medições em bancada dedicada seguem pendentes.

A [prova RC.2 por instância](TEST_MATRIX.md#contadores-por-instância-rc2) confirmou `media status --rc2` com sessões, contextos e contadores atribuídos à unidade verificada. Standard e Luminor Optimized converteram PCMA ↔ G.729 com payloads idênticos e mantiveram os contadores isolados. Os contratos para workers, quotas, latência e deadlines seguem pendentes.

O [cotejo da rede com a revisão OpenSIPS](TEST_MATRIX.md#cotejo-de-sockets-e-contadores-de-rede) confirmou os dois sockets esperados após rollback e detectou uma revisão divergente sem alterar a operação ativa. O Doctor conferiu rotas e contadores IPv4/IPv6 do namespace. A validação visual nos clientes Windows nativos e a bancada dedicada seguem pendentes.

A [prova de endereço anunciado e NAT](TEST_MATRIX.md#endereço-de-mídia-anunciado-e-nat) confirmou a declaração do arquivo RTPengine, o SDP e tráfego traduzido em ambas as pernas. A verificação usa `--media-config` em network check ou Doctor e conserva a distinção entre endereço declarado e tradução efetiva. Ainda depende de confirmação própria a configuração de NAT de cada ambiente de instalação.

A [prova de conectividade PostgreSQL](TEST_MATRIX.md#consulta-postgresql-no-doctor) confirmou a consulta SQL somente leitura com a identidade local pelo socket Unix. O Doctor distinguiu aceitação de conexões de autorização para a consulta. A verificação usa `--postgres-database` e foi reproduzida no PostgreSQL 17 da VM.

A [prova de certificados TLS no Doctor](TEST_MATRIX.md#certificados-tls-da-revisão-no-doctor) confirmou datas do PEM de servidor associado à revisão aplicada e a recusa de links no caminho final. O ensaio em QEMU conferiu, por conexão TLS com credencial sintética, o certificado realmente servido pelo OpenSIPS da fixture. A confirmação do certificado servido em produção ainda exige evidência do ambiente correspondente.

A [prova da fila CDR](TEST_MATRIX.md#ocupação-da-fila-cdr-no-doctor) confirmou autorização, saturação da fila, replay para PostgreSQL e indisponibilidade da origem após parar o spool. O diagnóstico usa `--cdr-token-file` e depende do socket de métricas configurado na API. A fila do executor de implantação e a ocupação da fila do coletor SIP Ladder seguem sem diagnóstico próprio.

A [prova da fila de implantação](TEST_MATRIX.md#fila-de-implantação-no-doctor) confirmou pendência, recusa de um segundo pedido, rollback, recuperação e liberação do slot sob o executor real. Com a mesma sessão usada na verificação de integridade, o Doctor passou a distinguir a última solicitação da revisão aplicada. A ocupação da fila SIP Ladder continua sem uma fonte integrada.

A [prova de contadores do SIP Ladder](TEST_MATRIX.md#contadores-do-sip-ladder-no-doctor) confirmou dois metadados no PostgreSQL, seis descartes por fila cheia no intervalo e isolamento das amostras após reinício. Use `--sip-ladder-counters` com acesso autorizado ao journal. A ocupação instantânea da fila ainda depende de uma fonte própria.

O [relatório executivo](EXECUTIVE_REPORT.md) consolida os entregáveis da CLI e as pendências de homologação. A aplicação experimental da série sobre `78e6dd6` em diretório descartável reproduziu o binário publicado byte a byte e passou nos contratos reais em contêiner. A repetição na VM com kernel, G.729, NAT, TLS e CDR validou o mesmo candidato. A inspeção visual dos clientes Windows nativos e a bancada dedicada permanecem pendentes.

A [prova funcional de concorrência](TEST_MATRIX.md#continuidade-com-duas-chamadas-sobrepostas) confirmou dois diálogos PCMA sobrepostos, áudio nas quatro pernas e drenagem completa, com e sem diagnósticos. O [protocolo da bancada dedicada](INTEGRATION_PLAN.md#comparação-de-desempenho-da-cli) mantém a campanha de capacidade e estabilidade como pendência separada.

A [prova do security status](TEST_MATRIX.md#política-de-segurança-compilada-da-revisão-aplicada) confirmou a projeção autorizada da revisão ativa, com regra de origem, limites CAPS compilados e datas do PEM de servidor. A aplicação efetiva de quotas e políticas de acesso continua sujeita à verificação no ambiente de destino.

A [prova de ACL e limite de ingresso no fio](TEST_MATRIX.md#acl-e-limite-de-ingresso-no-fio) confirmou 403, 503, preservação da sessão admitida, limpeza após CANCEL e nova admissão com o lab26 autenticado na VM isolada. O controle com módulos Debian confirmou as recusas e reteve uma sessão durante a janela de observação da limpeza. O ensaio dessa etapa cobriu o limite individual. A qualificação de capacidade sustentada segue pendente.

A [prova do limite global de ingresso](TEST_MATRIX.md#limite-global-de-ingresso-no-fio) confirmou recusa global 503, preservação de duas sessões NG, limpeza individual após CANCEL e readmissão após a janela com OpenSIPS lab26. A qualificação sob carga sustentada permanece pendente.

A [prova da quota de sessões por trunk](TEST_MATRIX.md#quota-de-sessões-por-trunk-no-fio) confirmou o 503 específico após a janela de CAPS, a preservação da sessão pendente e a readmissão após CANCEL com lab26. A execução também confirmou os limites individual e global na mesma fixture.

A [prova de liberação após 486](TEST_MATRIX.md#liberação-de-sessão-após-486) confirmou o encerramento das transações observadas, lista NG vazia e readmissão no mesmo trunk de uma vaga com lab26. A observação anterior com módulos Debian continua registrada na matriz.

A [revalidação da composição com o spool CDR](TEST_MATRIX.md#revalidação-da-composição-com-o-spool-cdr) aplicou a série da CLI sobre a exportação descartável de `918ed7a`. O candidato reproduziu o SHA-256 publicado e a VM confirmou a saturação, o replay e a indisponibilidade do novo spool pelo Doctor. A integração segue sob decisão do responsável.

A [prova com OpenSSH nativo do Windows](TEST_MATRIX.md#openssh-nativo-do-windows) confirmou pré-login institucional, SGR e Unicode após autenticação, recusa de chave de host divergente e compatibilidade com comandos remotos, SCP e SFTP. A inspeção visual em Windows Terminal e PuTTY para Windows segue pendente.

A [prova de disponibilidade do banner](TEST_MATRIX.md#disponibilidade-e-permissões-no-banner) confirmou a permissão do socket para um usuário comum e os estados do RTPengine durante parada e recuperação. Após desligar o Node Agent, o banner continuou disponível e exibiu Unknown.

A [prova de cor antes da autenticação](TEST_MATRIX.md#cores-antes-da-autenticação) verificou o azul e o reset nos atributos do console Debian. O OpenSSH e o PuTTY trataram os controles do aviso sintético de formas diferentes. Use o aviso institucional em texto simples para os clientes e mecanismos previstos.

A [prova de inventário nftables](TEST_MATRIX.md#inventário-autorizado-do-nftables) confirmou leitura autorizada, recusa para usuário comum e igualdade do ruleset estático antes e depois. O security status projeta o estado da leitura e omite os nomes da tabela e da cadeia da fixture.

A [comparação com a CLI da baseline](TEST_MATRIX.md#comparação-com-a-cli-da-baseline) detectou e corrigiu a troca da linha textual de `media sessions`. O candidato `66a9816d` foi validado lado a lado com a baseline para os diagnósticos legados, o limite NG e as consultas da API real.

O [pacote de suporte sanitizado](TEST_MATRIX.md#projeção-sanitizada-do-pacote-de-suporte) passou a incluir contagens de rotas e mídia, a versão no manifesto e os IDs da revisão aplicada sob opção explícita e integridade confirmada. A VM confirmou a omissão dos IDs sem opção, com perfil viewer e com divergência local.

A [prova de codecs no Doctor](TEST_MATRIX.md#capacidades-do-binário-no-doctor) confirmou a equivalência do inventário local de `--media-codecs` e a classificação da indisponibilidade da consulta com o serviço de mídia respondendo.

A [prova HTTP da Management API no Doctor](TEST_MATRIX.md#resposta-http-da-management-api-no-doctor) confirmou a recusa anônima na rota protegida. Após parar o processo na fixture, o diagnóstico HTTP retornou `UNKNOWN` e o ping NG seguiu em `PASS`.

A [auditoria Go de a1637d8](TEST_MATRIX.md#auditoria-go-do-candidato-a1637d8) conferiu o hash do binário publicado, retornou zero achados no catálogo oficial consultado e repetiu testes globais, vet e detector de corridas na revisão exportada.

A checagem local de upgrade verifica os manifestos e os arquivos do bundle unificado com digest de referência. A fixture histórica do empacotador oficial confirmou 14 arquivos, recusa de divergências e escopo de integridade. O executor empacotado de `upgrade --apply --alpha-only` exige a compatibilidade do trio instalado e das migrações. [Atualização do Alpha](../../installation/unified-debian13.md#atualização-do-plano-administrativo)

A checagem de recuperação conferiu o manifesto privado, o dump PostgreSQL e a igualdade da revisão indicada. As duas VMs Debian 13 no Ryzen passaram backup, retomada após interrupção, restauração e reboot pela CLI instalada. [Procedimento e evidências](../../installation/restored-clean-debian13.md#prova-da-cli-instalada-no-ryzen)

A [fixture para inspeção visual nativa](TEST_MATRIX.md#preparação-da-inspeção-visual-no-windows) disponibiliza sessões descartáveis para Windows Terminal e PuTTY sem publicar portas. A preparação e a limpeza foram verificadas. O registro visual dos dois clientes e a comparação de carga em bancada dedicada permanecem pendentes.

A [revalidação sobre 0505cd9](TEST_MATRIX.md#revalidação-da-composição-sobre-0505cd9) combinou a série da CLI com a revisão comum às duas branches principais consultadas. O build permaneceu idêntico. A VM confirmou chamadas sobrepostas com áudio, replay do CDR e rollback pelo executor. A homologação depende da prova gráfica nativa e da bancada dedicada.

A [consulta de papéis administrativos](TEST_MATRIX.md#catálogo-administrativo-de-papéis) usa o contrato `users:manage` e confirmou leitura autorizada, recusas 401 e 403 e regressão da CLI anterior. A aplicação de permissões pelas demais rotas e MFA seguem com recortes próprios de evidência.

A [consulta TLS local](TEST_MATRIX.md#negociação-tls-de-um-listener-local) conferiu no OpenSIPS real a cadeia, o nome, a versão, a cifra e o certificado público servido. A VM confirmou também as recusas de CA e nome incompatíveis e de PEM com permissões amplas. A inspeção visual nativa e a bancada dedicada seguem pendentes.

O [amostrador da CLI](TEST_MATRIX.md#amostragem-da-cli-para-a-bancada-dedicada) passou pelas regressões de agendamento, descritor conferido, cancelamento e saídas, com ensaio de duas janelas do binário real em Debian sem rede. A série de capacidade com gerador externo e a inspeção gráfica Windows seguem pendentes.

A [prova do amostrador com chamadas reais na VM](TEST_MATRIX.md#correlação-da-amostragem-com-chamadas-pcma) correlacionou a referência e os diagnósticos com os timestamps de duas chamadas PCMA sobrepostas e confirmou áudio íntegro e drenagem NG. A homologação de carga depende da reserva do SBC dedicado e de gerador externo. A inspeção dos clientes gráficos Windows continua pendente.

A [prévia de cabeçalhos SIP](TEST_MATRIX.md#prévia-de-cabeçalhos-sip-pelo-simulador) usa o simulador publicado pela API para INVITE inicial e resposta ao INVITE. A prova real confirmou as regras, a revisão, as recusas e a simulação numérica legada e V2.

O [aceite funcional do candidato](TEST_MATRIX.md#aceite-do-candidato-na-composição-f4639a0) repetiu a composição sobre `f4639a0` e reproduziu o binário de `e401806` byte a byte. Os dois perfis QEMU terminaram com código zero. O [relatório executivo](EXECUTIVE_REPORT.md#conferência-dos-entregáveis-e-do-aceite) identifica os entregáveis, as dependências e os gates externos.
