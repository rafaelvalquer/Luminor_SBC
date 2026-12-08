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

### Contadores SIP do OpenSIPS

O ensaio `67195dc` executou o OpenSIPS 3.6.10-1 com lab26 e Digest em namespace sem rota padrão. A opção `--sip-metrics` habilita `mi_datagram` somente na cópia de execução e consulta uma lista fixa via `get_statistics`. O socket Unix usa modo `0600` em diretório privado. A consulta valida o UID do remetente e o identificador JSON-RPC. Os hashes da revisão continuam associados ao artefato original gerado pelo compilador. [OpenSIPS MI Datagram](https://docs.opensips.org/manual/3-6/modules/mi_datagram/) · [Funções MI](https://docs.opensips.org/manual/3-6/interface-coremi/)

Em 12 cenários de roteamento com Digest, a engine registrou 48 requisições, nove respostas recebidas, sete transações UAS e nove UAC. O TM contou 12 conclusões 4xx e quatro 5xx. Esses contadores descrevem transações nas pernas do B2BUA. O gauge `inuse_transactions` registrava 12 objetos no momento da última leitura. O ensaio confirmou a liberação das sessões RTPengine, enquanto o TM ainda retinha objetos. A métrica do TM tem semântica própria e o ensaio deixou a contagem 2xx em zero. [Contadores TM](https://docs.opensips.org/manual/3-6/modules/tm/#exported-statistics)

Os artefatos estão em `~/luminor-lab/packages/p7-sip-mi-67195dc/verified`. O SHA-256 de `sip-statistics.json` é `8fb9a55d6743446036a382d79b929cee21140a9774aa3d91d7468dca6c4bad31` e o de `sip.pcap` é `90c5a4ce5025138a7d0d997ac1a40f7e0244524bfa6e99e932f4ad50b417eb41`. O Alpha permaneceu HTTP 200 e o snapshot do host conferiu. A MI geral permite operações administrativas. O Node Agent usa o exportador nativo de leitura.

O exportador nativo passou em um ensaio separado com os pacotes oficiais `opensips-prometheus-module` e `opensips-http-modules` `3.6.10-1`, mais `libmicrohttpd12t64` `1.0.1-4`. O OpenSIPS oficial carregou apenas `httpd.so` e `prometheus.so` para exportação. `/metrics` no loopback retornou HTTP 200 e quatro séries selecionadas do TM. Um OPTIONS com 200 no fio incrementou as quatro, incluindo `2xx_transactions`. Os caminhos `/`, `/no-such-metrics`, `/mi` e `/mi/which` devolveram HTTP 400. O volume Docker `luminor-opensips-prom-evidence` contém a configuração e as amostras em `/evidence/native-prometheus-verified`. O SHA-256 de `after.prom` é `a280ed2b0258b55c5b4e9865a0a9d428c12809bfa9a42a9247f605d49986ac5c`. Esse primeiro ensaio usou o TM oficial. [Exportador Prometheus do OpenSIPS](https://docs.opensips.org/manual/3-6/modules/prometheus/) · [HTTPD do OpenSIPS](https://docs.opensips.org/manual/3-6/modules/httpd/)

O ensaio integrado `68d9bc7` combinou os módulos oficiais com lab26 e os binários Go de `b25566e`. Na Lightsail, uma chamada B2BUA atendida entregou 200 pacotes PCMA íntegros por ponta. O RTPengine passou de 0 a 1 sessão e voltou a 0. O TM passou de 0 a 3 transações em uso e voltou a 0 após a liberação. A API reproduziu os contadores finais UAS `2`, UAC `3` e transações 2xx `4`. A consulta autenticada recebeu HTTP 503 com o exportador desligado, e o token SIP recebeu HTTP 401 na rota de mídia. O caso unitário recusou chaves duplicadas, valores nulos e amostras incompletas. O detector de corrida, `go vet` e 50 testes Python passaram.

As evidências estão em `~/luminor-lab/packages/p7-sip-api-68d9bc7/proof`. O SHA-256 de `verified/result.json` é `7faafaf8e8e169f554691736ceb60fa63fe2929911ad9a7f92ecea97a874d5c6`. A captura `verified/call/call.pcap` tem SHA-256 `aaf109156b637d378e9578fe13cad6a369afd7fa597d4424c6fde0a8e2fd1ad5`. O scrape `sip-api.prom` tem SHA-256 `f61c1347fbd9a1a9e998f02bbe675c0c7e37ac4c61d04185f971e529cd6c0691`. O Alpha persistente manteve a release `81bac4f`, respondeu HTTP 200 e a fila ficou livre. [Reprodução](docs/installation/lightsail-alpha.md#métricas-sip)

O candidato `eae25b8` empacotou o opt-in e passou o ciclo systemd em Debian 13.8 na Lightsail. O mesmo preparador validou a revisão pelo Node Agent e montou a configuração de execução da sinalização. O listener foi encontrado somente em `127.0.0.1:18888` no namespace de ensaio. `/` e `/mi` responderam 400. Uma sessão de viewer com `system:read` e o token SIP leram as séries. Credenciais de mídia e Linux foram recusadas na rota SIP. O artefato de cada revisão manteve o hash esperado. As chamadas SIPp antes, depois de publicar e após rollback entregaram 200 PCMA por ponta e encerraram sem sessões de mídia. O systemd registrou três IDs de invocação e, antes da primeira chamada após rollback, a nova instância reportou zero transações 2xx.

O `.deb` de ensaio tem SHA-256 `36dad8780cbf7ec09ab0032d5272ea1d70fe241f22143088c350c6199cf0e368`. Em `~/luminor-lab/packages/p7-sip-package-eae25b8/verified`, os SHA-256 de `sip-exporter.json` e `sip-exporter-rollback.json` são `1c6807bbee9a3037862503bae10522dfd309169c78d814b1d77ad1fd1ff6b4e0` e `05117d1eae3b4ed90333355d91b137b93b02b8dca6f3345efb5daee6fe21ef47`. O pacote foi extraído e projetado em montagens privadas. A verificação local confirmou ausência/0 equivalentes, recusa por módulos ausentes e oito conflitos com preservação do destino. A execução preservou o host e o Alpha persistente permaneceu em `81bac4f`. A publicação de uma nova versão dos pacotes e a ativação no host, além das métricas de latência, filas e perdas, continuam pendentes. [Configuração do pacote](docs/installation/config-deb.md#exportador-sip-opcional)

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

A implantação ainda exige integração com o supervisor, distribuição da identidade ao produtor da engine, confiança entre processos do mesmo UID e recuperação de eventos antigos sem ACK. Permanecem pendentes as perdas antes do aceite, a confirmação pela fonte EVI, custos, QoS, perda de conexão no commit, alarmes, RBAC e exportação. A integração respeita os gates P5–P6.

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

Detalhamento na [especificação de arquitetura](docs/architecture/adaptive-media-engine.md).
