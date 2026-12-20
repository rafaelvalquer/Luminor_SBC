# Luminor SBC Performance Lab

Esta bancada mede o produto existente. O checkout de referência do Core é `9ce3c1744d85bc00feae68e2681fae94373be468`. A proveniência de cada runtime é verificada separadamente. Use um diretório de evidências privado fora do Git.

- [Plano](PERFORMANCE_LAB_PLAN.md), [estado](PERFORMANCE_PROJECT_STATUS.md) e [matriz](BENCHMARK_TEST_MATRIX.md)
- [Inventário](HARDWARE_INVENTORY.md) e [metodologia](BENCHMARK_METHODOLOGY.md)
- [Resultados](PERFORMANCE_RESULTS.md), [capacidade](CAPACITY_REPORT.md) e [limites operacionais](OPERATIONAL_LIMITS.md)
- [Comparação das engines](ENGINE_COMPARISON.md), [custo da observabilidade](OBSERVABILITY_OVERHEAD.md) e [painel de ensaios](evidence/campaign-controls.svg)
- [p99 nas janelas de 30 minutos](evidence/long-window-p99.svg) e [afinidades Ryzen a carga fixa](evidence/ryzen-p5-scale-profile.svg)
- [Exploração e sustentação locais](evidence/local-sustained-compare.svg), [latência por INVITE na Lightsail](evidence/lightsail-ng-ordinal.svg) e [coortes PCMU](evidence/pcmu-load-compare.svg)

## Planejar e analisar

A partir da raiz do repositório, com Python 3.11 ou superior:

```bash
python3 lab/performance/campaign.py plan hostinger bridge-userspace concorrencia --cpus 4 --max 4000
python3 lab/performance/campaign.py plan lightsail transcoding-rc2 abba --cpus 2 --max 100 --target 50
python3 lab/performance/campaign.py assess /caminho/privado/campanha /caminho/privado/exportacao
python3 -m unittest discover -s lab/performance -v
```

`plan` gera a sequência de degraus, os tempos de medição e o teto. Se a execução for interrompida, preserve o plano e os JSON de cada tentativa em `rodadas/`. `assess --plan ARQUIVO` reavalia as evidências desde o início e sugere o próximo degrau. `--invalidate UUID` exclui a rodada da análise sem editar a evidência. Preserve a lista de invalidações com a exportação. Cada tentativa tem UUID próprio. A exportação gera JSON, CSV e um resumo de limites com três repetições independentes para as janelas longas.

O planejador trabalha offline. O executor de carga existente na Hostinger atende apenas a matriz mista descrita abaixo. A implantação de uma rampa externa certificada para os demais modos permanece pendente.

## Prova funcional Linux

Com o runtime instalado, uma raiz de evidências privada com modo 0700 e a máquina disponível, execute:

```bash
bash lab/performance/smoke.sh lightsail "$EVIDENCIAS" "$MODULOS_OPENSIPS" "$HOME/luminor-lab/aws-suite.lock"
```

Para esse passo remoto, transfira apenas o checkout revisado e execute o comando via alias SSH. O namespace usa somente loopback. A unidade transitória mantém a trava e limita duração, tarefas, memória e tamanho por arquivo. Leia `exit-status` e `smoke.json` no diretório informado, com `sudo -n` quando o SSH usa uma conta sem privilégios. O mesmo caminho se aplica a Linux com pacotes instalados nas outras máquinas, usando a trava da reserva correspondente.

## Calibração PCMA entre Hostinger e Lightsail

O executor usa os aliases SSH existentes e dois peers WireGuard com rotas `/32`. A Hostinger é o SBC e escuta o encapsulamento UDP na porta 51820. A Lightsail executa os endpoints SIPp sob a trava da fila. Ambos os processos são limitados por unidades transitórias. Use uma área de evidências privada fora da worktree.

```bash
python3 lab/performance/routed_calibration.py --caps 4 --evidencias "$EVIDENCIAS"
```

O perfil padrão de calibração usa o runtime já preparado em `/tmp/luminor-25375d0-runtime` na Hostinger e o `wg` extraído em `/tmp/luminor-routed-74656c36/tools/usr/bin/wg` nos dois hosts. Os executáveis e a configuração são conferidos por SHA-256. Se esses artefatos tiverem sido removidos, prepare a mesma versão em uma área privada. Essa calibração admite 2, 4 ou 8 CAPS por 60 segundos e uma chamada inicial. Ela guarda capturas privadas nos hosts e só publica o resumo final depois da drenagem e da limpeza confirmada. Para testar o par preparado a partir do Core fixado, passe `--sbc-runtime INDICE.json`. O índice privado contém `diretorio` e `sha256` para `bin/opensips`, `bin/rtpengine` e `opensips-example.cfg`. Preserve também o manifesto de módulos e os hashes dos pacotes.

## Calibração mista Hostinger

A suíte existente usa o lock `/run/luminor-p7-native.lock`. Os parâmetros abaixo apontam para o PostgreSQL e para as engines já extraídas. O gerador e o SBC ficam em namespaces separados do mesmo host. Reserve CPUs 0–3 e valide o manifesto dos runtimes e o SHA-256 da fixture antes da partida.

```bash
LUMINOR_MIXED_CPS=2 bash lab/run-routing-benchmark-native.sh \
  "$POSTGRES_EXTRAIDO/runtime" "$ENGINES" "$GERADOR" "$TOM_G729" "$EVIDENCIAS" 10 individual
PATH="$GERADOR/path:$PATH" python3 lab/inspect-routing-benchmark-native.py "$RODADA"
```

Os adaptadores de entrada da análise ainda precisam integrar a instrumentação de cada modo e topologia. Use os resultados funcionais publicados em `evidence/` para conferir o formato resumido e a rastreabilidade das primeiras provas.

## Rampa exploratória de concorrência

Cada chamada permanece aberta além do aquecimento, da janela central e da drenagem. O executor comprova o patamar pela interseção dos intervalos ACK → BYE nas duas pernas SIP de cada PCAP. A abertura da coorte registra CAPS oferecidos e CPS estabelecidos por captura. O verificador PCMA acompanha sequências, conteúdo de áudio, lacunas e jitter de chegada nos quatro sentidos e compara os dois hosts por fluxo. O resumo Linux usa a janela SIP local em cada captura. CPU e memória do cgroup incluem o capturador e o amostrador.

```bash
python3 lab/performance/routed_calibration.py --sbc-host hostinger --sbc-runtime "$INDICE" \
  --hold-calls 50 --caps 4 --window 60 --evidencias "$EVIDENCIAS"
python3 lab/performance/hold_series.py --sbc-runtime "$INDICE" --degraus 10 25 50 \
  --caps 4 --window 60 --evidencias "$SERIE_PRIVADA"
```

Use diretórios privados existentes para evidências. A série salva o checkpoint em `serie.json`, conserva tentativas e ignora degraus válidos após conferir o relatório e seu SHA-256. Para acrescentar uma tentativa a um degrau inválido use `--reexecutar-invalido` após diagnosticar o resultado. A série para na primeira invalidação. Uma falha de rede, de captura ou de evidência fica fora da estimativa de saturação.

Para o controle invertido, execute `routed_calibration.py --sbc-host lightsail` com o índice próprio da Lightsail, `--hold-calls 10 --caps 2 --window 30`. A Hostinger permanece como âncora WireGuard e assume os dois endpoints. As duas máquinas mantêm suas travas próprias. As capturas completas ficam sob `/var/tmp/luminor-routed-<id>` em cada host. Cada unidade tem limite de 512 MiB por arquivo de captura, 275 MiB de memória e 310 segundos de execução. Reserve ao menos 1 GiB livre por host antes de cada rodada. O TShark usa um PCAP de SIP filtrado e as engines do SBC encerram após a verificação NG, antes da análise offline.

Os degraus da série de concorrência têm duração de 30 ou 60 segundos, em Bridge Userspace com PCMA. A latência informada é INVITE → 200 observada no ponto de captura. O p99 interno e as repetições de 30 a 60 minutos continuam como critérios separados para a capacidade.

## Comparação exploratória de encaminhamento na Lightsail

Use o índice do candidato pareado da Lightsail. O executável e a configuração verificados são os mesmos nos dois modos. O ramo Kernel exige a tabela 42 livre e programa uma regra UDP restrita às portas de mídia, dentro do namespace de rede da rodada. A ausência de fallback, a remoção da tabela e a preservação dos listeners e do firewall do host integram a verificação. A coleta de `/proc/rtpengine/42/list` correlaciona as portas PCMA observadas no SBC com os contadores. Cada porta deve atingir ao menos 45 pacotes/s entre as amostras internas à janela SIP, para PCMA de 20 ms com cadência nominal de 50 pacotes/s. O gate de integridade RTP continua verificando as duas capturas.

```bash
python3 lab/performance/routed_calibration.py --sbc-host lightsail --sbc-runtime "$INDICE" \
  --forwarding kernel --hold-calls 10 --caps 2 --window 30 --evidencias "$EVIDENCIAS"
python3 lab/performance/compare_forwarding.py --sbc-runtime "$INDICE" \
  --calls 10 --caps 2 --window 30 --evidencias "$COMPARACAO_PRIVADA"
```

A sequência é Userspace → Kernel → Kernel → Userspace. O comparador para na primeira rodada inválida, preserva os quatro modos planejados, o índice das tentativas e os logs individuais em `comparacao.json` e retoma rodadas aprovadas com verificação de hash. Para iniciar outra sequência após invalidação, use um novo diretório privado. O delta agregado é publicado somente após quatro rodadas válidas. Leia a CPU do cgroup junto à CPU por processo e às métricas do guest, que incluem softirq. O amostrador consulta a tabela do módulo no modo Kernel, elevando o trabalho de coleta desse modo. Estas janelas curtas atendem à comparação exploratória.

## Prova exploratória de Bridge AUTO

Execute com o índice privado do candidato da respectiva máquina. A Lightsail prepara a regra somente no namespace e deve comprovar o encaminhamento nas portas da tabela 42. A Hostinger usa o controle sem módulo, exige seleção de tabela `-1` e comprova tráfego em ambas as direções com os contadores dos sockets UDP na janela SIP. Os dois caminhos exigem a validação dos PCAPs e o encerramento completo.

```bash
python3 lab/performance/routed_calibration.py --sbc-host lightsail --sbc-runtime "$INDICE_LIGHTSAIL" \
  --forwarding auto --hold-calls 10 --caps 2 --window 30 --evidencias "$EVIDENCIAS"
python3 lab/performance/routed_calibration.py --sbc-host hostinger --sbc-runtime "$INDICE_HOSTINGER" \
  --forwarding auto --hold-calls 10 --caps 2 --window 30 --evidencias "$EVIDENCIAS"
```

## Comparação exploratória RC.2 na Hostinger

A sequência local testa PCMA e PCMU com G.729 no mesmo RTPengine. O padrão é de dez chamadas SIPp a 5 CAPS em loopback. Use --calls e --caps para definir patamares maiores, com rampa de até três segundos para a fixture de quatro segundos. Use o índice privado da Hostinger e o pacote de entradas RC.2 verificado para a bancada. A afinidade fixa as engines nas CPUs 0–1 e SIPp e captura nas CPUs 2–3. O executor informa o diretório privado no início e preserva um checkpoint por rodada. O manifesto é gerado após a comparação do estado do host. O exportador aceita apenas séries completas e válidas.

```bash
python3 lab/performance/rc2_remote.py --runtime "$INDICE_HOSTINGER" --inputs "$RC2_PRIVADO" --series 3
python3 lab/performance/rc2_export.py "$CHECKPOINT_PRIVADO" "$MANIFESTO_RESULTADO" "$PREFIXO_EXPORTADO"
```

Para a calibração inicial selecione `--series 1`. Recupere `rodadas/comparacao.json` e `resultado.sha256` do mesmo diretório privado antes de exportar.

## Refinamento e sustentação de Bridge Userspace

Use `--window 300` ou `600` para refinamento e `1800` ou `3600` para sustentação. Janelas longas exigem o runtime pareado e Bridge Userspace. A combinação de chamadas, CAPS e duração determina o limite por arquivo e o espaço exigido nos dois hosts. O executor usa por padrão um teto de 2.304 MiB por host e uma reserva de 1 GiB além do limite da captura. A unidade verifica a disponibilidade antes de criar o namespace. Os PCAPs integrais continuam em área privada.

```bash
python3 lab/performance/hold_series.py --sbc-runtime "$INDICE_HOSTINGER" --degraus 10 \
  --caps 2 --window 1800 --evidencias "$SERIE_PRIVADA"
```

A análise PCMA verifica pacotes, tons e continuidade ao longo de múltiplas voltas da sequência RTP. O vigia remoto para a sua própria unidade quando o canal do controlador fecha durante uma rodada longa. O limite de vida do systemd continua valendo e os resultados ficam provisórios até as duas unidades confirmarem o encerramento. Para retomar um checkpoint, use o mesmo diretório, runtime e parâmetros.

## Descoberta adaptativa com gerador externo

A rampa começa qualificando UAC e UAS SIPp sem SBC em loopback isolado, a 120% do degrau proposto. Exige o patamar na captura integral, ausência de erros UDP e folga de CPU e descritores. A qualificação em loopback cobre o gerador. O túnel e a rede são verificados pela segunda captura na rodada roteada.

```bash
python3 lab/performance/stress_bridge.py --sbc hostinger --sbc-runtime "$INDICE_HOSTINGER" \
  --eixo concorrencia --inicio 50 --teto 400 --caps 10 --evidencias "$CAMPANHA_PRIVADA"
```

Os pools RTP e os limites da unidade são calculados pela carga, duração e orçamento. O gerador atual conserva a guarda por processo para os descritores de áudio. A partir de um PASS, o executor aumenta a carga por um fator configurável até o teto. Ao comprovar uma falha na saída do SBC com entrada íntegra, refina entre os degraus com janela de cinco minutos. Uma falha de rede ou captura permite uma tentativa adicional e preserva as duas evidências. A guarda de RAM considera a reserva do host e limita somente a unidade transitória. Os resultados têm escopo de descoberta até a homologação dos critérios de capacidade, incluindo p99 interno.

O executor também aceita `--rc2-codec`, `--rc2-variant` e `--rc2-inputs` em conjunto para rodadas Userspace de transcodificação roteada. A comparação entre variantes deve cruzar os hashes integrais de áudio assumindo a mesma fonte, carga e janela. Cada rodada comprova o caminho, mede as cadeias NG e ancora os primeiros 200 pacotes de saída nas referências RC.2 existentes.

## Diagnóstico Bridge local na Hostinger

O diagnóstico executa uma janela de 60 s sem depender do enlace entre as VPSs. O SBC pode usar uma ou duas vCPUs, com SIPp e captura fixados nas CPUs 2–3. As duas engines e os endpoints ficam no mesmo namespace descartável, sem rota padrão. O PCAP integral comprova as quatro pernas e o checkpoint exige drenagem NG e teardown. O cgroup compartilhado tem teto de 1 GiB e o uso de CPU inclui o gerador e a captura.

```bash
python3 lab/performance/stress_bridge.py --diagnostico-local --sbc-vcpus 1 \
  --sbc-runtime "$INDICE_HOSTINGER" --chamadas 400 --caps 80 \
  --reserve-ram-mib 1024 --evidencias "$DIAGNOSTICO_PRIVADO"
```

## Série RC.2 com gerador externo

Use um diretório privado por ABBA. Cada rodada passa pelo executor roteado, pelas travas das duas máquinas, pela validação de mídia e pela confirmação de teardown. A retomada relê as evidências de rodadas fechadas. Uma invalidação impede a publicação do comparativo e preserva os logs. O modo --counts-only do validador pode identificar déficits nas capturas de uma rodada reprovada sem reclassificá-la como válida.

```bash
python3 lab/performance/rc2_routed_series.py --runtime "$INDICE_HOSTINGER" \
  --inputs "$RC2_PRIVADO" --codec PCMA --calls 10 --caps 2 --window 60 \
  --evidencias "$ABBA_PRIVADO"
```

## Diagnóstico Bridge local no Ryzen com Docker/WSL2

Use a imagem local luminor-sbc-lab:candidate-20261129 e o volume luminor-ngfix-assets somente para leitura. A prova usa o runtime legado com binários verificados pelo executor. O SBC usa as CPUs 16 e 18. O SIPp e a captura usam 20 e 22. Antes do teste, confira se os contêineres do soak terminaram e se as CPUs escolhidas estão disponíveis. O contêiner admite apenas loopback sem rota padrão, limita RAM e PIDs, e usa uma trava em volume Linux. Guarde o PCAP e os logs no contêiner encerrado ou copie para o armazenamento privado antes de removê-lo.

```bash
git archive --format=tar --output="$BUNDLE/scripts.tar" HEAD \
  lab/performance lab/rtpengine_ng.py lab/sipp/p0-uac.xml lab/sipp/p0-uas.xml
cp lab/performance/{ryzen_bridge,routed_sbc,routed_hold}.sh "$BUNDLE"
docker volume create --label luminor.scope=performance-lab luminor-benchmark-ryzen-lock
docker run --name "$CONTAINER_EXCLUSIVO" --pull never --network none \
  --cpuset-cpus 16,18,20,22 --memory 1g --pids-limit 512 --cap-drop ALL \
  --cap-add NET_ADMIN --cap-add NET_RAW --cap-add SETUID --cap-add SETGID \
  --cap-add CHOWN --cap-add KILL --cap-add DAC_OVERRIDE --security-opt no-new-privileges \
  --env LUMINOR_PERF_CONTAINER=1 \
  --mount type=volume,src=luminor-ngfix-assets,dst=/runtime,readonly \
  --mount type=volume,src=luminor-benchmark-ryzen-lock,dst=/reservation \
  --mount "type=bind,src=$BUNDLE,dst=/bundle,readonly" \
  --entrypoint /usr/bin/timeout luminor-sbc-lab:candidate-20261129 \
  --signal=TERM --kill-after=12s 210s /bin/bash /bundle/ryzen_bridge.sh 400 80
```

Acima de 496 chamadas no Ryzen, a própria prova verifica o SHA-256 do SIPp 3.7.3 do contêiner e amostra os dois processos desde o aquecimento até a drenagem. A guarda de desenho é um descritor por diálogo mais 32 de folga no cenário PCMA/UDP IPv4, com teto de 1.024 no SIPp e dimensionamento separado do relay. O orçamento conta registros Ethernet e o launcher limita o tamanho de cada arquivo. Use 2 GiB de RAM nesse diagnóstico. O terceiro argumento do launcher escolhe o pool SHM de 32 ou 64 MiB, e o quarto escolhe 60 ou 300 segundos. A janela de 300 s exige prazo de contêiner maior e reserva de disco de 2 GiB além da captura. [Alocação de sockets no SIPp 3.7.3](https://github.com/SIPp/sipp/blob/v3.7.3/src/rtpstream.cpp#L1698-L1763)

O modo opcional LUMINOR_PERF_CAPTURE_SINK=1 grava todos os bytes do PCAP. O gravador sincroniza lotes de até 64 MiB em thread separada e libera o cache das regiões já gravadas, com até oito lotes pendentes. O controle direto de gerador seleciona generator no quinto argumento. Um exemplo de qualificação usa ryzen_bridge.sh 960 192 64 60 generator. Para a rodada com SBC, o quinto argumento é bridge ou pode ser omitido. Use prazo de 900 s para o refinamento com janela de 300 s e preserve a captura e os logs no contêiner encerrado.

O modo LUMINOR_PERF_SAMPLE_WORKERS=1 registra uso de CPU por TID das duas engines no contêiner. O resumo identifica a cobertura e as CPUs observadas de cada thread. A escolha LUMINOR_PERF_RYZEN_SBC_CPUS aceita 16, 16,18 ou 16,18,24,26. SIPp e captura continuam nas CPUs 20 e 22. Inclua todas as CPUs escolhidas no argumento --cpuset-cpus. Registre a afinidade efetiva antes de comparar cargas.

O diagnóstico Ryzen aceita de dois a oito pares SIPp com `LUMINOR_PERF_RYZEN_PARTITIONS`. Chamadas e CAPS são divididos igualmente. Cada par usa uma porta SIP a partir de 5060 e faixas RTP e RTCP próprias por IP. No Bridge, o perfil descartável aceita somente a origem do laboratório, transporte UDP, portas previstas e destino 7000 no UAS do mesmo par. O perfil do runtime é verificado por hash antes de gerar a configuração de ensaio. A prova analisa cada diálogo, exige a interseção dos patamares e confere cada associação RTP contra o SDP do respectivo par.

Para reproduzir o controle direto a 1.152 chamadas e 232 CAPS, inclua as CPUs 24 e 26 em `--cpuset-cpus`, passe `LUMINOR_PERF_RYZEN_GENERATOR_CPUS=20,22,24,26`, `LUMINOR_PERF_RYZEN_PARTITIONS=2` e `LUMINOR_PERF_RYZEN_CAPTURE_MAX_MIB=6144`, e use `ryzen_bridge.sh 1152 232 64 60 generator`. Use o gravador assíncrono e `LUMINOR_PERF_RYZEN_CAPTURE_KIB=131072`. O plano confere o espaço necessário com a reserva de 2 GiB antes de iniciar e os quatro SIPp mantêm o teto individual de 1.024 descritores. [Resultado do controle](evidence/ryzen-generator-1152.json)

O Bridge particionado admite pools de SHM de 64, 96 ou 128 MiB. Para exercitar a fila ampliada do gravador, use LUMINOR_PERF_RYZEN_CAPTURE_QUEUE_BATCHES=16 com LUMINOR_PERF_CAPTURE_SINK=1 e cgroup de pelo menos 3 GiB. O executor consulta o menor limite visível na árvore de cgroups e registra esse valor e o maior tempo de espera da fila. Mantenha a duração externa do contêiner suficiente para drenar o gravador e verificar o PCAP após o patamar. As opções ampliadas devem ser registradas como nova condição de ensaio.

Quando a sincronização de disco limitar a captura, o Ryzen particionado aceita LUMINOR_PERF_RYZEN_CAPTURE_RAM=1 em conjunto com tmpfs privado montado em /capture-ram no contêiner. Desative o gravador durante a captura. A guarda confere o limite efetivo do cgroup, a RAM livre, o espaço livre no tmpfs e a reserva de disco. Após encerrar a captura e a telemetria da janela, o executor persiste o PCAP em lotes, compara todos os bytes com o temporário, sincroniza a publicação e prossegue com as mesmas verificações SIP, SDP e RTP. O patamar de 1.600/320 usa tmpfs de 7 GiB, limite do contêiner de 10 GiB e prazo externo de 900 s.

A opção --local de rc2_routed_series.py executa a série ABBA na Hostinger com runtime pareado e namespace privado em loopback. O SBC usa CPUs 0 e 1, e o SIPp e a captura usam 2 e 3. A prova registra um PCAP Ethernet das quatro pernas, áudio decodificado, identidade do ELF, contadores NG e estado de rede antes e depois. Para exportar a série local com rc2_routed_export.py, informe --local e os quatro diretórios de tentativa na ordem ABBA.

Para comparar duas e quatro CPUs no Bridge particionado, LUMINOR_PERF_RYZEN_SBC_CPUS=16,18,28,30 amplia somente a afinidade do SBC. Mantenha LUMINOR_PERF_RYZEN_GENERATOR_CPUS=20,22,24,26 e inclua as oito CPUs em --cpuset-cpus. Verifique a topologia SMT registrada e preserve a mesma carga, a duração e a captura nas rodadas comparadas.

O Bridge particionado inclui a porta UDP NG na captura de controle e registra as latências internas, separadas do tempo INVITE → 200 OK. O relatório indica se o p99 de travessia ficou dentro da meta de 5 ms. A configuração LUMINOR_PERF_RYZEN_GENERATOR_CPUS=12,14,20,22,24,26 reserva seis CPUs para o gerador e exige cpuset sem sobreposição com o SBC.

O diagnóstico local Kernel na Lightsail requer o módulo já disponível, a tabela 42 livre, um runtime pareado e a reserva exclusiva da VM. A topologia limita o SBC à vCPU 0 e o SIPp e a captura à vCPU 1. O controle comprova as portas Kernel negociadas e compara a rede e o firewall antes e depois. Use um diretório privado já criado para as evidências.

```bash
python3 lab/performance/stress_bridge.py --sbc lightsail --diagnostico-local \
  --sbc-vcpus 1 --forwarding kernel --chamadas 36 --caps 8 \
  --sbc-runtime "$INDICE_LIGHTSAIL" --evidencias "$EVIDENCIAS_PRIVADAS"
```

A sonda de pass-through PCMU usa um runtime pareado e uma raiz privada existente com modo 0700 na Lightsail. O launcher valida o codec, o payload e o áudio das duas saídas, testa a drenagem e adquire a trava da VM.

```bash
bash lab/performance/pcmu_passthrough.sh "$EVIDENCIAS_PRIVADAS" "$INDICE_LIGHTSAIL"
```

Para a sonda G.729, gere as duas fixtures em uma área privada com uma das bibliotecas RC.2 já verificadas. O comando a seguir prepara os tons de quatro segundos e seu manifesto. O launcher confere o manifesto, os hashes dos tons e a identidade da biblioteca usada na geração.

```bash
python3 lab/performance/make_g729_tones.py "$LIB_G729_VERIFICADA" "$FIXTURES_NOVAS"
bash lab/performance/pcmu_passthrough.sh "$EVIDENCIAS_PRIVADAS" "$INDICE_LIGHTSAIL" \
  --g729-fixtures "$FIXTURES_NOVAS"
```

Para G.722, o launcher gera as duas fontes localmente com o FFmpeg. Use `bash lab/performance/pcmu_passthrough.sh "$EVIDENCIAS_PRIVADAS" "$INDICE_LIGHTSAIL" --g722`.

O diagnóstico Bridge local aceita `--janela-local` para selecionar uma das janelas previstas em `hold_plan.py`. O padrão é 60 s. Cada janela usa o mesmo dimensionamento de captura, RAM, disco, descritores e tempo de execução.

A sonda Opus usa o SIPp compilado com suporte ao replay PCAP, o text2pcap e a biblioteca libopus disponíveis no host. Execute `bash lab/performance/pcmu_passthrough.sh "$EVIDENCIAS_PRIVADAS" "$INDICE_LIGHTSAIL" --opus`. O relatório inclui o estado NG durante a janela comum de mídia e depois do BYE.

O diagnóstico RC.2 Ryzen reutiliza o runtime pareado e as fixtures RC.2 verificadas. Monte o checkout em `/suite:ro` e o conjunto privado em `/bundle:ro` com `paired-runtime.tar.gz`, `archive-sha256.txt`, `runtime-sha256sums.txt`, `runtime-index.json` e `inputs.tar.gz`. Grave os manifestos de texto com final de linha LF. Preserve a trava Linux em `/reservation` e as evidências em `/evidence`.

Crie o contêiner com `--network none --cgroupns private --cpuset-cpus 16,18,20,22 --memory 1g --memory-swap 1g --pids-limit 512`. Preserve o namespace PID padrão e as permissões mínimas do diagnóstico Ryzen. Verifique os modos com `docker inspect` antes de iniciar. Use um prazo externo e chame `bash /suite/lab/performance/rc2_ryzen.sh 1 10 5` para um ABBA por codec a 10 chamadas e 5 CAPS. [Referência do Docker](https://docs.docker.com/reference/cli/docker/container/run/#pid-settings---pid)

O executor misto nativo aceita as variáveis `LUMINOR_MIXED_BRIDGE_CPS` e `LUMINOR_MIXED_TRANSCODE_CPS` juntas. Use 8 e 2 para o perfil A, 2 e 8 para B, e 5 e 5 para C. Em um bloco de 10 s a oferta total é de 100 chamadas. O último argumento `individual` executa um bloco. Para comparar variantes EVI, use a mesma combinação das taxas em toda a série.

O perfil misto de mídia longa usa `LUMINOR_MIXED_MEDIA_SECONDS=30` ou `60` junto às taxas por classe. Um piloto usa 1 CAPS de Bridge e 1 CAPS de transcoding por 10 s de oferta no modo `individual`. O executor dimensiona os prazos pela duração de mídia e confere a sequência RTP por fluxo.

Para repetir o ABBA de Bridge local, execute quatro diagnósticos Lightsail de mesma duração e carga, com `--forwarding userspace`, `kernel`, `kernel`, `userspace`, usando um diretório privado por rodada. Compare o uso amostrado da vCPU do SBC, o processo RTPengine, a latência interna e a continuidade de áudio. Preserve cada captura com seu SHA-256 e mantenha a ordem se houver tentativa recusada antes da carga. [Série a 36/8](evidence/bridge-kernel-userspace-lightsail-local-abba.json)

## Contact Center intercalado na Lightsail

No checkout revisado e privado da Lightsail, use o índice validado do candidato fixado. O namespace da prova permite somente loopback. A unidade transitória mantém a fila exclusiva, e a saída conserva PCAP, hash do perfil, drenagem NG e snapshots do host.

```bash
umask 077
PROVA=$(mktemp -d "$HOME/luminor-lab/contact-center.XXXXXXXX")
git archive HEAD engines/opensips lab | tar -x -C "$PROVA"
PYTHONPATH=lab/performance python3 -B -c '
from pathlib import Path
import sys
from routed_calibration import runtime_index
sys.stdout.buffer.write(runtime_index(Path(sys.argv[1])))
' "$INDICE_LIGHTSAIL" > "$PROVA/runtime.index"
sudo -n systemd-run --wait --pipe --collect \
  -p RuntimeMaxSec=90s -p TimeoutStopSec=10s -p KillMode=control-group \
  -p TasksMax=96 -p MemoryMax=275M -p LimitFSIZE=32M -p UMask=0077 \
  flock -w 15 -E75 "$HOME/luminor-lab/aws-suite.lock" /bin/bash \
  "$PROVA/lab/performance/contact_center_lightsail.sh" "$PROVA"
```

Confira `exit-status`, `proof.sha256` e `contact-center.json` na área privada. A sonda executa quatro fluxos intercalados por bloco. O relatório funcional usa três blocos e não mede o limite de taxa do perfil E. [Prova](evidence/contact-center-lightsail.json)

## Escala Ryzen com gerador fixo

No contêiner isolado do diagnóstico PCMA particionado, o perfil `generator-p5` reserva `24,26,28,30` ao gerador e aceita o ramo `generator` por 60 s com 64 MiB de SHM. Qualifique a oferta de gerador acima da carga do SBC, com as mesmas CPUs e o mesmo SIPp e captura. Nos perfis Bridge abaixo, mantenha o mesmo número de pares, carga e duração. O runner valida o cpuset efetivo e registra os grupos SMT do guest.

| `LUMINOR_PERF_RYZEN_CPU_PROFILE` | `--cpuset-cpus` do contêiner |
| --- | --- |
| `4c-4t` | `0,2,4,6,24,26,28,30` |
| `8c-8t` | `0,2,4,6,8,10,12,14,24,26,28,30` |
| `12c-12t` | `0,2,4,6,8,10,12,14,16,18,20,22,24,26,28,30` |
| `4c-8t` | `0-7,24,26,28,30` |
| `8c-16t` | `0-15,24,26,28,30` |
| `12c-24t` | `0-24,26,28,30` |

A prova fica em `affinity-topology.json`. A comparação descreve os grupos do guest WSL2. A medição física por CCD exige o mapa do host, e o caso de 32 threads no SBC exige um gerador externo qualificado.

## Coortes exploratórias PCMU

Dentro do namespace local descartável, com o índice pareado e o pacote de entradas RC.2 verificado já extraído, execute uma coorte por diretório privado novo. Na Lightsail, use `--lightsail-local` para reservar uma vCPU de cada lado. O ensaio confirma duas pernas SIP, SDP por diálogo, áudio PCMU íntegro nas quatro direções, ausência de transcoders com mídia ativa, drenagem e p99 interno.

```bash
python3 -B lab/performance/pcmu_load.py --runtime "$INDICE" --inputs "$ENTRADAS_RC2_EXTRAIDAS" --evidencias "$EVIDENCIAS_NOVAS" --chamadas 10
```

As chamadas têm quatro segundos de mídia, com a mesma quantidade de CAPS configurados na abertura da coorte. [Evidências](evidence/pcmu-load-hostinger.json) Para G.722, G.729 ou Opus, acrescente `--codec G722`, `--codec G729` ou `--codec OPUS`. No launcher Docker Ryzen, use `g722`, `g729` ou `opus` no quarto argumento. O teste valida a fonte por áudio decodificado e associa o PT negociado aos fluxos de cada diálogo. [Prova](evidence/g722-load-ryzen-p99-refinement.json)

Para medir as rajadas de 500 ms na mesma unidade, acrescente `--setenv=LUMINOR_CONTACT_CENTER_PERIODO_MS=500` aos argumentos de `systemd-run`. A sonda agenda 20 blocos de quatro tentativas em 10 s e registra taxa oferecida e CPS de estabelecimento separadamente. A opção `750` agenda 14 blocos em 10,5 s. [Provas](evidence/contact-center-paced-lightsail.json)

O executor misto nativo também aceita `LUMINOR_MIXED_CDR_FORMAT=v1` ou `v2` para uma execução completa. Para ativar o Ladder no perfil Standard, use `LUMINOR_MIXED_SIP_TRACE_COLLECTOR` com o caminho absoluto do binário verificado no diretório privado. Compare as variantes com a mesma carga e o mesmo modo EVI.

No diagnóstico local PCMA Userspace da Lightsail, `stress_bridge.py --diagnostico-local --sbc lightsail --forwarding userspace --aquecimento` valida uma chamada anterior no mesmo SBC. A coorte principal começa após a drenagem dessa sessão e mantém o cálculo de p99. O relatório preserva a prova em `aquecimento`. [Provas por INVITE](evidence/lightsail-bridge-warm-control.json)

O launcher Ryzen aceita o modo opcional `pcmu` com uma série e CAPS iguais ao total de chamadas, de 2 a 150. Reutilize as reservas do RC.2 e os mounts privados. O comando `bash /suite/lab/performance/rc2_ryzen.sh 1 150 150 pcmu` produz uma coorte PCMU de quatro segundos por fluxo. A prova confere os dois SDP, a fonte de mídia nas quatro pernas, zero transcoders na janela e drenagem ao final. [Resultados](evidence/pcmu-load-ryzen.json)

### Discovery com gzip

Na Lightsail use o perfil local Bridge PCMA Kernel quando precisar de evidência integral com menor ocupação de disco. Prepare a pasta privada e o índice de runtime como no diagnóstico Kernel padrão. O exemplo mantém a reserva de 1 GiB, reserva mais 32 MiB para a extração SIP/NG e usa um teto físico de 640 MiB para o PCAP compactado.

```bash
python -B lab/performance/stress_bridge.py --diagnostico-local --sbc lightsail \
  --forwarding kernel --chamadas 125 --caps 25 --janela-local 300 \
  --sbc-runtime "$INDICE_RUNTIME" --evidencias "$EVIDENCIAS_PRIVADAS" \
  --captura-compacta --teto-compactado-mib 640
```

A prova expõe o tamanho e o SHA-256 do arquivo compactado e do PCAP descompactado. O diagnóstico mantém as verificações SIP, RTP, Kernel, drenagem NG e a meta de p99 interno. Os demais modos de carga continuam com seus perfis de captura já validados.

### Prova operacional do Console na bancada nativa

O executor nativo aceita os assets estáticos do Core fixado através de `LUMINOR_MIXED_OPERATIONS_WEB_ROOT`, junto do pacote de API e CLI indicado em `LUMINOR_MIXED_OPERATIONS_BIN_DIR`. A opção `LUMINOR_MIXED_OPERATIONS_BROWSER=1` abre somente `state/operator/console.sock` no diretório privado do bloco e espera a prova de navegador via arquivos de controle. Use a porta local de um túnel SSH ligado a esse socket e um navegador descartável com `check-console-operations.cjs`. A senha de teste passa uma vez pelo FIFO `browser-password.fifo`. O navegador indica prontidão, consulta o Call Intelligence durante a carga e confirma o logout. Os marcadores `browser.ready` e `browser-result.json` sincronizam o início da oferta e a verificação final. [Prova do Console](evidence/observability-browser-hostinger.json)

O perfil F usa o binário fixado indicado por `LUMINOR_MIXED_HEALTH_AGENT`, junto da API, CLI e métricas SIP nativas. O executor cria unidades distintas para as engines e associa o Node Agent a elas dentro do namespace privado. O teste exige uma observação nova enquanto houver sessões NG e verifica o esvaziamento do slice temporário no encerramento. [Prova completa](evidence/observability-full-profile-hostinger.json)

Para medir o custo incremental do Health na mesma topologia, use `LUMINOR_MIXED_HEALTH_ABBA=1`, `LUMINOR_MIXED_PACKET_CAPTURE=sip-media,sip-media,sip-media,sip-media` e os quatro argumentos `individual individual individual individual`. Mantenha a API e CLI habilitadas e deixe a opção de navegador desativada nessa série. O verificador `export_health_abba.py DIRETÓRIO_DA_RODADA` confere as quatro qualificações, os hashes do runtime e a mudança esperada do Node Agent antes de publicar as diferenças.

Para o refinamento do Perfil F por 300 s a 22 CAPS, use 11 CAPS por classe e `LUMINOR_MIXED_PACKET_CAPTURE_MIB=768` com `sip-media`. O orçamento da bancada reserva separadamente o PCAP de qualificação e o PCAP operacional. Acima de 2.400 chamadas por bloco, o executor exige 6 GiB de RAM disponível na partida, limita o verificador e o gerador a 2 GiB cada e acrescenta 120 s ao prazo de drenagem e análise. Acima de 9.000 chamadas ou em janelas superiores a 300 s dentro do perfil estendido, o verificador recebe 2,5 GiB e a reserva de partida passa a 7 GiB. O gerador mantém 2 GiB. A bancada admite 5.100 chamadas por classe, com portas de origem dimensionadas por IP. As engines e o Node Agent mantêm suas unidades separadas. A validação mantém as portas planejadas por endereço, o hash de cada captura e a prova de mídia e CDR. [Rodada medida](evidence/observability-full-profile-22-caps-300s-hostinger.json)

O pass-through Opus usa reprodução da fixture PCAP e a palavra-chave `[auto_media_port]` para portas por chamada. O perfil validou RTP a 48 kHz, PT96 e payloads de 80 bytes. [Documentação SIPp sobre portas de mídia](https://sipp.readthedocs.io/en/v3.6.1/scenarios/keywords.html) · [Prova](evidence/opus-load-ryzen-p99-refinement.json)

## Coortes nativas de curta duração

O launcher `native_cohort.sh` executa pass-through, Standard PCMA ↔ PCMU/G.722/Opus e RC.2 unidirecional no runtime pareado. A revisão da suite precisa estar em uma raiz privada com permissão 0700, contendo `lab`, `engines` e um diretório `evidence` também privado. Use `/var/tmp/luminor-perf-cohort.XXXXXXXX` na Hostinger ou `~/luminor-lab/rc2-passload.XXXXXXXX` na Lightsail, criados por `mktemp -d`.

```bash
bash "$raiz/lab/performance/native_cohort.sh" hostinger \
  "$indice_runtime" "$inputs" "$raiz/evidence/g722-14" g722 14
```

Perfis aceitos incluem `pcmu`, `g722`, `g729`, `opus`, `standard-pcmu`, `standard-g722`, `standard-opus`, `direction-(pcma|pcmu)-(encoder|decoder)-(reference|optimized)`, `tcp-pcma`, `tls-pcma` e `sdes-ingress`, `sdes-egress`, `sdes-both`. O teto nativo convencional do pass-through é 150 chamadas. Na Hostinger a unidade transitória pode expandir até 496 (PCMU, G.722 e G.729) ou 176 (Opus), quando comprovar RAM efetiva de 768–1.024 MiB, pids.max entre 256 e 512, limite de captura calculado e reservas de 1 GiB de RAM e 2 GiB de disco. O teto Standard é 50 na Lightsail e 150 no Ryzen e na Hostinger quando as guardas correspondentes forem verificadas; o direcional é 25. Esses valores são guardas da bancada. As coortes têm quatro segundos de mídia.

Na Hostinger, o launcher utiliza as ferramentas privadas da bancada SIPp 3.7.7. Para os perfis Opus dessa máquina, prepare `tools/bin/text2pcap` (Wireshark 4.4.19, pacote Debian 4.4.19-0+deb13u1, SHA-256 `02e998bdafce3f031c9467344603cd9406f4148fb7337ede8593df17a840940b`) e `tools/lib/libopus.so.0` (libopus0 1.5.2-2, SHA-256 `621e97f23655dbf2727873b7717e3b65ae8c734f84a0848f88c21edb95202357`) na raiz privada. O executável `tools/path/text2pcap` chama a primeira ferramenta com as bibliotecas privadas já preparadas do TShark. Os arquivos de copyright Debian de ambos os pacotes foram retidos com a bancada, preservando os avisos GPL e BSD e as licenças de terceiros. Nenhum pacote de sistema foi instalado nesta etapa.

A unidade transitória mantém as travas até a saída, limita recursos, cria o namespace de rede descartável e confere o snapshot após a carga. Preserve o PCAP e o relatório com seus SHA-256, `exit-status`, `memory.events`, `pids.events` e snapshots. A ausência da prova ou evento OOM/PID torna a rodada inválida. A meta de p99 é avaliada separadamente da integridade de mídia e a capacidade sustentada exige as janelas longas definidas na metodologia.

### Janela prolongada do Perfil F

Use 1.800 s com as taxas explícitas de 2 CAPS de Bridge e 2 CAPS de Transcoding, perfis nativos de métrica, CDR v2, SIP Ladder, Health, API/CLI e captura operacional `sip-media`, com navegador ativo. O limite planejado de 3.600 chamadas por classe cabe no teto de 5.100. A unidade externa deve preservar o watchdog de até 2.400 s, o handoff privado do navegador em 45 s e a janela de navegador/túnel de pelo menos 1.900 s após a prontidão. O JSON da fixture `check-console-operations.cjs` recebe `base`, `password`, `executablePath` e `workloadSeconds: 1800` pela entrada padrão; o segredo continua restrito ao handoff privado por FIFO. A prova exige cinco consultas iniciais e consultas periódicas até 1.740 s, 34 amostras relativas a `BROWSER_READY`, horizonte real de pesquisa de 40 minutos, HTTP 200 e logout 204. Janelas de até 300 s usam a prova anterior de cinco consultas. O verificador rejeita prova ausente ou atraso superior a 15 s nos alvos periódicos.

### Transportes protegidos e AUTO

As coortes TLS/SDES nativas têm teto de 25 chamadas, quatro segundos de mídia, PKI efêmera no RuntimeDirectory e capturas privadas. Para SDES Hostinger, prepare em `sdes-wheels/` as três wheels públicas registradas em [transport-sdes-hostinger-dec20.json](evidence/transport-sdes-hostinger-dec20.json), com SHA-256 e versões pinadas; o launcher extrai as dependências em cada rodada privada com Python 3.13. No Ryzen, use o mount `/wheels:ro` com CFFI 1.17.1 para Python 3.12, pycparser 2.22 e pylibsrtp 0.12.0, todos verificados pelo launcher e instalados em diretório temporário do contêiner junto de `/run` em tmpfs. A captura SDES pode conter material efêmero de sinalização e permanece na bancada.

O Docker Ryzen aceita `auto-pcma` para 1–10 chamadas e série única. Monte também `installer/rtpengine-runtime.py` e `lab/performance/routed_auto.py` pinados da revisão na suite, além das fixtures TCP. O resultado exige que a política AUTO normal constate a ausência do módulo, comprove o PID e binário efetivos, registre tabela -1 e preserve SIP/RTP/NG. [Prova AUTO](evidence/bridge-auto-ryzen-pareado-dec20.json). Para a sonda SIP Only Hostinger, use a raiz privada `/var/tmp/luminor-perf-cohort.<id>` com modo 0700, dependências `sip_cancel.py` e `rtpengine_ng.py`, índice pareado e o terceiro argumento `hostinger` de `sip_only_probe.sh`. [Prova SIP Only](evidence/sip-only-hostinger-pareado.json).
