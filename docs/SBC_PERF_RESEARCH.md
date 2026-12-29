# SBC_PERF_RESEARCH.md

Estado corrente da pesquisa de performance do SBC. Este arquivo é a memória de continuidade:
deve ser lido antes de cada iteração (inclusive após troca automática de modelo) e atualizado
ao final dela.

## Hipótese atual

**Causa de recusa da oferta de mídia.** A classificação da resposta NG definitiva por quota passou nos controles nativos com ASan e UBSan. O `mf1` preserva o ordinal da tentativa e passou replay, API, Console e guardas de restauração. A compilação pareada passou no Ryzen e a emissão padrão está desligada. O próximo passo atômico é vincular a opção do perfil à capacidade `mf1` do coletor no journal ativo, antes da prova de chamada na versão instalada. Os baselines históricos de CPS, latência, jitter, CPU e RAM seguem por topologia. [Contrato e controles](development/call-health-intelligence.md#recusa-inicial-de-transcodificação-no-histórico)

**Codec de áudio recebido no DELETE terminal.** Em `56ce1736`, o PCAP NG, o journal e a API concordaram sobre os codecs PCMA ↔ Opus e os 270 pacotes recebidos de cada perna. O utilitário de recuperação de `f128f0c4` restaurou o mesmo histórico em Debian limpo no Ryzen. As referências de CPS, latência, jitter, CPU e RAM seguem nas baselines por topologia. O próximo passo funcional da P7 é verificar como vincular à chamada a causa de recusa de transcodificação já observada no NG. [Composição e codecs](installation/v0.1.0-qualification-report.md#composição-de-bancada-com-histórico-de-codecs) · [Restauração](installation/restored-clean-debian13.md#restauração-do-histórico-de-codecs-em-56ce1736)

**Integridade da mídia por tentativa.** A API instalada do Alpha `59cfe137` confirmou no Ryzen HTTP 503 para divergências de tentativa e horário na consulta e na exportação. A reposição do fato preservou as respostas e a captura coordenada passou. A API foi reconstruída byte a byte. O destino `v010-cli-tls-integrated-restore.p4OuWZ` recuperou os dados, passou o reboot e completou as duas chamadas de failover PCMA. O próximo passo é conferir a cobertura de codec por perna e o diagnóstico de conversão na composição instalada. As referências de CPS, latência, jitter, CPU e RAM seguem nas baselines por topologia. [Restauração e capturas](installation/restored-clean-debian13.md#restauração-e-reboot-da-candidata-59cfe137)

**Checkpoint funcional da candidata `0a160595`.** A instalação limpa conferiu 40 arquivos pela CLI. A sequência com Console via SSH, chamadas, política de rotas, rollback e captura coordenada passou no Debian 13. O arquivo externo corrigido em `6e04f656` reproduziu o SHA-256 `5a0720bfbd1a9752026dbc014b4b2beb843418d733af797611a58e28883fec85`. A restauração do mesmo snapshot conferiu três arquivos e dez tabelas. Após a restauração e após o reboot, cada chamada PCMA completou failover, RTP, RTCP e zero sessões residuais. A reconstrução offline reproduziu os seis ELF OpenSIPS pareados e a CLI de `8d4098c3`. O próximo passo da entrega é conferir o vínculo entre os artefatos da candidata e os testes de falhas de mídia expostos no Call Intelligence. As referências de CPS, latência, jitter, CPU e RAM seguem nas baselines por topologia. [Restauração e chamadas](installation/restored-clean-debian13.md#restauração-e-reboot-da-candidata-0a160595)

**Ultrapassagem no temporizador de saída.** A candidata com contagem de pendentes preservou a ordem na fila nativa do RTPengine 12.5.1.31 quando o pacote anterior ainda estava na árvore ou no callback. Preservou também a saída raw síncrona e a limpeza da fila. A repetição em quatro braços QEMU confirmou por PCAP que a pausa induzida permitiu a ultrapassagem de 132 por 133 no original. A candidata preservou 132→133 com a mesma pausa. O trio Debian sem a sonda também passou upgrade, Bridge, G.729, failover e rollback. Os controles RFC 4733 passaram com o mesmo ELF. Duas sessões PCMA sobrepostas mantiveram cada perna e a sessão sobrevivente após o primeiro BYE. Duas séries locais A/B/B/A com os binários sem instrumentação completaram 1.704 chamadas G.729. No patamar de 100 sessões a 10 CPS, a candidata consumiu 70,526–70,632% de um núcleo no RTPengine e a referência, 66,551–69,684%. O gerador usou 99,342–100% das duas CPUs alocadas. As baselines de capacidade seguem por topologia. A repetição local com `--sipp-no-stdin` reduziu a ocupação do gerador para 7,395–8,325%. A mesma oferta completou 1.408 chamadas e preservou as capturas e o áudio amostrado. A referência consumiu 63,685% de uma CPU e a candidata, 68,625%. O p99 de trânsito RTP foi 43,128–49,284 ms na referência e 21,946–26,009 ms na candidata. O perfil exploratório resolveu as pilhas dos caminhos imediato e agendado, com a CPU da série instrumentada em 95,947%/92,500% de um núcleo. A série usou outra imagem e coleta DWARF. Na mesma imagem, anexar `perf stat` ao PID elevou a CPU do RTPengine entre 18,201 e 34,394 pontos percentuais com volume RTP estável. Coletar pelas quatro CPUs reservadas variou a CPU do processo em −4,403 e +0,575 pontos em dois braços exploratórios. As duas provas completaram 2.112 chamadas. A série de 60 s a 10 CPS e 100 sessões concluiu 3.008 chamadas e passou a auditoria de áudio em 64 fluxos. Uma campanha Docker passou a usar os núcleos reservados antes da janela do A2, que ficou excluído da comparação de CPU e latência. O próximo passo de medição é reservar a bancada também contra essa campanha e manter gerador independente. [Controle da coleta](development/media-p2.md#efeito-da-coleta-de-contadores-na-mesma-imagem). A prova sustentada entre hosts permanece pendente. A comparação Bridge c1000 na Ryzen mantém a atribuição de `ep->mtx` e a contagem de `sys_enter_epoll_ctl`. [Métricas, áudio e limites](development/media-p2.md#comparação-g729-com-folga-no-gerador).

**Pressão de agendamento na ordem RTP.** O bundle `629a8018` completou 30 chamadas PCMU ↔ G.729 no QEMU, 20 delas com pressão de CPU confirmada pelos processos concorrentes. Os três braços preservaram a ordem. A leitura do RTPengine fixado apontou a hipótese de envio imediato ultrapassar um pacote ainda pendente no temporizador de saída. Para testar a hipótese na mesma build, correlacione sequência, prazo de envio, callback e PCAP. As referências de CPS, latência, jitter, CPU e RAM continuam por topologia. O próximo ensaio comparável de capacidade segue Bridge c1000 na Ryzen com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Pressão e próximos testes](development/media-p2.md#ordem-rtp-sob-pressão-de-agendamento).

**Espaçamento do gerador na sequência completa de mídia.** Dois clones QEMU do bundle `629a8018` repetiram as publicações, Bridge, G.711 ↔ G.729, re-INVITEs e rollback. A chamada-alvo entregou 36 pacotes por direção, em ordem nas duas rodadas. Com espera mínima, o menor intervalo medido passou de 19,698/15,231 ms para 21,255/21,248 ms. Como o controle também passou, a causa histórica continua aberta. As referências de CPS, latência, jitter, CPU e RAM permanecem por topologia. O próximo diagnóstico da inversão deve reproduzir a condição sob pressão controlada de agendamento. A comparação de capacidade Bridge c1000 na Ryzen mantém a atribuição de `ep->mtx` e a contagem de `sys_enter_epoll_ctl`. [Comparação funcional de ritmo](development/media-p2.md#espaçamento-rtp-na-sequência-completa).

**Workers do relay e ordem RTP.** A comparação diagnóstica em QEMU no bundle `629a8018` confirmou as topologias pelo número de workers e descritores epoll. As 32 chamadas PCMU ↔ G.729 passaram, incluindo 16 com a configuração original. O caso histórico permanece reproduzível no PCAP e a execução nova não discrimina as configurações. O próximo ensaio deve reproduzir a inversão na configuração original, repetindo o fluxo completo que a antecedeu, antes de repetir o contraste de pollers. As referências de CPS, latência, jitter, CPU e RAM seguem por topologia. A próxima medição de capacidade continua Bridge c1000 na Ryzen com atribuição de `ep->mtx` e `sys_enter_epoll_ctl`. [Comparação funcional](development/media-p2.md#workers-do-relay-e-ordem-rtp-em-pcmu--g729).

**Ordem RTP na conversão fixa instalada.** Em QEMU, `629a8018` recebeu os pacotes PCMU 132 e 133 com intervalo de 19,631 ms e os enviou ao tronco G.729 na ordem 133, 132. Outra execução completa passou. Para isolar a causa, compare a configuração original com um único worker ou poller por worker, preservando o ritmo e o oráculo de ordem nos dois lados. O recorte funcional preserva as referências de CPS, latência, jitter, CPU e RAM. A comparação Bridge c1000 na Ryzen continua com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Capturas e resultados](development/media-p2.md#ponte-e-conversão-fixa-no-bundle-629a8018).

**Failover TLS gerenciado no bundle instalado.** Em Debian 13 QEMU, `629a8018` confirmou a decisão de retry sob duas revisões publicadas e após rollback. Ladder, Routing Trace no PostgreSQL e PCAPs confirmaram os três desfechos e a drenagem. O ensaio é funcional. As referências de CPS, latência, jitter, CPU e RAM continuam por topologia. A próxima comparação Bridge c1000 na Ryzen mede `ep->mtx` e `sys_enter_epoll_ctl`. [Prova instalada](installation/v0.1.0-qualification-report.md#failover-tls-gerenciado-no-bundle-instalado).

**Fechamento do tronco durante o INVITE TLS na P1/P5.** Com o bundle `629a8018`, o contêiner correlacionou o recebimento completo, FIN e 408 ou retry após cerca de 30,5 s conforme a política. O alternativo confirmou PCMA e drenagem. O ensaio funcional mantém as referências de CPS, latência, jitter, CPU e RAM por topologia. A próxima comparação Bridge c1000 na Ryzen mantém a atribuição de `ep->mtx` e a contagem de `sys_enter_epoll_ctl`. [Capturas do fechamento](development/routing-p5.md#conexão-tls-fechada-depois-do-invite).

**Falha de conexão TLS na P1/P5.** Em loopback no bundle `629a8018`, a recusa no primário produziu 408 ou retry conforme a política, cerca de 30,6 s após RST. O alternativo confirmou TLS 1.3, PCMA bilateral e drenagem. O ensaio funcional preserva as referências de CPS, latência, jitter, CPU e RAM por topologia. O próximo par comparável segue Bridge c1000 na Ryzen com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Capturas TLS](development/routing-p5.md#conexão-recusada-no-invite-inicial-em-tls).

**Falha de transporte TCP na P1/P5.** O ensaio funcional em loopback do bundle `629a8018` observou cerca de 31 s entre RST e 408 no ingresso com retry limitado a 503. Com 408 permitido, RST e FIN após INVITE levaram ao alternativo no mesmo intervalo com PCMA e drenagem. As baselines de CPS, latência, jitter, CPU e RAM permanecem por topologia. A próxima medição comparável segue Bridge c1000 na Ryzen, atribuindo `ep->mtx` e contando `sys_enter_epoll_ctl`. [Capturas TCP](development/routing-p5.md#falha-de-conexão-tcp-durante-o-invite-inicial).

**Cortes do restore TLS.** Três clones Debian QEMU com `629a8018` voltaram a completar TLS, PCMA e RTCP após recuperação de preparação, publicação e pós-commit. O histórico permaneceu idêntico no pós-commit. O teste é funcional. As referências de CPS, latência, jitter, CPU e RAM seguem por topologia. A próxima medição comparável segue Bridge c1000 na Ryzen, com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Prova dos cortes](installation/restored-clean-debian13.md#cortes-durante-a-restauração-do-perfil-tls).

**Restauração integrada do perfil TLS.** Dois Debian 13 QEMU com `629a8018` preservaram o histórico Ladder e confirmaram PCMA, RTCP e zero sessões residuais em chamadas antes e depois do restore. A prova é funcional. As referências de CPS, latência, jitter, CPU e RAM seguem nas baselines por topologia. Próxima comparação em bancada dedicada Ryzen com Bridge c1000, atribuindo `ep->mtx` e contando `sys_enter_epoll_ctl`. [Evidência](installation/restored-clean-debian13.md#restauração-do-listener-tls-e-do-histórico-do-ladder).

**CANCEL P5 com mídia concorrente.** O 487 saiu em 13,124 ms no pacote `0a2901ce`, com o mesmo ID NG, oito amostras PCMA por ponta e RTCP preservados antes e depois na chamada ativa. A repetição da expiração suspensa confirmou o rollback com os hashes originais. São provas funcionais em QEMU. As baselines de CPS, latência, jitter, CPU e RAM por topologia continuam vigentes. O próximo ensaio de capacidade segue Bridge c1000 na Ryzen, atribuindo `ep->mtx` e contando `sys_enter_epoll_ctl`. [Capturas e relógios da fixture](installation/v0.1.0-qualification-report.md#cancel-suspenso-com-outra-chamada-ativa).

**Diagnóstico TLS do SIP Ladder.** A revisão `76eb3a72` reconciliou HEP e Ladder das duas pernas TLS em quatro chamadas no guest Debian e passou a restauração com PostgreSQL 17.12. O empacotamento `f7d3a2e7` passou nove controles de preflight e cinco chamadas após instalação limpa com os módulos oficiais. Os testes foram funcionais. As baselines de CPS, latência, jitter, CPU e RAM seguem vigentes. O próximo ensaio comparável continua sendo Bridge c1000 na Ryzen, com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Capturas e teste transacional](installation/v0.1.0-qualification-report.md#pré-requisito-para-o-ladder-em-tls).

**Suspensão de resposta no perfil P5.** Com `0a2901ce`, o CANCEL durante a suspensão recebeu 487 após 9,546 ms, e a expiração de outra chamada produziu 408 antes da retomada. Os ensaios em QEMU verificam a ordem SIP e a drenagem de mídia. Continuam vigentes as referências de CPS, latência, jitter, CPU e RAM por topologia. O próximo ensaio de capacidade segue Bridge c1000 na Ryzen, atribuindo `ep->mtx` e contando `sys_enter_epoll_ctl`. [Capturas e relógios do guest](installation/v0.1.0-qualification-report.md#cancelamento-durante-a-suspensão-no-pacote-debian).

**Prazo P5 por revisão.** A configuração gerenciada opta pelo prazo de estabelecimento e muda a varredura do B2BUA para 1 s. Em QEMU, `cab4434e` publicou e reverteu o perfil e completou sete controles. A candidata `0a2901ce` preservou a sessão de uma chamada PCMA durante a expiração de outra, com 408 em 4,112 s. Os tempos em QEMU são funcionais. Para medir o custo da varredura, compare perfis com e sem o prazo em uma bancada dedicada. As baselines de CPS, latência, jitter, CPU e RAM continuam por topologia. Na linha Bridge, o próximo ensaio segue c1000 na Ryzen, com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Prova funcional concorrente](installation/v0.1.0-qualification-report.md#chamada-ativa-durante-a-expiração-gerenciada).

**Retenção na candidata W2.** `de822dac` fechou o egresso tardio e preservou os controles de chamada com a retenção ligada e desligada em QEMU. A rodada é funcional. As referências de CPS, latência, jitter, CPU e RAM ficam nas baselines por topologia. O próximo ensaio comparável segue Bridge c1000 na Ryzen, com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Pacote e evidências](installation/v0.1.0-qualification-report.md#retenção-do-invite-de-saída-na-candidata-w2).

**To-tag do CANCEL na candidata W2.** A rodada `1d9bac29` confirmou a correção de tag e a drenagem em oito cenários funcionais. As referências de CPS, latência, jitter, CPU e RAM ficam nas baselines por topologia. A próxima medição comparável segue Bridge c1000 na Ryzen, com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Prova instalada](installation/v0.1.0-qualification-report.md#to-tag-do-cancel-inicial-no-pacote-debian).

**Encerramento após 2xx tardio.** Em QEMU, a candidata `26ae87a4` reproduziu a ausência de ACK e BYE. A retenção experimental `64f4de26` encerrou a perna pelo peer e drenou o relay. Os intervalos até o 408 pertencem ao ensaio funcional. As referências para CPS, latência, jitter, CPU e RAM estão nas baselines por topologia. O próximo ensaio de desempenho segue Bridge c1000 na Ryzen, com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Comparação em laboratório](installation/v0.1.0-qualification-report.md#controle-com-a-retenção-experimental-da-p5).

**Timeout nativo no pacote P5.** Os intervalos funcionais até o 408 foram 30,582 s e 29,373 s em QEMU. O caso concorrente preservou a mesma sessão de mídia e voltou a zero após BYE. As referências de CPS, latência, jitter, CPU e RAM ficam nas baselines por topologia. A hipótese de contenção em `ep->mtx` continua em avaliação. O próximo ensaio comparável é Bridge c1000 na Ryzen, atribuindo `ep->mtx` e contando `sys_enter_epoll_ctl`. [Capturas funcionais](installation/v0.1.0-qualification-report.md#timeout-nativo-do-invite-no-pacote-p5).

**Publicação do diálogo no pacote P5.** O módulo instalado de `26ae87a4` passou cinco fluxos de chamada em QEMU, com drenagem e mídia bilateral nos controles diretos. A rodada foi funcional. As referências de CPS, latência, jitter, CPU e RAM estão nas baselines por topologia. A hipótese de contenção no `ep->mtx` do Bridge continua em avaliação. O próximo ensaio comparável é Bridge c1000 na Ryzen, atribuindo `ep->mtx` e contando `sys_enter_epoll_ctl`. [Prova funcional](installation/v0.1.0-qualification-report.md#publicação-do-diálogo-p5-no-pacote-instalado).

**Ciclo TCP do SIP Ladder.** Quatro chamadas concluíram a troca coordenada de pacotes em guest Debian 13 QEMU. A rodada mediu correção funcional e preservação de estado. As referências de CPS, latência, jitter, CPU e RAM continuam nas baselines por topologia. A contenção no lock `ep->mtx` continua como hipótese para o Bridge. O próximo ensaio comparável é Bridge c1000 na bancada Ryzen, atribuindo `ep->mtx` e contando `sys_enter_epoll_ctl`. [Evidência funcional](installation/v0.1.0-qualification-report.md#ciclo-tcp-com-downgrade-do-coletor).

**Mídia anunciada através de NAT.** O instalador `1535400b` aceitou bind privado e anúncio IPv4 independente. Três chamadas mantiveram o mesmo IPv4 de mídia no SDP durante publicação e rollback SIP, com oito amostras PCMA por ponta e RTCP bilateral. A prova funcional não atualiza CPS, latência, jitter, CPU ou RAM. As baselines por topologia seguem vigentes. O próximo ensaio comparável continua sendo Bridge c1000 na bancada Ryzen, com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Prova da mídia anunciada](installation/v0.1.0-qualification-report.md#mídia-anunciada-atrás-de-nat-ipv4).

**SIP Ladder com IPv4 anunciado através de NAT.** O manifesto `0c3336b3` completou três chamadas com anúncio SIP e DNAT e três chamadas do controle SNAT, com RTP/RTCP bilateral e direção reconciliada com os PCAPs. A recusa de revalidação em uma rodada concorrente com QEMU tem causa indeterminada. O ensaio funcional preserva as referências históricas de CPS, latência, jitter, CPU e RAM por topologia. A próxima medida de desempenho segue Bridge c1000 na bancada Ryzen, comparando `ep->mtx` e `sys_enter_epoll_ctl`. [Prova NAT](installation/v0.1.0-qualification-report.md#ip-anunciado-e-sip-ladder-através-de-nat).

**Ciclo de pacotes com o SIP Ladder.** O conjunto `ba69ea9f` passou no preflight e na instalação limpa, com quatro chamadas TCP. A troca coordenada do trio W2 e coletor preservou a revisão em `.21` e os traces anteriores durante três chamadas UDP de verificação. Os ensaios funcionais mantêm as referências históricas de CPS, latência, jitter, CPU e RAM por topologia. A próxima medida segue Bridge c1000 na bancada Ryzen com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Prova do ciclo de pacotes](installation/v0.1.0-qualification-report.md#troca-coordenada-de-pacotes-com-listener-publicado).

**Porta local efêmera e SIP Ladder.** O controle TCP com `df45d745` completou a chamada e deixou cinco eventos de egresso sem direção. Em `b4d77033`, quatro chamadas TCP passaram com as portas do HEP correspondentes às portas do PCAP, RTP e RTCP bilaterais. Trata-se de prova funcional, sem novas medidas comparáveis de CPS, latência, jitter, CPU ou RAM. Conservam-se as baselines por topologia. A próxima medida segue Bridge c1000 na bancada Ryzen, comparando a atribuição de `ep->mtx` e `sys_enter_epoll_ctl`. [Prova TCP](installation/v0.1.0-qualification-report.md#porta-local-da-conexão-tcp-no-ladder).

**Continuidade da direção no SIP Ladder.** O controle instalado confirmou que a classificação dependia do inventário inicial do coletor. A candidata transmite o bind da geração em cada evento HEP e mantém o identificador do CDR. O manifesto `df45d745` classificou dez mensagens por chamada durante publicação, rollback e retorno dos serviços, com oito amostras RTP por ponta e RTCP bilateral. Este ensaio funcional preserva as referências históricas de CPS, latência, jitter, CPU e RAM de cada topologia. O próximo teste de performance continua sendo o par Bridge c1000 na bancada Ryzen, com atribuição do lock `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Capturas e resultados](installation/v0.1.0-qualification-report.md#publicação-de-listener-e-direção-no-sip-ladder).

**Alpha com simulação W2 empacotada.** A montagem do manifesto `210732ab` conferiu os binários e manteve o conjunto Debian do defer7. No reboot P7, a captura tardia bloqueou a chamada e o controle de marcadores detectou um falso PASS do host. A repetição com os dois controles está em execução. As atividades funcionais não coletaram CPS, latência, jitter, CPU ou RAM comparáveis. A próxima medida segue Bridge c1000 na Ryzen com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Artefatos](installation/unified-debian13.md#alpha-com-paridade-w2-em-6e5b0e17).

**Publicação e rollback com W2.** Em QEMU, a recusa de uma ERE inválida conservou a chamada durante nove janelas RTP e RTCP. O simulador corrigido conferiu o hash e o rollback restaurou A/B e o artefato original no clone. A prova funcional não atualiza CPS, latência, jitter, CPU ou RAM. A próxima medição segue Bridge c1000 na Ryzen com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Prova de configuração](architecture/routing-manager-v2.md#paridade-do-simulador-em-standard-r2-com-w2).

**Consulta pós-reboot em defer7.** O Console e a API reais passaram a consulta de CDR, Ladder e tentativas de roteamento no mesmo clone. O ensaio funcional não coletou CPS, latência, jitter, CPU ou RAM comparáveis. O próximo teste segue Bridge c1000 na Ryzen com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Evidência funcional](installation/v0.1.0-debian13-validation.md#consulta-do-failover-defer7-no-console-instalado).

**Recuperação da prova defer7.** A prova persistente local passou os dois boots em QEMU com replay, Ladder e downgrade. Nas 36 amostras do writer no segundo boot não houve espera de lock. O ensaio funcional não mediu CPS, latência, jitter, CPU ou RAM comparáveis. O próximo teste de performance segue Bridge c1000 na Ryzen com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Fixture e manifestos](architecture/rtp-ng-context-identity.md#recuperação-do-bundle-e-retomada-da-vm-em-wsl-separado).

**Cancelamento de escrita do Ladder.** Em PostgreSQL 17.12 no Windows, o escritor liberou a chave bloqueada em 12 repetições e a nova tentativa gravou exatamente uma mensagem. O controle não mediu CPS, latência, jitter, CPU ou RAM e o bloqueador real do Debian 13 segue indeterminado. A próxima coleta de performance segue Bridge c1000 na Ryzen com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Regressão](architecture/rtp-ng-context-identity.md#cancelamento-da-escrita-do-ladder).

**Inventário do Console.** O CycloneDX npm foi incluído no empacotamento Alpha. A prova de build e extração não gerou medidas de CPS, latência, jitter, CPU ou RAM. A próxima medição de performance segue Bridge c1000 na Ryzen com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Evidência de empacotamento](installation/unified-debian13.md#inventário-npm-do-console).

**Controle da sonda SQL em PostgreSQL 17.12.** A amostra de um segundo identificou uma sessão que bloqueou uma escrita controlada com prazo de dois segundos. Falta medir o bloqueador do Ladder no Debian 13. O teste sintético não atualiza a baseline de CPS, latência, jitter, CPU ou RAM. A próxima coleta de performance segue Bridge c1000 na Ryzen com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Evidência SQL](architecture/rtp-ng-context-identity.md#controle-do-bloqueador-em-postgresql-1712).

**Coleta de bloqueios no Ladder da P7.** A fixture defer7 ganhou uma amostra SQL limitada à chamada pós-reboot. Os controles simulados passaram. A interrupção do Docker impediu a medida no guest. A iteração não produziu dados de CPS, latência, jitter, CPU ou RAM. A hipótese funcional de contenção SQL depende da amostra do bloqueador. O próximo teste de performance segue Bridge c1000 na Ryzen com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. [Prova funcional pendente](architecture/rtp-ng-context-identity.md#coleta-sql-da-chamada-pós-reboot).

**Checkpoint de persistência defer7.** A P8 passou backup, restauração e cortes no manifesto da branch vencedora. Na P7, os cancelamentos na persistência do Ladder ocorreram em QEMU. A prova não mediu CPS, latência, jitter, CPU ou RAM em topologia comparável. A próxima medida de pesquisa segue sendo Bridge c1000 na Ryzen com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. O diagnóstico funcional deve identificar a espera SQL do Ladder antes de avaliar custo ou mudar o prazo de escrita. [Diagnóstico P7](architecture/rtp-ng-context-identity.md#prova-persistente-defer7-e-diagnóstico-do-ladder).

**Checkpoint funcional da branch vencedora.** O bundle defer7 passou branch divergente, replay após retenção e a chamada após failover com administração suspensa. A prova funcional conferiu SIP, RTP, RTCP e journals. As referências de CPS, latência, jitter, CPU e RAM permanecem na baseline por topologia. A próxima medida de pesquisa segue sendo Bridge c1000 na Ryzen com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. O QG7 exige comparar os pacotes instalados sob carga e topologia equivalentes. [Evidência funcional](architecture/rtp-ng-context-identity.md#recibos-w2-da-tentativa-vencedora).

**Checkpoint funcional de re-INVITE após failover.** A candidata restore2 recusou a renegociação depois do failover com administração ativa e suspensa. Pela primária, o teste funcional confirmou 50 pacotes PCMA por ponta em cada janela, RTCP e encerramento. As referências de CPS, latência, jitter, CPU e RAM permanecem as da baseline por topologia. A próxima medida da pesquisa segue sendo o par Bridge c1000 na Ryzen com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. O QG7 exige comparação da candidata em condições equivalentes. [Prova funcional](architecture/rtp-ng-context-identity.md#re-invite-após-failover-com-w2-diferido).

**Checkpoint funcional da P7 e P8 no mesmo manifesto.** O bundle restore2 passou reboot e downgrade local da P7 e os três cortes do restore da P8. A iteração verificou consistência e persistência em QEMU. Os valores históricos de CPS, latência, jitter, CPU e RAM permanecem na baseline por topologia. A próxima medição de pesquisa continua sendo o par Bridge c1000 na Ryzen com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. O QG7 da candidata exige comparação com gerador e condições equivalentes. [Reboot P7](architecture/rtp-ng-context-identity.md#reboot-e-downgrade-no-manifesto-usado-pela-p8) · [Cortes P8](installation/restored-clean-debian13.md#cortes-abruptos-no-mesmo-backup-w2r2).

**Checkpoint de manutenção e restauração P8.** A correção valida o contrato W2 diferido durante manutenção, backup e restore. Os binários das engines conferiram por SHA-256 com a prova anterior. As referências de CPS, latência, jitter, CPU e RAM permanecem por topologia na tabela. A próxima medida da pesquisa é o par Bridge c1000 na bancada Ryzen com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. O QG7 da candidata exige ambiente, gerador e carga equivalentes aos da baseline. [Prova do contrato W2](installation/restored-clean-debian13.md#captura-e-restauração-com-w2-diferido-e-routing-trace-r2).

**Checkpoint do fechamento W2 com RTP retido.** A prova NG observou o corte terminal, a época seguinte nos relatórios tardios e a expiração física com o atraso configurado. O patch atua no caminho de controle do delete e preserva o temporizador de mídia. O ensaio não mediu CPS, latência, jitter, CPU ou RAM. Os valores de referência continuam separados por topologia. A próxima medida da pesquisa é o par Bridge c1000 na bancada Ryzen com atribuição de `ep->mtx`; QG7 exige a comparação entre a candidata instalada e a baseline nas mesmas condições. [Provas W2](architecture/rtp-ng-context-identity.md#fechamento-w2-durante-a-retenção-rtp).

**Checkpoint de failover com transações de codec.** O rearme da oferta após delete imediato confirmado passou no fio e preservou o atraso padrão no BYE. O ensaio exibiu a falta de recibo de fechamento W2 no delete terminal com retenção. A iteração não mediu CPS, latência, jitter, CPU ou RAM. As referências por topologia permanecem na tabela, com o próximo par Bridge c1000 na bancada Ryzen para discriminar a contenção em `ep->mtx`. O QG7 segue dependente de comparação entre a candidata instalada e a baseline em topologia e carga equivalentes. [Provas funcionais](architecture/rtp-ng-context-identity.md#downgrade-coordenado-do-spool-com-w2-diferido).

**Checkpoint de mídia P2 e reboot W2.** O par ngid8 com negociação diferida preservou o áudio nas três janelas do re-INVITE recusado. Os pacotes combinados com r2 passaram preflight, instalação e recuperação da fila W2 em dois boots Debian offline. As amostras funcionais não medem CPS, latência, jitter, CPU ou RAM. As referências por topologia permanecem na tabela. O próximo passo de pesquisa continua sendo o par Bridge c1000 na bancada Ryzen com atribuição de `ep->mtx` e contagem de `sys_enter_epoll_ctl`. Para QG7, comparar a candidata instalada com a baseline na mesma topologia. [Evidências funcionais](architecture/rtp-ng-context-identity.md#continuidade-de-mídia-com-re-invite-sendonly-recusado).

**Checkpoint do journal r2 na recuperação P8.** A fixture QEMU compara proveniência do journal ativo com o PostgreSQL. Ela verifica recuperação funcional. Os valores de referência de CPS, latência, jitter, CPU e RAM por topologia permanecem os da tabela abaixo. Para a pesquisa de contenção em `ep->mtx`, o próximo passo é o par Bridge c1000 na bancada Ryzen, comparando `--poller-per-thread` e a contagem de `sys_enter_epoll_ctl`. O QG7 de P7 requer comparar a candidata ngid8 com a baseline em topologia e carga equivalentes. [Prova funcional](installation/restored-clean-debian13.md#recuperação-composta-do-journal-de-roteamento-r2).

**Checkpoint da recuperação P8.** O ensaio composto do bundle ngid8 usa QEMU sem NIC para provar captura, consistência e restauração. Esta iteração não mediu CPS, latência, jitter, CPU ou RAM do plano de mídia. Permanecem a baseline histórica por topologia e a hipótese de disputa em `ep->mtx`. O próximo passo de performance é o par Bridge c1000 com e sem `--poller-per-thread` na bancada Ryzen e contagem de `sys_enter_epoll_ctl`. [Evidência funcional](installation/restored-clean-debian13.md#repetição-com-o-bundle-ngid8).

**Checkpoint de integração P7.** O bundle `d09edc0` passou dois boots funcionalmente em Debian 13 QEMU, com seis chamadas PCMA, replay e downgrade do spool. O ensaio não coletou CPS, latência, jitter, CPU ou RAM comparáveis. As referências históricas da tabela continuam válidas para suas respectivas topologias. A confirmação da hipótese sobre a disputa em `ep->mtx` segue pendente. Próximo passo da pesquisa: repetir Bridge c1000 na bancada Ryzen com `--poller-per-thread`, comparando a contagem de `sys_enter_epoll_ctl` e a atribuição do lock com o perfil anterior. Para QG7 da candidata P7, usar o mesmo gerador e topologia nos dois builds. [Evidência funcional](architecture/rtp-ng-context-identity.md#resultado-dos-dois-boots).

O dataplane RTP se beneficia de: batching de syscalls (joelho no lote 8), filas SPSC por
worker em vez de MPMC compartilhado, lote adaptativo com orçamento de latência, separação
hot/cold na tabela de sessões e io_uring para recepção. Evidência de microbenchmark obtida;
benchmark integrado pendente.

**Atualização 2026-12-22 (profiling real):** em Bridge, ~83% das amostras do processo
RTPengine estão no kernel (epoll_wait ~44%, sendmsg/UDP ~24%, mutex de kernel ~19%),
com IPC 0,31, 12,6% de branch-misses e 21% de cache-misses. O gargalo é o caminho de
syscall/rede e memória, não cópias. Detalhes em
`research/performance-lab-v2/results/profiling/PROFILING_RESULTS.md` (commit `d71a57b`).

**Atualização 2026-12-23 (FP-A):** a contenção de ~19% no mutex do kernel **não** é o
lock do poller do RTPengine: `--poller-per-thread` não reduziu CPU (NEUTRAL). Um patch
que reduz o churn de lock no `poller_poll` mediu ~6% menos CPU em média (238,0/251,5 vs
261,0% de um núcleo), ainda INCONCLUSIVO com n=2. O custo dominante segue sendo
recv/send UDP no kernel.

**Atualização 2026-12-23 (FP-A2b, c2000):** na Hostinger, o A/B pareado no SBC real
(Bridge c2000, 4 pares, todos válidos) atendeu o critério de redução ≥ 5% com IC95
inteiro abaixo de 0: delta médio de CPU do RTPengine −7,59% (IC95 [−11,31%, −3,87%]),
4/4 pares a favor, 0 perda RTP e sem crash; no entanto n=4 e a VPS compartilhada
(steal ~15-34%) dominam o ruído. Na bancada Ryzen dedicada (rodada local, n=4 —
3 pares iniciais + re-teste do par 1) o critério não se reproduziu (delta médio
−0,01%, IC95 [−1,73%, +1,70%], cruzando zero) e a 1 perda reversa do par 1 não se
repetiu no re-teste (flaky); a adoção permanece pendente/INCONCLUSIVE.

**Atualização 2026-12-25 (mutex do kernel — dono IDENTIFICADO):** `perf record -g`
(60 s dentro da janela, rodada `bridge_c1000_w120_mutexcallers2` PASS, 743.626 amostras,
método inside) mostrou a cadeia `do_epoll_wait → mutex_lock → __mutex_lock_slowpath`
(22,02% do processo) + rwlock irmão `queued_write_lock_slowpath` (14,49%). Pela fonte do
kernel 6.6 (`fs/eventpoll.c`) o lock é o **`ep->mtx`** do epoll, tomado em
`ep_send_events` — ou seja, **não** é o lock do poller nem sk_lock/timers/futex
(descartados: sem frame na árvore). Topologia: **1 epoll único compartilhado por 32
threads `poller`** (default `num_cpu_cores(4)` = 32 núcleos online no Ryzen, não 4),
pinadas em 4 CPUs — o oversubscription amplifica o spin (`mutex_spin_on_owner` 11,99%).
Contender (irmãos poller vs `epoll_ctl` de outras threads) é **hipótese não medida**;
nenhum frame `epoll_ctl` no relatório e fds estáveis (4006) durante o record pesam para
disputa entre os irmãos poller. **Tensão:** o A3-config (`--poller-per-thread`, NEUTRAL)
deveria ter reduzido CPU se a disputa fosse entre irmãos — reavaliar com n≥3 ou
repetir o perfil com a flag. Consequência: A2/A2b atacam `p->lock` (userspace), **lock
distinto** — não endereçam os ~22% + 14,6% do kernel. Evidências em
`research/performance-lab-v2/results/profiling/mutex-callers/` (RTP_Lab, commit
`187e042`); ver `PROFILING_RESULTS.md` §5 e `FP-A_SOURCE_ANALYSIS.md` §4.1/§5.

## Baseline

| Item | Valor |
| --- | --- |
| Commit baseline | `55daf2c190dffe94be1d90b7129c36ad043c922e` |
| Bridge sustentado (Hostinger, 2 vCPUs SBC) | 2.000 chamadas, 3 rodadas de 30 min aprovadas (histórico) |
| Bridge máximo exploratório (Hostinger) | 2.500, com ressalvas de captura (histórico) |
| Pass-through G.711 (Hostinger) | 1.400 exploratório; 1.000 homologado (3 × 30 min, 52,4% médio das 4 vCPUs) |
| Pass-through G.729 (Hostinger) | 1.500 exploratório; 1.000 em 30 min com r1 DEGRADED, r2 FAIL (5 pacotes RTP) e r3/r4 PASS (r5 em execução) |
| Transcoding Standard (Hostinger) | 500 marginal; 525 DEGRADED (RSS 1,27 GB) |
| Transcoding Luminor (Hostinger) | 500 PASS; 525 FAIL (RSS 1,52 GB) |
| Ryzen Bridge (4 CPUs lógicas) | 2.500 aprovadas em exploração (histórico) |
| Fwd UDP loopback recepção-só, lote 1 | 550.813 pps / 1.815 ns por pacote (medido) |
| Fwd UDP loopback recepção-só, lote 16 | 1.401.657 pps / 713 ns por pacote (medido) |
| Fwd UDP loopback recepção-só, lote 64 | 1.473.309 pps / 679 ns por pacote (medido) |
| Fwd UDP loopback recepção-só, lote 64 | 1.473.309 pps / 679 ns por pacote (medido) |
| Fila SPSC 1P/1C | 150,53 Mops/s; p50 442 / p99 578 ciclos (medido) |
| Fila MPMC CAS 1P/1C | 57,86 Mops/s (medido) |
| Fila mutex 1P/1C | 29,99 Mops/s; p50 1.530 / p99 3.808 ciclos (medido) |
| Fila mutex 4P/4C | 14,15 Mops/s (medido) |
| Fila MPMC CAS 4P/4C | 11,77 Mops/s (medido) |
| Sessões AoS 64K | 7,14 ns/pacote (medido) |
| Sessões hot/cold 64K | 4,47 ns/pacote (medido) |
| Sessões SoA 64K | 4,69 ns/pacote (medido) |
| Sessões AoS 1M | 16,51 ns/pacote (medido) |
| Sessões hot/cold 1M | 13,19 ns/pacote (medido) |
| Sessões SoA 1M | 15,01 ns/pacote (medido) |
| Recepção+envio real, recvmmsg 16 | 168.888 pps (medido) |
| Recepção+envio real, recvmmsg 32 | 176.769 pps (medido) |
| Recepção+envio real, io_uring K=16 | 205.161 pps (medido) |
| Recepção+envio real, io_uring K=32 | 215.309 pps (medido) |
| Recepção+envio real, io_uring K=64 | 216.445 pps (medido) |
| Latência / jitter / CPU / RAM do SBC | A medir no benchmark integrado |

Os valores históricos vêm da campanha `benchmark/capacity-cps10` e da missão de pesquisa;
não substituem a reprodução da baseline no SBC real. Os valores de microbenchmark vêm de
`research/performance-lab-v2/results/` (branches de pesquisa publicadas em origin).

## Testes realizados

- EXP-RTP-002 (2026-12-22, `6ee286a`): microbenchmark de batching UDP; PROMISING,
  +154,5% pps no lote 16 vs 1; joelho no lote 8. **Correção (2026-12-22):** o envio de
  egresso do harness original falhava silenciosamente; os números são de recepção apenas.
- EXP-RTP-007 (2026-12-22, `358d556`): filas; PROMISING. SPSC ~5× mutex em 1P/1C e p99
  6,6× menor; MPMC CAS perde para mutex em 4P/4C (não adotar lock-free automaticamente).
- EXP-RTP-014 (2026-12-22, `283f30b`): batching adaptativo AIMD; PROMISING. Converge ao
  máximo sob saturação; +18% vs fixo 8; orçamento de latência ainda não imposto.
- EXP-RTP-005 (2026-12-22, `525e63a`): layouts de sessão; PROMISING. Hot/cold -37% vs AoS
  em 64K sessões e -20% em 1M; SoA não supera hot/cold; AoS suficiente quando cabe em L2.
- EXP-RTP-009 (2026-12-22, `bf07d7f`): io_uring vs recvmmsg; PROMISING. +21% (K=16 vs 16)
  e +22% (K=32 vs 32) em recepção+envio real; exige seccomp permissivo no container.
- EXP-RTP-008 (2026-12-22, `5a2074b`): afinidade; NEUTRAL. SPSC 154,97 Mops/s em núcleos
  distintos vs 158,47 em irmãos SMT; p50 de latência 442 vs 408 ciclos (dentro da variância).
  Não emparelhar threads quentes de mídia no mesmo núcleo SMT.
- EXP-RTP-013 (2026-12-22, `f06f50e`): PGO/LTO; NEUTRAL. Base 159,48 Mops/s vs LTO 142,27
  e PGO 144,77: sem ganho reproduzível.
- EXP-RTP-014 v2 (2026-12-22, `fa2bb0c`): batching adaptativo com orçamento de latência
  (200 us). Lote médio ≈16,05 a 50k pps vs 32 saturado; throughput equivalente ao fixo 16.
- EXP-RTP-014 v3 (2026-12-22, `47b49b2`): atraso por pacote com `SO_TIMESTAMPNS`.
  p50/p99 ≈ 1 µs em todos os cenários; como a fila saturada deveria elevar o p99 se o
  timestamp fosse de chegada, a semântica do timestamp no loopback é incerta (provável
  dequeue) → **INCONCLUSIVO** para atraso de batching; exige NIC real.
- EXP-RTP-006 (2026-12-22, `7da657b`): sharding; **WINNER** de arquitetura. Shard por
  5-tuple por pacote separa as duas pernas da mesma chamada em 50% (W=2) a 93,7% (W=16);
  shard por Call-ID: 0% e balanceamento max/média ≤ 1,007 (chi² abaixo do crítico).
  Regra: nunca shardar por pacote; sempre por identidade de sessão.
- EXP-RTP-003 (2026-12-22, `6734ee3`): cópias de memória; NEUTRAL. 0,51 ns/pacote sem cópia,
  2,94 com 1, 6,58 com 2, 11,63 com 3: cada cópia custa ~2,4-5 ns, muito abaixo do custo de
  syscall (~700-2.000 ns). Cópias não são o gargalo dominante.
- EXP-RTP-004 (2026-12-22, `6734ee3`): pools; PROMISING. Pool por thread 3,62 ns/op vs
  malloc 7,76 (1 thread) e escala a 0,92 ns/op com 4 threads; pools compartilhados com
  mutex/atômico não escalam (59-68 ns/op). False sharing da instrumentação detectado e
  corrigido (thread-local).
- FP-A (2026-12-23, `23ce7b3`, `3154319`): otimização do event loop do RTPengine
  mr12.5.1.31. A1 (drenar lote por evento) descartada: `stream_fd_readable` já drena até
  EAGAIN upstream. A3-config (`--poller-per-thread`) NEUTRAL: 266,7% de um núcleo vs
  261,0% (não reduz CPU; a contenção de 19% no slowpath não é do lock do poller). A2
  (patch do churn de lock no `poller_poll`) INCONCLUSIVE/PROMISING: r1 238,0%, r2 251,5%
  vs controle 261,0/255,4% (~5% menor em média, mas sobreposição de faixa com n=2).
- FP-A2b na Hostinger (2026-12-23): A/B pareado de 12 pares (11 válidos) no SBC real
  (EPYC, 4 vCPUs), controle e A2b compilados na mesma máquina, hash verificado por rodada:
  delta médio de CPU do RTPengine −3,87% (mediana −2,97%), IC95 [−10,31%, +2,58%],
  7/11 pares a favor. **INCONCLUSIVO**: a VPS compartilhada (steal 15-40%) tem ruído
  (±10%) maior que o efeito. Evidências em
  `research/performance-lab-v2/results/hostinger/fp-a2b-runs/`.
- FP-A2b na Hostinger (c2000, 2026-12-23): A/B pareado de 4 pares (4 válidos) no SBC
  real (EPYC, 4 vCPUs), mesma configuração (CALLS=2000), controle e A2b compilados na
  mesma máquina, hash verificado por rodada: delta médio de CPU do RTPengine −7,59%
  (mediana −8,53%), IC95 [−11,31%, −3,87%], 4/4 pares a favor, 0 perda RTP em todos.
  O critério de redução ≥ 5% com IC95 inteiro abaixo de 0 foi atendido; porém n=4 e a
  VPS compartilhada dominam o ruído, a decisão de adoção permanece pendente da bancada
  Ryzen. Evidências em
  `research/performance-lab-v2/results/hostinger/fp-a2b-runs-c2000/`.
- FP-A2b na Ryzen local (Docker, c1000, n=4): delta médio −0,01% (mediana −0,10%,
  IC95 [−1,73%, +1,70%], cruzando zero) → INCONCLUSIVE; a 1 perda reversa do par 1
  do A2b (FAIL 0/1) não se reproduziu no re-teste (`fa?-c1000-p1r2`, PASS 0/0 nos
  dois lados) e foi confirmada como flaky. O efeito do c2000 não se reproduziu na
  bancada Ryzen dedicada. Evidências em
  `research/performance-lab-v2/results/ryzen/fp-a2b-runs/` (commit `96824cc`).
- FP-A — dono do mutex do kernel identificado (2026-12-25): `perf record -g` na rodada
  `bridge_c1000_w120_mutexcallers2` (PASS) com 743.626 amostras (dwarf, 999 Hz, 60 s
  dentro da janela) + fonte do kernel 6.6 → `__mutex_lock_slowpath` (22,02%) é o
  **`ep->mtx`** do epoll em `ep_send_events`; rwlock irmão `ep->lock` 14,61%. Topologia
  real: 32 threads `poller` (default `num_cpu_cores(4)`) em 1 epoll, 4 CPUs. Contender
  hipótese não medida (nenhum frame `epoll_ctl` no relatório); A3-config NEUTRAL criou
  tension a resolver (reavaliar A3 com n≥3). Evidências em
  `research/performance-lab-v2/results/profiling/mutex-callers/` (commit `187e042`).
- Ambiente: WSL2 sem distro Linux nativa; Docker Desktop restaurado em 24/dez (as
  execuções locais voltaram a funcionar após o bloqueio HTTP 500 de 23/dez); Hostinger
  via SSH (4 vCPUs, Debian 13, kernel 6.12.118). Profiling com perf na imagem derivada
  `luminor-sbc-prof:local` (linux-perf instalado por `profiling/install-perf.sh`).

## Próximo passo atômico

O manifesto `213a9e3e` passou reboot, replay, PRACK, failover e a prova instalada de mídia. Seu binário RTPengine também passou 24 failovers em bancada com quota. O preflight de 26/12 às 19:15 UTC confirmou um único ext4 no laboratório externo. Repetir a P7 quando houver ext4 em dispositivo separado de `/` e `/var/lib`. [Inventário externo](development/call-health-intelligence.md#preflight-externo-de-213a9e3e). Para QG7, executar a comparação de CPS, latência, jitter, CPU e RAM com gerador independente. Os baselines existentes continuam válidos para as configurações e cargas registradas.

Na mesma candidata, a parada do backend por 6,882 s preservou seis janelas de RTP/RTCP e a retomada reconciliou 31 itens. O backup P8 restaurou duas recusas e confirmou chamadas novas. Nenhum desses ensaios mede CPS, latência, jitter, CPU ou RAM. O Docker Desktop local devolveu acesso negado ao socket na consulta padrão e a consulta autorizada ficou sem resposta. O coletor do soak preservou 15.302 s ao reaplicar os horários históricos de um gerador que retornou erro. Os CPS e as demais medidas históricas seguem identificados pela campanha original. O próximo ensaio depende de um executor funcional com armazenamento de evidências e perfil comparável. [Reprodução do encerramento](development/soak-ng-recovery.md#duração-preservada-nos-encerramentos-do-gerador).

A bancada funcional executou instalação por SSH, Console em navegador externo à VM, publicação HMR, failover e transcodificação no mesmo boot da candidata `213a9e3e`. A extensão confirmou manipulação A/B, o contador de pacotes do RTPengine no Console em 53 janelas de mídia e recuperação após rollback. A prova usou QEMU TCG e uma chamada para a verificação das métricas. A extensão confirmou telefonia durante a parada, reconciliação das filas e restore seguido de nova chamada. A prova local do perfil publicado confirmou nove janelas de mídia bidirecional durante a recusa HTTP 422. A auditoria de empacotamento vinculou os ELF do manifesto ao SBOM. A repetição isolada do build incremental e a reconstrução limpa do RTPengine produziram os mesmos bytes do daemon instalado. Quatro módulos OpenSIPS, o core pareado e tm conferiram após recompilação limpa. O índice APT assinado autenticou os dois .deb OpenSIPS do fornecedor. O CycloneDX v9 vinculou os oito executáveis Go aos builds reproduzidos. O v10 registrou os grafos Go e conferiu os módulos observados nos binários. [Build reproduzido](installation/unified-debian13.md#reprodução-incremental-do-rtpengine-em-213a9e3e). A prova defensiva em QEMU confirmou permissões, autenticação e continuidade SIP em uma chamada. Os baselines de CPS, latência, jitter, CPU e RAM seguem os registrados por topologia. Para a hipótese de contenção em `ep->mtx`, o próximo ensaio é o par Bridge c1000 na Ryzen com atribuição do lock e contagem de `sys_enter_epoll_ctl`. Para QG7, medir baseline e candidata com gerador separado em topologia equivalente. [Recuperação funcional](installation/restored-clean-debian13.md#continuidade-após-rollback-no-manifesto-213a9e3e).

Quadro dos 15 experimentos: com dados/decididos 002, 003, 004, 005, 006, 007, 008, 009,
013 e 014 (10); bloqueados por ambiente 001, 010, 011 e 012 (exigem RTPengine real,
gargalo de rede comprovado ou headers/privilegios de XDP/AF_XDP/DPDK); 015 depende dos
vencedores e do benchmark integrado.

**Kernel forwarding (EXP-RTP-001) — BLOCKED (evidência 2026-12-22):** o runtime do
laboratório não inclui o módulo de kernel do RTPengine nem seu código-fonte; o kernel WSL2
não permite módulos; na Hostinger `modprobe -n xt_RTPENGINE` falha (módulo ausente) e não há
headers em `/lib/modules/6.12.118+deb13-amd64/build`. Carregar módulo em máquina
compartilhada exigiria autorização explícita.

**RC.2 recuperada (2026-12-22):** runtime completo com as engines reference
(`d710246a…`) e optimized (`0e681d98…`) em `D:\Projetos\Luminor_RC2_Runtime` e
`/root/luminor-rc2` da Hostinger; hashes verificados. ABBA fechado a c100 (Ryzen, % de 1
núcleo do RTPengine): Standard 60,75/61,37/64,81 (mediana 61,37) vs Luminor
59,72/59,49/59,22 (mediana 59,49) → Luminor ~3,1% menor na mediana, com separação
completa das 6 comparações pareadas (p≈0,1 bicaudal); requer mais amostras para p<0,05.

**Marco 2026-12-22:** o SBC real rodou localmente (container `luminor-sbc-lab` + volume
`luminor-ngfix-assets`), permitindo o benchmark integrado. Qualificações PASS no SBC real:
Bridge (192/192 chamadas, 0 perda, p99 0,176 ms, 1,77% CPU), Pass-through G.711 (157/157,
0 perda, p99 0,296 ms, 1,25% CPU) e G.729 (157/157, 0 perda, p99 0,283 ms, 1,25% CPU).
Commits `f66064c` e `4f61870` na branch experimental. `perf_event_paranoid=2` limita
contadores PMU no container (perf indisponível na imagem).

**Escada integrada Bridge (4 vCPUs, CAPS 10, 60 s)** (`8114814`, análise em
`research/performance-lab-v2/benchmarks/INTEGRATED_EXPLORATION_2026-12-22.md`): c500 PASS
(32,9% das 4 CPUs; RTPengine 129,7%), c1000 PASS (63,4%; 251,7%), c2000 FAIL estrito
(84,8%; 336,9%) por 2 pacotes de perda reversa estimada, com SIP 100% e 0 retransmissões.
Escala ~0,045% das 4 CPUs por chamada; saturação extrapolada em ~2.200-2.400 chamadas,
consistente com o joelho histórico (2500/3000).

**Pass-through c500 no SBC real** (`5933203`): G.711 PASS (RTPengine 147,2%; jitter 4,7 ms)
e G.729 PASS (135,5%; jitter 6,2 ms), ambos com 0 perda RTP.

**Hostinger (2026-12-22):** primeira rodada da linha de pesquisa na VPS comercial
(`ed6e116`): Bridge c500 → **PASS** (EPYC 9355P, 4 vCPUs; 1.152/1.152 chamadas, 0 perda
RTP, RTPengine 66,7% de 1 núcleo, SBC 34,6% das 4 vCPUs, steal 6,8%, jitter 10,5 ms,
p99 SIP 60,7 ms, RSS 1.096 MB). Patamar c1000 (`f76da7f`): SIP 100% (1.652/1.652, 0
retransmissões) mas **FAIL estrito** por 1 pacote de perda estimada (RTPengine 103,2% de 1
núcleo; steal 5,9%). Análise em
`research/performance-lab-v2/results/hostinger/HOSTINGER_RESEARCH_2026-12-22.md`.
Execuções feitas com a máquina ociosa, sem benchmark concorrente.

1. Qualificar Pass-through G.711 e G.729 no SBC real (transcoding bloqueado: apenas uma
   variante de libbcg729 disponível).
2. Profiling do SBC real (perf) durante carga; se o container permitir contadores.
3. Benchmark integrado com escada de carga e comparação baseline vs candidatos.
4. EXP-RTP-015 (híbrido) somente após evidência integrada.

## Registro de iterações

| Data | Iteração | Resultado | Próximo passo |
| --- | --- | --- | --- |
| 2026-12-22 | Configuração do OpenCode (plugin de fallback de modelos) e criação deste arquivo | Concluída | Executar profiling da baseline quando houver Linux |
| 2026-12-22 | EXP-RTP-002: microbenchmark de batching de syscalls UDP (`6ee286a`) | PROMISING (recepção); correção metodológica registrada | Refazer com envio real |
| 2026-12-22 | EXP-RTP-007: filas SPSC/MPMC/mutex (`358d556`) | PROMISING: SPSC 5× mutex; MPMC CAS perde em 4P/4C | Priorizar sharding/SPSC |
| 2026-12-22 | EXP-RTP-014: batching adaptativo AIMD (`283f30b`) | PROMISING: +18% vs fixo 8; converge ao máximo sob saturação | Impor orçamento de latência |
| 2026-12-22 | EXP-RTP-005: layouts de sessão (`525e63a`) | PROMISING: hot/cold -37% vs AoS em 64K | Validar no benchmark integrado |
| 2026-12-22 | EXP-RTP-009: sonda io_uring (`833bfff`) | Disponível só com seccomp unconfined | Implementar bench comparativo |
| 2026-12-22 | EXP-RTP-009: io_uring vs recvmmsg (`bf07d7f`) | PROMISING: +21-22% pps | ABBA + latência |
| 2026-12-22 | EXP-RTP-008: afinidade/SMT (`5a2074b`) | NEUTRAL: SMT não supera núcleos distintos | Evitar SMT para threads quentes |
| 2026-12-22 | EXP-RTP-013: PGO/LTO (`f06f50e`) | NEUTRAL: sem ganho | Repetir em workload real |
| 2026-12-22 | EXP-RTP-014 v2: orçamento de latência (`fa2bb0c`) | PROMISING: lote médio 16 a 50k pps vs 32 saturado | Instrumentar p99 por pacote |
| 2026-12-22 | SBC real local: qualificação Bridge/G.711/G.729 (`f66064c`, `4f61870`) | 3× PASS, 0 perda | Escada de carga |
| 2026-12-22 | Escada integrada Bridge c500/c1000/c2000 (`8114814`) | c500/c1000 PASS; c2000 FAIL estrito (84,8% das 4 CPUs) | Repetição c1000 r2 PASS (`db28834`); relatório final publicado |
| 2026-12-22 | Relatório final `LUMINOR_MEDIA_FASTPATH_RESEARCH_REPORT.md` (`db28834`) | Linha documentada; não homologada (falta Hostinger e RC.1) | Próximos passos da seção 9 |
| 2026-12-23 | FP-A event loop RTPengine: A3-config NEUTRAL (`23ce7b3`), A2 INCONCLUSIVE 238,0/251,5 vs 261,0/255,4% (`3154319`, `a13a1be`) | ~5% menos CPU em média, não significativo com n=2 | Revisão estática achou risco de dupla entrega no A2; A2b (revalidação) pronto em `61fa374`/`59b3693` |
| 2026-12-23 | Docker/WSL do host travado (HTTP 500 no engine; wsl.exe pendurado) | Ambiente de benchmark indisponível | Bloqueio persiste mesmo após reiniciar Docker Desktop/WSL/serviço: exige reboot do Windows |
| 2026-12-23 | FP-A2b na Hostinger: 12 pares A/B no SBC real (11 válidos) | INCONCLUSIVO: −3,87% médio, IC95 [−10,3%, +2,6%], 7/11 a favor | Repetir na bancada Ryzen quando o Docker voltar; VPS não resolve ~5% |
| 2026-12-23 | FP-A2b na Hostinger (c2000): 4 pares A/B (4 válidos) | Critério de redução ≥ 5% com IC95 inteiro abaixo de 0 atendido (delta médio −7,59%, IC95 [−11,31%, −3,87%]); n=4 | Repetição pareada com mais pares; adoção pendente da bancada Ryzen |
| 2026-12-24 | FP-A2b na Ryzen local (Docker, c1000, n=3) | INCONCLUSIVE: delta médio −0,41%, IC95 [−2,62%, +1,79%]; 1 perda reversa estimada em 1 par | Mais repetições pareadas na bancada Ryzen; adoção permanece INCONCLUSIVE |
| 2026-12-24 | Re-teste do par 1 do A2b na Ryzen (`fa?-c1000-p1r2`, `96824cc`) | PASS 0/0 nos dois lados → perda reversa era flaky; análise n=4 INCONCLUSIVE (−0,01%, IC95 [−1,73%, +1,70%]) | `perf record -g` para identificar o dono de `__mutex_lock_slowpath` |
| 2026-12-25 | Perf record -g do mutex (rodada `bridge_c1000_w120_mutexcallers2` PASS, 743.626 amostras, `187e042`) | Dono IDENTIFICADO: `ep->mtx` do epoll (`ep_send_events`), 1 epoll com 32 threads `poller` em 4 CPUs; contender = hipótese não medida | Discriminar contender: perfil com `--poller-per-thread` + contagem de `sys_enter_epoll_ctl`; reavaliar A3 com n≥3 |
| 2026-12-26 | Prova funcional P7 com o manifesto `210732ab` no Debian 13 QEMU | Dois boots PASS. Seis sessões, 42 CDRs, 12 tentativas, zero fila. Publicação, rollback, captura e restore P8 passaram. Inventário do Debian da prova funcional registrado. Sem medição de CPS, latência, jitter, CPU ou RAM | Repetir os três cortes P8 no mesmo manifesto. Para QG7, medir baseline e candidata na mesma bancada |
| 2026-12-26 | Cortes P8 no Alpha `210732ab` com clones em tmpfs | Três cortes e reboots PASS. Inventário de 464 pacotes reconciliado. Sem baseline de carga ou medição de jitter, latência, CPU ou RAM | Reservar Debian 13 autorizado com ext4 dedicado para a prova externa P7. Para QG7, medir baseline e candidata com gerador separado |
| 2026-12-26 | Preflight P7 na Lightsail e consulta do Console no manifesto `210732ab` | Lightsail sem volume ext4 separado. Consulta CDR, Ladder e Routing Trace passou no clone local. A suspensão administrativa preservou mídia e expôs lacuna do Ladder. Sem medição de CPS, latência, jitter, CPU ou RAM | Repetir P7 após disponibilizar volume separado. Executar QG7 em bancada comparável com gerador externo |
| 2026-12-26 | Comparação HEP e PostgreSQL no Alpha `210732ab` com banco parado | Controle 27/27. Queda 9/27 com `partial=false`. RTP e RTCP passaram. Sem medição de CPS, latência, jitter, CPU ou RAM | Implementar indicação limitada de captura parcial. Para QG7, obter baseline com gerador separado |
| 2026-12-26 | Marca de captura parcial em bundle derivado `17f958a2` | Controle 27/27; queda 9/27 com `partial=true`. Testes de concorrência e restore SQL passaram. Sem medição de CPS, latência, jitter, CPU ou RAM | Integrar nova candidata e medir QG7 em bancada com gerador separado |
| 2026-12-26 | Montagem do Alpha `5bd5a8c5` e manifesto `7275913d` | Coletor recompilado e artefatos conferidos. Dois boots P7 passaram. Sem medição de CPS, latência, jitter, CPU ou RAM | O restore P8 e os três cortes preservaram a marca após o commit. O APT offline classificou as 46 cláusulas restantes do SBOM. A suspensão do PostgreSQL preservou RTP/RTCP e marcou a lacuna. Quatro documentos de licença e sete Build IDs ELF foram conferidos. O Console correlacionou CDR, Ladder e duas tentativas do failover pós-reboot. O opt-in de recusas passou nas regressões focadas. A VM local parou por E/S. Na cópia recuperada, quota e replay misto passaram com RTP preservado. O manifesto integral `ca5c15c8` passou a persistência P7 local em dois boots. O SBOM da instalação compilou o grafo Debian e a evidência ELF. O restore de admissão preservou duas recusas e processou novas chamadas com RTP bilateral. A publicação e o rollback em `ca5c15c8` preservaram RTP/RTCP na rejeição de ERE inválida e restauraram a rota anterior. O controle funcional sem administração preservou seis janelas RTP/RTCP e drenou a observabilidade. Os binários pareados passaram PCMA ↔ G.729 em bancada P0 isolada e o SBOM registrou o executável OpenSIPS selecionado em serviço. A candidata passou dois novos boots e o Chrome conciliou CDR, Ladder e Routing Trace após o failover. O Console mostrou o identificador da sessão real entre duas listas vazias. O teste funcional verificou 138 janelas RTP/RTCP, sem nova medição de capacidade. O pacote `ec6c1daa` preservou os binários anteriores e repetiu a visualização da sessão após instalação limpa em 139 janelas RTP/RTCP. O SBOM do novo manifesto consolidou o grafo de 464 pacotes instalados e reproduziu os três arquivos web. O mesmo pacote passou dois boots P7, replay e restore P8 com quota de grupo. Esses ensaios são funcionais. Os três cortes do restore de recusas confirmaram descarte, rollback e preservação após commit, com os 15 guardas por boot. A publicação HMR no pacote confirmou dois cabeçalhos no fio e RTP/RTCP durante a chamada. Repetir o preflight externo após disponibilização do ext4. Medir QG7 em bancada com gerador separado |
| 2026-12-26 | Qualificação funcional do perfil G.711/G.729 em ec6c1daa | A VM confirmou SIP 488 com preferência publicada. Passaram 14 verificações SDP NG e 70 regressões do compilador. Baselines de CPS, latência, jitter, CPU e RAM preservados | Provar a seleção por perna e o retry no OpenSIPS instalado. QG7 exige bancada com gerador independente |
| 2026-12-26 | Perfil G.711/G.729 com B2BUA recompilado | 18 direções com 200 pacotes RTP cada, tons, failover, re-INVITE, quota e CANCEL. Sem nova medição de CPS, latência, jitter, CPU ou RAM | Empacotar o módulo e o compilador juntos. Repetir P7 instalada e manter QG7 em bancada separada |
| 2026-12-26 | Montagem de 1b420a3f, P7 local e validação da conversão W2 | Dois boots e replay passaram com seis sessões, 42 CDRs e 12 tentativas. O áudio da chamada com perfil publicado passou e o re-INVITE diferido recebeu 503. Sem nova medição de CPS, latência, jitter, CPU ou RAM | Corrigir a comparação do SDP negociado no modo diferido. Repetir a P7 externa em ext4 dedicado e medir QG7 com gerador independente |
| 2026-12-26 | Projeção do payload negociado no W2 diferido | Dezesseis casos NG, seis re-INVITEs SIP e failover com áudio passaram em bancada. Baselines de CPS, latência, jitter, CPU e RAM preservados | Montar o bundle pareado e verificar os recibos W2 e o áudio durante a transação no Debian 13 instalado. Para a hipótese de desempenho, medir QG7 com gerador separado |
| 2026-12-26 | Bundle `289a6fc3` com perfil de conversão publicado em W2 | Publicação instalada, 18 direções com áudio, 14 janelas RTP/RTCP e 16 recibos W2. Prova funcional sem nova medição de CPS, latência, jitter, CPU ou RAM | Repetir a P7 no mesmo manifesto. Para QG7, medir baseline e candidata com gerador separado |
| 2026-12-26 | P7 local no mesmo manifesto `289a6fc3` | Dois boots e replay com 11 arquivos offline conferidos, seis sessões, 42 CDRs, 12 tentativas e fila vazia. Baselines de CPS, latência, jitter, CPU e RAM preservados | Confirmar ext4 dedicado no host externo autorizado. Para QG7, medir baseline e candidata com gerador separado |
| 2026-12-26 | Preflight externo e diagnóstico de resposta confiável para `289a6fc3` | O host externo tem apenas o ext4 da raiz. Bancada confirmou 183 e PRACK no perfil fixo e isolou a recusa do 200 sem SDP. Baselines de CPS, latência, jitter, CPU e RAM preservados | Reconhecer a resposta confiável já confirmada na transação. Para P7 externa, obter ext4 dedicado. Para QG7, medir com gerador separado |
| 2026-12-26 | Rollback pela API e troca de trio W2 em `289a6fc3` | A versão anterior recusou a revisão fixa com a chamada ativa e 17 janelas RTP/RTCP durante a recusa. O retorno ao trio novo recuperou a conversão. Prova funcional sem nova medição de CPS, latência, jitter, CPU ou RAM | Tratar o 200 sem SDP após resposta confiável e manter QG7 em bancada dedicada |
| 2026-12-26 | Final sem SDP vinculado ao 183 confiável da mesma transação | Oito casos 200, dez controles 488 e 28 janelas RTP/RTCP. Quatro chegadas antecipadas do final foram forçadas em build de teste. Baselines de CPS, latência, jitter, CPU e RAM preservados | Verificar recibos da seleção confiável na VM W2 e repetir a corrida entre CANCEL e 2xx. Para QG7, manter gerador separado |
| 2026-12-26 | Recibos do final confiável e 2xx após CANCEL | Quatro chamadas com 16 registros W2 e 12 janelas RTP/RTCP em `1a89c0c4`. Quatro corridas de CANCEL com 20 janelas RTP/RTCP em bancada. Provas funcionais sem nova medição de CPS, latência, jitter, CPU ou RAM | Selecionar a capacidade no launcher de distribuição e validar o par anterior. Para QG7, medir com gerador separado |

O encerramento coordenado do soak passou com uma falha simulada do OpenSIPS e quatro processos de carga. O inventário externo confirmou a ausência de ext4 dedicado. O ensaio preserva os baselines históricos de CPS, latência, jitter, CPU e RAM. A hipótese de custo da observabilidade segue pendente de medição comparável no QG7. O próximo passo da campanha é executar o piloto com os dois launchers e gerador independente antes da janela integral. [Reprodução e inventário](development/soak-ng-recovery.md#encerramento-coordenado-do-gerador).

O preflight externo da P7 confirmou a seleção de um ext4 separado em um namespace local de montagem. O teste preserva os baselines históricos de CPS, latência, jitter, CPU e RAM. A hipótese de custo da observabilidade continua pendente de carga comparável no QG7. O próximo passo funcional é verificar o volume provisionado no host externo antes da instalação e após reboot. [Comando e evidências](development/call-health-intelligence.md#validação-do-ponto-de-montagem-externo).

A auditoria de quatro capturas de failover por 503 confirmou a unicidade de diálogo e sessão comercial em 213a9e3e. Os horários servem à correlação PCAP e SQL. Os baselines de CPS, latência, jitter, CPU e RAM seguem os históricos e a hipótese de custo da observabilidade ainda exige comparação no QG7. O próximo controle funcional é a resposta 2xx tardia na candidata. [Quadros e evidências](installation/v0.1.0-debian13-validation.md#diálogo-único-no-failover-de-213a9e3e).

Na candidata 213a9e3e em QEMU, a prova do prazo experimental confirmou a liberação de mídia com retenção desativada e identificou a falta de ACK e BYE após 2xx tardio. Os tempos do 408 são observações funcionais do timer nessa fixture. A baseline de CPS, latência, jitter, CPU e RAM continua histórica e o QG7 exige gerador independente. O próximo controle funcional é validar o encerramento da perna depois da expiração da chamada. [PCAPs e horários](development/routing-p5.md#resposta-tardia-em-213a9e3e).

O PCAP e o journal de 213a9e3e vincularam a falha de 2xx tardio à busca da entidade apagada no callback B2BUA. Os testes do verificador são funcionais e preservam os baselines de CPS, latência, jitter, CPU e RAM. O próximo passo é implementar e provar a retenção limitada do contexto SIP de encerramento e medir a contribuição da varredura na precisão do prazo. O QG7 ainda exige carga comparável. [Diagnóstico e evidências](development/routing-p5.md#entidade-expirada-e-verificador-do-encerramento).

A prova da janela WAIT do manifesto 213a9e3e encontrou a transação aos 2,019 s e perdeu o lookup TM aos 8,063 s, contados do 487. Esses tempos são funcionais. Os baselines de CPS, latência, jitter, CPU e RAM permanecem históricos. O próximo ensaio compara os dois tipos de célula em bundle de bancada pareado. [Evidências](development/routing-p5.md#fronteira-do-wait-no-tm).

No bundle experimental abf4a683, a transação marcada permaneceu consultável aos 8,059 s e expirou antes do controle aos 36,026 s. A prova é funcional e preserva os baselines de CPS, latência, jitter, CPU e RAM. O próximo incremento liga a identificação do diálogo tardio ao ACK e ao BYE e valida uma transação comum concorrente. [Quadros e artefatos](development/routing-p5.md#bundle-experimental-com-retenção-por-transação).

O bundle e9cb3084 confirmou três ACKs e dois BYEs para os dois diálogos tardios UDP durante a retenção. É uma prova funcional. Os baselines de CPS, latência, jitter, CPU e RAM permanecem históricos. Para avançar, restringir o armamento ao abandono confirmado pelo B2BL e validar a identidade do INVITE original. [Evidência e limites](development/routing-p5.md#ack-e-bye-tardios-no-bundle-de-bancada).

O bundle 8d8daf95 comprovou o CANCEL comum, o armamento no prazo e o encerramento tardio em UDP na fixture. O ensaio funcional não atualizou CPS, latência, jitter, CPU ou RAM. O próximo passo é forçar a janela entre a confirmação no B2BE e a entrega do callback ao B2BL e provar a preservação da chamada. [Evidências e limites](development/routing-p5.md#armamento-explícito-na-expiração-em-bancada).

A prova A/B e56f1c42 reproduziu a corrida de expiração e preservou o diálogo experimental em quatro varreduras. Os baselines de CPS, latência, jitter, CPU e RAM continuam históricos. A pausa foi instrumentação funcional da fixture. O próximo incremento é validar a identidade e o destino tardio antes de alterar o estado do TM e testar a corrida com CANCEL. [PCAPs e limites](development/routing-p5.md#corrida-entre-confirmação-b2be-e-expiração-b2bl).

A auditoria funcional de `3348fb06` confirmou o destino de três ACKs e dois BYEs no experimento UDP e o CANCEL comum. A publicação do lifetime após instalar o diálogo compilou em OpenSIPS 3.6.10. Os baselines de CPS, latência, jitter, CPU e RAM permanecem históricos. A hipótese de custo da retenção exige uma comparação pareada com gerador separado e mesma mídia. O próximo passo funcional é arbitrar expiração e confirmação sob o ownership da tentativa e forçar CANCEL concorrente no manifesto que inclui a publicação atômica. [Prova e limites](development/routing-p5.md#destino-do-2xx-tardio-e-publicação-do-diálogo).

Em `27698756`, o failover 503 passou com e sem a pausa de confirmação. A sessão de mídia drenou a zero em ambas as chamadas. As três varreduras de preservação pertencem à fixture funcional. A hipótese de custo da retenção segue aberta e os baselines de CPS, latência, jitter, CPU e RAM permanecem históricos. O próximo controle é inserir CANCEL entre a confirmação e o callback no mesmo manifesto. [PCAPs e hashes](development/routing-p5.md#failover-e-corrida-no-mesmo-bundle-de-bancada).

O segundo guest de `27698756` completou o CANCEL concorrente, com 487 na origem, BYE/200 na alternativa e zero sessões ao final. Esta é uma prova funcional. Os baselines de CPS, latência, jitter, CPU e RAM permanecem históricos. O próximo ensaio retém o callback além dos oito segundos do guarda para conferir a expiração e o retorno tardio do callback. [Captura e janela observada](development/routing-p5.md#cancel-durante-o-callback-de-confirmação).

O controle `783159fc` reteve o callback por 12 s. O cleaner encerrou a chamada após sete adiamentos e o relay retornou a zero. O failover normal passou na mesma build. Os baselines de CPS, latência, jitter, CPU e RAM seguem históricos. O próximo incremento é proteger os efeitos laterais do TM e repetir a regressão conjunta no mesmo manifesto. [Expiração e evidências](development/routing-p5.md#expiração-com-callback-retido-além-do-limite).

Foram repetidos 41 casos de roteamento e uma chamada PCMA ↔ G.729 em contêineres Debian isolados. O OpenSIPS concordou com o simulador e o relay entregou os tons nos dois sentidos antes de drenar a zero. A hipótese de custo da retenção segue aberta e os baselines de CPS, latência, jitter, CPU e RAM continuam históricos. O próximo controle funcional pendente é forçar a pausa antes da seleção no manifesto com a rota síncrona em uso. [Bancada e captura](installation/v0.1.0-qualification-report.md#controles-independentes-de-roteamento-e-transcoding).

O Console passou seis execuções integradas com API e PostgreSQL, incluindo o histórico RTCP de uma captura nova do manifesto `213a9e3e`. Foram observadas duas chamadas de bancada e zero sessões residuais. Os baselines de CPS, latência, jitter, CPU e RAM continuam históricos. A hipótese de custo da retenção permanece aberta. O próximo controle de performance depende de uma janela reservada com gerador separado e o mesmo perfil nas duas versões. [Fixtures e hashes](installation/v0.1.0-qualification-report.md#console-com-api-e-postgresql-reais).

As fixtures de Console confirmaram failover, re-INVITE e exportações com as engines pareadas de `213a9e3e`. A hipótese de custo da retenção permanece aberta. Os baselines históricos de CPS, latência, jitter, CPU e RAM continuam vigentes. O próximo passo de performance é qualificar o gerador independente antes de medir as duas versões com o mesmo perfil e a mesma oferta de chamadas. [Evidência funcional](installation/v0.1.0-qualification-report.md#console-com-as-engines-pareadas-da-candidata).

O preflight offline aceitou o manifesto original `213a9e3e` e recusou a cópia com uma entrada de pacote repetida. O ensaio não iniciou as engines. Os baselines históricos de CPS, latência, jitter, CPU e RAM permanecem vigentes e a hipótese de custo da retenção continua aberta. O próximo passo da pesquisa é qualificar o gerador independente com o perfil de referência. [Prova funcional do instalador](installation/v0.1.0-qualification-report.md#unicidade-das-entradas-do-manifesto-de-pacotes).

O QEMU confirmou failover normal, CANCEL comum e CANCEL durante a reserva do 2xx em `f11ea02e`. As três chamadas drenaram a zero. Os tempos da fixture pertencem a ensaios funcionais com pausa instrumentada e os baselines de CPS, latência, jitter, CPU e RAM continuam históricos. A hipótese de custo da retenção exige comparar builds sem instrumentação com a mesma oferta e mídia. [Quadros e limites](development/routing-p5.md#cancel-antes-da-seleção-da-resposta-no-tm).

Em `5210c488`, o TM removeu a célula observada 33 s após armar a retenção. A expiração e o failover de controle drenaram a zero. A resolução do journal e a pausa instrumentada delimitam a prova funcional. Os baselines históricos de CPS, latência, jitter, CPU e RAM continuam vigentes. O próximo passo funcional é observar a coexistência dos casos concorrentes e o próximo passo de performance é qualificar o gerador independente. [Prova da expiração](development/routing-p5.md#expiração-antes-da-seleção-e-remoção-da-transação-tm).

Na rodada simultânea de `5210c488`, o RTPengine preservou a sessão da chamada estabelecida até seu próprio BYE. A segunda chamada expirou e o relay drenou após o encerramento das duas. As contagens são funcionais. Os baselines históricos de CPS, latência, jitter, CPU e RAM e a hipótese de custo da retenção seguem vigentes. O próximo ensaio funcional troca a expiração pelo CANCEL concorrente. A medição comparável continua condicionada ao gerador independente. [Captura simultânea](development/routing-p5.md#chamada-estabelecida-durante-a-expiração-de-outra-tentativa).

No manifesto `f11ea02e`, o CANCEL da tentativa concorrente preservou a mesma sessão da chamada estabelecida e a drenagem geral terminou em zero. O próximo ensaio funcional verifica a suspensão assíncrona. Os baselines históricos de CPS, latência, jitter, CPU e RAM e a hipótese de custo da retenção continuam vigentes. A medição comparável depende de um gerador independente. [Captura simultânea](development/routing-p5.md#chamada-estabelecida-durante-o-cancel-de-outra-tentativa).

Em outro guest de `f11ea02e`, o temporizador nativo passou no failover curto e na expiração durante a suspensão. O TM removeu a célula correlacionada e o relay terminou com zero sessões. Os intervalos da pausa pertencem à prova funcional. Os baselines históricos e a hipótese de custo da retenção seguem vigentes. O próximo recorte funcional é testar CANCEL durante a suspensão. [Capturas e journal](development/routing-p5.md#expiração-durante-a-suspensão-assíncrona-da-resposta).

O CANCEL durante a suspensão falhou no controle e passou em `e5a2e524`, junto de CANCEL comum e failover. O TM removeu a célula retida e o relay drenou todas as sessões. O próximo recorte repete a expiração com o bundle corrigido. CPS, latência, jitter, CPU e RAM mantêm os baselines históricos. A hipótese de custo ainda depende de comparação com gerador independente. [Controle e correção](development/routing-p5.md#cancel-durante-a-suspensão-assíncrona-da-resposta).

O mesmo bundle passou a regressão de expiração e removeu a célula correlacionada 31 s após o armamento no journal. O failover passou e a contagem de sessões terminou em zero. A medição funcional usa uma pausa instrumentada. CPS, latência, jitter, CPU e RAM mantêm os baselines históricos. O próximo passo de desempenho é qualificar o gerador externo e comparar builds sem a pausa. [Regressão e horários](development/routing-p5.md#cancel-durante-a-suspensão-assíncrona-da-resposta).

Sem pausa injetada no worker, o bundle `1cb0db93` passou os encerramentos do CANCEL e da expiração sob temporizador nativo. O intervalo de CANCEL a 487 registrado no controle foi de 9.241,868 ms. É uma medida funcional do cenário de 7 s, separada dos baselines históricos de CPS, latência, jitter, CPU e RAM. O próximo controle mede o 487 após o armamento antecipado da retenção. [Manifesto e capturas](development/routing-p5.md#suspensão-nativa-sem-pausa-injetada-no-worker).

Os dois casos simultâneos passaram em `1cb0db93` e conservaram a sessão estabelecida durante a limpeza da tentativa concorrente. A emissão do 487 ao armar a retenção reduziu o intervalo funcional de 9.241,868 ms para 47,851 ms em `4241873b` no cenário controlado de CANCEL durante suspensão. Os baselines históricos de CPS, latência, jitter, CPU e RAM continuam vigentes. O próximo controle aplica a mesma correção a chamadas simultâneas. [Tempos e hashes](development/routing-p5.md#487-no-ingresso-ao-armar-a-retenção-por-cancel).

O bundle `4241873b` passou as provas simultâneas de CANCEL e expiração com a mesma sessão ativa preservada. O intervalo entre CANCEL e 487 foi de 27,757 ms nessa fixture. Os baselines históricos de CPS, latência, jitter, CPU e RAM seguem vigentes. O próximo controle de protocolo verifica os To tags do CANCEL e INVITE. A medição de capacidade depende do gerador independente. [Capturas simultâneas](development/routing-p5.md#487-no-ingresso-ao-armar-a-retenção-por-cancel).

O bundle `64f4de26` passou o controle de To tag e registrou 19,395 ms entre CANCEL e 487 durante a suspensão. São observações funcionais. Os baselines históricos de CPS, latência, jitter, CPU e RAM e a hipótese de custo da retenção continuam vigentes. O próximo passo de capacidade permanece a qualificação do gerador independente. [PCAPs de CANCEL](development/routing-p5.md#to-tag-no-cancel-inicial).


O coletor do soak conferiu o resumo histórico de 64 s com 240 chamadas por perna em replay offline e reprovou a alteração de um único contador para 239. A validação do resultado preserva as baselines de CPS, latência, jitter, CPU e RAM. O próximo passo é verificar o piloto de 60 segundos já enfileirado, com mídia e drenagem reais, quando a campanha concorrente liberar a bancada. [Replay e critérios do resumo](development/soak-ng-recovery.md#conferência-do-resumo-antes-da-aprovação).


O launcher do soak passou a reconhecer a falha de qualquer uma das quatro pernas SIPp sem aguardar a primeira. A regressão reproduziu o atraso no launcher anterior e validou limpeza de filho suspenso. A suíte na imagem Debian do piloto passou 21 testes. Trata-se de correção do supervisor, com baselines de CPS, latência, jitter, CPU e RAM preservadas. O próximo controle permanece o piloto em fila, com mídia e drenagem observadas. [Supervisão do gerador](development/soak-ng-recovery.md#falha-de-uma-perna-sipp-durante-a-oferta).


A reaplicação da captura histórica do soak confirmou 240 fluxos de 100 RTP e os tons nas quatro pernas, protegendo o PCAP contra escrita. Os controles do piloto passaram a detectar cobertura concentrada, duplicação e extensão de sequência incompatível com a fixture. A suíte passou 28 testes e os baselines de CPS, latência, jitter, CPU e RAM seguem vigentes. O próximo passo é concluir o piloto já enfileirado com as novas verificações. [Cobertura por fluxo](development/soak-ng-recovery.md#cobertura-rtp-por-fluxo-no-piloto).


O piloto ao vivo confirmou a oferta de 8 CPS na fixture mista, com 480 chamadas, quatro direções de áudio e drenagem em 64 s observados pelo supervisor. As quatro amostras registraram pico de 28 sessões e 346,39 MiB no cgroup do SBC, sem OOM ou throttling observado. O ensaio funcional preserva os baselines de capacidade, latência, jitter, CPU e RAM, e a hipótese sobre o custo de observabilidade segue para QG7. O próximo passo do soak é reservar a janela entre SBC e gerador em hosts distintos e repetir o preflight dos launchers nesse par antes das 72 horas. [Resultados e manifesto](development/soak-ng-recovery.md#piloto-ao-vivo-com-os-dois-launchers).


O piloto misto concluiu 480 chamadas na sub-rede alternativa a 8 CPS ofertados. O resumo confirmou os quatro grupos RTP e a captura conferiu 480 INVITEs e 48.000 datagramas de mídia no caminho UAC → SBC. A rodada verificou endereçamento funcional. Os baselines de CPS, latência, jitter, CPU e RAM e a hipótese de custo de observabilidade em QG7 seguem vigentes. O próximo passo atômico é provar a troca coordenada do resumo e dos marcadores em diretórios independentes antes do piloto entre hosts. [Evidências](development/soak-ng-recovery.md#endereços-configuráveis-na-bancada).


O repasse de controle em diretórios independentes concluiu as 480 chamadas na mesma oferta de 8 CPS e preservou o resumo até a drenagem. A prova exercita o runner funcional. Os baselines de CPS, latência, jitter, CPU e RAM e a hipótese de custo da observabilidade em QG7 continuam vigentes. O próximo passo atômico é executar o preflight de conectividade e repasse com dois hosts reservados antes de gerar novas chamadas. [Evidências](development/soak-ng-recovery.md#repasse-de-estado-com-diretórios-independentes).


O repasse SSH sintético passou entre Hostinger e Lightsail nos dois sentidos, inclusive após falha. A Hostinger reportou 4 CPUs para o runtime misto que exige 8. A prova de transporte preserva os baselines de CPS, latência, jitter, CPU e RAM. QG7 ainda requer a comparação do custo de observabilidade em hardware de referência. O próximo passo do soak é confirmar o par de hosts com runtime compatível e enlace privado antes do piloto SIP/RTP. [Preflight e inventário](development/soak-ng-recovery.md#preflight-ssh-entre-hosts).


O pacote P5 `0a2901ce` confirmou o ingresso em 6,162 s, com margem para o prazo de 12 s e 7,062 ms após a retomada do 2xx. A amostra verifica a ordem de sinalização e o ciclo de mídia na VM. Os baselines de CPS, latência, jitter, CPU e RAM e a hipótese de custo de observabilidade em QG7 continuam vigentes. O próximo passo funcional é instrumentar a falha de alocação do callback de diálogo na bancada. O piloto externo do soak ainda requer o par de hosts compatível e o enlace privado. [Prova P5](installation/v0.1.0-qualification-report.md#retomada-do-2xx-antes-do-prazo-no-pacote-p5).


O teste nativo P5 confirmou a preservação do diálogo e do prazo em falha de alocação, seguida de retry. Os baselines de CPS, latência, jitter, CPU e RAM e a hipótese sobre o custo de observabilidade em QG7 seguem vigentes. O próximo passo funcional é observar a falha injetada em uma chamada na engine instrumentada. [Teste e manifesto](development/routing-p5.md#falha-de-alocação-ao-publicar-o-diálogo).

Na finalização v0.1.0, a VM Debian 13 sem NIC no Ryzen verificou o handoff B2BE/B2BL nos dois lados do limite do cleaner, com zero sessões residuais. A iteração foi funcional e preservou os baselines de CPS, latência, jitter, CPU e RAM, bem como a hipótese de custo de observabilidade. O próximo passo da entrega é validar instalação e rollback da composição com Console 2.0, CLI e schema 23 no Ryzen. [Prova SIP](development/routing-p5.md#repetição-da-janela-b2beb2bl-no-ryzen)


Na composição v0.1.0, o Ryzen confirmou instalação offline, PCAP autenticado, rollback, inventário VLAN e dois listeners UDP com NAT e failover. Hipótese e baselines de CPS, latência, jitter, CPU e RAM foram preservados. Próximo passo funcional é identificar o HTTP retornado pelo Node Agent na revalidação pelo executor e repetir as duas orientações do Opus no pacote instalado. O responsável pelo produto dispensou a janela de 72 horas para o aceite da v0.1.0. As medições históricas continuam registradas com a duração observada.

O bundle 31f997a9 passou a prova SIP, RTP e RTCP das duas orientações do Opus com rollback no Ryzen. Os listeners TCP e mTLS 1.3 passaram em namespaces distintos, incluindo perda de fluxo e drenagem. O SBOM do bundle foi reproduzido. A hipótese sobre observabilidade e os baselines de CPS, latência, jitter, CPU e RAM continuam os mesmos. A compilação e o failover UDP com FQDN fixado passaram no Ryzen. A prova combinada revelou uma incompatibilidade entre os listeners nomeados e o contexto do SIP Ladder. A correção passou as regressões e o preflight do bundle ea758077. O próximo passo funcional é observar dois diálogos Opus no runtime instalado, cotejar o Ladder e a CLI e conferir o rollback para a revisão b1.


O backup e restore do bundle 8a50af4d passaram com mTLS e reboot no destino limpo do Ryzen. As hipóteses e os baselines de CPS, latência, jitter, CPU e RAM foram preservados. O bundle ea758077 passou na VM com duas chamadas Opus, duas portas verificadas pela CLI, 52 eventos no SIP Ladder e rollback para b1. O próximo passo atômico é conferir a troca b1→b2→b1 com a guarda de recuperação no bundle 67b1d9aa.


A prova de rede verificou uma chamada SIP e PCMA/RTCP sobre VLAN 802.1Q 173, com IPs locais de SIP e mídia distintos. Os baselines de CPS, latência, jitter, CPU e RAM e a hipótese de observabilidade permanecem vigentes. O bundle 67b1d9aa passou instalação, Opus e rollback b2→b1→b2→b1 no Ryzen. O próximo passo funcional é comprovar backup, restauração e reboot com listener nomeado mTLS e contexto b2 no mesmo manifesto.


A prova funcional de peers públicos diretos e grupos IPv4/CIDR/FQDN passou em namespace isolado no Ryzen, com failover, PCMA e RTCP. Os 234 testes offline e os testes de corrida Go passaram. A hipótese e os baselines de CPS, latência, jitter, CPU e RAM seguem vigentes. O próximo passo é empacotar a composição com os avisos aprovados e repetir a instalação funcional do manifesto produzido.


O bundle a545d18f passou preflight para rede privada e para IP público direto com mídia separada. As hipóteses e os baselines de CPS, latência, jitter, CPU e RAM continuam os mesmos. O P8 passou no manifesto 67b1d9aa com mTLS nomeado, contexto b2, restore e reboot. O bundle a545d18f passou a instalação, Opus, Ladder e rollback no Ryzen e foi publicado na integração. O próximo passo funcional é fechar as evidências do cenário integral e revisar os gates de promoção sobre o manifesto publicado.

O manifesto 1bc61b69, do Alpha 5ffe50b0, passou o preflight, a instalação, Opus, SIP Ladder, PCAP e rollback no Ryzen. A correção do launcher passou GNU awk e mawk e as suítes Quality First. O mesmo manifesto passou backup, restore e reboot com mTLS, além da instalação via SSH e download do PCAP no Console 2.0. Os baselines de CPS, latência, jitter, CPU e RAM e a hipótese sobre o custo de observabilidade mantêm os valores históricos. O próximo passo funcional é conferir a cobertura das tentativas e falhas de mídia no Routing Trace da candidata, conforme o item 26 da matriz.

Na P7, a consulta ao Routing Trace foi testada no PostgreSQL 17.12 no Ryzen com os leitores da base 9d736721 e com a correção. O controle reproduziu a resposta indevida e a nova validação recusou tentativa e horário divergentes. A hipótese de custo no caminho de observabilidade e os baselines de CPS, latência, jitter, CPU e RAM seguem históricos. O próximo passo é implementar o registro opt-in da avaliação de candidatos na primeira tentativa e sua validação no leitor, incluindo compatibilidade de ativação e recuperação do journal.

O leitor r3 passou decodificação, persistência, replay e consulta à API com PostgreSQL real no Ryzen. O cenário gerou fatos de fixture. Os baselines de CPS, latência, jitter, CPU e RAM e a hipótese sobre o custo de observabilidade seguem históricos. O próximo passo atômico é propagar ao contexto B2BUA os descartes observados e os resultados de admissão SIP nos pontos existentes do compilador, com exigência explícita de capacidade antes de ativar a emissão.

O Ryzen confirmou em fio dois descartes e oito verificações de admissão na primeira tentativa r3. O retry após SIP 503 manteve a identidade da chamada e o formato r2. A verificação do coletor se vincula ao inode do journal. Os baselines de CPS, latência, jitter, CPU e RAM e a hipótese sobre o custo de observabilidade seguem históricos. O próximo passo funcional é instalar o bundle r3 com o leitor pareado e confirmar chamada, projeção no banco e recuperação no coletor ativo.

As duas chamadas foram repetidas com os pacotes Debian da candidata e as opções W2 do compilador no namespace do Ryzen. A primeira instalação completa retornou 503 na criação da perna B2BUA. Os baselines históricos de CPS, latência, jitter, CPU e RAM seguem como referência e a hipótese de custo de observabilidade continua aberta. O próximo passo funcional é cotejar a configuração ativa da VM com o artefato que passou no namespace e confirmar a criação da tentativa no PostgreSQL. [Provas do r3](development/call-health-intelligence.md#avaliação-r3-no-console-e-na-candidata-debian)

O Ryzen confirmou duas chamadas com oferta PCMA, failover, projeção no PostgreSQL, recuperação do coletor e consulta pelo Chromium em `ecb3679a`. A validação foi funcional e conserva os baselines históricos de CPS, latência, jitter, CPU e RAM e a hipótese do custo de observabilidade. O próximo passo atômico é aplicar o endereçamento candidato com SIP e mídia em IPs separados e conferir persistência no reboot antes de repetir o restore. [Prova instalada](development/call-health-intelligence.md#avaliação-r3-no-console-e-na-candidata-debian)

A candidata `ecb3679a` passou a publicação e o rollback de PCMA ↔ Opus com Routing Trace `r3`. O restore trocou o bind RTP `.23` pelo `.22` e confirmou uma chamada no listener recuperado. A repetição do reboot segue na sessão `46239`, em `LuminorP7Recovery:/root/luminor-p7/v010-address-restore.UcyQRO`. Na P2, a captura mostra inversão nas duas saídas do relay após a segunda renegociação PCMU ↔ G.729. Os baselines históricos de CPS, latência, jitter, CPU e RAM e a hipótese de custo da observabilidade seguem vigentes. O próximo passo atômico após o reboot é repetir a sequência PCMU ↔ G.729 como única VM da bancada e cotejar entrada e saída por SSRC. [Restore](installation/restored-clean-debian13.md#endereços-sip-e-mídia-separados-em-ecb3679a) · [RTP](installation/v0.1.0-qualification-report.md#ordem-rtp-na-prova-pcmu-e-g729)

O reboot confirmou SIP em `.21` e RTP em `.22`, com rede e histórico preservados. A correlação offline da ocorrência PCMU ↔ G.729 confirmou a ultrapassagem de um pacote por outros dois em cada saída, com entradas ordenadas. A hipótese técnica aponta para a fila de saída, com identificação dos callbacks ainda pendente. As medições históricas de CPS, latência, jitter, CPU e RAM e a hipótese de custo da observabilidade continuam vigentes. O próximo passo atômico é colher o resultado da VM G.729 independente na sessão `81966` e conferir a build de controle a partir do tarball Debian verificado. [Reprodução e capturas](installation/v0.1.0-qualification-report.md#ordem-rtp-na-prova-pcmu-e-g729)

A repetição com uma única VM parou em HTTP 503 ao validar o perfil fixo, antes da primeira chamada. O RTPengine de controle reproduziu o binário distribuído byte a byte. O ensaio nativo comparou a ordem de saída com uma variante de bancada e aprovou a variante. A atribuição da ocorrência em fio à fila segue como hipótese e as referências históricas de CPS, latência, jitter, CPU e RAM continuam vigentes. O próximo passo atômico é capturar o resultado da validação administrativa na fixture para localizar o HTTP 503 antes da comparação de mídia. [Logs e builds](installation/v0.1.0-qualification-report.md#ordem-rtp-na-prova-pcmu-e-g729)

A repetição instrumentada em `ecb3679a` recebeu HTTP 200 nas duas validações e confirmou o caso completo PCMA e PCMU com G.729, incluindo sequência RTP, failover e rollback. A intermitência anterior segue registrada e a hipótese sobre a fila ainda depende da comparação instalada. O ambiente descartável de compilação foi alinhado aos 16 pacotes FFmpeg `7:7.1.5-0+deb13u1` da série de dependências da candidata. As referências históricas de CPS, latência, jitter, CPU e RAM e a hipótese de custo da observabilidade seguem vigentes. O próximo passo atômico é conferir as dependências do novo pacote de bancada antes de instalar o bundle isolado. [Evidências](installation/v0.1.0-qualification-report.md#ordem-rtp-na-prova-pcmu-e-g729)

O par instalado `ecb3679a` e `c3e657f3` usou FFmpeg `7:7.1.5-0+deb13u1` e aprovou G.729, renegociação, failover e rollback. Ambos entregaram 200 pacotes em ordem por direção na janela PCMU/G.729 selecionada. A hipótese sobre a inversão inicial segue aberta. Os baselines históricos de CPS, latência, jitter, CPU e RAM e a hipótese de custo da observabilidade permanecem vigentes. O próximo passo funcional é executar o recorte integrado de continuidade administrativa no manifesto `ecb3679a`, preservando o critério G.729 parcial e a variante na bancada. [Comparação](installation/v0.1.0-qualification-report.md#ordem-rtp-na-prova-pcmu-e-g729)

O Ryzen aprovou a continuidade administrativa e os controles locais de acesso em `ecb3679a`. A chamada verificou failover, mídia, renegociação, encerramento e reconciliação r3 após a retomada. Os baselines históricos de CPS, latência, jitter, CPU e RAM e a hipótese de custo da observabilidade permanecem vigentes. O próximo passo funcional é repetir no manifesto `ecb3679a` as recusas de origem SIP e de configuração inválida com mídia ativa. [Prova instalada](installation/v0.1.0-qualification-report.md#continuidade-e-controles-administrativos-no-ryzen)

O Ryzen confirmou manipulação A/B, SIP 403/404 sem egresso, HTTP 422 com nove janelas de mídia preservadas e rollback seguido de chamada PCMA em `ecb3679a`. Os baselines históricos de CPS, latência, jitter, CPU e RAM e a hipótese de custo de observabilidade conservam os valores anteriores. O próximo passo é encadear instalação SSH, Console, publicação e verificação de continuidade em um mesmo boot da candidata. [Política publicada](installation/v0.1.0-qualification-report.md#política-publicada-e-recusa-com-mídia-ativa)

O Ryzen aprovou instalação por SSH, Console, publicação, rollback e continuidade em um mesmo boot de `ecb3679a`. A retomada do PostgreSQL acrescentou uma sessão, sete CDRs e duas tentativas. A reconstrução offline dos três executáveis Go r3 também conferiu. Os baselines históricos de CPS, latência, jitter, CPU e RAM permanecem vigentes. O próximo passo funcional é capturar o snapshot ao final da sequência e validar a restauração em destino limpo. [Prova integrada](installation/v0.1.0-qualification-report.md#ssh-console-política-e-continuidade-no-mesmo-boot)

O restore do snapshot integrado de `ecb3679a` preservou a configuração e os registros anteriores em um Debian limpo. A nova chamada PCMA com failover passou e o histórico final ficou em seis sessões, 34 eventos CDR e nove tentativas. A CLI recomposta em `0a160595` conferiu os 40 arquivos da distribuição com TLS e o pacote externo passou preflight e verificação do SBOM. Os baselines históricos de CPS, latência, jitter, CPU e RAM permanecem vigentes. O próximo passo funcional é instalar `0a160595` e conferir a CLI empacotada e a telefonia nesse manifesto. [Restore](installation/restored-clean-debian13.md#restore-do-ensaio-integrado-em-ecb3679a) · [Distribuição](installation/v0.1.0-qualification-report.md#distribuição-com-cli-tls-e-utilitários-de-recuperação)

A integração `mf1` passou no manifesto `61214f6e` no Ryzen. Uma chamada confirmou a recusa NG por quota, SIP 503 e o fato na tentativa do CDR. O rollback confirmou PCMA, RTCP e `m3`, e a sinalização respondeu a OPTIONS com o spool mascarado. A hipótese sobre o custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM seguem vigentes. O próximo passo funcional é capturar o snapshot com os fatos reais e conferir as mesmas consultas após restaurá-lo em um Debian limpo. [Contrato e evidências](development/call-health-intelligence.md#recusa-inicial-de-transcodificação-no-histórico)

O arquivo interno de `61214f6e` conferiu após extração e duas gerações do CycloneDX produziram o mesmo conteúdo. Os 32 pacotes Debian têm evidência de licença no inventário. A origem P8 capturou o snapshot real e confirmou 501 pacotes instalados, vinculados ao segundo SBOM. O próximo passo funcional é conferir as respostas autenticadas no destino limpo. [Arquivo, SBOM e hashes](installation/v0.1.0-qualification-report.md#candidata-com-histórico-de-recusas-por-quota)

A restauração de `61214f6e` no Ryzen conservou os fatos `mf1` e `m3`, o inventário Debian e a configuração. O controle PCMA após restore confirmou RTP e RTCP nas duas direções. Os baselines de CPS, latência, jitter, CPU e RAM e a hipótese sobre o custo da observabilidade seguem vigentes. O próximo passo funcional é conferir os fatos na interface do Console instalado e os diagnósticos da CLI desse manifesto. [Backup, destino e hashes](installation/restored-clean-debian13.md#restauração-das-recusas-por-quota-em-61214f6e)

O Console instalado mostrou a recusa e os codecs de `61214f6e` no Ryzen. A inspeção do JSON da CLI encontrou uma consulta à unidade agregadora do PostgreSQL, apesar de o cluster instalado estar ativo. A correção consulta `postgresql@17-main.service`. O próximo passo funcional é validar a CLI corrigida com o cluster ativo e parado. A hipótese de custo de observabilidade e os baselines históricos de CPS, latência, jitter, CPU e RAM permanecem vigentes. [Evidência instalada](installation/v0.1.0-qualification-report.md#candidata-com-histórico-de-recusas-por-quota)

A CLI de `f8da00b8` passou em Debian 13.8 na Lightsail com PostgreSQL 17.12 temporário. A prova confirmou unidade ativa, parada e reiniciada e seis eventos do journal pelo alias `postgresql`. A hipótese e os baselines de CPS, latência, jitter, CPU e RAM permanecem vigentes. O próximo passo funcional é incorporar a CLI verificada ao próximo bundle interno. [Prova na Lightsail](installation/v0.1.0-qualification-report.md#diagnóstico-do-cluster-postgresql-na-cli)

A Lightsail recebeu e verificou a preparação do bundle com a CLI corrigida. O próximo passo é obter a entrada de `61214f6e` em uma janela sem carga no Ryzen ou de uma cópia independente. A hipótese e os baselines históricos continuam com as mesmas referências. [Preparação e hashes](installation/v0.1.0-qualification-report.md#diagnóstico-do-cluster-postgresql-na-cli)

O arquivo de `61214f6e` chegou à Lightsail com o SHA-256 preservado. O manifesto recomposto `9cd804a5` passou a conferência dos pacotes, do arquivo com recuperação, do SBOM reproduzível e do preflight de instalação. Os baselines de CPS, latência, jitter, CPU e RAM continuam os históricos. O próximo passo funcional é instalar `9cd804a5` em Debian limpo e verificar o diagnóstico do cluster na CLI empacotada. [Arquivo, manifesto e preflight](installation/v0.1.0-qualification-report.md#candidata-interna-com-a-cli-corrigida)

O manifesto `9cd804a5` passou a instalação offline em contêiner Debian 13 limpo na Lightsail, incluindo a CLI instalada e uma chamada PCMA com RTP e RTCP. A hipótese sobre o custo de observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências históricas. O próximo passo funcional é conferir as condições da prova integral de persistência e recuperação do mesmo manifesto em Debian 13 com volume dedicado. [Prova e hashes](installation/v0.1.0-qualification-report.md#instalação-limpa-e-diagnóstico-do-postgresql)

A checagem em fila exclusiva confirmou a ausência de montagem dedicada na Lightsail após a prova. O próximo passo é validar a montagem ext4 dedicada no Debian que receberá a prova persistente de `9cd804a5`. Na Hostinger, o próximo passo é iniciar a cópia somente após receber o destino privado e verificar espaço e acesso.

O manifesto `9cd804a5` passou dois boots isolados em contêiner com journals em ext4 separado e preservou os registros consultados no PostgreSQL. A restauração do dump em banco vazio conferiu as mesmas três tabelas. A chamada PCMA após o reboot retomou RTP, RTCP e a projeção CDR. A hipótese de custo de observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm suas referências históricas. O próximo passo é aplicar o snapshot completo do mesmo manifesto em Debian limpo e confirmar a retomada dos serviços e do histórico restaurado. [Resultados e hashes](installation/v0.1.0-qualification-report.md#persistência-em-ext4-entre-inicializações-isoladas)

A Lightsail confirmou a recusa antecipada de uma montagem de journals `0700` após a correção dos dois instaladores. A hipótese de custo de observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências históricas. O próximo passo é compor o bundle com os scripts corrigidos e repetir a instalação. A restauração completa ainda requer uma VM QEMU offline disponível. [Regressão do instalador](installation/v0.1.0-qualification-report.md#validação-da-travessia-da-montagem-de-observabilidade)

O manifesto `85ad1e3f` incorporou os instaladores corrigidos e passou a instalação offline, a CLI e a chamada PCMA em contêiner Debian 13 na Lightsail. Os baselines históricos de CPS, latência, jitter, CPU e RAM e a hipótese de custo da observabilidade mantêm suas referências. O próximo passo é capturar o snapshot completo de `85ad1e3f` em um guest QEMU Debian 13 disponível e restaurá-lo em outro guest limpo. [Composição e resultados](installation/v0.1.0-qualification-report.md#candidata-interna-com-a-validação-da-montagem)

O Ryzen passou a captura e a restauração integral de `85ad1e3f` em duas VMs Debian 13 offline na janela exclusiva. O controle de digest, o histórico autenticado, o inventário e a chamada PCMA pós-restore conferiram. Os baselines históricos de CPS, latência, jitter, CPU e RAM e a hipótese de custo da observabilidade permanecem vigentes. O próximo passo funcional é cotejar o manifesto instalado e a cobertura do cenário integral da seção 50 na topologia candidata, com evidências distintas para cada gate em aberto. [Backup, destino e hashes](installation/restored-clean-debian13.md#snapshot-integral-da-candidata-85ad1e3f)

`85ad1e3f` passou chamadas de oferta inicial PCMA ↔ G.729 e PCMU ↔ G.729, failover 503 e rollback na Lightsail. A prova funcional preserva a hipótese de custo da observabilidade e os baselines históricos de CPS, latência, jitter, CPU e RAM. O próximo passo é validar o fluxo de instalação e administração via SSH com o Console real na mesma candidata, preservando os gates residuais de mídia e da P5. [Áudio, RTCP e revisões](installation/v0.1.0-qualification-report.md#chamadas-g711-e-g729-no-manifesto-85ad1e3f)

`85ad1e3f` passou instalação por SSH, Console no Chromium, política, continuidade administrativa e recuperação do snapshot do mesmo ensaio em duas VMs Debian no Ryzen. A hipótese de custo de observabilidade e os baselines históricos de CPS, latência, jitter, CPU e RAM seguem vigentes. Próximo passo funcional é validar a topologia candidata e registrar a cobertura restante da seção 50, incluindo os gates residuais de mídia e P5. [Prova integrada](installation/v0.1.0-qualification-report.md#ssh-console-e-recuperação-no-ensaio-integrado-de-85ad1e3f)

O teste de `85ad1e3f` na Lightsail confirmou Opus ↔ PCMA, os listeners nomeados e a correlação no SIP Ladder. Os baselines históricos de CPS, latência, jitter, CPU e RAM e a hipótese de custo da observabilidade mantêm suas referências. O próximo passo funcional é confirmar a restauração e o reboot com endereços SIP/RTP separados na mesma candidata. [Áudio, RTCP e rollback](installation/v0.1.0-qualification-report.md#pcma-e-opus-com-listeners-nomeados-em-85ad1e3f)

`85ad1e3f` recuperou os endereços separados de SIP mTLS e RTP após restore e reboot em duas VMs offline no Ryzen. A chamada preservou o Ladder e confirmou os fluxos de mídia na captura. A hipótese de custo de observabilidade e os baselines históricos de CPS, latência, jitter, CPU e RAM mantêm suas referências. O próximo passo é verificar os pré-requisitos da validação funcional na topologia externa e preservar a cobertura dos casos residuais da seção 50. [Restauração e reboot](installation/restored-clean-debian13.md#restauração-mtls-e-endereços-sip-e-rtp-em-85ad1e3f)

A instalação offline de `85ad1e3f` na Lightsail passou a chamada mTLS com SRTP entre duas redes privadas roteadas. O PCAP conferiu 800 pacotes e os tons passaram nas duas pontas. A hipótese de custo da observabilidade e os baselines históricos de CPS, latência, jitter, CPU e RAM mantêm suas referências. A prova externa continua condicionada à montagem ext4 dedicada. O próximo passo funcional de mídia é verificar DTMF entre as pontas na instalação do mesmo manifesto. [Chamada e pré-requisitos externos](installation/v0.1.0-qualification-report.md#mtls-e-srtp-em-redes-privadas-roteadas)

Em `85ad1e3f`, o controle RFC 4733 direto passou sobre SRTP com W2 diferido. A conversão SIP INFO ↔ RFC 4733 retornou SIP 503 nas duas posições de INFO porque o planejador não projeta injeção e bloqueio de DTMF. A hipótese de custo de observabilidade e os baselines históricos de CPS, latência, jitter, CPU e RAM mantêm suas referências. Após a revisão pré-diff, o próximo passo é compartilhar entre planejador e handlers a política direcional de DTMF, validar a projeção isolada e conferir a reserva de G.711 ↔ G.729 antes da prova instalada. [Controle e regressão](installation/v0.1.0-qualification-report.md#conversão-dtmf-sob-admissão-de-codecs)

A política direcional de DTMF passou à mesma função no planejador e nos handlers. Os 20 controles nativos e a compilação W2 diferida com Opus passaram no Debian offline. A hipótese de custo da observabilidade e os baselines históricos de CPS, latência, jitter, CPU e RAM mantêm suas referências. O próximo passo é projetar o estado DTMF nos monólogos temporários sob o lock da sessão e verificar a reserva durante a recomposição de handlers. [Builds, revisão e hashes](development/media-codec-transitions.md#política-direcional-de-dtmf-no-planejador-de-codecs)

O RTPengine W2 projetou a injeção e entregou RFC 4733 no NG isolado com os quatro limites direcionais zerados. O caminho passou a selecionar uma perna sem alteração prévia de estado e só usa o handler com payload de evento. A hipótese de custo da observabilidade e os baselines históricos de CPS, latência, jitter, CPU e RAM mantêm suas referências. O próximo passo é projetar o bloqueio síncrono e reservar o pico da recomposição nas rotas afetadas antes de liberar `block DTMF` e `unblock DTMF`. [Controles e hashes](development/media-codec-transitions.md#injeção-rfc-4733-com-admissão-direcional)

A build W2 passou a prova de bloqueio direcional DTMF com reserva antes da recomposição de handlers. Os controles verificaram retomada SDP, reservas com G.729 concorrente e readmissão após teardown. A hipótese de custo da observabilidade e os baselines históricos de CPS, latência, jitter, CPU e RAM mantêm suas referências. O próximo passo é compor o par W2 com o novo RTPengine e executar as duas chamadas SIP INFO ↔ RFC 4733 instaladas. [Build e resultados](development/media-codec-transitions.md#bloqueio-direcional-dtmf-com-reserva-de-codecs)

A instalação offline de `fdc94b59` passou as duas orientações de SIP INFO ↔ RFC 4733 com mTLS e SRTP. A composição gerou arquivo com recuperação e CycloneDX reproduzíveis. A hipótese de custo de observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm suas referências. O próximo passo funcional é verificar backup, restauração e a chamada de controle na nova composição, com os critérios externos rastreados em separado. [Manifesto e resultados](installation/v0.1.0-qualification-report.md#conversão-dtmf-instalada-no-manifesto-fdc94b59)

O manifesto `fdc94b59` passou backup, restore, reboot e chamada mTLS com RTP no Ryzen. Na Lightsail, passaram upgrade e rollback do trio W2 com preservação do histórico, além do SBOM derivado dos pacotes instalados. A hipótese de custo da observabilidade e os baselines históricos de CPS, latência, jitter, CPU e RAM mantêm suas referências. O próximo passo da validação externa é confirmar uma montagem ext4 dedicada para os journals na topologia autorizada. [Restore e reboot](installation/restored-clean-debian13.md#restauração-mtls-e-endereços-sip-e-rtp-em-fdc94b59) · [Upgrade e rollback](installation/v0.1.0-qualification-report.md#upgrade-pareado-e-rollback-de-fdc94b59)

`fdc94b59` passou três chamadas de oferta inicial G.711 ↔ G.729 na Lightsail, com áudio decodificado, failover 503 e rollback. A hipótese de custo da observabilidade e os baselines históricos de CPS, latência, jitter, CPU e RAM mantêm suas referências. O próximo passo funcional é concluir no Ryzen o ensaio encadeado de SSH, Console, política, parada administrativa e recuperação do mesmo snapshot. [Chamadas e evidências](installation/v0.1.0-qualification-report.md#conversão-g711-e-g729-em-fdc94b59)

Na mesma candidata, passaram PCMA ↔ Opus, oito renegociações, correlação pelos listeners nomeados e rollback. A hipótese e os baselines de CPS, latência, jitter, CPU e RAM conservam as referências anteriores. A VM de origem do ensaio integrado adquiriu a janela no Ryzen e iniciou a instalação. [Opus e listeners](installation/v0.1.0-qualification-report.md#pcma-e-opus-com-listeners-nomeados-em-fdc94b59)

Duas VMs Debian 13 no Ryzen aprovaram o ensaio integrado de `fdc94b59` com SSH, Console, publicação, rollback, continuidade e restauração do snapshot do mesmo ensaio. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM conservam as referências anteriores. O próximo gate de persistência externa depende da montagem ext4 dedicada na topologia autorizada. [Origem, destino e hashes](installation/v0.1.0-qualification-report.md#ssh-console-política-e-recuperação-em-fdc94b59)

Em `fdc94b59`, o Ryzen conferiu HMR na prévia e no SIP, consulta CDR e Ladder, métricas da sessão no Console 2.0 e rollback seguido de chamada PCMA ↔ G.729. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM conservam as referências anteriores. O próximo gate da topologia candidata é a persistência com montagem ext4 dedicada. [HMR e telemetria](installation/v0.1.0-qualification-report.md#hmr-sessão-ativa-e-métricas-do-console-20-em-fdc94b59)

Na Lightsail, `fdc94b59` confirmou o histórico de recusa por quota e os codecs da chamada PCMA após rollback. A hipótese de custo de observabilidade e os baselines de CPS, latência, jitter, CPU e RAM conservam as referências anteriores. O preflight externo confirmou que os hosts ainda aguardam um dispositivo dedicado. O próximo passo funcional em laboratório é concluir a prova de PCAP que está na fila do Ryzen. [Quota e histórico](installation/v0.1.0-qualification-report.md#quota-de-transcodificação-no-call-intelligence-em-fdc94b59)

O Ryzen confirmou o download autenticado de PCAP em `fdc94b59`, com hash idêntico na API e no Console 2.0 e auditoria do acesso recusado. A hipótese de custo de observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. O próximo gate de persistência externa exige o provisionamento da montagem ext4 dedicada. [PCAP e auditoria](installation/v0.1.0-qualification-report.md#download-autenticado-de-pcap-pelo-console-20-em-fdc94b59)

Na Lightsail, `fdc94b59` passou os controles de serviços, RBAC, TOTP e revogação. No Ryzen, passaram a migração legada ao schema 23 e os restores transacionais com o Goose e o helper empacotados. A hipótese de custo de observabilidade e os baselines históricos de CPS, latência, jitter, CPU e RAM conservam suas referências. A prova externa de persistência depende do disco ext4 dedicado. [Controles defensivos](installation/v0.1.0-qualification-report.md#controles-administrativos-instalados-em-fdc94b59) · [Compatibilidade PostgreSQL](installation/v0.1.0-qualification-report.md#migração-legada-e-restauração-postgresql-em-fdc94b59)

Na Lightsail, `fdc94b59` confirmou mTLS e SRTP através de NAT privado. A auditoria dos PCAPs do Ryzen confirmou um diálogo de egresso por chamada em duas execuções de failover normal após SIP 503. A hipótese de custo de observabilidade e os baselines históricos de CPS, latência, jitter, CPU e RAM mantêm suas referências. O próximo gate externo da P7 é verificar o armazenamento dedicado após provisionamento. [NAT e SRTP](installation/v0.1.0-qualification-report.md#mtls-e-srtp-através-de-nat-ipv4-em-fdc94b59) · [Diálogos no failover](installation/v0.1.0-qualification-report.md#contagem-de-diálogos-no-failover-normal-de-fdc94b59)

O Quality First de `4b7392c8` passou, e a Lightsail confirmou persistência do histórico de saúde do Node Agent após reinício em `fdc94b59`, com retomada das engines e chamada de controle. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. O próximo gate da prova externa continua sendo verificar o volume ext4 dedicado. [CI](installation/v0.1.0-qualification-report.md#quality-first-da-composição-fdc94b59) · [Saúde instalada](installation/v0.1.0-qualification-report.md#histórico-de-saúde-após-falha-e-reinício-em-fdc94b59)

Na Lightsail, `fdc94b59` confirmou a saúde da sonda SIP, a degradação sem o exportador e a recuperação, com chamada PCMA durante a lacuna. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. O próximo passo da prova externa é conferir a montagem ext4 dedicada após o provisionamento. [Sonda SIP instalada](installation/v0.1.0-qualification-report.md#sonda-do-exportador-sip-instalada-em-fdc94b59)

O ensaio funcional da VLAN em `fdc94b59` levou à validação do diagnóstico do cluster PostgreSQL no instalador do Console. A última instalação na Lightsail parou durante o `initdb`. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. O próximo passo de rede é executar a captura 802.1Q da candidata em uma fixture Debian com o provisionamento do banco confirmado. [Diagnóstico de instalação](installation/v0.1.0-qualification-report.md#diagnóstico-da-porta-do-postgresql-no-preparo-do-console)

No Ryzen, a candidata `fdc94b59` instalada em QEMU passou a captura 802.1Q com SIP e mídia em IPs distintos e preservou a topologia. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. O próximo passo da prova de persistência externa é conferir a montagem ext4 dedicada após o provisionamento. [VLAN instalada](installation/v0.1.0-qualification-report.md#instalação-da-candidata-fdc94b59-na-vlan-do-ryzen)

No Ryzen, `fdc94b59` passou a chamada funcional PCMU ↔ G.729 com re-INVITE de cada ponta, ordem RTP no PCAP após a segunda renegociação e rollback. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. A próxima ação de persistência externa continua sendo verificar o volume dedicado após provisionamento. [Renegociação](installation/v0.1.0-qualification-report.md#renegociação-do-perfil-fixo-pcmu-e-g729-em-fdc94b59)

A auditoria offline de `fdc94b59` confirmou o efeito do reinício do decodificador e da repetição do trecho G.729 nas primeiras janelas após re-INVITE. A chamada com estado contínuo de áudio na fixture passou todas as janelas e a auditoria de ordem RTP. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. O próximo passo da prova externa é verificar o volume dedicado após provisionamento. [Auditoria de áudio](installation/v0.1.0-qualification-report.md#auditoria-da-primeira-janela-de-áudio-após-re-invite)

A distribuição interna `bb730d8d` preservou os pacotes Debian e o Alpha de `fdc94b59`, passou montagem reproduzível e confirmou a chamada de controle na VLAN do Ryzen. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. O próximo passo externo depende da montagem ext4 dedicada, ainda ausente na consulta em leitura das VPS. [Distribuição e instalação](installation/v0.1.0-qualification-report.md#distribuição-interna-com-diagnóstico-postgresql)

No Ryzen, `bb730d8d` restaurou o snapshot de `fdc94b59`, passou a chamada de failover pós-restore e reproduziu o SBOM instalado. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. O próximo passo da prova externa continua sendo conferir o volume ext4 dedicado após provisionamento. [Restauração e inventário](installation/restored-clean-debian13.md#restauração-de-fdc94b59-em-bb730d8d)

No Ryzen, o segundo boot de `bb730d8d` preservou a montagem de observabilidade, a configuração e o histórico restaurado, e passou nova chamada de failover. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. O próximo passo da prova externa é validar a montagem ext4 na topologia autorizada. [Reboot do destino](installation/restored-clean-debian13.md#reboot-do-destino-restaurado-em-bb730d8d)

A prova funcional de `bb730d8d` no Ryzen confirmou listeners TCP e UDP no mesmo nó com rotas separadas, re-INVITE, RTP, RTCP e SIP Ladder Standard. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm suas referências. A prova de persistência externa depende da montagem ext4 dedicada. [Listeners e evidências](installation/v0.1.0-qualification-report.md#listeners-tcp-e-udp-na-distribuição-bb730d8d)

A cópia de entrega de `bb730d8d` passou a conferência em leitura do arquivo, dos 32 pacotes e dos dois SBOMs. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. O próximo passo externo é verificar a montagem ext4 dedicada após provisionamento. [Arquivos e hashes](development/v0.1.0-finalization.md#referências-da-candidata-interna-atual)

O gate de distribuição passou a recusar pacotes sem evidência de licença no inventário. O controle negativo passou e os dois SBOMs de `bb730d8d` foram reproduzidos byte a byte. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. O próximo passo externo é verificar a montagem ext4 dedicada após provisionamento. [Controle](installation/v0.1.0-qualification-report.md#recusa-de-sbom-sem-evidência-de-licença)

Duas VMs Debian 13 no Ryzen passaram o ensaio encadeado da própria candidata `bb730d8d` com publicação, continuidade e restauração do snapshot do mesmo ensaio. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. O próximo passo da prova externa é verificar a montagem ext4 dedicada após provisionamento. [Ensaio e hashes](installation/v0.1.0-qualification-report.md#ssh-console-política-e-recuperação-em-bb730d8d)

A auditoria offline da inversão RTP confirmou duas retenções em intervalos distintos, com mídia ativa no sentido oposto. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. O próximo passo funcional da mídia é comparar os ELFs na mesma base da candidata. A prova externa depende da montagem ext4 dedicada. [Cronologia e hashes](installation/v0.1.0-qualification-report.md#cronologia-e-identidade-do-rtpengine-na-inversão-histórica)

A reconstrução de `b20c3e25` reproduziu o ELF de mídia de `bb730d8d`. A variante preservou a ordem na sonda UBSan e passou as regressões NG com o controle. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. O próximo passo funcional é comparar o trio de bancada instalado em SIP, áudio e RTCP. [Build e evidências](installation/v0.1.0-qualification-report.md#ordenação-rtp-na-base-de-bb730d8d)

O trio experimental `2b86d2c9` passou a comparação instalada com `bb730d8d` em duas VMs no Ryzen. A sonda de flush da fila passou com UBSan. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. O gate de desempenho permanece com a bancada de performance. [Capturas e revisão](installation/v0.1.0-qualification-report.md#variante-de-ordenação-no-trio-debian-instalado)

A comparação funcional PCMU ↔ G.729 passou com `io_uring` ativo nos dois ELFs em VMs no Ryzen. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. O gate de desempenho permanece na bancada de performance e a persistência externa ainda depende da montagem dedicada. [Capturas e hashes](installation/v0.1.0-qualification-report.md#variante-de-ordenação-com-io_uring-ativo)

Duas chamadas PCMU ↔ G.729 com mídia sobreposta passaram na variante com `io_uring`, incluindo re-INVITEs e continuidade após o primeiro BYE. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. A Lightsail segue sem montagem dedicada, confirmada às 09:44 UTC. O gate de desempenho permanece na bancada de performance. [PCAP e oráculo](installation/v0.1.0-qualification-report.md#duas-chamadas-pcmu-e-g729-sobrepostas-com-io_uring)

A candidata `bb730d8d` passou os controles defensivos em QEMU e a chamada de controle com transcodificação. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. A formatação sem backup foi autorizada para a Hostinger, cujo plano de controle é o próximo pré-requisito da prova externa. [Controles e hashes](installation/v0.1.0-qualification-report.md#controles-administrativos-instalados-em-bb730d8d)

A candidata `bb730d8d` comprovou áudio G.722 na oferta inicial em ponte. O primeiro re-INVITE recebeu SIP 503 antes do egresso. A hipótese de custo da observabilidade e os baselines de CPS, latência, jitter, CPU e RAM mantêm as referências anteriores. O próximo passo funcional é confirmar a guarda de reoferta que recusou o perfil filtrado. [Quadros e áudio](installation/v0.1.0-qualification-report.md#ponte-g722-e-recusa-no-re-invite-em-bb730d8d)
