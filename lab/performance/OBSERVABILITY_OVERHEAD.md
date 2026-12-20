# Custo da observabilidade

Use uma carga fixa previamente aprovada e repita uma série alternada com o mesmo cenário, versão, CPU, duração e topologia. Mantenha os controles obrigatórios de segurança.

| Série | Variantes |
| --- | --- |
| Sinalização e mídia | Perfil mínimo suportado, CDR comercial, SIP Ladder, Routing Trace e Call Intelligence |
| Saúde e persistência | Health Intelligence, Journal v1, Journal v2 e observabilidade completa |
| Consultas operacionais | Management API, Console 2.0 e CLI & Diagnostics com taxas de consulta registradas |
| Captura | Sem captura operacional, SIP somente e SIP com mídia |

Registre CPU, RSS, pico de memória, disco, WAL, bytes de journal, pressão EVI, descartes, tamanho de filas e tempo até eliminar o backlog. Mantenha a coleta de qualidade constante entre variantes e quantifique seu custo separadamente.

Os 200 marcos CDR reconciliados e a ausência de contrapressão EVI na prova curta da Hostinger confirmam a projeção naquele bloco. O custo incremental dos recursos permanece pendente de um comparativo à mesma carga. A documentação do Core preserva as séries anteriores de journal e coleta. [Call Intelligence e Health Intelligence](../../docs/development/call-health-intelligence.md)

No patamar PCMA de 30 minutos, cada PCAP integral ocupou 784.128.768 bytes. Na Hostinger, a memória de arquivos do cgroup chegou a 226,8 MiB e a anônima chegou a 38,6 MiB. São medições com captura integral ativa. A comparação a carga fixa entre os perfis de instrumentação ainda é necessária antes de usar a captura reduzida como evidência de qualidade.

A captura imediata do diagnóstico RC.2 a 100 chamadas e 50 CAPS registrou 32 descartes do tcpdump na terceira rodada. A repetição em buffer validou a sequência ABBA inteira, com captura integral e zero descartes em cada rodada. O controle de qualidade exigiu SIP, sequência RTP, áudio e contadores NG em todas as rodadas. O custo de CPU incremental da coleta aguarda medição pareada. [Evidência da repetição](evidence/rc2-abba-100.json)

No Bridge local a 400 chamadas, o PCAP integral descartou 249.747 pacotes com o cgroup limitado a 275 MiB. A repetição com 1 GiB gravou 1,384 GB em PCAP, com quatro pernas completas, zero descartes e zero OOM. O pico de cache de arquivos foi de 904,3 MiB e o pico de memória anônima foi de 77,7 MiB. A primeira tentativa fica classificada como FAIL_CAPTURE. [Dados da comparação de captura](evidence/bridge-local.json)

Na janela externa de cinco minutos RC.2 a 10 chamadas, cada PCAP integral ocupou 92.032.270 bytes. O processo tcpdump consumiu 0,14 CPU-s no gerador e 0,16 CPU-s no SBC durante a janela amostrada. Os respectivos cgroups consumiram 13,39 e 20,22 CPU-s. A amostragem separa a CPU do processo e não atribui a ele toda a escrita, os buffers e o custo do caminho no kernel. [Prova RC.2](evidence/rc2-routed-pcma-10-300.json)

No controle do gerador Ryzen a 960 chamadas e 192 CAPS, o gravador com sincronização em linha chegou a uma pausa de 3.922,49 ms e o capturador descartou 719.450 pacotes. Com a sincronização em thread separada e até quatro lotes pendentes, a maior pausa registrada pelo gravador foi 187,33 ms. A repetição passou com PCAP integral de 1,66 GB e zero descarte. Os dois ensaios usaram as mesmas CPUs e um cgroup de 2 GiB. [Evidência da captura](evidence/ryzen-generator-960.json)

No Bridge Ryzen a 2.200 chamadas por 60 s, o PCAP integral ocupou 7.611.518.935 bytes. O cgroup atingiu 7,11 GiB durante a janela, dos quais até 6,58 GiB foram classificados como memória de arquivos, incluindo o tmpfs. O processo tcpdump consumiu 0,1404 núcleo equivalente e o RTPengine usou 3,356. Essas medições descrevem custos do perfil com captura, sem uma série pareada de sobrecarga incremental. [Métricas e hashes](evidence/bridge-ryzen-partitioned.json) · [RSS e jitter por carga](evidence/bridge-ryzen-memory-jitter.svg)

### Referência histórica de publicação EVI

Na série nativa Hostinger a 48 CAPS, quatro blocos de 960 chamadas reconciliaram 19.200 marcos do CDR e drenaram as sessões de mídia. A ordem individual, lote, lote, individual registrou 28, 0, 0 e 45 relatos de EAGAIN. Esses registros medem contrapressão de publicação EVI. Uma série histórica complementar a 48 CAPS com Standard, Journal v2 e Ladder registrou CPU mediana de 25,158 s em individual e 25,178 s em lote. Os volumes medianos de WAL foram 16,715 MB e 17,367 MB. Cada série usou o seu próprio runtime e perfil. [Séries históricas](../../docs/development/call-health-intelligence.md)

Para exportar um novo ABBA nativo de EVI individual e lote, execute o runner misto com os argumentos `individual batch batch individual` e passe a raiz resultante para `python3 lab/performance/evi_native_export.py "$RAIZ_DA_SERIE"`. O exportador verifica a igualdade da configuração do SBC e do perfil entre os blocos, os hashes das capturas, a falta de descartes e os resultados SIP, RTP, NG e CDR já validados pelo runner.

### ABBA nativo Hostinger a 4 CAPS agregados

Cada bloco de 10 s de oferta completou 40 chamadas em duas classes e confirmou os 200 marcos do CDR. As duas variantes usaram o mesmo perfil Standard com Journal v1 e o mesmo SIPp. O modo individual consumiu em média 1,142 CPU-s no cgroup do SBC e o modo em lote 0,910 CPU-s. Os picos médios amostrados de memória foram 75,28 MB e 76,90 MB. O WAL médio foi 337.132 bytes em individual e 332.964 bytes em lote. Ambos registraram zero relatos EAGAIN nessa carga. O comparativo cobre o modo EVI no perfil observado. [Métricas e hashes](evidence/observability-evi-native-hostinger.json)

### Referências locais de Journal e Ladder

| Série histórica | Oferta agregada | Resultado |
| --- | ---: | --- |
| Journal v1/v2, Standard em Docker | 8 CAPS | Quatro blocos válidos de 96 chamadas. A mediana de CPU passou de 2,927 para 2,983 CPU-s e o journal mediano passou de 110.952 para 152.649,5 bytes por bloco. |
| Journal v1/v2, Standard e SIPp 3.7.7 | 16 CAPS | Quatro blocos válidos de 576 chamadas. A mediana de CPU passou de 14,345 para 15,001 CPU-s. |
| Essential, Standard e Diagnostic, loopback e SIPp 3.8.0 | 48 CAPS | Seis blocos válidos, 5.760 chamadas, 19.200 mensagens SIP Ladder e zero sessões RTPengine residuais. O Diagnostic registrou os metadados adicionais em 9.600 mensagens. |

As séries de 8 e 16 CAPS que compararam perfis Essential, Standard e Diagnostic com a topologia anterior reprovaram por mídia unidirecional em três blocos. As projeções foram verificadas, e esses blocos ficaram fora da comparação de custo. [Journal v1/v2](../../docs/development/call-health-intelligence.md#comparativo-local-dos-journals-cdr-v1-e-v2) · [Perfis de observabilidade](../../docs/development/call-health-intelligence.md#perfis-de-observabilidade-na-carga-mista-da-p7)

Na carga mista local da Hostinger a 10 CAPS agregados por 120 s, o EVI individual registrou 15 relatos de EAGAIN. O PostgreSQL reconciliou os 6.000 marcos CDR esperados e o RTPengine drenou as sessões. Falta o comparativo em lote à mesma carga para medir a diferença de contrapressão e custo. [Prova](evidence/mixed-caps-120-hostinger.json)

### ABBA Hostinger a 10 CAPS agregados por 120 s

Cada bloco ofereceu 600 chamadas Bridge PCMA e 600 de PCMA ↔ G.729 com o mesmo perfil e runtime. Foram 4.800 chamadas e 24.000 marcos CDR reconciliados no conjunto, com SIP válido, mídia validada, captura sem descartes e drenagem NG.

| Modo EVI | CPU média por bloco | Pico médio de memória | WAL médio por bloco | Relatos de EAGAIN nos dois blocos |
| --- | ---: | ---: | ---: | ---: |
| Individual | 16,435 CPU-s | 106,66 MB | 10,68 MB | 0 |
| Lote | 16,838 CPU-s | 104,52 MB | 11,27 MB | 0 |

Os 15 relatos de EAGAIN da primeira execução individual não reapareceram nos quatro blocos. A série não demonstra diferença de contrapressão nessa carga. As médias descrevem duas repetições por modo, com caminhos de publicação distintos e os demais hashes de configuração equivalentes. [Provas](evidence/observability-evi-native-hostinger-c120.json)

Na composição privada usada no benchmark nativo da Hostinger, foram encontrados os executáveis OpenSIPS, RTPengine e CDR Spool, além de `tracer.so` e `proto_hep.so`. O coletor SIP Ladder precisa ser preparado em separado. O perfil F completo também requer API e Console autenticados, consultas reais da CLI e uma configuração de Health Intelligence vinculada às unidades isoladas. Os módulos `httpd.so` e `prometheus.so` estavam ausentes do runtime testado. O scrape de CDR pode usar o socket privado do spool após configurar o receptor autorizado. A prova de sobrecarga de captura operacional exige uma janela adicional, mantendo constante a captura de qualificação.

### Journal v2 no pacote nativo já montado

O primeiro bloco v1 passou. No primeiro bloco v2, o gerador terminou e o PostgreSQL mostrou 500 marcos CDR, 100 chamadas e 100 tentativas projetadas. A validação de replay reprovou porque o cursor não chegou ao fim. O spool usado registrou `malformed_record` no offset zero. A leitura independente validou a estrutura e o checksum dos 500 frames v2 gravados. A série ABBA parou após essa tentativa. O próximo controle usa um CDR Spool compilado do Core fixado e preserva as demais condições. [Prova da tentativa](evidence/observability-journal-native-v2-invalid.json)

O CDR Spool e o coletor Ladder foram compilados do fonte fixado usando imagem local Go 1.26.12 e cache de módulos, sem acesso à rede. Foram verificados os hashes do arquivo de entrada e dos dois executáveis Linux amd64. O replay v2 e a coleta Ladder ainda aguardam ensaio com esses binários na Hostinger. [Proveniência do build](evidence/observability-pinned-go-build.json)

### Journal e SIP Ladder com binários fixados

O spool recompilado do Core fixado passou os quatro blocos ABBA, na ordem v1/v2/v2/v1, com 100 chamadas e 500 registros por bloco. Engenhos, oferta, EVI individual e configuração normalizada permaneceram equivalentes, com a alteração isolada no formato. SIP, RTP e drenagem passaram e houve zero EAGAIN nos quatro blocos.

| Medida média por bloco | Journal v1 | Journal v2 |
| --- | ---: | ---: |
| CPU SBC | 1,755 CPU-s | 1,566 CPU-s |
| Pico de memória SBC | 88,62 MB | 85,47 MB |
| WAL PostgreSQL | 851.136 bytes | 846.672 bytes |
| Journal CDR | 117.050 bytes | 160.550 bytes |
| Captura SIP de trace | 18.590 bytes | 18.590 bytes |

As duas repetições por formato descrevem a carga ensaiada. O coletor SIP Ladder compilado com o mesmo Core completou a integração privada com 100 chamadas, 500 registros CDR, 50 traces do ingresso PCMA e 500 mensagens SIP no PostgreSQL. Os contadores de descarte e erro registrados ficaram em zero. O perfil F completo continua condicionado ao runtime de métricas, Health Intelligence no escopo do laboratório e execução simultânea de consultas API, CLI e Console. [ABBA Journal](evidence/observability-journal-native-hostinger.json) · [Ladder](evidence/observability-ladder-native-hostinger.json) · [Build fixado](evidence/observability-pinned-go-build.json)

### Captura integral no Bridge Kernel Lightsail

A 100 chamadas e 20 CAPS de abertura por 60 s, as quatro rodadas preservaram SIP, 375.000 pacotes por perna, 200 portas Kernel e drenagem. Todas tiveram zero descarte de captura. A gravação direta registrou 1.064 e 1.067 eventos no limite de memória do cgroup. O FIFO registrou 16 e 5 com a mesma carga, confinamento e afinidade. Os p99 internos foram 4,653 e 6,641 ms na gravação direta, e 5,270 e 5,271 ms no FIFO. O efeito isolado do gravador sobre p99 permanece inconclusivo. [Provas das quatro rodadas](evidence/bridge-kernel-lightsail-100-recorder-controls.json) · [Retenção do par adicional](evidence/bridge-kernel-lightsail-100-recorder-pair-retention.json)

A 150 chamadas e 30 CAPS, ambas as gravações diretas perderam mais de 21 mil pacotes no capturador. O FIFO produziu dois PCAPs integrais verificados com 562.500 pacotes por perna e zero descartes. Em ambas as rodadas, o p99 interno excedeu 5 ms. [Gravação direta](evidence/bridge-kernel-lightsail-capacity-growth.json) · [FIFO](evidence/bridge-kernel-lightsail-150-capture-sink.json)

O refinamento da publicação individual na Hostinger reconciliou 11.100 marcos CDR no degrau de 74 CAPS em 30 s, com 1.182 relatos de EAGAIN. A 76 CAPS, o journal continha 11.400 marcos íntegros ao encerramento e a projeção encerrou com 11.366. Os contadores de registros e o SHA-256 do journal preservam a distinção entre gravação e prazo de projeção. [Provas do mix](evidence/mixed-caps-stress-hostinger.json)

A 100/20 na Lightsail, o FIFO com gzip usou 16,12% de CPU de execução na vCPU de geração e captura. As duas rodadas FIFO sem gzip haviam usado 13,39% e 13,68%. O arquivo retido caiu de aproximadamente 346 MB para 32,5 MB com todos os bytes do PCAP verificáveis. No refinamento de cinco minutos, o mesmo perfil reteve 169 MB de um PCAP de 1,81 GB. O ensaio usa os tons PCMA repetíveis da bancada. [Capturas gzip](evidence/discovery-gzip-lightsail.json) · [Controles sem gzip](evidence/bridge-kernel-lightsail-100-recorder-controls.json)
