# Backlog de desenvolvimento

| Fase | Entrega e dependências |
| --- | --- |
| P0 | Preflight em Debian 13, versões reproduzíveis, laboratório isolado, B2BUA, áudio bidirecional, primeiro transcoding e baseline |
| P1 | Trunks, autenticação, registro, estados, cancelamento e correlação sobre o B2BUA da P0 |
| P2 | Perfis de mídia, codecs, SRTP, NAT, DTMF e admissão sobre o laboratório da P0 |
| P3 | Pacotes, instalador, serviços, firewall e CLI em VM limpa |
| P4 | API, Node Agent, PostgreSQL, autenticação e publicação de configurações |
| P5 | Roteamento local, manipulações, failover e equivalência do simulador |
| P6 | Console web usando as operações reais de P4 e P5 |
| P7 | CDR, métricas, traces, correlação e diagnóstico sobre as engines |
| P8 | Hardening, recuperação, backup, restauração e atualização |
| P9 | Matriz completa, testes em VM e cloud, carga, soak de 72 horas, correções e release |

Os critérios de cada fase e da homologação continuam definidos no plano mestre, seções 45 e 50. As metas de carga e os requisitos de evidência estão nas seções 39–42.

As frentes de mídia, rede, roteamento e console podem avançar em paralelo quando trabalham sobre contratos estáveis. Consulte o [registro de integração da Alpha](docs/development/alpha-workstreams.md) para dependências, responsáveis e evidências. A homologação mantém os critérios do plano mestre.

O manifesto `210732ab` já tem CycloneDX 1.5 consolidando o Debian instalado, os binários Go e npm. Os três assets do Console foram reproduzidos com mapa de fontes isolado. O CycloneDX v3 registrou 1.478 vínculos Debian e os comprovantes de 460 pacotes. A auditoria da candidata `7275913d` classificou as 46 cláusulas e preservou as duas escolhas com mais de um provedor instalado. O manifesto `7275913d` confirmou o arquivo `LICENSE` do RTPengine. Obter a declaração de distribuição para os três pacotes Luminor sem documento, comprovar as licenças aplicáveis e completar a procedência de build das engines. O SBOM v4 já registra os Build IDs e os metadados ELF disponíveis, incluindo GCC 14.2.0 nos módulos e no RTPengine. [Evidência ELF](docs/installation/unified-debian13.md#identificadores-de-compilação-das-engines-distribuídas). [Documentos dos pacotes](docs/installation/unified-debian13.md#documentos-de-licença-nos-pacotes-distribuídos). [Resolução offline](docs/installation/unified-debian13.md#resolução-das-cláusulas-debian-restantes). [Auditoria Debian](docs/installation/unified-debian13.md#dependências-debian-e-cobertura-de-evidências-de-licença). [Inventário e hashes](docs/installation/unified-debian13.md#inventário-consolidado-do-manifesto-210732ab).

A prova local da P7 com as guardas de captura e conclusão passou no Alpha `6e5b0e17`, manifesto `210732ab`. A publicação e o rollback passaram com o Alpha instalado desse manifesto. A captura, a restauração e a chamada de continuidade da P8 passaram com o mesmo pacote. Os três cortes também passaram com o snapshot verificado, destino limpo, rollback pré-commit e preservação pós-commit. [Recuperação dos cortes](docs/installation/restored-clean-debian13.md#preparação-das-provas-de-corte-do-manifesto-210732ab). [Captura, recuperação e hashes](docs/installation/restored-clean-debian13.md#backup-w2r2-com-o-alpha-empacotado-em-6e5b0e17). [Publicação e rollback](docs/architecture/routing-manager-v2.md#publicação-e-rollback-no-alpha-empacotado). O preflight da P7 na Lightsail em 26/12 confirmou que o laboratório ainda precisa de um volume ext4 separado. [Inventário do dispositivo](docs/development/call-health-intelligence.md#preflight-externo-do-manifesto-210732ab-em-26122026). QG7 e o cenário integral com 72 horas exigem bancada comparável e gerador separado. [Dois boots da candidata](docs/installation/unified-debian13.md#repetição-dos-dois-boots-no-alpha-com-paridade-w2).

A comparação HEP/SQL confirmou 18 perdas por falha de gravação e `partial=false` durante a queda do PostgreSQL. A implementação passou com `--expect-outage marked` no bundle derivado `17f958a2`. A candidata completa `7275913d` foi empacotada com o coletor, a migração e o restore de `5bd5a8c5`. [Pacote e inventário](docs/installation/unified-debian13.md#candidata-completa-com-a-marca-do-sip-ladder). A prova persistente local P7 passou em `7275913d`. O Chrome consultou após reboot o CDR, o Ladder e duas tentativas de roteamento do mesmo failover nesse manifesto. [Evidência do Console](docs/installation/v0.1.0-debian13-validation.md#consulta-do-failover-pós-reboot-na-candidata-7275913d). O coletor do pacote completo marcou a perda após uma interrupção real do PostgreSQL, com RTP e RTCP contínuos. [Controle e interrupção na candidata](docs/installation/v0.1.0-debian13-validation.md#marca-de-captura-parcial-na-candidata-completa-7275913d). A captura e o restore P8 passaram no mesmo manifesto, com a marca do Ladder preservada. Os três cortes passaram com o mesmo backup e preservaram a marca após o commit. O próximo passo da P7 é repetir o preflight em leitura com o ext4 dedicado já disponível, antes da instalação externa. QG7 exige bancada dedicada. [Cortes da candidata](docs/installation/restored-clean-debian13.md#recuperação-após-três-cortes-no-manifesto-7275913d). [Backup e restore da candidata](docs/installation/restored-clean-debian13.md#backup-e-restore-com-a-marca-do-sip-ladder-no-manifesto-7275913d). [Prova P7 da candidata](docs/installation/unified-debian13.md#persistência-p7-na-candidata-7275913d). [Validação local](docs/installation/v0.1.0-debian13-validation.md#validação-da-marca-de-captura-parcial). [Comparação HEP/SQL](docs/installation/v0.1.0-debian13-validation.md#comparação-hep-e-sql-durante-indisponibilidade-do-postgresql). A prova de independência da telefonia e o replay do CDR já passaram no manifesto `210732ab`. [Resultados da suspensão](docs/installation/v0.1.0-debian13-validation.md#continuidade-da-telefonia-sem-backend-no-manifesto-210732ab).

A revisão QG1 confirmou a política fail-open do SIP Ladder. O incremento proposto é expor perdas conhecidas no histórico já persistido. A indicação deve permanecer após a reconciliação de ACK, respeitar identidade e retenção e ser aplicada após a volta do banco mesmo sem novo HEP. Limitar o buffer de marcadores e contar saturação. A prova deve cobrir cessação, banco indisponível, reentrega idempotente, tombstones, retomada e tráfego SIP inalterado. Um replay de mensagens exige identidade estável por datagrama admitido e controle de duplicação quando o resultado de um commit é incerto.

O opt-in `observability.routing_admission` integra recusas de quota e taxa anteriores ao B2BUA ao perfil Standard/r2. A prova de quota e replay passou no Debian recuperado com a base `7275913d` e as alterações de `2b50ada4`. O preflight confirmou a capacidade do pacote de configuração. O manifesto `ca5c15c8` entrega a versão coordenada do par W2. A candidata passou a persistência P7 no perfil padrão e a prova de quota com a1, replay e restore em dois guests limpos. A P7 externa aguarda ext4 dedicado. Repetir o preflight em leitura sob a fila da Lightsail assim que o volume existir e conferir sua identidade com `findmnt` e `lsblk`. O cenário integral, QG7 e o soak de 72 horas ainda exigem bancada autorizada. [Backup e restore](docs/installation/restored-clean-debian13.md#backup-e-restore-de-recusas-no-manifesto-ca5c15c8). [Pacote e inventário](docs/installation/unified-debian13.md#candidata-integral-com-admissão-standardr2). Descarte de candidatos e quotas dentro de uma chamada admitida continuam no escopo do Routing Trace por chamada. [Gates e diagnóstico](docs/development/call-health-intelligence.md#opt-in-de-recusas-no-perfil-standard-com-routing-trace-r2).

O [relatório parcial de homologação](docs/installation/v0.1.0-qualification-report.md) consolida as provas da candidata e indica quais critérios da seção 50 exigem verificação adicional antes da release.

A Visão geral lista identificadores de sessão do RTPengine e a consulta durante uma chamada passou no Chrome com o backend da candidata. O pacote `ec6c1daa` passou a instalação limpa e a visualização sem montagem de teste. Reunir a consulta de sessão ativa e as demais operações da seção 50 na mesma topologia de homologação. [Evidências](docs/installation/v0.1.0-debian13-validation.md#sessão-de-mídia-observada-durante-chamada-real).

O manifesto `ec6c1daa` repetiu a persistência P7, o replay e o restore P8 de a1, além da consolidação do SBOM. A próxima prova local de recuperação é repetir os três cortes no mesmo manifesto. A repetição externa depende de ext4 separado. [P7 e SBOM](docs/installation/unified-debian13.md#persistência-p7-na-candidata-ec6c1daa) · [P8](docs/installation/restored-clean-debian13.md#backup-e-restore-de-recusas-no-manifesto-ec6c1daa).

## Retomada de homologação persistente P7

O bundle defer7 e a raiz Debian foram recuperados do VHDX em modo somente leitura. A prova local passou os dois boots no QEMU 10.0.13, incluindo verificação da fila offline, replay, Ladder pós-reboot e downgrade. A próxima prova P7 exige laboratório externo autorizado, montagem ext4 dedicada e fila exclusiva no caso da Lightsail. Preservar o mesmo manifesto e as capturas HEP e SQL para investigar a falha anterior em caso de recorrência. [Prova local](docs/architecture/rtp-ng-context-identity.md#recuperação-do-bundle-e-retomada-da-vm-em-wsl-separado).

A fixture Debian 13 do bundle `d09edc0` passou instalação com credenciais systemd nativas, retenção padrão, reboot, replay idempotente e downgrade do spool. A próxima validação de P7 é repetir o bundle no laboratório funcional externo autorizado e obter baseline comparável para QG7. [Resultado](docs/architecture/rtp-ng-context-identity.md#resultado-dos-dois-boots).

O bundle local `d09edc0` integra identidade NG por contexto e remoção imediata somente da tentativa inicial exclusiva com confirmação. O build8 passou os controles de fio, fault injection, W2 concorrente e DTMF. A configuração pareada exige preservar a seleção v1 na instalação e na recuperação. A fixture QEMU comprovou o ciclo de instalação e recuperação do spool descrito acima. A lacuna de mídia observada durante proposta sendonly recusada em ambos os modos permanece em P2; o controle sendrecv recusado passou. Após o gate local, permanecem a validação funcional externa autorizada, QG7, cenário integral da matriz e soak de 72 horas em bancada adequada. [Checkpoint](docs/architecture/rtp-ng-context-identity.md#bundle-integral-e-fixture-p7).

A P8 também comprovou captura e restauração do journal ativo r2 com o mesmo bundle. Um guest recuperou a tentativa original byte a byte e registrou uma segunda chamada, conferindo a proveniência de cada tentativa com o PostgreSQL. O ensaio usa backup somente leitura e a fixture offline da P8. Para a próxima prova da P7, confirmar um volume persistente separado de `/` e `/var/lib`, reservar a fila exclusiva do laboratório externo e executar a instalação opt-in, chamada, reboot, replay e rollback do bundle. [Recuperação r2](docs/installation/restored-clean-debian13.md#recuperação-composta-do-journal-de-roteamento-r2) · [Pré-requisito de armazenamento](docs/development/call-health-intelligence.md#pré-requisito-do-perfil-persistente-na-lightsail).

O recorte P2 repetiu a recusa de `sendonly` no ngid8. O atraso da mudança de direção preservou o RTP nas três janelas com NG v1 e legado. O par W2 diferido com Routing Trace r2 passou preflight, instalação e dois boots em Debian 13 isolado, incluindo o replay da fila W2. O próximo gate é repetir a prova funcional no laboratório externo autorizado e executar o cenário integral, incluindo QG7 e soak, na mesma candidata. [Evidências de mídia e instalação](docs/architecture/rtp-ng-context-identity.md#continuidade-de-mídia-com-re-invite-sendonly-recusado).

O failover transacional passou após o rearme condicionado à confirmação do delete exclusivo. O SIP Ladder foi recompilado com a reconciliação de respostas fora de ordem. O ciclo Routing Trace r2 do par W2 conserva a confirmação explícita de cada fase, e o prazo terminal padrão revelou uma janela W2 sem recibo de fechamento. O próximo incremento W2 deve validar o limite lógico da janela no BYE com RTP retido, incluindo repetição do delete, isolamento de branch e admissão dos relatórios anteriores ao corte. [Quadros e evidências](docs/architecture/rtp-ng-context-identity.md#downgrade-coordenado-do-spool-com-w2-diferido).

O fechamento W2 com retenção padrão passou nos controles de fio e nos dois boots com o bundle `0.1.0~ngid8defer4+w2deferred1`. O retorno r2 e a fase r1 admitiram RTCP dos dois emissores da tentativa vencedora. Para P8, capturar um backup W2 de formato 2 dessa instalação e restaurá-lo em outro Debian 13 limpo, com o mesmo manifesto, nó e capture ID 271, backup somente leitura e ext4 dedicado. Comparar journals, arquivos frios, filas e PostgreSQL, drenar as filas e completar uma nova chamada com áudio e RTCP. Os gates externos da P7 e a campanha de capacidade e estabilidade continuam pendentes. [Fechamento e reboot](docs/architecture/rtp-ng-context-identity.md#fechamento-w2-durante-a-retenção-rtp) · [Recuperação P8](docs/installation/restored-clean-debian13.md).

O bundle `0.1.0~ngid8defer5+restore2+w2deferred1` passou reboot, replay, downgrade e retorno da P7, além de captura, restauração, chamada de continuidade e os três cortes abruptos da P8 no QEMU. No laboratório externo autorizado, confirme uma montagem ext4 separada de `/` e `/var/lib`, reserve a fila exclusiva e repita instalação, failover, reboot, replay e rollback com o mesmo manifesto. Reserve ambiente e gerador comparáveis para QG7 e para a campanha integrada de 72 horas. [Reboot P7](docs/architecture/rtp-ng-context-identity.md#reboot-e-downgrade-no-manifesto-usado-pela-p8) · [Cortes P8](docs/installation/restored-clean-debian13.md#cortes-abruptos-no-mesmo-backup-w2r2).

A prova da seção 50 expôs a recusa do re-INVITE após failover. O bundle `0.1.0~ngid8defer7+w2deferred1` passou o controle NG da branch vencedora, a prova instalada com administração suspensa e a recuperação composta P8 com cortes. O reboot P7 recuperou as filas e o downgrade isolado passou. Assim que o laboratório local estiver acessível, conferir o disco de evidências da repetição HEP e rodar a fixture atualizada no mesmo manifesto. Correlacionar HEP, o log SQL e o estado de quem bloqueia a escrita antes de alterar o coletor. [Recibos e pacote](docs/architecture/rtp-ng-context-identity.md#recibos-w2-da-tentativa-vencedora) · [Reprodução P7](docs/architecture/rtp-ng-context-identity.md#coleta-sql-da-chamada-pós-reboot).

## Retomada sobre `5c6649d`

A prioridade de retomada P0 é engenharia convencional da classe A. A recusa de um final estabelecido sem stream utilizável reutiliza o seletor do próprio plano da chamada e evita atingir a aplicação. A revisão de arquitetura confirmou a ordem de validação de geração e tags, e exigiu excluir fragmentos e finais do estabelecimento inicial. A preparação antecipada dos bytes de ofertas permanece no recorte já validado. [Checkpoint e gates](TEST_MATRIX.md#checkpoint-rtpengine-em-13122026)

Para falhas após aplicação, mantenha vivo o grafo confirmado enquanto a requisição prepara mídias, sockets, handlers e SDP candidatos. Adquira a diferença de quota antes da publicação e preserve os objetos ativos e o cache anterior até a confirmação da geração sob o lock de escrita. Em erro, descarte apenas os recursos candidatos e devolva o excedente da quota. O caminho oferta/resposta nativo da versão fixada aplica a mídia antes de formatar o SDP. A reaplicação dos SDPs recuperou áudio com perda mensurável de continuidade, por isso não atende aos critérios de rollback. [Resultado da reaplicação](docs/development/media-codec-transitions.md#falha-de-reescrita-depois-da-aplicação-do-grafo)

Amplie a injeção registrada para etapas internas de preparação, aquisição de quota, confirmação e descarte. A prova ainda exige identidade de descritores e handlers, continuidade RTP e RTCP, endpoints aprendidos, cache SDP, operações NG repetidas com cookies iguais e novos, concorrência com DELETE e ausência de sessões residuais. A P1 de retomada mantém as correções SIP já integradas e ainda requer a matriz de referências TM, UDP/TLS após transporte, respostas tardias e cleanup bilateral. Capacidade, soak de 72 h e o cenário integral do capítulo 50 seguem como critérios da release.

Sobre `68d6429`, a vista antecipada passou a renderizar os codecs e o MID da seção rejeitada sem descritor, usando a segunda seção para a conexão da sessão. A seção ativa pega emprestados os descritores existentes durante a formatação. A omissão de MID e a seleção de sockets diferente continuam pelo caminho nativo. A próxima fronteira é o preparo das interfaces e dos mapas de sockets de ambas as pernas, seguido da publicação dos codecs e sinks. A reserva antecipada de portas protege os retornos do alocador, e o teste após aplicação permanece como verificação independente da publicação do grafo. [Evidência funcional](TEST_MATRIX.md#preparo-de-sdp-com-duas-seções)

A regressão `--section-growth-rollback` reproduziu a destruição da chamada em `f0f6bf1` quando faltou o wildcard do remetente. O candidato agora reserva os dois pares para o recorte de novas seções RTP/AVP com interfaces estáveis e devolve reservas parciais antes de `call_apply_mono_dialogue`. Os dois sentidos, a concorrência, o retry na mesma geração e a liberação completa do pool passaram. A ampliação a escolha de interface, mux ou contextos fora desse recorte precisa modelar os mapas de cada perna. A publicação posterior em userspace deve preservar as referências de `packet_stream` e `stream_fd` lidas pelos callbacks. A publicação no kernel exige verificar a troca dos destinos por socket local. [Evidência do alocador](TEST_MATRIX.md#reserva-de-portas-para-crescimento-de-seção)

A P1 repetiu as quatro chamadas UDP do bloqueio local com o RTPengine de `b18b506`. Os casos anteriores de BYE e CANCEL continuam aproveitáveis. A integração do patch TM local depende ainda do controle negativo da liberação e da prova do retorno `-2` da rota local. As falhas reais após tentativa de transporte UDP/TLS têm gate separado. [Repetição e pendências](TEST_MATRIX.md#repetição-do-ensaio-tm-antes-do-transporte)

Sobre `c4ea94f`, a publicação reversível das filas RTP foi exercitada no defer PCMA. A próxima etapa reaproveita esse mecanismo em mudanças de direção de uma chamada PCMA ↔ G.729 com codecs e endpoints fixos. Projete a demanda a partir dos handlers instalados, incluindo rotas em hold. Adquira o delta atômico antes das trocas, reconcilie o vetor efetivo após aplicá-las e devolva apenas o delta se a troca for revertida. O cache, o recibo e o SDP ficam para depois da confirmação. As novas verificações incluem quota concorrente, continuidade no transcodificador, RTCP com tradução de SSRC e teardown concorrente. Trocas de codecs ou endpoints exigem preparação e publicação de estado adicional. [Injeções e escopo](TEST_MATRIX.md#rollback-na-publicação-da-direção-rtp)

A disputa entre DELETE e falha da confirmação do defer PCMA passou em UBSan. Use o mesmo controle como referência na transcodificação, acrescentando a devolução da quota. A expiração concorrente ainda requer ensaio próprio. [Resultados](TEST_MATRIX.md#rollback-na-publicação-da-direção-rtp)

O defer NG já projeta e reserva as duas rotas PCMA ↔ G.729 antes de alterar a direção, reconcilia o uso instalado e devolve o delta ao restaurar as filas. A bancada comprovou a continuidade com codecs fixos. A extensão PCMU ↔ G.729 passou em hold, resume, alternância unidirecional, saturação e rollback com mídia bidirecional. Os próximos gates cobrem troca de codecs, outros pontos de falha, encerramento concorrente com quota e o ciclo SIP do OpenSIPS. As validações de portas e Adaptive Media Engine continuam no plano. [Escopo e testes](docs/development/media-codec-transitions.md#rollback-de-direção-com-transcodificação-pcma--g729)

A bancada comprovou a troca simétrica de ponte PCMA ↔ PCMU com os mesmos sockets e rollback após cada troca. O próximo incremento prepara uma ponte que passa a transcodificar G.711 ↔ G.729. Generalize o plano em duas pernas e projete o delta de quota antes de publicar handlers e caches. Inclua no commit transacional a tradução de RTCP e a vida útil dos objetos por SSRC. Preserve o checkpoint negativo do caminho geral. [Evidências](TEST_MATRIX.md#rollback-na-publicação-da-direção-rtp)

Sobre `69a0e1f`, as fixtures já exercitam o preparo e o descarte privado do transcoder. A publicação reinicia o sequenciamento do monólogo e deve suceder todas as operações falíveis sob o lock da chamada. O próximo gate integra essa fronteira aos dois candidatos, à reserva de quota, ao SDP e ao recibo NG, com RTP e RTCP durante as falhas. [Preparo privado](docs/development/media-codec-transitions.md#preparo-privado-de-handlers-g711g729)

A confirmação NG prepara e troca as duas pernas para converter uma ponte G.711 em transcodificação G.711/G.729. O próximo gate cobre o retorno para ponte, as falhas do grafo geral e a integração à renegociação SIP, cuja política precisa considerar a aquisição de quota no final. [Escopo validado](docs/development/media-codec-transitions.md#confirmação-ng-da-troca-de-ponte-para-g729)

A mesma transação NG já confirma a volta à ponte, mantendo a quota antiga até validar o uso zero. O próximo incremento precisa vincular a política de SDP por perna no OpenSIPS à confirmação, aos abortos e ao encerramento SIP. Os gates gerais do grafo e de integração permanecem. [Volta à ponte](docs/development/media-codec-transitions.md#confirmação-ng-da-volta-de-g729-à-ponte)

O OpenSIPS passa a seleção autorizada do re-INVITE ao PREPARE da geração NG. A bancada cobre ida, volta, CANCEL, readmissão após retry e recusa de COMMIT em PCMA e PCMU. O BYE com re-INVITE pendente correlaciona as transações das duas pernas e libera a mídia também no timeout do destino. A matriz PCMA/SDES confirmou rekey nos dois sentidos em userspace e kernel, fallback AUTO e controles de recusa. A homologação de AME ainda exige SIP Only, os demais codecs e perfis de segurança, observabilidade por sessão e carga externa sustentada. [Seleção e evidências](docs/development/media-codec-transitions.md#seleção-autorizada-no-re-invite) · [Readmissão](docs/development/media-codec-transitions.md#readmissão-após-retry-da-geração-deferida) · [BYE pendente](docs/development/media-codec-transitions.md#encerramento-com-re-invite-pendente) · [SRTP](docs/development/media-p2.md#matriz-integrada-de-srtp-e-encaminhamento)

## Auditoria de retomada sobre `820dd4a`

O checkpoint auditado é `820dd4a` na branch `feature/luminor-sbc-v0.1`. `origin/main` e a branch remota de trabalho apontavam para o mesmo commit, e o diretório principal estava limpo. Desde a referência histórica `6ab1cc6a`, dez commits integraram a limpeza do BYE antes do ACK, o CANCEL bilateral, o tratamento do ACK prematuro, a falha antes do transporte do re-INVITE, a comparação de revisões do Alpha e as regras de continuidade. O CI de `820dd4a` passou nas duas branches. [CI da branch](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49140761526) · [CI da main](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49140761979)

A inspeção encontrou 37 worktrees, com alterações preservadas em 15 auxiliares. Ensaios de roteamento, egressos, console e mídia em branches antigas continuam separados do checkout principal. O capítulo 50 agora tem 46 critérios rastreados com evidências delimitadas. A classificação `ISOLADO` preserva o resultado de bancada sem atribuir aprovação ao cenário integral. [Rastreabilidade da homologação](TEST_MATRIX.md#rastreabilidade-da-definition-of-done-v010)

| Fase | Evidência disponível | Pendência em relação ao plano mestre |
| --- | --- | --- |
| P0 | Laboratório Debian, chamada B2BUA e áudio/transcoding verificados | Baseline integrado e comparável de desempenho em bancada dedicada |
| P1 | Trunks e vários fluxos SIP já têm provas. BYE antes do ACK tem correção e regressão registradas | Completar a matriz de recuperação, provar ciclo de vida TM e falhas de transporte, consolidar a evidência de SIP Core |
| P2 | Codecs, quotas, fast path e modos de mídia têm ensaios funcionais isolados. A instalação W2 r2 v3 revelou divergência da porta RTP de origem após 503→200; regressão separada confirmou reutilização da identidade NG entre duas chamadas com retenção terminal | Corrigir [identidade NG e retirada da tentativa](docs/architecture/rtp-ng-context-identity.md), depois completar transições, perfis, quotas e regressões AME/RC.2 previstas |
| P3 | Pacotes, instalador e unidades systemd foram exercitados | Homologar o conjunto da release em VM limpa com os recursos do plano |
| P4 | Identidade, diagnóstico, rascunhos, publicação e recuperação têm evidências | Verificar o cenário integrado de operação e configuração da versão candidata |
| P5 | Roteamento, manipulação e simulador avançaram com provas SIP | Completar failover e encerramento de diálogo tardio, cobertura HMR e publicação integrada |
| P6 | Alpha está ativo na Lightsail com histórico, simulação e comparação | Completar páginas e operações integradas previstas, sujeitas aos gates de publicação |
| P7 | Métricas, SSE, CDR e SIP Ladder passaram em escopos delimitados. W2 com re-INVITE adiado passou a instalação, a coleta de RTCP e o rollback no Debian descartável; preflight e chamadas com o par extraído passaram na Lightsail. CSV da página CDR, exportação comercial observada do período e JSON da captura SIP retida passaram com API e PostgreSQL reais. O r2 registra tronco e hash do perfil por tentativa e passou ativação protegida, instalação, identidades, credenciais nativas, fila em disco, reboot, reentrega e downgrade r2→r1→r2 em QEMU v4 com o `delete-delay=0` do P0. Foram reconciliadas seis sessões, 42 eventos/marcos e 12 tentativas, com filas vazias | Revalidar a persistência na candidata após corrigir a identidade NG e retirada da tentativa, homologar no laboratório autorizado, os fatos comerciais ainda não persistidos, Call Inspector (conteúdo SIP/SDP e diffs mediante política de redação), QoS, retenção e capacidade. [W2](docs/installation/config-deb.md#regressão-funcional-do-par-w2-na-lightsail) · [r2 QEMU](docs/installation/config-deb.md#persistência-e-downgrade-r2-na-fixture-v4) |
| P8 | Backup, restauração e downgrade passaram em escopos isolados | Completar a matriz de confiabilidade, atualização e hardening para a release |
| P9 | Há prova funcional de telefonia durante suspensão administrativa | Executar o cenário integral da seção 50, capacidade, carga e soak de 72 horas em bancada apropriada e preparar a release |

O `FAIL` histórico de BYE antes do ACK continua na matriz. `d18fd95` liberou o slot UAS que aguardava o ACK da resposta convertida e preservou o processamento do BYE diante de ACK atrasado. O `PASS` correspondente exige `200/BYE` e DELETE para a mesma identidade NG do preparo, com a lista de sessões vazia. A prioridade desta rodada é reforçar a prova em torno da transação já corrigida com retransmissão do BYE de ingresso e BYE após confirmação bilateral da recuperação. A contagem completa de referências TM, a devolução das portas e as falhas após tentativa de transporte continuam como gates específicos. [Capturas e critérios](docs/development/media-codec-transitions.md#recuperação-automática-após-488)

## Métricas agregadas de mídia

O Node Agent consulta `statistics` no socket NG local do RTPengine e expõe sete valores agregados em `GET /v1/media/statistics` no seu socket Unix. As leituras concorrentes compartilham a mesma amostra por cinco segundos e a consulta ao daemon tem prazo de um segundo. Uma falha de coleta recebe HTTP 503. O comando e os campos são da versão fixada do relay. [Protocolo NG do RTPengine 12.5.1.31](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/docs/ng_control_protocol.md#statistics-message)

A Management API expõe `GET /api/v1/media/metrics` no endpoint de loopback já existente. O texto segue o formato Prometheus 0.0.4. As séries sob `luminor_sbc_rtpengine_` são `sessions`, `transcoded_media`, `packets_per_second`, `bytes_per_second`, `relayed_packets_total`, `relay_errors_total` e `rejected_sessions_total`. Sessões incluem o total do RTPengine, e o indicador de transcoding representa mídias segundo a engine. As séries são agregadas e sem labels de sessão. Admin e operador usam a permissão `media:read` com sessão Bearer válida. Uma credencial de serviço opcional autoriza somente essa rota e permite coleta independente da sessão humana. [Configuração e rotação](docs/installation/lightsail-alpha.md#coleta-de-métricas-pelo-prometheus)

O bundle `8bf0983` passou com detector de corrida, `go vet`, 50 regressões Python e revisão defensiva independente. Na Lightsail, uma unidade transitória carregou o segredo descartável com `LoadCredential=` dentro do namespace de teste. O modo `LUMINOR_LAB_SYSTEMD_METRICS_CREDENTIAL=1` observou `0 → 1 → 0` sessões e o aumento de 400 pacotes após BYE. O token do coletor continuou válido após o logout, e o stream humano encerrou após a revogação. Token incorreto e uso do token de coleta em stream, sessões, rede, revisões e logout receberam 401. A unidade foi descarregada, o snapshot do host conferiu e o Alpha respondeu HTTP 200.

Em `~/luminor-lab/packages/p7-collector-8bf0983/verified/collector`, o SHA-256 de `metrics.json` é `f205dfee12953c30cee816ad69c05e8717a7fb7b1a24979d2363e106e48cab88` e o de `call.pcap` é `7aee2e4335f97722b19f6c5c302b82802db55b347a16d058ef39057c7c32d5d1`. O ensaio validou o endpoint com um consumidor de teste.

### Métricas Linux

O Node Agent lê `/proc/stat`, `/proc/meminfo` e `/proc/net/dev`. O cache de cinco segundos limita a leitura concorrente. A rota `GET /api/v1/system/metrics` expõe CPU e memória do host e bytes por interface no namespace do agente. A autorização exige `network:read` ou uma credencial Linux própria. As duas credenciais de coleta mantêm escopos independentes. [Configuração](docs/installation/lightsail-alpha.md#métricas-linux)

O candidato `81bac4f` passou revisão independente, detector de corrida, `go vet` e 50 testes Python. Na Lightsail, a suíte com `LUMINOR_LAB_SYSTEMD_METRICS_CREDENTIAL=1` confirmou avanços nos ticks de CPU e nos bytes de `lo`, o mesmo total de memória de `/proc/meminfo` e ausência de interfaces do host no namespace. O delta de `lo` inclui todo o tráfego local da suíte, inclusive PostgreSQL e HTTP. A API recusou tokens trocados e a sessão revogada com 401, e a conta viewer com 403. As regressões SIP, PCMA, SSE, publicação e rollback passaram. O SHA-256 de `~/luminor-lab/packages/p7-linux-81bac4f/verified/linux-statistics.json` é `6c28a9103b9e616d4ef837a929b75ad6e16a68c0e72b21a65b5d2d046e40b262`.

### Ingestão e retenção no Prometheus

O ensaio `ebb4a4b` usou o bundle Alpha `81bac4f` e os pacotes `prometheus` e `promtool` `2.53.3+ds1-2` amd64 do Debian 13.8. Os arquivos foram conferidos com o índice APT e extraídos em diretório privado. O Prometheus iniciou no loopback do namespace da suíte. Os dois jobs autenticados ficaram disponíveis. Uma chamada SIPp produziu `0 → 1 → 0` sessões, e os contadores de mídia e loopback avançaram. Após reiniciar com os dois scrapes desligados, o coletor recuperou valores e timestamps pelo WAL. Nenhum bloco havia sido compactado nesse ensaio.

Em um segundo namespace descartável, dois blocos de 568 bytes foram criados com `promtool`, com amostras separadas por 48 horas. Em testes independentes, a política de 24 h e a de 852 bytes removeram o bloco antigo, mantiveram a amostra recente consultável e incrementaram somente o contador da política exercitada. Essa prova foi repetida em contêiner Debian com limite de 192 MiB e uma CPU. A medição na Lightsail foi funcional. O crescimento do WAL, a compactação sob carga e a retenção prolongada seguem para a bancada de capacidade.

Os artefatos ficam em `~/luminor-lab/packages/p7-prometheus-ebb4a4b`. Os SHA-256 são `2f47a1a0c22ccacbb7c64dbc4209bdc7810bf7abc26cd5d02877fcf2d2dbf6a2` para `verified/prometheus-ingestion.json`, `11f14db3d3fbe72fb9a910da95ee54bf24a9a5a5081d10a8b23597ca2295fd9f` para `retention/time/result.json` e `4d144581fd8e5be1028dd530ecfba488706b61e331ae3aa87504401e694431f0` para `retention/size/result.json`. O Alpha permaneceu na release `81bac4f` com HTTP 200 e fila liberada. [Configuração e reprodução](docs/installation/lightsail-alpha.md#armazenamento-e-retenção)

A prova inicial de interrupção deixou um coletor descartável órfão durante a espera do verificador. O processo foi encerrado pelo PID e caminho de execução conferidos. O ensaio corrigido, com espera periódica, confirmou em três repetições que o verificador termina seu processo Prometheus ao receber `SIGTERM`. Nenhum coletor permaneceu ativo. O SHA-256 de `signal-check.log` é `36e98d2814a2704cfc99d437d40e6402641852ef52c145847b6a50b092165326`.

#### Terceiro job para métricas SIP

O executor `7daa7e7` acrescenta `luminor-sip` ao ensaio Prometheus quando há exportador SIP. Usa `credentials_file` próprio e o endpoint `/api/v1/sip/metrics`, com redirecionamentos desligados. Após a chamada de controle, exige avanço no contador 2xx do TM e, com a expansão ligada, no contador CORE de requisições recebidas. Com todos os scrapes desligados, a leitura após reinício compara os valores e timestamps recuperados do WAL.

No Debian isolado com Prometheus `2.53.3+ds1-2` e endpoints HTTP de teste, o job legado consultou apenas mídia e Linux. O modo TM acrescentou o job SIP, e o modo expandido recuperou as duas séries SIP após o reinício. Os 50 testes Python, `bash -n` e `promtool check config` passaram. O fixture e as três amostras estão em `~/luminor-lab/packages/p7-prometheus-sip-7daa7e7/container`. O SHA-256 de `prometheus-intake.json` é `938c52214ea8b0d3a131a15b0dc2f88aaa9073da84029e2d639c89930507e8d0`.

Na Lightsail, a unidade transitória executou sob a fila exclusiva com o bundle Alpha `1a98f90`, módulos lab18.1 e configuração `0.1.0-lab18.1+sip2`. Com três jobs autenticados, os contadores SIP de respostas 2xx e requisições recebidas avançaram de 4 para 8 e de 4 para 7, respectivamente. Valores e timestamps reapareceram após reiniciar o Prometheus sem scrapes. Publicação, rollback e comparação dos snapshots do host passaram. O Alpha respondeu HTTP 200. O relatório `verified/prometheus-ingestion.json`, em `~/luminor-lab/packages/p7-prometheus-sip-7daa7e7`, tem SHA-256 `313fe7add7a12e5f909aa58144db6f77be5a560a8e3e15d1f3dd1524fb28e7ee`.

### Contadores SIP do OpenSIPS

O ensaio `67195dc` executou o OpenSIPS 3.6.10-1 com lab26 e Digest em namespace sem rota padrão. A opção `--sip-metrics` habilita `mi_datagram` somente na cópia de execução e consulta uma lista fixa via `get_statistics`. O socket Unix usa modo `0600` em diretório privado. A consulta valida o UID do remetente e o identificador JSON-RPC. Os hashes da revisão continuam associados ao artefato original gerado pelo compilador. [OpenSIPS MI Datagram](https://docs.opensips.org/manual/3-6/modules/mi_datagram/) · [Funções MI](https://docs.opensips.org/manual/3-6/interface-coremi/)

Em 12 cenários de roteamento com Digest, a engine registrou 48 requisições, nove respostas recebidas, sete transações UAS e nove UAC. O TM contou 12 conclusões 4xx e quatro 5xx. Esses contadores descrevem transações nas pernas do B2BUA. O gauge `inuse_transactions` registrava 12 objetos no momento da última leitura. O ensaio confirmou a liberação das sessões RTPengine, enquanto o TM ainda retinha objetos. A métrica do TM tem semântica própria e o ensaio deixou a contagem 2xx em zero. [Contadores TM](https://docs.opensips.org/manual/3-6/modules/tm/#exported-statistics)

Os artefatos estão em `~/luminor-lab/packages/p7-sip-mi-67195dc/verified`. O SHA-256 de `sip-statistics.json` é `8fb9a55d6743446036a382d79b929cee21140a9774aa3d91d7468dca6c4bad31` e o de `sip.pcap` é `90c5a4ce5025138a7d0d997ac1a40f7e0244524bfa6e99e932f4ad50b417eb41`. O Alpha permaneceu HTTP 200 e o snapshot do host conferiu. A MI geral permite operações administrativas. O Node Agent usa o exportador nativo de leitura.

O exportador nativo passou em um ensaio separado com os pacotes oficiais `opensips-prometheus-module` e `opensips-http-modules` `3.6.10-1`, mais `libmicrohttpd12t64` `1.0.1-4`. O OpenSIPS oficial carregou apenas `httpd.so` e `prometheus.so` para exportação. `/metrics` no loopback retornou HTTP 200 e quatro séries selecionadas do TM. Um OPTIONS com 200 no fio incrementou as quatro, incluindo `2xx_transactions`. Os caminhos `/`, `/no-such-metrics`, `/mi` e `/mi/which` devolveram HTTP 400. O volume Docker `luminor-opensips-prom-evidence` contém a configuração e as amostras em `/evidence/native-prometheus-verified`. O SHA-256 de `after.prom` é `a280ed2b0258b55c5b4e9865a0a9d428c12809bfa9a42a9247f605d49986ac5c`. Esse primeiro ensaio usou o TM oficial. [Exportador Prometheus do OpenSIPS](https://docs.opensips.org/manual/3-6/modules/prometheus/) · [HTTPD do OpenSIPS](https://docs.opensips.org/manual/3-6/modules/httpd/)

O ensaio integrado `68d9bc7` combinou os módulos oficiais com lab26 e os binários Go de `b25566e`. Na Lightsail, uma chamada B2BUA atendida entregou 200 pacotes PCMA íntegros por ponta. O RTPengine passou de 0 a 1 sessão e voltou a 0. O TM passou de 0 a 3 transações em uso e voltou a 0 após a liberação. A API reproduziu os contadores finais UAS `2`, UAC `3` e transações 2xx `4`. A consulta autenticada recebeu HTTP 503 com o exportador desligado, e o token SIP recebeu HTTP 401 na rota de mídia. O caso unitário recusou chaves duplicadas, valores nulos e amostras incompletas. O detector de corrida, `go vet` e 50 testes Python passaram.

As evidências estão em `~/luminor-lab/packages/p7-sip-api-68d9bc7/proof`. O SHA-256 de `verified/result.json` é `7faafaf8e8e169f554691736ceb60fa63fe2929911ad9a7f92ecea97a874d5c6`. A captura `verified/call/call.pcap` tem SHA-256 `aaf109156b637d378e9578fe13cad6a369afd7fa597d4424c6fde0a8e2fd1ad5`. O scrape `sip-api.prom` tem SHA-256 `f61c1347fbd9a1a9e998f02bbe675c0c7e37ac4c61d04185f971e529cd6c0691`. O Alpha persistente manteve a release `81bac4f`, respondeu HTTP 200 e a fila ficou livre. [Reprodução](docs/installation/lightsail-alpha.md#métricas-sip)

O candidato `eae25b8` empacotou o opt-in e passou o ciclo systemd em Debian 13.8 na Lightsail. O mesmo preparador validou a revisão pelo Node Agent e montou a configuração de execução da sinalização. O listener foi encontrado somente em `127.0.0.1:18888` no namespace de ensaio. `/` e `/mi` responderam 400. Uma sessão de viewer com `system:read` e o token SIP leram as séries. Credenciais de mídia e Linux foram recusadas na rota SIP. O artefato de cada revisão manteve o hash esperado. As chamadas SIPp antes, depois de publicar e após rollback entregaram 200 PCMA por ponta e encerraram sem sessões de mídia. O systemd registrou três IDs de invocação e, antes da primeira chamada após rollback, a nova instância reportou zero transações 2xx.

O `.deb` de ensaio tem SHA-256 `36dad8780cbf7ec09ab0032d5272ea1d70fe241f22143088c350c6199cf0e368`. Em `~/luminor-lab/packages/p7-sip-package-eae25b8/verified`, os SHA-256 de `sip-exporter.json` e `sip-exporter-rollback.json` são `1c6807bbee9a3037862503bae10522dfd309169c78d814b1d77ad1fd1ff6b4e0` e `05117d1eae3b4ed90333355d91b137b93b02b8dca6f3345efb5daee6fe21ef47`. O pacote foi extraído e projetado em montagens privadas. A verificação local confirmou ausência/0 equivalentes, recusa por módulos ausentes e oito conflitos com preservação do destino. A execução preservou o host e o Alpha persistente permaneceu em `81bac4f`. [Configuração do pacote](docs/installation/config-deb.md#exportador-sip-opcional)

O pacote `0.1.0-lab18.1+sip1` fixa ambas as engines em `0.1.0-lab18.1`. A prova offline executou upgrade apenas da configuração, recusou uma versão incompatível de módulos, aceitou o par independente lab26/lab18.1 e voltou à versão original. O instalador aceitou o par exato e recusou o par incorreto. O SHA-256 dos três manifests, antes da atualização, depois dela e após o downgrade, foi `3e617959f2e2edf69878311644caf1be59b02ddf9fb5ed73ddf5561d4f9d46cd`. A simulação de `daemon-reload` ficou restrita ao passo de execução do instalador dentro do contêiner offline.

Na Lightsail, a instalação APT real selecionou somente `luminor-sbc-config`. `daemon-reload`, a verificação das unidades e o parser passaram. Com a opção desligada, o runtime gerado permaneceu byte a byte idêntico. Configurações ativas, binários, interfaces, rota padrão, firewall e listeners conferiram. O SHA-256 dos dois snapshots de host foi `f851d2258f550fe44bf546d2e98b617703982031af59e266f72fa311b3b7b2b8`. O Alpha respondeu HTTP 200 e manteve a mesma release. A ativação no host e as métricas de latência, filas e perdas seguem pendentes. [Procedimento de atualização](docs/installation/config-deb.md#atualização-apenas-da-configuração)

O executor `a89360f` repetiu a validação com os dois pacotes de engines `0.1.0-lab18.1` e o `.deb` de configuração `0.1.0-lab18.1+sip1`. O executor conferiu os pins de OpenSIPS e RTPengine no pacote. A Lightsail confirmou o listener no loopback, 200 pacotes PCMA por ponta e ausência de sessões após as chamadas. As revisões publicadas preservaram seus hashes e o rollback restaurou a original. Os estados 2xx zerados e as três invocações estão em `~/luminor-lab/packages/p7-sip-installed-a89360f/verified/sip-exporter-rollback.json`, SHA-256 `2fec3099fead5d6f44392e87e3224f2ef07aa712ae7ef757bc9697eb2709b372`. A captura da chamada inicial tem SHA-256 `77a6cff0a541748efee11bacf1411a78ce6e06bd4f8e4d74a19c352a7816a572`. O Alpha persistente foi atualizado para `f1ff88f` depois desse ensaio. [Release Alpha](docs/installation/lightsail-alpha.md#release-com-api-de-métricas-sip)

#### Recepção SIP e fila UDP

Em contêiner Debian sem rede externa, o OpenSIPS 3.6.10-1 manteve o primeiro SIP OPTIONS em um worker por três segundos. O segundo OPTIONS elevou `opensips_net_waiting_udp` de 0 a 1280 bytes, o mesmo valor de `rx_queue` em `/proc/net/udp`. Os dois OPTIONS receberam SIP 200, e a fila voltou a zero. O script `queue-kernel-probe.sh`, configurações e amostras estão em `~/luminor-lab/packages/p7-sip-intake-1a98f90/udp-queue-container`. A amostra durante a espera tem SHA-256 `f300d680facc9e1b2cbac940181ba76005f6d9f87ef7329bae6f1d5516101fb0`. No código da versão fixada, TCP e TLS retornam zero e a medição UDP percorre apenas sockets IPv4. [OpenSIPS 3.6.10](https://github.com/OpenSIPS/opensips/blob/3.6.10/socket_info.c#L1002-L1034)

A primeira execução na Lightsail, em `~/luminor-lab/packages/p7-sip-intake-f0b45d7`, falhou na asserção de zero requisições descartadas. A captura registrou ACK e BYE encaminhados e a chamada entregou 200 pacotes PCMA por ponta. O callback B2B finalizou as duas requisições antes da rota principal e o core as registrou em `drop_requests`. A descrição da série e a asserção foram corrigidas em `1a98f90`. A execução inicial restaurou o snapshot do host e o Alpha respondeu HTTP 200. O SHA-256 de `verified/baseline/call.pcap` é `8ddcd6011538f453ba344020762be61fab7a5ddcc4c4331e391d0560455835c9`. [Semântica do contador](docs/installation/config-deb.md#estatísticas-sip-de-recepção)

No contêiner Debian, `check-package-offline.sh` executou o preparador do `.deb` `0.1.0-lab18.1+sip2` com os módulos lab18.1 e confirmou `10 → 17 → 10` séries em três inicializações do OpenSIPS. A opção desligada explicitamente e a opção ausente produziram o mesmo arquivo de runtime. Solicitar a expansão com o exportador desligado retornou 69 e preservou esse arquivo. O script e as amostras estão em `udp-queue-container`. O SHA-256 de `offline-intake-1.prom` é `f60677e5d0a18651e1c0e5d0b982bf22738f5f02b27b3247c86c45e1e2645349`.

A repetição systemd usou o bundle de `1a98f90`, SHA-256 `dc190e4f0ad2795ecbe82fc3aadfe8ba84b303c36f3c92263405a313f01bc572`, e o `.deb`, SHA-256 `88d165e5c7199c74163b09225ef23c75e0d80aaa726c7fd5e77583bf8d367e66`. Depois de adquirir a trava, a unidade transitória validou as 17 séries, áudio, publicação e rollback. O CORE contou três requisições adicionais, duas respostas e dois encerramentos de callback antes da rota principal. O gauge UDP permaneceu zero nessa chamada. Os snapshots do host conferiram e o Alpha respondeu 200. Em `~/luminor-lab/packages/p7-sip-intake-1a98f90`, o SHA-256 de `verified/sip-exporter.json` é `c3adcfd587d42d3ec536f379fc712d685a8e4b8b7b37f6c59cbbf563e3de05c3`. O detector de corrida, `go vet`, `govulncheck` e os 50 testes Python da revisão passaram.

### Latência de roteamento observada no PCAP

O verificador de chamada direta gera `sip-setup.json` a partir do mesmo PCAP da regressão SIP. O filtro `ip && sip.CSeq.method == "INVITE"` seleciona as transações. O verificador separa as pernas por endereço e Call-ID e vincula cada 200 ao CSeq e ao Via branch do INVITE. Usa a primeira ocorrência, verifica a ordem dos quatro quadros e calcula os intervalos em nanossegundos sem conversão para ponto flutuante. O relatório guarda quadros e SHA-256 do PCAP. A leitura inclui o tempo observado entre os dois INVITEs, a espera pela resposta do destino, o encaminhamento do 200 e o tempo total de estabelecimento nessa captura.

Reanalisei com TShark 4.4.19 as chamadas SIPp de `p7-sip-installed-a89360f`, capturadas em `lo` no namespace da Lightsail com OpenSIPS e RTPengine lab18.1. Os quadros de referência foram `1 → 5 → 6 → 9` nas três chamadas, na ordem INVITE de ingresso, INVITE de egresso, 200 do destino e 200 para o chamador. Os relatórios e capturas ficam no diretório privado `~/luminor-lab/packages/p7-sip-setup-timing`.

| Chamada | Roteamento | Espera pelo destino | Encaminhamento do 200 | Estabelecimento |
| --- | ---: | ---: | ---: | ---: |
| Perfil inicial | 4,218 ms | 0,583 ms | 1,099 ms | 5,900 ms |
| Revisão publicada | 3,935 ms | 0,665 ms | 0,650 ms | 5,250 ms |
| Após rollback | 2,104 ms | 0,467 ms | 1,757 ms | 4,328 ms |

O SHA-256 de `baseline.json` é `397d53cb605acd8e1d7a30a9f5ad6e2ada430800189da70b3b50fd4f8e6e9a4e`. Os testes rejeitaram um 200 com branch divergente e timestamps fora de ordem e confirmaram a escolha do primeiro INVITE em presença de retransmissão. As três chamadas dão uma referência funcional da bancada. Séries na engine, percentis e comparação sob carga ainda precisam de provas próprias.

#### Medição nativa na rota direta

O protótipo usou somente módulos nativos do OpenSIPS 3.6.10 e o perfil P1 compilado em `58089f5`. Em um contêiner Debian isolado com 256 MiB e 1 CPU, a configuração de execução usou endereços de loopback e instrumentou o trecho entre a seleção da rota e a conclusão de `b2b_init_request`. Os contadores de amostras e microssegundos começaram em zero e permaneceram em zero após um INVITE para um destino recusado com SIP 404. Uma chamada SIPp atendida registrou uma amostra de 2,036 ms no log e no scrape. O mesmo PCAP mediu 2,230 ms entre os INVITEs e 3,324 ms até o 200 do chamador. Houve 200 pacotes PCMA por ponta, zero sessões NG após BYE, listener do exportador no loopback, HTTP 400 nas rotas MI e hash inalterado do artefato compilado.

Em `~/luminor-lab/packages/p7-routing-latency-native-58089f5`, `probe-counters.sh` reproduz o ensaio e `result.json` tem SHA-256 `049abfacccb73f39110e3ae57aed511b6aad89bf6c95e11c1754dd993b5cf6e2`. A primeira configuração usou `no_reset` e o exportador classificou as duas séries como gauges. Retirar esse flag fez a versão fixada expor `counter`, conforme conferido em `after.prom`, SHA-256 `4ac2850e092011e17bbe7bbdc1be5a0a7ea75eb39ff4a9b6565c806615a92e3b`. [Classificação das séries no exportador 3.6.10](https://github.com/OpenSIPS/opensips/blob/3.6.10/modules/prometheus/prometheus.c#L396-L403)

O módulo `benchmark` usa o relógio de parede e sincroniza o acumulador com um lock por timer. A prova avalia os pontos de instrumentação no fluxo síncrono direto. A coleta contínua precisa de relógio monotônico e de uma avaliação do custo da atualização concorrente. A cobertura de retry, recusas intermediárias e percentis continua pendente. [Escopo do módulo](https://docs.opensips.org/manual/3-6/modules/benchmark/) · [Relógio](https://github.com/OpenSIPS/opensips/blob/3.6.10/modules/benchmark/benchmark.h) · [Atualização do acumulador](https://github.com/OpenSIPS/opensips/blob/3.6.10/modules/benchmark/benchmark.c#L334-L399)

#### Relógio monotônico e chamadas simultâneas

A revisão da versão 3.6.10 identificou o tick de 100 ms exposto pelo timer interno e os relógios de parede de `cfgutils` e `benchmark`. O protótipo `lab/prototypes/routing-latency-monotonic` usa `clock_gettime(CLOCK_MONOTONIC)` em um módulo auxiliar sem estado mutável próprio. O módulo devolve segundos e microssegundos em dois destinos graváveis distintos. A rota consome as duas saídas somente no retorno positivo. O OpenSIPS rejeitou `$rm` como destino no teste de inicialização. O teste usa os contadores do módulo `statistics` e lê o resultado após encerrar as chamadas. Soma e contagem são atualizadas separadamente. [Tick interno](https://github.com/OpenSIPS/opensips/blob/3.6.10/config.h#L143-L148) · [Atualização de estatísticas](https://github.com/OpenSIPS/opensips/blob/3.6.10/statistics.h#L208-L250)

Copie a fonte e o `Makefile` para `modules/luminor_monotonic` na árvore validada do OpenSIPS 3.6.10 e execute `make -j1 modules modules=modules/luminor_monotonic`. O ensaio usou o executável Debian 3.6.10-1 de revisão `777caadd07` e Docker sem rede externa. O binário amd64 tem SHA-256 `f852b6e1d6aba5a35704b1e79fbadcea63ef809180bc4dcede1d468f0fca56b9`.

Na chamada direta, a engine registrou 3,263 ms e o PCAP registrou 3,364 ms entre os INVITEs. As duas chamadas concorrentes somaram 3,593 ms na engine em duas amostras. O PCAP mediu 2,188 ms e 1,619 ms entre os INVITEs. O RTPengine registrou duas sessões simultâneas e zero após os BYEs. Cada uma das quatro pontas recebeu 200 pacotes PCMA íntegros. O INVITE recusado com 404 deixou os contadores em zero. Os relatórios em `~/luminor-lab/packages/p7-routing-latency-monotonic-117cfaf` têm SHA-256 `dff621df37166da5d8f9df2a3a72a4159499d73dcab11a99e6af5a8813d473c3` para `direct/result.json` e `85b4325cdae3e7ef6db3c98b6a626472768c4890fa4662f7ae4d1f76a454c432` para `parallel/result.json`.

#### Contagem de amostras descartadas

O fragmento `lab/prototypes/routing-latency-monotonic/statistics.cfg` publica quatro contadores nativos no protótipo. `routing_setup_samples` e `routing_setup_microseconds` incluem amostras válidas de 0 a 2 s. `routing_setup_discarded_clock` conta leituras indisponíveis ou deltas negativos, e `routing_setup_discarded_window` conta valores acima de 2 s. O ponto final só é chamado após inicialização B2B bem-sucedida. Cada desfecho contribui para exatamente um grupo de contagem e a coleta não muda o resultado SIP da chamada.

Em contêiner Debian sem rede externa, sete chamadas SIPp receberam SIP 200, entregaram 200 PCMA por ponta e encerraram sem sessões NG. A chamada de controle registrou `1480 µs`. Controles com entrada determinística aceitaram `0` e `2000000 µs`, classificaram `2000001` e `3000000 µs` como fora da janela e registraram separadamente o estado de relógio indisponível e o delta negativo. Cada INVITE recusado com SIP 404 preservou todas as séries em zero. As entradas determinísticas foram aplicadas apenas às cópias de execução. Os relatórios e o verificador estão em `~/luminor-lab/packages/p7-routing-latency-discards-1508ebd`. O SHA-256 de `over.json` é `5fb4dc063752e4c27ac6b49e603e7a2377574c0c7627af0196e0cc543f3cde38` e o de `clock.json` é `cf7b8cf48c3c5e960732944f749d9c6ae4346368719f40c1c227d3b2f7d9e7e7`.

O ensaio exploratório com atraso real terminou com falha da chamada e encerramento inesperado do OpenSIPS. Os logs ficaram na área local privada `.worktrees/p7-routing-latency-discards/window`. A prova com entradas determinísticas valida a classificação dos contadores. A resposta sob atraso real, o custo sob carga e a publicação contínua das métricas seguem pendentes. O protótipo fica fora dos pacotes e das rotas usadas pelo instalador.

#### Faixas de latência e reinício da engine

O fragmento do protótipo incrementa uma única faixa por amostra válida, com limites superiores inclusivos de 1, 5, 20, 100 e 2000 ms. O Prometheus calcula a taxa de cada contador antes de somar as faixas cumulativas, incluindo `+Inf`. As regras em `lab/prototypes/routing-latency-monotonic/prometheus.rules.yml` usam uma janela de um minuto. O teste do `promtool` 2.53.3 confirmou seis séries, reset de uma entre duas instâncias e a estimativa de p95 agregada de 4200 µs para entradas conhecidas. A distribuição contém somente as amostras válidas dentro da janela de duração. A fração descartada deve ser lida nos contadores já separados. [Taxa, resets e percentis no Prometheus](https://prometheus.io/docs/prometheus/latest/querying/functions/)

Sete chamadas SIPp em contêiner sem rede externa verificaram o incremento único nas cinco faixas, os limites inclusivos e o descarte acima de 2 s. Na prova integrada, um Prometheus 2.53.3 coletou uma chamada cuja duração medida na engine foi `2796 µs`. O p95 estimado na faixa correspondente foi `4800 µs`. O OpenSIPS reiniciou e os contadores nativos voltaram a zero. O Prometheus observou um reset e preservou o p95 calculado para a amostra ainda presente na janela. Esse p95 de laboratório resulta da interpolação de uma única amostra. Os relatórios e scripts estão em `~/luminor-lab/packages/p7-routing-latency-histogram-6b3e353`. O SHA-256 de `live/prometheus-restarted.json` é `62f8f79a7c14eb6014d84c78b442fe2388da378960f938ff07b25290d76b8aad`.

#### Coleta autenticada pela Management API

O Node Agent e a API reconhecem as nove séries de latência quando presentes. O grupo TM permanece obrigatório. CORE e fila UDP formam um grupo opcional independente das séries de latência. Os únicos totais aceitos são 10, 17, 19 e 26 séries completas, dentro do limite de 8 KiB do exportador. A API usa nomes `luminor_sbc_sip_script_routing_setup_*_total`, preserva as séries anteriores e reaproveita o acesso SIP existente. Contagens individuais vindas da engine são preservadas, pois um scrape pode ocorrer entre duas atualizações de contadores.

Duas chamadas SIPp em contêiner Debian sem rede externa usaram OpenSIPS 3.6.10-1, lab18.1, Node Agent e API reais. Com todos os grupos, a API retornou 26 séries, incluindo uma amostra de `1684 µs` e um incremento na faixa até 5 ms. Com TM e latência, retornou 19 séries e preservou um descarte acima do limite, exercitado com entrada determinística. Nas duas chamadas, os nove valores conferiram com o exportador, houve 200 PCMA por ponta e o RTPengine voltou a zero sessões. A API devolveu 503 com a origem parada e 401 em consultas sem credencial e de escopo cruzado. A reexecução unitária cobriu layouts legados, grupo parcial, chave desconhecida, duplicatas e precisão inteira. Detector de corrida, `go vet`, `govulncheck` e 50 testes Python passaram.

O executor e os relatórios ficam em `~/luminor-lab/packages/p7-routing-metrics-api-eec9570`. Os SHA-256 de `normal/api.prom` e `over/api.prom` são `9f8dacaa89bb01945dfd40eea3a80308918a0e9e50954d84b3f1b824ef3e9ad9` e `6a23f920741deeed0c70c8fef5610d3008111eb16b8370e48721f983ecb5e842`. A prova usou o fragmento de medição em uma cópia de execução. A ativação persistente e a investigação da falha sob atraso real seguem pendentes.

#### Pacote de laboratório da latência SIP

O `.deb` `luminor-sbc-lab-sip-routing-latency_0.1.0-lab1_amd64.deb` foi compilado serialmente em Debian 13 com o tarball fixado do OpenSIPS 3.6.10. O pacote exige `opensips=3.6.10-1`, inclui a licença do módulo e guarda o fragmento, regras e manifesto fora de `/usr/share/doc`. A primeira instalação em imagem mínima mostrou que o manifesto nesse diretório era excluído. A versão final preservou os três arquivos operacionais e recusou uma fonte com hash divergente antes de produzir um pacote.

Em contêiner sem rede externa, o APT simulou a instalação de somente um pacote. `dpkg -i` preservou as configurações e unidades existentes e o listener do exportador permaneceu fechado. Com ativação explícita no perfil de ensaio, `opensips -C` passou e a chamada SIPp entregou 200 PCMA por ponta. A API autenticada retornou 26 séries e registrou uma amostra de `1956 µs`. Após remover o pacote, o módulo e o listener estavam ausentes e os snapshots de configuração e unidades conferiram com o estado inicial.

O pacote e as evidências estão em `~/luminor-lab/packages/p7-sip-routing-latency-deb-8fba393`. O SHA-256 do `.deb` é `426c869292c37251805f0ca3fa1bab8183e74032b3a99b5d4bba8d1388be49a6` e o de `result.json` é `221cfeea82f88e316f76733cfd5b0db35f570bbd3aaa7060a3ac0e89187753d1`. O uso por serviço persistente continua pendente. [Build e manifesto](docs/installation/config-deb.md#pacote-de-laboratório-da-latência-sip)

#### Ensaio isolado pelo systemd

Em `80d60fc`, `lab/prepare-sip-routing-latency-profile.py` injeta o fragmento aprovado numa cópia de um perfil direto compilado. Recusa perfis já instrumentados, imports e chamadas B2B fora do recorte do ensaio. O verificador em contêiner confirmou a recusa de reinstrumentação, preservou o hash do perfil original e validou 26 séries pela API, `1949 µs` em uma amostra e 200 PCMA por ponta. O `result.json` dessa execução tem SHA-256 `5677c0cf417650f46687ff55710379f1194659d3b84296789657b8532392da0f`.

O launcher P0 aceita `--systemd-netns` para iniciar OpenSIPS e RTPengine em unidades transitórias. A opção exige que o chamador já esteja no namespace nomeado, com apenas loopback e sem rota padrão, e confere o namespace dos PIDs do systemd. Os arquivos de runtime e logs das engines ficam em `/var/lib` durante o ensaio, de modo que `ProtectHome=yes` preserve o isolamento. A revisão verificou o ciclo de vida: a solicitação de partida é síncrona e o encerramento atua somente nas unidades transitórias do ensaio. Os 53 testes Python e os cinco testes de captura passaram. Os controles de registro e cleanup usaram um systemd simulado.

Na Lightsail, as duas primeiras execuções entregaram áudio e falharam em asserções do verificador. A primeira passou um caminho literal ao Python. A segunda esperou 19 séries enquanto o perfil habilitava 26. A repetição corrigiu o caminho e executou sob a fila exclusiva com `LUMINOR_TIMING_INTAKE=1`. Os PIDs de ambas as engines pertenceram ao namespace isolado antes e depois do restart. A chamada entregou 200 PCMA por ponta, a API retornou 26 séries e a engine registrou 1039 µs. O scraper nativo voltou ao estado inicial após o restart. O ensaio removeu as unidades e o namespace, preservou os snapshots do host e confirmou Alpha HTTP 200. Nenhum pacote foi instalado no host.

As três execuções estão em diretórios próprios sob `~/luminor-lab/packages/p7-sip-routing-latency-systemd-80d60fc` e suas variantes `-pathfix` e `-intake`. No diretório `-intake`, o SHA-256 de `evidence/result.json` é `ed994b47f25227f17d5a942c4a334029255d46718a6abde599b399a4cee245a6`. O bundle `admin-bin.tar.gz` tem SHA-256 `5d21c8b61011f2d142f749d9b1dcbdad8429c1eb02fc74c57e3a6ddf1cf8c124`.

### Falhas de amostragem do Node Agent

O Node Agent conta as tentativas concluídas e os erros no ponto em que renova o cache de mídia, Linux e SIP. Um snapshot por fonte conserva `falhas ≤ tentativas` inclusive com leituras concorrentes. A API exporta séries com três valores de `source` predefinidos via `system:read` ou credencial própria. O endpoint usa somente o snapshot e continua respondendo com uma fonte indisponível. O agente anterior, indisponível ou com amostra parcial resulta em HTTP 503. [Configuração do coletor](docs/installation/lightsail-alpha.md#tentativas-e-falhas-de-coleta)

Em um contêiner Debian de 256 MiB e uma CPU sem rede externa, a API Go, o Node Agent Go e o OpenSIPS 3.6.10-1 usaram loopback e socket Unix. Duas requisições consecutivas ao exportador indisponível retornaram 503 e produziram uma tentativa e uma falha. Após iniciar o exportador e expirar o cache, o scrape SIP retornou 200 com dez séries TM. A leitura diagnóstica mostrou duas tentativas e uma falha. A credencial SIP e a de diagnóstico receberam 401 quando trocadas. O script `check.sh` e as amostras estão em `~/luminor-lab/packages/p7-collection-metrics`. `failed.prom` tem SHA-256 `139e531bc1dba8aa4e34d460af3df83918e1affb05ec1687bff91481c92114a7` e `recovered.prom` tem SHA-256 `70301665bd04f727ba3e43057591975242458c5f38f147ae3067ad527f1af3da`. O ensaio autenticou por credencial de serviço e dispensou conexão ao banco.

Na Lightsail Debian 13 amd64, o executor P7 sobre `a8f4add` carregou a credencial de diagnóstico por `LoadCredential=` em uma unidade descartável, com o bundle Alpha `02a99aa` e Prometheus 2.53.3. As tentativas avançaram de 4 para 6 em mídia, de 2 para 4 em Linux e de 2 para 5 em SIP. As falhas ficaram em zero com as fontes saudáveis. Os quatro jobs voltaram do WAL com valores e timestamps após reiniciar o Prometheus com os scrapes desligados. A rota recusou credenciais de mídia, Linux e SIP, e a credencial de diagnóstico recebeu 401 nas três rotas vizinhas. A credencial continuou válida após logout e a sessão revogada recebeu 401.

Em `~/luminor-lab/packages/p7-collection-systemd-a8f4add-v2`, o SHA-256 de `verified/prometheus-ingestion.json` é `5b4f0ad3d22bdfebc09d8024433e8dada93fb1f5f0fa85eec050836ff0344428`. O hash de `verified/collector/call.pcap` é `dfbe69ff7286d9b424d6af8d51fb454e4f40c65c2693a5da28441dfa1525d985`. Passaram a publicação e o rollback de controle, os snapshots do host coincidiram e o Alpha respondeu HTTP 200. O primeiro ensaio parou na verificação executável do bundle arquivado. A repetição ajustou as permissões somente em uma cópia privada. A prova de falha de origem continua registrada separadamente no contêiner. [Reprodução](docs/installation/lightsail-alpha.md#tentativas-e-falhas-de-coleta)

A repetição sobre `8570b0f` validou a queda e a retomada do exportador SIP durante a suíte systemd. Antes da parada, o executor conferiu a unidade, o PID e o namespace próprio. O endpoint SIP retornou 503 e o job de diagnóstico continuou disponível por HTTP 200. O par tentativas/falhas evoluiu de 6/0 para 7/1, ficou em 7/1 na segunda consulta por causa do cache e chegou a 8/1 após reiniciar o OpenSIPS. A publicação V2 e o rollback validaram suas próprias invocações da engine. O Prometheus já havia encerrado o ensaio de WAL quando a falha da origem foi exercitada. O SHA-256 de `~/luminor-lab/packages/p7-collection-sip-recovery-8570b0f-v2/verified/collection-sip-recovery.json` é `c8403a71c86119711347ece19577dce31a36b2fb820ed817b86e62876aa8d75b`. Snapshots, fila e Alpha HTTP 200 conferiram.

A repetição sobre `6f8bbd2` manteve o mesmo processo Prometheus durante a parada e a retomada do OpenSIPS isolado. O job SIP passou de `up=1` a `0` e voltou a `1`. Os jobs de mídia, Linux e diagnóstico permaneceram em `up=1` nas três amostras. Sem consultas diretas à API SIP para impulsionar o cache, as tentativas e falhas evoluíram de 6/0 para 7/1 e 8/1. A primeira rodada parou antes da interrupção porque a união PromQL descartava a série de falhas com labels iguais. A repetição incluiu o nome da métrica na chave de correspondência. O relatório em `~/luminor-lab/packages/p7-collection-continuous-6f8bbd2-v2/verified/collection-sip-recovery.json` tem SHA-256 `09a287efd91b8c7e5027b37e956f65dd516480031560b5a72da0b4eb14c35a0f`. A recuperação do WAL, SIPp, publicação, rollback, igualdade dos snapshots, fila livre e Alpha HTTP 200 passaram.

### Regressão da coleta de mídia

O bundle `ccc8d5b` com SHA-256 `43d473e50a7666745be8f34234c5a506e45e82a56b24ed107ebd20f443b6dfdc` passou com `LUMINOR_LAB_SYSTEMD_MEDIA_METRICS=1` em `lab/verify-routing-v2-systemd.sh`. A Lightsail usou API, Node Agent e PostgreSQL descartáveis com fila exclusiva. Na chamada SIPp com 200 PCMA por ponta, a API mostrou sessões `0 → 1 → 0` e pacotes acumulados `0 → 392 → 400`. Sem sessão a API devolveu 401, para viewer devolveu 403 e após logout voltou a 401. Publicação e rollback da revisão de controle passaram. A comparação de rota, interfaces, firewall, listeners e namespaces conferiu. O Alpha persistente respondeu HTTP 200.

O PCAP `~/luminor-lab/packages/p7-media-metrics-ccc8d5b/verified/baseline/call.pcap` tem SHA-256 `cd092b600ceb86ecdef574b127079964cf32b77a80173ab8180986885e282719`. O relatório `metrics.json` da mesma pasta tem SHA-256 `1d35a9d85b4912232c5c4bc640c6ff30982920aeeb20ee6900264fdf50ebdd18`. O Node Agent também foi verificado no contêiner isolado em `/var/tmp/luminor-p7-ng-agent.NgYghWKt`, com amostra reutilizada, atualização após o prazo e 503 após parada do relay. O primeiro ensaio nessa bancada reutilizou um cookie NG. A repetição usou cookies exclusivos. Passaram `go test ./...`, `go vet ./...`, `go test -race ./...` e a verificação de sintaxe Bash no Debian.

### Telemetria ao vivo no console

A visão geral faz `GET /api/v1/media/metrics/stream` com a sessão Bearer no cabeçalho e a permissão `media:read`. A API limita a oito conexões simultâneas de telemetria, com janela de até 30 segundos por conexão e revalidação entre as amostras de cinco segundos. A aba oculta, a navegação para outra página e o logout encerram a conexão no console. Com a aba visível, o console reconecta com atraso e informa quando o relay está indisponível.

No ensaio `LUMINOR_LAB_SYSTEMD_MEDIA_STREAM=1`, o candidato API `14bdeab` acompanhou uma chamada SIPp na Lightsail isolada com sessões `0 → 1 → 0` e contador final de 400 pacotes. O stream recebeu o evento de sessão revogada e encerrou após logout. A API recusou acesso inicial sem sessão e com viewer. A captura `~/luminor-lab/packages/p7-media-sse-14bdeab/verified/baseline/call.pcap` tem SHA-256 `977009ecca4bb92d155d185c999add1a951bc0f2fab7408d4993b8d192c3cd65`. O relatório `media-stream.json` da mesma pasta tem SHA-256 `275179e0e808452dcfbd6f09bd1a7963682ea02b9e8339bbceafcd5335a816ba`.

Passaram 23 testes Playwright, incluindo atualização, perda de sessão, aba oculta, navegação e reconexão. O Chromium com API, Node Agent e PostgreSQL descartável também recebeu o stream autenticado e exibiu indisponibilidade sem valores numéricos quando o relay estava parado. Os testes Go com detector de corrida, `go vet` e a sintaxe Bash passaram.

## Persistência temporária de CDR

O worktree `p7-cdr-durable-replay` guarda a prova P7 em `759e8ca` e seu ADR em `docs/architecture/cdr-durable-replay.md`. A fila local testa limite de bytes e eventos, checksum, restauração após saída do processo e replay. A identidade combina nó, geração, sessão lógica e sequência. A fila compara os bytes serializados e rejeita UTF-8 inválido antes de codificar a identidade.

No PostgreSQL 17.12 real, a fixture reteve o ACK da fila após `COMMIT`, reabriu a fila e repetiu o evento. Houve uma linha de evento e uma âncora comercial para a sessão. Um payload divergente preservou os bytes já gravados e ficou pendente em disco. Duas execuções com detector de corrida passaram com socket Unix e sem rede. O teste PostgreSQL roda no worktree com `LUMINOR_LAB_CDR_PG_SOCKET` e `go test -race -parallel=2 -count=2 -shuffle=on ./lab/prototypes/cdrspool`.

O commit privado `f24a1ff` também passou por parada real de um cluster PostgreSQL 17.12 descartável. A fila sincronizou um evento com o banco parado e preservou o arquivo após `pgconn.ConnectError`. Na retomada do mesmo diretório de dados, o replay gravou um evento e uma âncora e removeu a pendência. Duas execuções da suíte de nove testes e `go vet` passaram. O teste usa `LUMINOR_LAB_CDR_PG_LIFECYCLE=1` em ambiente Linux descartável com `initdb` e `pg_ctl`.

O commit privado `23b7922` projeta início, progresso, atendimento, encerramento e perda de observação. A transação PostgreSQL grava o evento junto com o marco da sessão, da perna ou da tentativa. Cada marco usa o menor par de horário observado em microssegundos e sequência, para que empates e eventos tardios produzam o mesmo resultado no replay. Na prova com PostgreSQL 17.12 real, as duas ordens convergiram para 11 eventos e uma sessão. O fim ficou desconhecido após reabrir a fila e passou a ser conhecido com o evento observado. A sessão apresentou 20 s totais e 11 s faturáveis. O SIP 486 ficou na tentativa recusada. Duas execuções concorrentes com detector de corrida, `go vet` e `go test ./...` passaram.

No commit privado `9a55d63`, o OpenSIPS 3.6.10 emitiu marcos de chamadas SIPp reais em loopback por datagrama Unix. O coletor de prova persistiu na fila e reaplicou no PostgreSQL 17.12. INVITE, 200 ao INVITE e 200 ao BYE de saída produziram três marcos. O controle omitiu a resposta ao BYE e produziu dois, mantendo fim e durações desconhecidos. As duas chamadas entregaram 200 pacotes PCMA por ponta e o PCAP registrou apenas portas de mídia com tons sintéticos. O EVI carrega um identificador sintético e os campos de marco. [Event Datagram 3.6](https://docs.opensips.org/manual/3-6/modules/event_datagram/)

No commit privado `927829e`, duas chamadas SIPp compartilharam o OpenSIPS 3.6.10 e o RTPengine. Uma única consulta NG observou duas sessões ativas. Nas duas execuções com detector de corrida, os atendimentos se sobrepuseram por 5,505357 s e 5,506831 s antes do fim confirmado. O PostgreSQL 17.12 recebeu cinco eventos em duas sessões. A chamada confirmada recebeu sequências 1, 2 e 3 e duração faturável. A chamada sem resposta ao BYE preservou as sequências 1 e 2 e manteve fim e durações ausentes. Cada uma das quatro pontas recebeu 200 pacotes PCMA com tons em 20 de 20 janelas. Os PCAPs de mídia sintética tiveram SHA-256 `605dfa444188d5128c62fcec130c9ead53086b3260754ac65b50a24389e46d98` e `352955635ebc97872c42eb3219578d13e4b8f7b442444abce61d8456ddc8a879`. As capturas foram descartadas após a verificação. Passaram também `go vet` e `go test ./...`.

A primeira prova concorrente usou um worker UDP, dois egressos dedicados e hashes de Call-ID sintéticos. O teste `TestOpenSIPSEVIDeliversObservedMilestones` exige pelo menos um segundo entre o último atendimento e o encerramento confirmado. O manifesto `lab/prototypes/cdrspool/opensips-evi.SHA256SUMS` conferiu no checkpoint privado `196c381`.

Em `d2348de`, as duas chamadas usaram o mesmo egresso `127.0.0.30:5060`. A rota local recuperou o contexto e a chave da tupla B2BUA. A identidade persistida usa o digest da tupla, enquanto os Call-IDs em claro permaneceram na engine. Dois workers em sockets de ingresso distintos registraram os inícios, e um atendimento foi correlacionado por outro worker. A mesma consulta NG viu duas sessões ativas. Em duas repetições com detector de corrida, a sobreposição foi de 5,507066 s e 5,506916 s. O PostgreSQL conservou cinco eventos e duas sessões por execução, com fim e duração somente na que recebeu resposta ao BYE. Passaram `go vet`, `go test ./...` e as quatro pontas com 200 PCMA e tons em 20 de 20 janelas. SHA-256 das capturas de mídia sintética `11b25be5a635e897143480eb025129dbd26162380dbe2caa7c324565141957e1` e `8ddb6e69d94b9bfa617304cf01bdbd2df9a1b3fc9a80a7446d796a8ecf4105b1`.

O commit privado `99b693d` gera 128 bits aleatórios antes de cada boot do OpenSIPS e inclui nó e geração em cada marco. Duas repetições com detector de corrida reiniciaram a engine mantendo o egresso e o banco. Os mesmos digests de tupla se repetiram nas quatro instâncias. Cada repetição conservou dez eventos e quatro sessões no PostgreSQL 17.12 após replay integral, com conferência byte a byte. O coletor rejeitou explicitamente um datagrama sem geração. O manifesto `lab/prototypes/cdrspool/opensips-evi.SHA256SUMS` conferiu na prova.

Em `4441a7e`, a bancada configurou dois workers do OpenSIPS 3.6.10 no socket UDP `127.0.0.20:5060` e usou o mesmo egresso nas duas chamadas. Uma barreira do fixture liberou o lock antes da espera e sincronizou os atendimentos. Os dois 200 ao INVITE foram processados por PIDs distintos no mesmo socket. Com os dois BYEs confirmados, o PostgreSQL 17.12 conservou seis eventos byte a byte e duas sessões após replay. A sobreposição foi de 5,500627 s e 5,506545 s. Cada ponta recebeu 200 PCMA e o RTPengine passou de duas sessões ativas para zero. Duas repetições com detector de corrida no coletor Go também preservaram a regressão de geração após reinício. A distribuição natural do tráfego permanece em teste separado.

No protótipo privado `a5f29f6`, um produtor compatível enviou um evento canônico por socket Unix sequenciado. O coletor confirmou o aceite após sincronizar o arquivo e o diretório da fila. Falha ao gravar encerrou a conexão sem ACK. Reenvio após perda da resposta gerou um único evento e uma âncora no PostgreSQL 17.12. Foram recusados SOCK_STREAM, dados ou controle truncados e um processo de UID diferente. Duas repetições com detector de corrida passaram com a semente `1796681926426090383`, além de `go test ./...` e `go vet ./...`.

O protótipo privado `34a31b6` vinculou nó, UID e geração aleatória de 128 bits a cada ativação do listener Unix. Após reabrir o mesmo caminho, o coletor recusou o nó divergente e a geração anterior sem ACK. O PostgreSQL 17.12 preservou dois eventos e duas âncoras após reenvio. Passaram duas repetições com `-race -parallel=2 -count=2 -shuffle=on` e semente `1796686031318255464`, as regressões EVI em OpenSIPS, `go test ./...` e `go vet ./...`. A prova de identidade usou um produtor Go de ensaio.

O protótipo privado `85547a8` fecha a entrada na parada do listener e aguarda as conexões já admitidas. Duas conexões receberam ACK após a persistência. Uma conexão no backlog e novas tentativas foram recusadas. A primeira confirmação manteve a drenagem pendente. Após reabrir a fila, o PostgreSQL 17.12 confirmou dois eventos byte a byte e uma âncora. Passaram dez repetições com `-race`, regressões EVI com semente `1796686918159636220`, `go test ./...` e `go vet ./...`.

No protótipo privado `acbc9a5`, o supervisor conserva o spool ao fechar a entrada, drenar o listener e abrir outra geração. A parada definitiva tem prioridade sobre substituições concorrentes e fecha a fila depois da drenagem. Dez repetições com `-race` confirmaram ACKs em ambas as gerações, recusa da geração antiga no novo listener e recuperação de dois eventos e duas âncoras no PostgreSQL 17.12. Também passaram as regressões EVI com a semente `1796690660476900618`, `go test ./...` e `go vet ./...`.

No commit privado `a7dc6e3`, o supervisor registra um dos seis resultados por conexão aceita e concluída e preserva os contadores ao trocar a geração. O spool informa eventos e bytes pendentes sob o mesmo mutex que protege a ocupação. Os contadores distinguem recusa, erro de recepção, falta de espaço, falha de persistência, envio de ACK e erro ao enviar ACK após persistir. Eles cobrem o que o coletor observa após aceitar a conexão. Duas repetições com detector de corrida, PostgreSQL 17.12 por socket Unix, OpenSIPS EVI e SIPp passaram com a semente `1796733146287675641`. `go vet ./...` passou. O teste separado de reinício do PostgreSQL permaneceu desabilitado nessa execução.

Em `14933c2`, a exportação Prometheus do protótipo reúne seis resultados fixos e quatro gauges de ocupação e limite. O teste confirmou que a fila cheia aumenta seu contador, a troca de geração preserva os valores e o replay zera a ocupação. A leitura com o spool fechado retorna erro. Dez repetições com detector de corrida e `go vet` passaram. O `promtool check metrics` 2.53.3 aprovou a amostra extraída após uma admissão real por socket Unix. A evidência local está em `.worktrees/p7-cdr-prometheus/active.prom`, com SHA-256 `e683eb6bb8d1e74a68890cf4d4a9032786a9ef25a0ea5ca6cff247cc8dacc325`. A integração a um endpoint autenticado continua pendente.

Em `161c690af8fb19b0a3716ac7e6e1509f8906c663`, `GET /metrics` do protótipo atende em um socket Unix de fluxo separado, com modo 0600 e diretório pai 0700 pertencente ao usuário do processo. O launcher fornece um caminho absoluto e canônico, mantém os ancestrais protegidos contra escrita de terceiros e é responsável pela recuperação após encerramento abrupto. Após admissão confirmada, o teste recebeu HTTP 200 com o mesmo corpo antes e depois da troca de geração, HTTP 503 após o fechamento do spool e confirmou a remoção do socket no encerramento normal. Também confirmou as recusas de bind duplicado, pai público e caminho não canônico, além de HTTP 404 para rota desconhecida e 405 para POST. A revisão independente identificou a divergência de caminho, corrigida e coberta pela regressão. Em Linux amd64 isolado com Go 1.26.11 passaram `go test -race -count=10 ./lab/prototypes/cdrspool` e `go vet ./lab/prototypes/cdrspool`. O ensaio usou somente o spool local. A ligação ao coletor autenticado e a execução sob systemd seguem pendentes.

A rota opcional `GET /api/v1/cdr/metrics` passou a ler o socket Unix privado do spool de `161c690`. O adaptador reemite as seis séries de admissão e as quatro de ocupação e limite. A API exige credencial exclusiva ou sessão com `system:read`, limita cabeçalhos e corpo a 8 KiB cada, rejeita amostras fora do contrato e retorna 503 se o spool estiver indisponível. Passaram `go test ./...`, `go vet ./...`, `go test -race ./...` e cinco repetições de integração com o spool real em Debian amd64 com Go 1.26.12.

A Lightsail repetiu a ponte sob uma unidade transitória com UID dinâmico compartilhado entre os dois processos de teste, `PrivateNetwork=yes` e `LoadCredential=`, sob a fila exclusiva. O spool registrou um ACK e uma fila cheia. Após trocar a geração, a API expôs um registro pendente de 210 bytes. O replay drenou o spool e o endpoint privado retornou 503 após o fechamento. O `promtool` aprovou a amostra. O primeiro ensaio usou execução sob `/run` e parou antes da fixture por permissão. A repetição executou cópias descartáveis de `/var/lib` e verificou que o namespace continha apenas loopback e nenhuma rota padrão. Em `~/luminor-lab/packages/p7-cdr-systemd-484d4ee-v2`, `active.prom` tem SHA-256 `b13abee320e746d3de13a7cbfdc68a9a2a52f634a9277c3cd504ac955081ff9f` e `test.log` tem SHA-256 `3f53824c6b94d57bdd213643fac4c1faf998e52c943033831b313ec2931db0a7`. O diretório transitório foi removido, os snapshots do host coincidiram, a fila foi liberada e o Alpha respondeu HTTP 200.

A implantação ainda exige integrar o supervisor ao serviço, distribuir a identidade ao produtor da engine, definir a confiança entre processos do mesmo UID e recuperar eventos antigos sem ACK. Permanecem pendentes as perdas antes do aceite, a confirmação pela fonte EVI, custos, QoS, perda de conexão no commit, alarmes, RBAC e exportação. A integração respeita os gates P5–P6.

### Produtor CDR no systemd e coleta entre UIDs

O pacote opcional Debian amd64 instala o spool, a migração 00008 e sua unidade. A admissão autentica o UID do produtor com `SO_PEERCRED` e só confirma depois de sincronizar o registro. O PostgreSQL recebe o replay transacional por socket Unix. A credencial de banco entra por `LoadCredential=`. O grupo de métricas recebe acesso apenas ao diretório 0750 e ao socket HTTP Unix 0660. O `StateDirectory` e o canal de admissão permanecem privados.

Na Lightsail, duas execuções sob fila exclusiva usaram serviços isolados com UIDs distintos e grupo de métricas dedicado. A segunda execução usou UID 61705 no spool e 61421 na API. A tentativa de abrir a admissão com a identidade real da API, incluindo seus grupos suplementares, recebeu recusa. O mesmo processo Prometheus observou `up=1 → 0 → 1`. A fixture reteve a gravação no PostgreSQL, verificou um evento pendente após o reinício do produtor e liberou o sink. A fila voltou a zero. O PostgreSQL conservou uma única cópia e os bytes hexadecimais conferiram com o pacote emitido antes da parada.

Em `~/luminor-lab/packages/p7-cdr-persistent-8635207-v2`, o SHA-256 de `verified/scrape.json` é `61141e184eca3dba76669bee17d8b4e5b222590d6dc0289965e6f5de964576cd` e o de `verified/record.hex` é `317a2bc12812b6920a40a27107b524db9634527a5afa6099faef7693b65f3715`. Os snapshots do host, inclusive grupo, rede e firewall, conferiram. A fila foi liberada e o Alpha respondeu HTTP 200. O pacote extraído `0.1.0~lab1` tem SHA-256 `42906907962e495e5f09ea45799ef4948748be77da733f26bb5e9b8e36bb092e`. Go, vet e detector de corrida passaram no checkout integrado. A origem real dos eventos OpenSIPS continua como gate separado. [Instalação do spool](docs/installation/lightsail-alpha.md#métricas-do-spool-de-cdr-em-laboratório)

O controle de interrupção abrupta usou `LUMINOR_LAB_CDR_ABRUPT=1`. A suíte conferiu o PID e o namespace antes de enviar `SIGKILL` à unidade de teste. O systemd registrou um reinício automático e o mesmo processo Prometheus observou `up=1 → 0 → 1`. O registro já confirmado pelo spool ficou pendente até liberar o sink. A fila drenou e o PostgreSQL conservou uma cópia idêntica ao pacote emitido. Em `~/luminor-lab/packages/p7-cdr-persistent-8635207-abrupt`, o SHA-256 de `verified/scrape.json` é `a18a04a153b5cbd5f66e8e4351236433212d5effdbc308f17ad4e857405b44df`. O de `verified/record.hex` é `edd70b1335e9ef7abb763e30a7f8d2e9e3217753bb01f3250eb372db289a65ff`. Snapshots iguais e Alpha HTTP 200 passaram.

### Eventos OpenSIPS no produtor persistente

O renderizador opt-in associa o INVITE inicial e o BYE às transações efetivas do OpenSIPS. Emite marcos de início, atendimento e fim para o socket Unix datagrama do spool. O receptor verifica as credenciais do remetente pelo kernel e persiste os eventos aprovados antes do replay PostgreSQL. O datagrama EVI é unidirecional. A garantia de ACK permanece no canal de admissão separado. As perdas antes de o spool aceitar um datagrama continuam como gate.

O ensaio sobre `78fece0`, com os checkpoints P2 posteriores preservados, usou OpenSIPS 3.6.10, RTPengine userspace, dois diálogos SIPp no mesmo egresso e PostgreSQL 17 descartável na Lightsail. Cada chamada entregou 200 pacotes PCMA por ponta, sem lacunas nem duplicatas de áudio, e os dois tons passaram em 20 de 20 janelas. O RTPengine terminou com zero sessões. A consulta confirmou seis eventos, duas sessões comerciais e, em cada chamada, início, atendimento e fim nas sequências 1, 2 e 3. Os dois marcos de resposta registraram 200. O banco manteve identificadores de chamada em digest.

A rodada inicial encontrou quebras de linha CRLF na montagem da unidade transitória. Outras tentativas corrigiram o caminho de módulos Debian e retiraram `-E`, opção descontinuada no OpenSIPS. A execução aprovada está em `~/luminor-lab/packages/p7-cdr-evi-integrated-78fece0-v3`. O SHA-256 de `verified/cdr.json` é `0cd3bd7754ec4b2f86acf2ba5e9776eca34d5b975b4d70b119af0197a5d226b5`. As capturas `verified/calls/call-7000/call.pcap` e `call-7001/call.pcap` têm SHA-256 `4818e98f6f4e1e513bf4de048b096e6c3b9d66120cb4238d9d76a0bcaae3f58b` e `1d750b4a7b8e7a2bab9839dc41997a51b023e7ae578524655af5e36af77fed1f`. Snapshots do host conferiram, a fila foi liberada e o Alpha respondeu HTTP 200.

O controle seguinte correlacionou os callbacks pelo identificador nativo do TM, em vez de usar o Call-ID e o CSeq como chave transacional. No contêiner, o controle com a chave antiga completou os BYEs, mas ficou sem o sexto datagrama do primeiro par. Com o identificador TM, quatro chamadas e 12 marcos passaram. Duas chamadas usaram o mesmo Call-ID e CSeq no BYE reverso, com respostas liberadas em ordem inversa. Outra dupla encerrou por pernas diferentes. A Lightsail repetiu as duas chamadas SIPp usuais, com seis marcos, duas sessões, 200 PCMA por ponta e zero sessões NG. Em `~/luminor-lab/packages/p7-cdr-evi-tm-17b6dfd`, o SHA-256 de `verified/cdr.json` é `797e7e6e51431c2592a5bb7a5c124f3dc5af5051933f8f7d1db0b7f3ce465c44`. As capturas dos dois DIDs têm SHA-256 `dce1e96a2f36fe967959a0dc01ec6d5010e77c63197050a0f1f8c037cc92e177` e `61236769f31b292405d6acc38e6094299df6e9cf07e5cf748d8e3e7e71418917`. Snapshots e Alpha HTTP 200 conferiram.

### Falha final, failover e perda pré-recepção do EVI

A bateria `p7-cdr-evi-controls-f356dbf-v4` isolou três bancos e namespaces na Lightsail Debian 13. Com OpenSIPS 3.6.10 e módulos lab18.1, o `486` final chegou ao originador e o PostgreSQL guardou apenas o marco de início. Atendimento, encerramento e duração ficaram indeterminados pelo contrato atual. No failover, o primeiro egresso devolveu `503`, o segundo aceitou o INVITE com `200` e confirmou o BYE. O PostgreSQL guardou uma sessão comercial e os três marcos esperados. O `503` intermediário ficou visível no SIP e não foi projetado como encerramento comercial.

Ao apontar a engine para um socket EVI ausente, a chamada entregou 200 pacotes PCMA por ponta e os tons passaram em 20 de 20 janelas. O OpenSIPS registrou três falhas de envio e o PostgreSQL guardou zero eventos. O spool estava ativo no socket correto e não recebeu esses datagramas. O cenário comprova o limite anterior à admissão, com EVI sem ACK. Os três testes terminaram com lista NG vazia. Uma rodada preliminar com módulos stock encontrou resíduo RTP no `486` e não conseguiu habilitar o bloco de failover. A repetição usou os módulos do projeto. A fila foi liberada, os snapshots conferiram e o Alpha respondeu HTTP 200.

| Cenário | SHA-256 de `verified/cdr.json` |
| --- | --- |
| `no-200` | `b45f70e6335595bed8d5218b71d77e58d1dd348b68fa6462da93bed45d810a48` |
| `failover` | `11aba1bc9d8f31780f9fa678ed5989ab2113a9d27b9beff60f47a802cba56bd0` |
| `missing-socket` | `f23618c43949b25e365b4cb53bc1a91abe0449053bafcaa4411a484f04084993` |

### Causa final, tentativas e recuperação pela fonte

O perfil CDR opt-in usa sequências 1, 2 e 3 para início, atendimento e fim comercial. O CDR grava a resposta SIP final observada. Cada tentativa de saída ganha identidade própria com `leg=egress` e índice iniciado em 1. O início usa a sequência `2n+2` e a resposta final usa `2n+3`. Uma tentativa sem resposta final observada preserva somente o início. A projeção continua no esquema existente e conserva eventos legados.

Para validar o replay, provisione um diretório permanente exclusivo com modo `0750` e um arquivo regular de modo `0640`. Ambos pertencem ao UID do OpenSIPS e ao GID dedicado de entrega. Renderize o perfil com `--cdr-journal` e configure o mesmo caminho em `LUMINOR_CDR_EVI_JOURNAL` do spool, com acesso de leitura pelo grupo. O OpenSIPS escreve o evento estruturado no journal antes de tentar o datagrama Unix. Os dois caminhos compartilham identidade, conteúdo e timestamp. O leitor só avança o cursor depois que o spool confirma a persistência local. O PostgreSQL deduplica pelos mesmos identificadores.

O journal fica em modo append-only durante a execução. A prova cobre indisponibilidade do spool com o arquivo de origem preservado. Falhas de gravação na fonte, disco cheio, perda de energia antes da persistência no host, rotação automática, retenção e aferição do custo de I/O continuam pendentes. A opção permanece desabilitada por padrão. Mantenha espaço reservado nos ensaios e preserve o journal com o cursor. A rotação agora preserva o segmento anterior enquanto o spool drena os registros. O procedimento coordenado está descrito abaixo. `copytruncate` pode invalidar o offset silenciosamente e fica fora do procedimento.

Para voltar a um binário anterior a este formato, pare a unidade do spool e arquive `.evi-journal-cursor` fora do `StateDirectory`, junto da cópia preservada do journal. Remova a configuração de replay do serviço anterior e preserve os eventos `.cdr`. Ao restaurar o candidato, recoloque o cursor somente com o mesmo arquivo de origem ou reimporte o journal preservado desde o começo, com deduplicação no banco.


Na Lightsail Debian 13 amd64, OpenSIPS 3.6.10 com módulos lab18.1, RTPengine e PostgreSQL 17 passaram seis cenários sob a fila exclusiva, em namespaces descartáveis. O pacote está em `~/luminor-lab/packages/p7-cdr-journal-ea48fa9`. O manifesto verificou `source.tar` (`fe5246aba4c9e0c66474f01777bea3ff8bdc8bf49073d0b40a45741c7e3ead2b`) e `bundle.tar` (`6372d49384354957e1fe584dae6cfa77f6f8ec422e2a0a1431589c4ece079992`). Os seis snapshots de rede, firewall e grupos conferiram, a fila foi liberada e o Alpha respondeu HTTP 200. A lista NG terminou vazia em todos os cenários.

| Cenário | Resultado no PostgreSQL | SHA-256 de `verified/cdr.json` |
| --- | --- | --- |
| `no-200` | Uma sessão, quatro eventos, causa 486 na sessão e na primeira tentativa | `296c164e858b7faad21732a55f61ac0700c38cdee93559eaf126dc5f688aad66` |
| `failover` | Uma sessão, sete eventos, tentativas 503 e 200 e fim comercial 200 | `3efa9bf1a8e6d102ba723a409072d07a913a8e4518fe2bb4a00a13da1f6104ae` |
| `failover-exhausted` | Uma sessão, seis eventos, tentativas 503 e 480, causa comercial 480 sem atendimento | `d8194613d4cd52df339aa4027b9b4cdb83e0618743002e1c0ae6e346b087d780` |
| `recover` | Uma sessão, cinco eventos recuperados após cinco falhas EVI e zero registros com o spool parado. Um novo restart preservou cinco eventos únicos | `5fe36334c7a7e1ffc6b18b5e64f4a861429b03af3e3ada53bd7ec8d2918e6fc7` |
| `success` | Duas sessões e dez eventos com socket e journal ativos | `011bcebc95540aff93aa38b8d149b62ed34abc4bd56709f3bf5b8feaed63baae` |
| `missing-socket` | Controle sem journal, cinco falhas EVI, zero eventos | `f23618c43949b25e365b4cb53bc1a91abe0449053bafcaa4411a484f04084993` |

A chamada de recuperação entregou 200 pacotes PCMA por ponta, sem lacunas ou duplicatas. Os tons de 880 Hz e 440 Hz passaram em 20 de 20 janelas. O cursor chegou ao fim do journal e o SHA-256 do arquivo foi `c10e7c0111a4cd1f5cc60f8030b95702f938510a96499080e2a2d223e10c34cd`. O primeiro acesso SSH expirou. A nova tentativa conectou e a bateria final terminou com código 0.

QG1/QG2/QG9 tiveram revisão do contrato, da ordenação de persistência e da compatibilidade sem migração. Para QG3/QG5/QG8, o contêiner offline exerceu quatro chamadas com Call-ID e CSeq repetidos em dois pares, quatro renegociações recusadas e BYE pelas duas pernas. Houve 20 marcos no socket e 20 no journal, com zero sessões NG. Go test, vet e race passaram. O teste PostgreSQL 17 cobriu a entrega fora de ordem e a deduplicação. QG4 cobriu a vida útil do listener e do leitor Go, sem alteração de código C. Para QG6, o leitor confere tipo, UID, GID e modo do journal e o teste usa apenas interfaces isoladas. QG10 teve revisão independente do replay e da fonte SIP, e artefatos com hashes. QG7 mantém comparação de I/O, latência e retenção da fonte pendentes antes de ativação contínua.

No contêiner offline, o B2BUA encaminhou BYE com `481` nas duas direções e encerrou as sessões RTP. Antes da correção, cada CDR guardava quatro eventos, sem fim comercial. Depois, os dois guardaram cinco eventos e causa 481. A Lightsail repetiu a prova em `~/luminor-lab/packages/p7-cdr-bye-481-6759b6e`, com dez eventos, duas sessões, cursor no fim do journal e zero sessões NG. O SHA-256 de `bye-481/verified/cdr.json` foi `35a6eeb881a2fb0edccaf20549a6b7eaaede881157f8016350978dfd1be91549`. Os controles de atendimento normal e failover passaram. Os três snapshots conferiram e o Alpha respondeu HTTP 200.

No controle com UAS silencioso e timer reduzido para 2 s, o originador recebeu `408` sintetizado pelo TM em rota direta. O journal guardou os inícios da sessão e da primeira tentativa. Uma sonda nativa confirmou que o TM 3.6.10 chama a rota de falha da transação UAC local. O próximo candidato deve usar a identificação nativa da resposta interna para distingui-la de um 408 recebido pela rede e preservar a decisão de retry no B2BUA.

O incremento seguinte armou a rota de falha somente nos INVITEs iniciais gerados pelo B2BUA. O `t_local_replied("last")` filtra o 408 interno do TM e a mesma chave transacional impede duplicação. Cada tentativa recebe seu código final. A decisão comercial em uma rota com retry continua no B2BUA. O journal de diagnóstico mantém o socket de recepção quando há resposta de rede. O PostgreSQL preserva o código SIP e a identidade da tentativa.

Na Lightsail, a rodada de `~/luminor-lab/packages/p7-cdr-timeout-96d8b81-v3` passou os sete cenários. As tentativas iniciais com timer de 1 s foram recusadas pelo TM da VM. A rodada final usou o mínimo aceito de 2 s. O SHA-256 de `source.tar` foi `be95791a5fa412c35df35f759d0ec7beff8c64b6afde3193c435f6cb5ad19140`. Snapshots conferiram, a fila foi liberada e o Alpha respondeu HTTP 200.

| Cenário | Resultado no PostgreSQL | SHA-256 de `verified/cdr.json` |
| --- | --- | --- |
| `timeout-direct` | Quatro eventos, causa 408 na sessão e na tentativa | `574cc31fa8ae676d9f059869984d51564698ee8244042f7112b5365a16ab3c5f` |
| `remote-408` | Quatro eventos, 408 do destino registrado uma vez por escopo | `505621659fb07a7cd7281b1eb5b4390b026729688d81357e0d24ff9c8eb28f1c` |
| `timeout-failover` | Sete eventos, tentativas 408 e 200, sessão atendida e fim 200 | `7124a8c0c3cdedf9cb2245f7fb01e2973add1aad02be4408328f2fb3d5942deb` |
| `timeout-exhausted` | Seis eventos, duas tentativas 408 e fim comercial 408 | `610bc5aefc123ed92ec08b0a23ab72af2636a92199f92db3b04c249f03b23bdc` |
| `timeout-cancel` | Quatro eventos, CANCEL 200 e causa 487 na sessão e na tentativa | `fa4bd9127473b95095c1e92f88879fd38fd69b034469d24195229264f4f639fa` |
| `bye-481` | Duas sessões e dez eventos, fim 481 nos dois sentidos | `3cd89b0cd1d9567e7ad7bde5e085dc5ff5220d64131693899350ac886a0fb302` |
| `recover` | Cinco eventos recuperados, cinco únicos após reinício | `5f2676dc98b193bd50fbf08267cf8c2fddef6aafed7868a717ce373f99be737b` |

QG3/QG5/QG8 incluíram também seis controles offline, retransmissões e re-INVITEs da suíte anterior e uma amostra de 14 chamadas com resposta 486 agendada entre 1,85 s e 2,15 s, próxima ao timer de 2 s. O SIP retornou sete 408 locais e sete 486 remotos. Em cada chamada, tanto a causa comercial quanto o código da tentativa coincidiram com o SIP. A revisão QG10 identificou que o observador de rede ainda pode entrar antes de o TM fechar a decisão do timer. Falta forçar a ordem exata dos callbacks para provar que a causa do CDR sempre coincide com a vencedora. A habilitação persistente do journal permanece pendente de retenção, rotação segura e medição de I/O.


A ordem exata dos callbacks continua como controle adicional. Para operação persistente do journal, seguem pendentes o custo de I/O, os limites, a retenção automática e o rollback. Call Inspector, QoS e exportação seguem no backlog da fase. [Módulo event_flatstore](https://docs.opensips.org/manual/3-6/modules/event_flatstore/)

#### Rotação coordenada do journal de CDR

O spool aceita um único predecessor preservado em `<journal>.sealed`. Na troca, o cursor mantém o dispositivo, o inode e o offset do predecessor até confirmar todos os eventos pelo spool e alcançar EOF sem linha parcial. O avanço grava o novo inode em offset zero, inclusive se o ativo estiver vazio. Sem cursor, a importação começa pelo predecessor. São aceitos somente arquivos regulares com um link, modo 0640, UID do emissor e GID dedicado. O modo e os donos do diretório continuam verificados.

Procedimento para a implantação opt-in, em janela de manutenção sob coordenação exclusiva:

1. Pare o OpenSIPS emissor e o spool e confirme que os processos terminaram. Sincronize o journal antigo e confira espaço para manter os dois arquivos. Use um nome que comporte o sufixo `.sealed`.
2. Renomeie o arquivo ativo para `<journal>.sealed` no mesmo sistema de arquivos, com uma operação que recuse sobrescrita. Se o segmento selado já existir, interrompa a rotação e preserve ambos os arquivos.
3. Provisione um novo arquivo regular 0640 no caminho ativo com o UID do OpenSIPS e o GID do grupo de entrega. Sincronize o novo arquivo e o diretório com os dois serviços ainda parados.
4. Retome os serviços. Confirme que `.evi-journal-cursor` aponta para o dispositivo e inode do novo arquivo. Se apontar para o selado, aguarde o spool concluir o replay ou trate o erro preservando ambos. Antes de arquivar, pare o spool, sincronize o diretório de estado e confirme novamente a identidade do cursor. Arquive o selado fora do caminho de rotação sob a mesma coordenação e retome o spool.
5. Se precisar voltar para uma versão sem suporte a segmentos, finalize o replay antes do rollback e preserve journal, cursor e registros `.cdr` junto da evidência de drenagem.

A rotação validada exige a parada do emissor e do spool durante a troca. A política de retenção e o dimensionamento do armazenamento permanecem pendentes. Preserve `.sealed` em caso de erro. O replay interrompe o avanço se encontrar uma linha parcial no arquivo selado ou se o inode indicado pelo cursor estiver ausente. `copytruncate` permanece incompatível com este procedimento.


A Lightsail executou `rotate-recover` com duas chamadas geradas por dois boots do OpenSIPS e o spool parado. O banco permaneceu vazio antes da retomada. Depois da troca, havia dez eventos únicos e duas sessões comerciais. O cursor chegou ao último byte e identificou o inode do novo ativo. O hash do predecessor permaneceu idêntico e um novo reinício do spool conservou os dez eventos. As duas chamadas tiveram 200 pacotes PCMA por ponta, sem perdas ou duplicatas, tons verificados em 20 de 20 janelas e zero sessões no RTPengine ao final de cada chamada.

A bateria inicial passou `rotate-recover`, `recover`, `success` e `timeout-failover` em `~/luminor-lab/packages/p7-cdr-rotation-74d7f08`. O build final repetiu `rotate-recover` e `recover` no diretório `p7-cdr-rotation-74d7f08-v2`. Uma transferência do build final foi interrompida por SSH e a retomada passou pela verificação SHA-256. Os snapshots conferiram, a fila foi liberada e o Alpha respondeu HTTP 200.

| Artefato do build final | SHA-256 |
| --- | --- |
| `source.tar` | `fde1230a3ec04ad28bc71ab894ecd39aaa1a5f781e997612a08922c0eb9174ef` |
| `bundle.tar` | `527cb1ce9ae60c3e68c2aff1a7719abf8fb910d962696e4891054939580f37eb` |
| `rotate-recover/verified/cdr.json` | `558a8872deb19a659c760196c324a0428e9b3d5935b4ff57b81435b1dfa3d7e7` |
| Segmento selado | `633bc3c1653d67834b8f2a4a163bf19f8c5bd6c15a957837985dc446791e8bda` |
| Segmento ativo | `fc6e01c846b56125eab94c958bc771a9bf8ce9c21738ed5394a9f2b48c544984` |

A revisão independente cobriu ordem de persistência, seleção de inode, permissões e coordenação da parada. No Linux offline, `go vet ./...` e `go test -race ./...` passaram. Os testes cobriram fila indisponível, reinício antes do novo arquivo, falha de checkpoint, linha parcial no selado, inode ausente e compatibilidade com nomes longos. QG7, retenção automática, capacidade de armazenamento e rollback em unidade persistente continuam pendentes.


#### Métricas de replay do journal de CDR

A rota autenticada `/api/v1/cdr/metrics` repassa quatro gauges sem labels quando o spool está configurado com journal. A Management API aceita o snapshot legado e exige a família completa quando ela está presente. Na atualização em etapas, publique a Management API antes de atualizar o spool com o journal habilitado.

| Sufixo de `luminor_sbc_cdr_journal_` | Interpretação |
| --- | --- |
| `pending_bytes` | Bytes lógicos do segmento selado ainda em replay e do ativo além do cursor durável |
| `retained_bytes` | Bytes lógicos retidos no ativo e no selado, inclusive dados já confirmados |
| `replay_up` | Última passagem concluída com metadados válidos e amostra de até cinco segundos |
| `last_checkpoint_timestamp_seconds` | Instante Unix do último ciclo que avançou o cursor durável neste processo. Zero quando ainda não houve avanço |

O replay amostra os tamanhos fora do atendimento HTTP. Em falha de admissão, os bytes continuam visíveis se o arquivo e o cursor estiverem verificáveis. Caso as medidas fiquem indisponíveis ou a amostra expire, os bytes voltam a zero com `replay_up=0`. Trate esse zero como desconhecido. O último checkpoint continua visível durante a degradação. O instante representa persistência no spool local. A entrega ao PostgreSQL continua monitorada pelos contadores do spool e pela projeção de CDR.


Na Lightsail, o Prometheus validou a transição `replay_up=1 → 0 → 1` após o teste retirar e restaurar o acesso ao arquivo no namespace. A fila do journal subiu de 0 para 154 bytes com uma linha parcial e voltou a 0 quando a linha terminou. O journal reteve 155 bytes, o checkpoint avançou e o PostgreSQL projetou um evento. O histórico do Prometheus guardou cinco scrapes consecutivos de um segundo com `up{job="luminor-cdr"}=1`, inclusive durante a falha. API e spool permaneceram em serviços com UIDs distintos.

O lote `~/luminor-lab/packages/p7-cdr-journal-metrics-46561b1` também aprovou o controle legado, com queda e retomada do serviço pelo systemd, e a rotação, com dez eventos e dois CDRs. O lote `p7-cdr-journal-metrics-46561b1-v2` repetiu a coleta usando o histórico de amostras e conservou os mesmos binários. Snapshots conferiram, a fila exclusiva foi liberada e o Alpha respondeu HTTP 200.

| Artefato do lote final | SHA-256 |
| --- | --- |
| `source.tar` | `928f7829b070e9da9a5afcae18b8a986f417dad75f7db2e992a2982228f00ff2` |
| `bundle.tar` | `30904f0b98d99c3b40e4b1764ab2b90ff9780069f3d7133eb36ab84056034324` |
| `journal-metrics/verified/scrape.json` | `f70a8162d028c3198debb44f4dccda87845443c01df318444a62c9ac85ff5b1f` |

No Linux offline, passaram `go vet ./...` e `go test -race ./...`. A revisão independente cobriu snapshot concorrente, compatibilidade do scraper e preservação da autorização. As regressões exercitaram tamanho do segmento selado, spool lotado, expiração da amostra, família incompleta, labels extras, duplicidade e valores inconsistentes. Esta prova mede atraso em bytes e disponibilidade da coleta. A comparação de I/O e throughput para o QG7, os limites de armazenamento e o rollback persistente seguem pendentes.


Com o SIP Ladder de `21c3645` integrado, a regressão offline completa passou novamente. O build `~/luminor-lab/packages/p7-cdr-journal-metrics-ae8d7ca` aplicou também `00009_sip_trace.sql` e repetiu os controles de métricas e rotação. A coleta guardou cinco scrapes com up 1 e a rotação manteve dez eventos únicos após reinício. Snapshots conferiram e o Alpha respondeu HTTP 200. SHA-256 de `source.tar` `e6d0ab8510d9db18c3dd13d8619f3d777ea156860c2bf3dc2098fb7f1ab1cb3c`, de `bundle.tar` `0dc997a49e64e145b5d56eba17521b337280458626b303b8ed503fa85dd6bc9a`, de `journal-metrics/verified/scrape.json` `d546ec98721d7a12e8c8bfa6b4bc40f8818649cace9d154fc067980d7f678ac3` e de `rotate-recover/verified/cdr.json` `9b4967c6d1fbbf3ab8cf889e8a9bacd8b353071a35cbd53052b954f4296da78d`.

#### Custo de persistência do journal de CDR

O leitor confirma o cursor uma vez por passagem de até 128 registros. Cada registro ainda passa por `Spool.Put` e sua confirmação durável. Em erro de leitura, fila cheia ou cancelamento, o cursor avança apenas pelo prefixo confirmado. Um reinício entre a admissão e o checkpoint pode repetir até 128 registros por passagem. O spool e o PostgreSQL mantêm a identidade e a deduplicação. A promoção do segmento selado continua exigindo EOF íntegro.

O benchmark `BenchmarkJournalPass` usa o mesmo parser, 128 eventos e o mesmo spool durável nas duas variantes, com sistema de arquivos overlayfs em Linux amd64 no Docker offline, Go 1.26.12, Ryzen 9 5950X e `GOMAXPROCS=1`. As três medições usaram `go test ./internal/cdrspool -run '^$' -bench '^BenchmarkJournalPass$' -benchtime=12x -count=3`. O baseline é `b091520` com o mesmo benchmark. As medianas são de uma operação inteira de 128 registros.

| Variante | Baseline | Cursor por passagem |
| --- | --- | --- |
| Parser e admissão direta | 385,4 ms | 363,6 ms |
| Replay pelo journal com cursor | 761,2 ms | 375,9 ms |

O tempo do replay caiu 50,6% e a razão entre replay e admissão direta passou de 1,98 para 1,03. Em passagem completa do arquivo ativo, a quantidade de gravações do cursor passou de 128 para 1. O agendamento e o limite de registros por passagem permanecem. O benchmark cobre o leitor e a persistência local. O custo na engine de sinalização, a drenagem com PostgreSQL sob carga e a homologação de capacidade ficam para ensaios próprios.



No Linux offline, `go vet ./...` e `go test -race ./...` passaram. A revisão independente conferiu a ordem de persistência e a promoção em EOF. As regressões confirmaram o prefixo sob linha inválida, fila cheia e cancelamento, preservaram três eventos após falha do checkpoint e retomaram com o cursor antigo sem consumir novos slots. Um segmento com exatamente 128 registros só promoveu o sucessor no passe seguinte, ao ler EOF.

A Lightsail executou `rotate-recover`, `journal-metrics` e `success` no pacote `~/luminor-lab/packages/p7-cdr-journal-batch-b091520`. Na rotação, os dez eventos continuaram únicos após reinício. O teste de métricas recuperou o backlog de 154 bytes, projetou um evento PostgreSQL e guardou seis scrapes bem-sucedidos. As chamadas normais completaram os controles de áudio PCMA e registraram dez eventos em duas sessões. Snapshots conferiram, a fila foi liberada e o Alpha respondeu HTTP 200. O avanço paralelo `0f88dea` foi preservado na publicação. Ele acrescentou a prova de instalação limpa e seus artefatos, enquanto o binário e os executores destes três cenários permaneceram os mesmos.

| Artefato | SHA-256 |
| --- | --- |
| `source.tar` | `e6d0ab8510d9db18c3dd13d8619f3d777ea156860c2bf3dc2098fb7f1ab1cb3c` |
| `bundle.tar` | `e4de51fd151fe9c9d65ed5c158bba0eaea80c3ac48e8993a607a53ffe84703ec` |
| `journal-metrics/verified/scrape.json` | `9556f70f172a34420fd3baaad6c17c646a8bf1c32fafff38a83854b88073ab4a` |
| `rotate-recover/verified/cdr.json` | `40a419af064cad9d38b480c702097e78541566696ff31846cd3f0ff007183fcd` |
| `success/verified/cdr.json` | `ff49d45c02ecc76e339bbb213e51c4bda544e098bf5cf11f455cd5090ee6d20b` |
| `benchmark-baseline.txt` | `3b1416c4cf2a10aab98e0ded1a8b3a4903b87e69bea69920d06ff977b756d71d` |
| `benchmark-candidate.txt` | `d46a3f42539d6b7192ef7ee989104c244e06a1008db2914ca662fc61685b204d` |

Os dois resultados brutos do benchmark permanecem no diretório local `.worktrees/rtpengine-planner-source/p7-cdr-journal-batch-bundle`. O QG7 de capacidade e o ensaio de I/O do caminho completo ainda exigem bancada dedicada.


#### Pressão de armazenamento do journal de CDR

O spool publica quatro gauges adicionais quando o journal está habilitado. Eles medem o espaço disponível para usuários não privilegiados, inodes livres, total de inodes e validade da amostra. Um filesystem cheio pode reportar capacidade livre zero com `filesystem_stats_up=1`. Uma amostra indisponível é publicada com `filesystem_stats_up=0`. O total zero representa filesystem sem contabilização de inodes. A amostragem é independente do sucesso do replay, respeita as permissões do diretório e vence após cinco segundos. Os valores descrevem o filesystem e não representam quotas individuais.

Carregue `infrastructure/prometheus/cdr-journal.rules.yml` pelo `rule_files` do Prometheus que coleta o CDR. Os exemplos alertam por espaço abaixo de 64 MiB ou menos de 5% dos inodes livres durante cinco minutos. A indisponibilidade da amostra tem alerta separado após dois minutos. A rota conserva autenticação e aceita snapshots anteriores. Em atualização escalonada, publique a nova API antes do spool que expõe a família ampliada.

Na Lightsail, a suíte `~/luminor-lab/packages/p7-cdr-storage-74b60ff` executou `journal-storage`, `journal-metrics` e o controle legado sob a fila exclusiva. Um tmpfs de 4 MiB e 128 inodes, montado somente no diretório descartável, recebeu as escritas de pressão. Blocos e inodes esgotaram em etapas separadas, com `ENOSPC` em arquivos de teste no mesmo filesystem. Os bytes disponíveis passaram de 4.194.304 para zero e voltaram a 4.190.208 após liberar o arquivo de pressão. Os inodes disponíveis voltaram de zero para 126. O journal existente permaneceu íntegro, a API continuou coletável e o PostgreSQL confirmou dois eventos após a retomada. O tmpfs foi desmontado, os snapshots conferiram, a fila foi liberada e o Alpha respondeu HTTP 200.

O `promtool test rules` aprovou os controles de pressão, amostra indisponível, temporização e filesystem sem contagem de inodes. `go vet ./...` e `go test -race ./...` passaram no Linux offline. A revisão independente conferiu o contrato das métricas, compatibilidade e a janela de cleanup do mount.

| Artefato | SHA-256 |
| --- | --- |
| `source.tar` | `b5538809ccb921fffb7962671483f5e0ea74ddd8485c172b6d82922d0d376929` |
| `bundle.tar` | `50fd7977a8d71578c552d2bcbf179b95110d3e38d5bbc574d03339d0d16053ec` |
| `journal-storage/verified/scrape.json` | `8d11b0845ef785d91f79ee119ff3bbd0b417996cce50c29cdaaf6be2f7353d1e` |
| `journal-storage/verified/promtool.log` | `bbf35e6b8fce774c69d8c5f559bdfaa10712d829df2ae6ef8d642799ed5fcdd6` |

Próximas provas da P7 abrangem limite de armazenamento em implantação persistente, retenção e tratamento da escrita incompleta pelo emissor. O ensaio funcional usou arquivos de pressão separados do processo OpenSIPS.


#### Reversão da atualização do spool de CDR

Para a transição entre as versões testadas, o formato de `.cdr` e do cursor do journal é o mesmo. O processo anterior publica as métricas do journal sem a família de espaço e inodes. A API atual aceita os dois formatos. As migrações e o estado do PostgreSQL permanecem no mesmo lugar durante a troca.

1. Identifique os binários de destino e verifique seus hashes. Preserve exemplares dos binários atuais. Antes da troca, registre o backlog, o cursor e a versão ativa.
2. Pare a unidade do spool. Substitua o binário do spool pelo anterior sob o mesmo caminho, preservando `StateDirectory`, credenciais, configuração EVI, journal e arquivos `.cdr`. Retome a unidade e confira a coleta pela API atual.
3. Se a reversão incluir a API, faça a troca dela após o spool. Confira a rota autenticada de métricas e acompanhe a drenagem do backlog.
4. Para reaplicar a atualização, revise a versão da API primeiro e só então troque o spool. Confirme as métricas ampliadas e a continuidade da projeção. Preserve os artefatos enquanto houver registros pendentes.

O procedimento se aplica aos binários que entendem o mesmo formato do journal e do cursor. Uma versão anterior ao suporte do journal segue o procedimento de arquivamento e compatibilidade descrito na seção de causa final e recuperação.


A prova na Lightsail usou os binários atuais de `4d09b71` e os binários anteriores de `6df4eac`, extraídos de um bundle com SHA-256 confirmado. Os serviços descartáveis usaram a mesma base PostgreSQL 17, o mesmo journal e o mesmo `StateDirectory`. O PostgreSQL recusou a gravação do usuário do spool inicialmente e o candidato admitiu o primeiro evento. Com o spool anterior em execução, o dispositivo, o inode e o SHA-256 do journal, do cursor e do arquivo `.cdr` permaneceram iguais aos originais. A API atual leu as métricas da versão anterior e continuou a responder sem as séries novas de disco.

A API também voltou para a versão anterior. Nessa configuração, um segundo evento entrou pelo journal, o cursor avançou até o byte 313 e a fila chegou a dois itens. Depois de restaurar a permissão de INSERT, o spool anterior drenou os dois registros. Os IDs e payloads do PostgreSQL coincidiram com os arquivos do spool. A atualização foi reaplicada na ordem API → spool. A família de métricas de disco voltou e um terceiro evento encerrou a mesma sessão comercial. A consulta final confirmou três registros e os três marcos de uma única sessão, sem duplicação.

O lote `~/luminor-lab/packages/p7-cdr-rollback-4d09b71` passou também `journal-metrics` e `rotate-recover`. O controle de rotação repetiu duas chamadas PCMA e conservou dez eventos únicos após reinício. Snapshots conferiram nos três casos, a fila foi liberada e o Alpha respondeu HTTP 200. No Linux offline, `go vet ./...` e `go test -race ./...` passaram. A revisão independente cobriu o escopo das unidades, a troca atômica dos binários, a conservação do estado e a idempotência.

| Artefato | SHA-256 |
| --- | --- |
| `source.tar` | `4f0e6713449d2bbefb73cd6f9bba01ae1da68dd07f9063c8c0ba3e2e2d00eb78` |
| `bundle.tar` | `a2b9a805c4a5e953f224618e2cb6839976d811ebc4c2f5f1d4e21fb7a7e4b2c4` |
| `journal-rollback/verified/scrape.json` | `2889bcfb9b00059f380ef6cbf8fa627197c019bd4bf99db1b0a3d2f993b3afb2` |
| `journal-rollback/verified/rollback-binaries.sha256` | `13fa64bb69b640b6e790d1ebccdeb716470be8d45dfb136c4828e735ae1d6258` |
| `journal-metrics/verified/scrape.json` | `cec9cba3ed208c695521d8b134d4a5dd2ebbe18395f3f0470b03ec3cfced01cf` |
| `rotate-recover/verified/cdr.json` | `522a49b75c358176c8e099295b5d62f69839ab8bc0369d3f5d466d574f6889b8` |

A prova usa parada controlada das unidades administrativas. A ordem entre respostas SIP concorrentes, retenção automática, tratamento da escrita incompleta no emissor e limites de armazenamento persistente continuam em aberto na P7.


#### Diagnóstico de gravação incompleta no journal de CDR

Na Lightsail, o teste nativo usou o módulo `event_flatstore` do OpenSIPS 3.6.10, tmpfs de 4 MiB, namespace isolado e 4.032 bytes de prefixo previamente aceito. Com o espaço esgotado, a primeira chamada PCMA produziu um fragmento de 64 bytes sem quebra de linha. Após liberar espaço, a segunda chamada completou com áudio, mas a primeira mensagem nova foi anexada ao fragmento. Havia quatro linhas completas seguintes. O replay preservou o cursor no byte 4.032 e reportou `malformed_record` naquele offset. O log inclui categoria e posição e preserva a confidencialidade do conteúdo do CDR.

Na terceira chamada, a entrega direta por EVI foi restaurada e o PostgreSQL confirmou os cinco eventos esperados, além do evento do prefixo inicial. O replay do journal continuou pausado. As três chamadas passaram com 200 pacotes PCMA por ponta e lista NG vazia. A rotação também passou e conservou dez eventos únicos após reinício. `go vet ./...` e `go test -race ./...` passaram offline. A revisão independente confirmou que o diagnóstico conserva o cursor e os arquivos em erro.

| Artefato em `~/luminor-lab/packages/p7-cdr-short-write-ae2c6eb-v2` | SHA-256 |
| --- | --- |
| `source.tar` | `7a157cc117033202dea240bb12525131dabaeadaad3413b28786d1c56b5a8b4d` |
| `bundle.tar` | `12fa0acca3a026c0a8afbaefc18cb189877c4e215d980b491c37ee9eb13bf39a` |
| `journal-short-write/verified/cdr.json` | `646764f01ccd8e6b13a9eae5ade118b1338d1477ad583a227e001db8bc36525f` |
| `rotate-recover/verified/cdr.json` | `a6806a98c9928054338d33848012f9b43e7d6e24b31833f3f5d96b396a4e8605` |

Snapshots conferiram, o volume de teste foi descartado, a fila foi liberada e o Alpha respondeu HTTP 200. A recuperação automática depois do fragmento requer um formato que delimite cada novo registro e uma política durável para preservar e contabilizar o trecho inválido. Um evento truncado depende de outra cópia íntegra. Esse ponto permanece aberto nos requisitos transversais de [Call Intelligence e Health Intelligence](docs/development/call-health-intelligence.md).

#### Recuperação controlada de um fragmento CDR

O utilitário de manutenção e o binário do spool devem ser atualizados juntos. O fluxo usa uma posição de retomada obtida de evidência externa e o SHA-256 do segmento inalterado. A validação usa o parser do spool para conferir a lacuna e todas as linhas posteriores antes da selagem. O spool confere a autorização na montagem dedicada, valida novamente o segmento selado e persiste pelo menos um evento posterior antes de ultrapassar a lacuna no cursor. O arquivo recebe os bytes originais e o recibo de autorização. A recuperação de mais de uma lacuna e de fragmento terminal permanece pendente no formato legado.

Em Debian 13 sob QEMU sem NIC, OpenSIPS 3.6.10 e RTPengine em userspace atenderam três chamadas sob systemd com PostgreSQL 17. O ensaio inseriu 64 bytes de uma gravação parcial depois do primeiro checkpoint, parou o spool e deixou o OpenSIPS gravar o journal real da segunda chamada. A posição incorreta foi recusada antes da selagem. A retomada recuperou todos os cinco marcos da segunda chamada a partir do journal, incluindo a primeira linha anexada ao fragmento. O PostgreSQL avançou de 1/5/1 para 2/10/2 sessões, marcos e tentativas. Depois do arquivo e da retomada, a terceira chamada gerou 3/15/3. Houve 200 pacotes PCMA por ponta, tons conferidos, zero amostras ausentes e zero sessões NG residuais a cada chamada.

O lote Lightsail `~/luminor-lab/packages/p7-cdr-recovery.5wsGwOO9` validou a manutenção e o preflight Go com dados de teste e cursores controlados dentro de namespaces descartáveis. A fila exclusiva foi liberada. Os snapshots de firewall, interfaces, rotas, listeners e namespaces coincidiram. O Alpha respondeu HTTP 200. A regressão Go com race detector conferiu recusa por segunda lacuna, hash divergente, ausência de autorização e falha de persistência. Passaram `go vet`, 78 regressões Python e revisão independente.

| Artefato | SHA-256 |
| --- | --- |
| Pacote de configuração | `082ec7866d43aee5cc23c43522f0ea288d7976f5b8ac384008b764d179af794d` |
| Binário do spool | `0e521e0e29a3064f4048f3a3689ec9346335dd30182393447150881a0fb92c65` |
| Console serial QEMU | `322c89d61d95ba97f7273eacdc2236d54b4e62a3a941283a7b5b9fd1a55f2584` |
| Fonte CDR arquivada no QEMU | `8956997849259c30b96bdd3e9a75e62a65de82145520c69d2e695b13944e62e1` |
| Fragmento QEMU, bytes 1.146 a 1.209 | `15d63861b7af45eadc5211d96e645475d5b023aded197863d5ec022aade33b3f` |
| Resumo Lightsail | `33de0a7f0105145f86534e8375f9324d18b6df3b0a308b7f5c753786a462b2b1` |
| Snapshots Lightsail antes e depois | `ad77ca1ea161e8adfe05d3adec728040c6563ef2be6e472be9c5eb11c3328447` |

Os artefatos locais estão no diretório de evidências `.worktrees/p7-journal-maintenance/`. Os resultados cobrem o contrato de manutenção, a concorrência com gravador e spool, a persistência da autorização, a integração e a regressão funcional. QG7 para I/O sob filas saturadas e framing automático na fonte permanece em aberto. [Operação do journal](docs/installation/sip-ladder.md#recuperação-controlada-de-cdr)

#### Prova nativa do frame CDR

Em Docker offline, o OpenSIPS 3.6.10 validou a configuração com `opensips -C`. O daemon usou `event_flatstore` no loopback e publicou uma linha de teste com marcador de versão, SHA-256 computado pelo OpenSIPS, corpo CDR e terminador. A comparação com a linha calculada fora da engine passou byte a byte. O arquivo gerado tem SHA-256 `71a121b8cfcfebfb6dc44332bc117f1ce14bbea5fcceb7670eff80c9f61ae663`. O resumo tem SHA-256 `72d734f3021cf70490db752d55b671dc9f093be339c3ceb1911f5ca886159b02` e fica em `.worktrees/p7-journal-maintenance/probe-cdr-frame-native.txt`.

O próximo checkpoint deve implementar o leitor de frames antes de habilitar o gravador. A aceitação inclui cortes no corpo e no checksum, cópia íntegra depois de perda do separador, múltiplos fragmentos, auditoria de lacunas e rollback para o formato legado com o leitor capaz de ler ambos. O formato das revisões atuais permanece compatível.




#### Leitor versionado de CDR

O formato v2 usa `@LUMINOR-CDR/2@|`, o SHA-256 hexadecimal minúsculo do corpo, `|`, o corpo validado pelo parser CDR e o terminador `|@END!`. O gravador de laboratório confirmou o novo terminador byte a byte. Seu último byte difere do primeiro byte do marcador e evita completar um trailer truncado com o início do próximo registro. A janela máxima de ressincronização é 16.736 bytes por evento. O leitor CDR aceita frames consecutivos na mesma linha. Os journals legados mantêm leitura estrita por linha e Routing Trace mantém seu formato atual.

O cursor guarda total de intervalos descartados, bytes e uma cadeia SHA-256 vinculada ao dispositivo, inode, posição e digest da lacuna. Esses campos avançam com o prefixo que o spool confirmou como durável e passam ao sucessor. Os bytes do fragmento ficam no segmento original. Frame completo no EOF é confirmado pelo checksum e pelo terminador. O cursor permite reconhecer um LF tardio e autoriza a selagem sem LF somente no CDR, no mesmo inode e no EOF. Uma cauda selada incompleta, sem frame íntegro posterior, bloqueia o avanço e preserva os bytes.

No Debian 13 QEMU offline, OpenSIPS 3.6.10, RTPengine em userspace, systemd e PostgreSQL 17 atenderam três chamadas. A primeira gravou o formato legado. A segunda gravou v2 com o spool parado e dois prefixos truncados adjacentes antes do primeiro frame. A retomada recuperou os cinco marcos e registrou um intervalo contíguo de 38 bytes. A terceira chamada voltou à escrita legada. O PostgreSQL passou de 1/5/1 para 2/10/2 e 3/15/3 sessões, marcos e tentativas. Cada chamada teve 200 pacotes PCMA por ponta, tons em 20 de 20 janelas e zero sessões NG depois do BYE. A duplicata do último frame, anexada sem LF, foi confirmada sem duplicar os marcos. Após a fila drenar, o segmento foi arquivado byte a byte e a cadeia de auditoria passou ao sucessor.

Na Lightsail, `~/luminor-lab/packages/p7-cdr-frame.HtoDhQTQ` confirmou recusa da selagem sem autorização pelo checkpoint de teste, retomada, arquivo íntegro e regressão da recuperação legada. A suíte foi executada na fila exclusiva em namespaces descartáveis. Firewall, rotas, interfaces, listeners e namespaces conferiram e o Alpha respondeu HTTP 200.

| Artefato | SHA-256 |
| --- | --- |
| Pacote de configuração | `2aa93cc43c75170eb101177ee85db4221fd9b1e88b8eb1099eb872c044c097ce` |
| Spool com leitor v2 | `0c28115f11221502eae8ea2eb21048bf149ee1c9c7b5417c0e4087ab8317ef7d` |
| Console serial QEMU | `75e3d6968640a399917f9586a3515e054207342bd81bc7b3b5c472113a043740` |
| Segmento misto arquivado no QEMU | `a34bc4c794297e4a0e3342e1dc176beec9b585675336b59d06d65f8ce3fa7c94` |
| Frame nativo com terminador final | `cab62b122c57fe9121f9187528b56d54832d074ff685ce0e5b101be9278cb3fc` |
| Resumo Lightsail | `1879f66ee688877f9050d4cd9f90c7145280b0ae5b67f240f0bcdc1f854b27d8` |

Passaram o Go Race Detector, `go vet`, 79 regressões Python e a revisão independente. Os testes Go cobrem cortes em todos os bytes, falha no transporte do LF, limite exato da janela, prefixo não confirmado e falha depois de persistir apenas parte do lote. Os roteiros e resumos locais ficam em `.worktrees/p7-journal-maintenance/`. A falha durante a primeira tentativa QEMU ocorreu porque a duplicata ainda ocupava a fila na hora da rotação. A repetição aguardou a drenagem real do spool. O compilador continua emitindo o formato legado. Ativação opt-in, ENOSPC nativo do gravador v2 e QG7 permanecem pendentes.

#### Emissão CDR v2 com ativação guardada

A chave opcional `observability.cdr_journal_format` aceita `v1` e `v2`. O compilador mantém o artefato idêntico com o valor omitido ou `v1`, e modifica apenas o evento de journal CDR em v2. O executor confere a correspondência da revisão com o artefato, o estado de replay e a capacidade do spool em execução para o inode ativo. O boot faz tentativas em uma janela curta. Com spool ausente, antigo, divergente ou cauda incompatível, o OpenSIPS mantém SIP e entrega EVI e suspende a assinatura CDR em disco nesse arranque. [Decisão de arquitetura](docs/architecture/cdr-journal-v2.md)

Em Debian 13 sob QEMU sem NIC, a API persistiu os perfis e o Node Agent validou os artefatos pelo OpenSIPS. O executor aplicou v1, recusou v2 com spool antigo sem trocar o arquivo ou reiniciar a unidade, publicou v2 com o leitor atualizado e voltou a v1 por rollback. Com v2 ativo e o spool parado, o volume temporário encheu e o `event_flatstore` gravou um fragmento de 64 bytes após o offset 4.032. Após liberar o volume, outra chamada produziu cinco frames íntegros. O spool retomou sem intervenção no cursor e registrou a lacuna real. Cinco chamadas tiveram 200 pacotes PCMA por ponta, sem duplicatas ou perdas, e zero sessões RTPengine residuais. O banco acumulou quatro sessões e vinte marcos. A chamada durante ENOSPC e com o spool parado permaneceu sem CDR íntegro para importar.

O lote `~/luminor-lab/packages/p7-cdr-writer.RdwPJgvI` conferiu a configuração de boot degradado e a partida com o socket do spool atrasado, em namespaces descartáveis da Lightsail. O listener de controle permaneceu no loopback do ensaio, os snapshots de firewall, interfaces, rotas, listeners e namespaces coincidiram e o Alpha respondeu HTTP 200. A regressão Linux executou `go vet ./...`, `go test -race -count=1 ./...` e 81 testes Python. A revisão independente cobriu boot concorrente, cauda incompatível, autorização, rollback e compatibilidade histórica. Quatro artefatos de `09135c3` conferiram byte a byte, incluindo Standard com SIP Ladder.

| Artefato | SHA-256 |
| --- | --- |
| Pacote de configuração | `9214245cf52b757f9129fcd2f543148f565382034475dfe44b46676e7614d078` |
| Binário do spool | `24ea686c032cb1b531e3b7f292632788c6cf924f55444ff7666d4fa46fc91b4e` |
| Executor de revisões | `0f4dd0da1105c3ff9120b743832b12b08b141d2743ef3cfbb5e77aaf1c6f2b00` |
| Console serial QEMU | `dab6c42b565544a385c214a6057c56acaefbfb8b8e790a14b95060150514aad1` |
| Artefato v2 da revisão publicada no QEMU | `db2b3d1655ed895beffef83f0ac40bd798f9d6abe2444ee574acf0fe372631a0` |
| Resumo Lightsail | `809256c61083ec8fe107ad870866d51b83579b88bd628a30907e943a705eae33` |
| Snapshots Lightsail antes e depois | `ad77ca1ea161e8adfe05d3adec728040c6563ef2be6e472be9c5eb11c3328447` |

A regressão funcional cobre QG1–QG6 e QG8–QG10 no recorte da emissão opt-in. A campanha QG7, a implantação persistente do perfil v2 e a homologação da P7 seguem abertas. Evidências locais em `.worktrees/p7-journal-maintenance/`.

## Adaptive Media Engine

| Fase | Incremento |
| --- | --- |
| P0 | Provas em laboratório isolado, mídia bidirecional, G.729 e baseline funcional. |
| P1 | Integração SIP/SDP e renegociação das duas pernas. |
| P2 | Seleção de caminho, políticas de segurança, reservas atômicas, CAC por recurso e liberação em BYE, CANCEL e timeout. |
| P4 | Contratos de configuração e consulta de decisão por sessão. |
| P6 | Media Profiles, Trunks, Route Groups e indicadores efetivos do dashboard. |
| P7 | Call Inspector, CDR, Prometheus e CLI com decisão, uso real e fallback. |
| P9 | Matriz de codecs, caminhos, renegociação e saturação seletiva. Benchmarks sustentados com geradores externos e análise de créditos de CPU. |

Para P9, o piloto PCMA usou a Hostinger como SBC e a Lightsail como gerador externo por WireGuard. A confirmação a 8 CPS contou os fluxos nas duas capturas e confirmou zero sessões NG. No Docker, o perfil misto PCMA e PCMA ↔ G.729 completou o piloto de 60 s e iniciou o ensaio de 72 horas. A campanha de homologação ainda requer os resultados completos de estabilidade e a medição de capacidade com gerador em host externo. [Evidências e critérios pendentes](docs/development/evidence-p0-debian13.md#carga-mista-e-estabilidade-no-docker)

Detalhamento na [especificação de arquitetura](docs/architecture/adaptive-media-engine.md).

### Integração interna da Transcoding Engine RC.2

O incremento segue a ordem de validação do artefato, instalação dos prefixos e instâncias, afinidade OpenSIPS, contratos de perfis e API, console, CAC com saúde e fallback, homologação funcional, comparação de desempenho e pacote interno. Batching tem etapa própria após o caminho unitário. A mudança usa os gates e dependências da fase correspondente do SBC.

A prova G.711 ↔ G.729 mede as quatro conversões direcionais com PCMA e PCMU e a remoção dos handlers no BYE. A instrumentação NG será usada para verificar a futura reserva por recurso, incluindo recusa, liberação e preservação do plano anterior em renegociação. [Conversão e contadores](docs/installation/transcoding-rc2.md#conversão-entre-g711-e-g729) · [Revisão prévia do CAC](docs/development/media-codec-transitions.md#revisão-prévia-da-reserva-por-recurso)

O OpenSIPS de bancada combina a quota de sessões da engine escolhida com as quatro dimensões existentes no mesmo lock. A reserva acompanha o tuple B2B durante o retry entre tentativas de mídia. A suíte local confirmou concorrência, isolamento, recusa anterior ao egresso e readmissão após 486, BYE com RTP bidirecional, CANCEL no alternativo e timeout SIP. A validação segue com as reservas por conversão negociada e as falhas durante negociação. [Quota de sessões](docs/installation/transcoding-rc2.md#quota-de-sessões-por-engine)

O candidato experimental admite por conversão em uma instância NG dedicada. Usa o pico por classe antes de aplicar as seções SDP e conserva a reserva anterior até a resposta final correlacionada. O piloto OpenSIPS vincula uma geração ao INVITE inicial B2BUA com SDP e exige confirmação NG do daemon. O próximo estágio valida falhas de callbacks e de transporte NG e amplia o ciclo de vida para renegociação e ramos pendentes, com restauração do grafo após erro tardio. A admissão direcional segue desabilitada na configuração padrão. [Pico no NG](docs/development/media-codec-transitions.md#pico-de-conversões-na-ordem-das-seções-sdp) · [Admissão direcional](docs/development/media-codec-transitions.md#admissão-direcional-em-uma-instância-ng-de-bancada)

A release privada `v1.0.0-rc.2` foi autenticada no GitHub. O tarball passou pela validação estática do inventário, checksums, manifesto, SBOM, licença, links, SONAME, símbolos e dependências. Em Debian 13.7 isolado, duas execuções com RTPengine 12.5.1.31-1 confirmaram os dois ELFs mapeados, os intervalos RTP e o isolamento de sessões NG em USERSPACE. O experimento usou ofertas G.729 diretas. O próximo gate é instalar os prefixos de forma versionada, manter a unidade Standard legada durante a migração e provar inicialização, isolamento e limpeza das unidades. [Procedimento e evidências](docs/installation/transcoding-rc2.md)

O instalador publicou a versão uma única vez sob concorrência e `umask 077`. Dois daemons com UID/GID 65534 carregaram os ELFs instalados em `/opt`. A reexecução recusou alterações sem sobrescrever a versão. A próxima etapa valida as unidades e a saúde de cada processo sob systemd, incluindo a separação de tabelas kernel. [Prova da instalação versionada](docs/installation/transcoding-rc2.md#instalação-versionada)

As duas unidades opt-in passaram sob systemd 257 na Lightsail em USERSPACE. O MainPID, a propriedade de NG, o SHA-256 e a parada independente foram verificados. A comparação preservou a rede da VM e o Alpha respondeu HTTP 200 após o teardown. A próxima etapa prova o isolamento no kernel e integra os conjuntos ao contexto B2BUA com falha fechada. [Prova systemd](docs/installation/transcoding-rc2.md#prova-systemd-na-lightsail)

O ensaio KERNEL confirmou PCMA nas quatro pernas dos dois daemons e contadores em tabelas 43 e 44. Encerrar a sessão Reference manteve o tráfego Optimized em kernel. O próximo incremento integra a seleção de conjuntos ao B2BUA, com validação contra o fallback implícito do módulo. [Prova simultânea](docs/installation/transcoding-rc2.md#prova-simultânea-do-kernel-fast-path)

O OpenSIPS de bancada persistiu o conjunto selecionado e usou o mesmo endpoint NG até DELETE, inclusive após retry SIP 503. Os controles com daemon indisponível e conjunto ausente retornaram 503 sem desvio ao Standard. A seguir vêm os casos SIP sequenciais e a integração da escolha de engine no contrato administrativo. [Afinidade de bancada](docs/installation/transcoding-rc2.md#afinidade-no-opensips-de-bancada)

O contrato de rascunhos aceita as duas escolhas RC.2 e conserva bytes e hashes históricos. O PostgreSQL real confirmou a validação e a simulação da revisão, a recusa de implantação RC.2 e a aceitação do pedido legado. A interface e a política de admissão e fallback seguem nos incrementos seguintes. [Contrato administrativo](docs/installation/transcoding-rc2.md#contrato-administrativo-de-rascunho)

O console Alpha edita a escolha por perfil existente, preserva o conteúdo restante e mostra a engine solicitada na simulação. Chromium, API, Node Agent e PostgreSQL reais comprovaram a reabertura do rascunho e o bloqueio de publicação. A próxima etapa implementa saúde e admissão por engine e registra fallback e engine efetiva. [Prova no console](docs/installation/transcoding-rc2.md#escolha-no-console-alpha)

O Node Agent passou a distinguir serviço ativo, biblioteca verificada na partida e resposta NG. A Lightsail validou parada, reinício e recusa por namespace distinto com o Agent sem privilégios. A admissão por recurso e a decisão sobre fallback são os próximos gates. [Diagnóstico das instâncias](docs/installation/transcoding-rc2.md#diagnóstico-de-partida-e-resposta-ng)

### Continuidade dos perfis de observabilidade

O coletor SIP Ladder aplica Essential, Standard e Diagnostic por nó. A compatibilidade das revisões mantidas pela Management API passa pela recompilação determinística no Node Agent. A próxima integração deve preservar os hashes do artefato quando a política estiver ausente, manter o CDR comercial e as tentativas base em Essential e tratar a autorização de captura por tronco na emissão do OpenSIPS. A comparação dos perfis ainda depende da profundidade de Routing Trace e dos eventos individuais de mídia. [Prova funcional e limites](docs/development/call-health-intelligence.md#verificação-do-coletor)
