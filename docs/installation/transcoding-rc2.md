# Transcoding Engine RC.2 no laboratório

## Verificação do artefato

Use a [release privada v1.0.0-rc.2](https://github.com/rafaelvalquer/Luminor_Transcoding_Lab/releases/tag/v1.0.0-rc.2). A API autenticada confirmou a release `473687981`, marcada como pré-release, e a tag apontou para `3161bd6052fb5babdaa524b3e787462204447393`. Guarde o tarball, seu `SHA256SUMS` externo e as evidências em área privada excluída do Git. A distribuição é interna e o manifesto tem `external_distribution_authorized=false`.

Em Linux com Python 3 e binutils, execute:

```bash
python3 installer/verify-transcoding-rc2.py \
  /private/luminor-transcoding-engine-1.0.0-rc.2-linux-x86-64-internal.tar.gz \
  /private/SHA256SUMS
```

O tarball conferiu com o digest do asset autenticado e com a soma externa. O verificador confirmou o inventário dos dois prefixos, o manifesto, o SBOM CycloneDX 1.5, os arquivos de licença, os checksums das bibliotecas estáticas e os dois links `libbcg729.so → libbcg729.so.0`. Os dois ELFs são x86-64, têm SONAME `libbcg729.so.0`, dependem de `libc.so.6` e requerem `GLIBC_2.2.5` em suas tabelas de símbolos. A troca de um byte no tarball e a lista de somas externa inválida foram recusadas em Debian 13.7 com binutils 2.44.

| Arquivo | SHA-256 |
| --- | --- |
| Tarball interno | `63792ebdd7a6df3b4a11950c7d03f15eba1016529cc35256ed5a72769f104f50` |
| `reference/lib/libbcg729.so.0` | `d710246a5350d00055d171c01b7446c2151b074d24f85cb87d0082fa3de08d8d` |
| `optimized/lib/libbcg729.so.0` | `0e681d9805e787a8976a9b655225dad75c410800b07ee747fdb1ef0e9db4b33b` |

O upstream Belledonne Communications aponta a tag `1.1.1` para `faaa895862165acde6df8add722ba4f85a25007d`, presente no manifesto das duas variantes junto do backport `53d06732711b8b03d292a4218c9570ec464cb751`. As variantes exportam as sete funções da biblioteca Debian `1.1.1-3+deb13u1` instalada na bancada. A correspondência de símbolos comprova compatibilidade estática de ABI para esse conjunto. A equivalência de áudio e a qualificação comercial da Reference aguardam comparação funcional no SBC.

## Prova local de dois processos

Execute apenas em namespace descartável com loopback ativo, sem rede externa e com `/tmp` executável em tmpfs. O tmpfs fornece dispositivo e inode comparáveis ao cruzar `/proc/PID/maps` com o arquivo aberto. No overlay da bancada, o número do dispositivo divergiu e a verificação recusou a identidade.

```bash
docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges \
  --tmpfs /tmp:rw,exec,nosuid,nodev,mode=1777,size=32m \
  -e PYTHONDONTWRITEBYTECODE=1 -v "$PWD:/src:ro" -v "$RC2_ASSETS:/private:ro" \
  --entrypoint python3 luminor-sbc-lab:candidate-20261129 \
  /src/lab/verify-rc2-dual-rtpengine.py \
  /private/luminor-transcoding-engine-1.0.0-rc.2-linux-x86-64-internal.tar.gz \
  /private/SHA256SUMS
```

Em duas execuções, RTPengine 12.5.1.31-1 com glibc 2.41 abriu NG em `127.0.0.1:22230` para Reference e `127.0.0.1:22231` para Optimized. As ofertas G.729 alocaram nas faixas 30000–30099 e 30100–30199, respectivamente. Cada processo exibiu no mapa somente seu ELF e o SHA-256 medido coincidiu com a tabela. A consulta da sessão cruzada falhou e ambos os processos ficaram sem sessões após DELETE. Os três testes existentes de decisão de encaminhamento passaram.

Evidências locais em `.worktrees/rc2-private-artifact` nesta bancada:

| Registro | SHA-256 |
| --- | --- |
| `artifact-verification.json` | `43f2a17bbb434875a9520363964fa320e1b4c87924f989114c579e86a0629719` |
| `dual-rtpengine.json` | `01dbdd938ec24265c67ce85fcae26910b10f889d36abf18407c02a288bd29c22` |
| `dual-rtpengine-repeat.json` | `a1616f44f67a2f32be376b1f650887ce010c648f148fad298e17f0568bdd028d` |

## Instalação versionada

Em Debian 13 amd64, use a mesma entrada autenticada com `--install`. Execute a operação com privilégio administrativo. O instalador publica a versão em `/opt/luminor/transcoding-engine/1.0.0-rc.2` e imprime o caminho e se a execução criou a versão.

```bash
sudo python3 installer/verify-transcoding-rc2.py --install \
  /private/luminor-transcoding-engine-1.0.0-rc.2-linux-x86-64-internal.tar.gz \
  /private/SHA256SUMS
```

A instalação usa os mesmos bytes da verificação, prepara a árvore no mesmo filesystem e publica por renomeação com bloqueio entre instaladores. Os diretórios da versão ficam em modo `0555`, os arquivos em `0444` e todos os componentes pertencem a root. Cada prefixo preserva seu link local. O manifesto, o SBOM, as licenças, `SHA256SUMS` e `SHA256SUMS.release` ficam junto da versão. A reexecução confere a árvore existente e recusa divergências. A ativação é uma etapa operacional independente.

Em duas execuções concorrentes seguidas de uma reexecução sob `umask 077` no Debian 13.7, houve exatamente uma publicação. Controles recusaram alteração de modo de arquivo, link para a biblioteca do sistema e pai sem travessia ou com escrita pública. As somas internas da versão instalada passaram com `sha256sum -c`. A prova em `/opt` via `lab/verify-rc2-dual-rtpengine.py --installed` rodou com UID/GID 65534, confirmou os hashes dos ELFs mapeados e encerrou sem sessões NG residuais. O registro privado `install-dual-rtpengine.json` tem SHA-256 `1d3e3750ec1d436dee49fae26a08073d9c93af0fd3ddd3a17a659800ca03dfd5`. A auditoria independente levou à sincronização dos ancestrais e à correção de suas permissões sob umask restritivo.

## Unidades RTPengine opt-in

O pacote de configuração inclui o template `luminor-sbc-media-rc2@.service` e os exemplos `rtpengine-rc2-reference.conf` e `rtpengine-rc2-optimized.conf`. Os exemplos usam loopback e ficam no diretório de exemplos do pacote. A ativação exige a instalação interna do prefixo e o arquivo da instância em `/etc/luminor/sbc`. A unidade legada continua disponível e o pacote de configuração distribui somente unidades, ferramentas e exemplos.

| Instância | NG em loopback | Portas RTP | Tabela kernel | Chain nftables |
| --- | --- | --- | --- | --- |
| Reference | 22230 | 30000–30099 | 43 | `luminor_rc2_reference` |
| Optimized | 22231 | 30100–30199 | 44 | `luminor_rc2_optimized` |

Cada lançamento recebe opções explícitas derivadas da configuração validada. O launcher confere o SHA-256 e a hierarquia de diretórios do ELF e passa seu caminho absoluto somente ao daemon, após retirar capabilities do ambiente de execução. A saúde da unidade exige o ELF esperado em `/proc/MainPID/maps`, a propriedade do socket NG pelo PID e resposta ao ping. Cada instância tem seu próprio usuário dinâmico e mantém `NoNewPrivileges`. Em `AUTO` ou `KERNEL`, o operador informa a tabela e a chain da instância por `LUMINOR_MEDIA_KERNEL_TABLE` e `LUMINOR_MEDIA_NFT_CHAIN`. O launcher verifica a regra existente. O padrão dos exemplos é USERSPACE.

### Prova systemd na Lightsail

Em 08/12/2026, `lab/verify-rc2-systemd.sh` usou o pacote `0.1.0~rc2unit` com SHA-256 `d013bed63a904e1d6f34f98f629c15e364b904266211ab48e742b365094b34a8`. A suíte adquiriu a fila exclusiva, verificou a transferência e isolou o ensaio em um namespace sem rota padrão. O systemd 257 subiu os daemons com UIDs distintos, 64274 e 64881. As sondas verificaram os hashes da tabela do artefato. Parar cada serviço derrubou somente seu NG, e o restart de Optimized produziu um MainPID novo. A limpeza removeu o namespace, as unidades temporárias e os prefixos montados. Rotas, interfaces, listeners e firewall conferiram antes e depois. O console Alpha respondeu HTTP 200.

A primeira tentativa falhou porque `/run` é montado com `noexec` na VM. O ensaio passou a criar a árvore descartável em `/var/opt`. A comparação de rotas IPv6 ignora a contagem regressiva de expiração. A primeira execução bem-sucedida mostrou o mesmo UID padrão do template nas duas unidades. O pacote final atribui um nome de usuário distinto por instância, e a suíte exige UIDs distintos enquanto ambas estão ativas.

O registro privado `~/luminor-lab/packages/rc2-systemd.Mm7MHr/rc2-systemd-final.log` tem SHA-256 `fde659c16488b535903d836fbf9010627d9527e3fb3d1866f4db2bdf13696ecf`. Localmente, o ensaio offline também confirmou recusa por PID trocado, hierarquia insegura, configuração divergente e par tabela/chain errado. Sem módulo kernel disponível, KERNEL recusou a ativação e AUTO iniciou em userspace.

### Prova simultânea do Kernel Fast Path

Na Lightsail com kernel `6.12.116+deb13-cloud-amd64`, a mesma suíte recebeu um quinto argumento com o caminho de um diretório de evidências novo. O executor manteve a fila exclusiva e transferiu também `lab/verify-rc2-kernel-flows.py` junto ao script. O namespace recebeu saltos UDP por faixa, 30000–30099 para a tabela 43 e 30100–30199 para a 44. A sonda nativa aprovou ambas as regras antes de iniciar as unidades. Os alvos RTPengine gerados pelo daemon permaneceram nas chains próprias. O ruleset do namespace conferiu após o tráfego, desconsiderando contadores.

Em duas repetições, cada uma das quatro pernas recebeu 240 quadros PCMA, com SSRC, sequência e payload conferidos. Os quatro fluxos tinham `last_kernel_packet` positivo e foram encontrados somente na tabela correspondente, com contadores PT8. Depois que a sessão Reference foi apagada e sua lista de fluxos ficou vazia, os dois contadores da Optimized passaram de 240 para 260 enquanto outros 20 quadros chegaram em cada ponta. O segundo DELETE deixou ambas as listas vazias. O encerramento retirou as duas tabelas e o namespace, preservou a rede do host e o console Alpha respondeu HTTP 200.

A prova inicial de 120 quadros encerrou a observação antes que o aprendizado dos endpoints resultasse em offload. Nessa tentativa as duas sessões encaminharam em userspace. A prova final envia 240 quadros a intervalos de 20 ms e cruza as duas portas distintas de offer/answer de cada sessão com o NG e os contadores do módulo. A segunda repetição exibiu `MIXED` no resumo NG porque os registros de kernel e userspace tinham o mesmo segundo. Os contadores por porta e o aumento de 20 após o primeiro DELETE confirmaram o uso efetivo do kernel também nessa execução.

Os registros e PCAPs estão no diretório privado da prova systemd. Os PCAPs complementam a verificação de quadros recebidos pelos quatro sockets.

| Registro | SHA-256 |
| --- | --- |
| `kernel-dual-e/streams.json` | `2acdbe5e4a8adc2e50b3dbc5195570ccb09744befbc64f8980bc8efbc4d6f781` |
| `kernel-dual-f/streams.json` | `c449b3bc4709075661ef636a1f4a96064d0808f8f5fa89a204f322c68cfb01b4` |
| `kernel-dual-e/dual-rtp.pcap` | `9c99f5f9e4ba0eb3bfec11bacfa04d221decff22ff10a56bca17df1a11f1778a` |
| `kernel-dual-f/dual-rtp.pcap` | `5e188985f5a489551d7d59ca4940d64759dd688acfb75662341b6b54b9772117` |

## Afinidade no OpenSIPS de bancada

O compilador aceita `transcoding_engine` em Media Profiles quando gera um artefato local com `--rc2-affinity`. O valor padrão é `standard`, vinculado ao conjunto 43. `luminor_optimized` usa o conjunto 44. A configuração estática declara um nó por conjunto e deixa o conjunto 0 vazio. A opção fica restrita a `--out` neste incremento.

```bash
python3 engines/opensips/compile-trunks.py perfil-local.json --rc2-affinity --out opensips-rc2.cfg
opensips -C -f opensips-rc2.cfg
```

No contêiner Debian 13.7 sem rede externa, o OpenSIPS 3.6.10 validou pelo parser os perfis de rota direta, DTMF e retry, usando os módulos candidatos. Com as duas bibliotecas RC.2, as rotas diretas receberam 200 pacotes PCMA por ponta, com tons conferidos. O PCAP vinculou `offer`, `answer` e `delete` à porta NG 22230 para Standard e 22231 para Optimized. No retry após SIP 503, o PCAP mostrou `offer → delete → offer → answer → delete` no conjunto 44 sob o mesmo Call-ID NG. A chamada entregou 200 pacotes PCMA por ponta.

Dois controles retornaram SIP 503 com ACK no PCAP e sem INVITE de egresso. Com o daemon Optimized parado, os datagramas de sessão capturados tentaram apenas a porta 22231. Com o conjunto 44 retirado da configuração de ensaio, nenhum datagrama NG de sessão foi emitido. As 46 regressões de roteamento passaram no Debian, incluindo a reprodução dos hashes de artefatos legados. No Windows, dois testes de simulação POSIX exigiram a repetição no Debian por dependência do `sed` do ambiente.

O ensaio do DTMF nessa configuração cobriu a geração dos guards e o parser. Re-INVITE, UPDATE, ACK com SDP, CANCEL concorrente, DTMF em chamada, SRTP e teardown em falha tardia precisam de provas específicas.

| Captura privada em `.worktrees/rc2-private-artifact` | SHA-256 |
| --- | --- |
| `affinity-final/reference/call.pcap` | `5b8b67de69e208be19dd5b3d155fb33c95383f9c271e237fc1953b67bb6baa12` |
| `affinity-final/optimized/call.pcap` | `22652ccf74ad2a7ef310ebc7a1619353aebc189d48a288e5773e8c7bbb01d19a` |
| `affinity-final/retry/call.pcap` | `870b6b90a82654b903a6926edb0242287a39eb67a9d3983512a25ad8935f290c` |
| `affinity-negatives-final/no-optimized-daemon.pcap` | `b69caa1a3dc080a3ab56e43986b0d2926990687f4321bf6e83e6971f9d2198c3` |
| `affinity-negatives-final/no-optimized-set.pcap` | `99b97e45d9a98ad0bf57bb8ea8f07d6bd39d5b01a8a6dc05cfd9b4ad862b12aa` |

## Quota de sessões por engine

Em bancada, acrescente `--rc2-standard-max-sessions N` e `--rc2-optimized-max-sessions N` a `--rc2-affinity --out`. Cada limite é opcional, positivo e independente. Uma rota sem escolha explícita consome a quota Standard. Configure os limites ao gerar o artefato local e use o módulo `b2b_logic` candidato quando uma rota reunir as cinco dimensões. Os perfis e artefatos históricos preservam os seus hashes.

O OpenSIPS reserva a vaga em uma única operação junto às quotas de trunk, IP Group, grupo de rotas e direção aplicáveis, antes da oferta ao relay. A reserva acompanha o tuple B2B durante o retry no mesmo conjunto NG e sua liberação segue o ciclo de vida desse tuple. O teto nativo do RTPengine continua disponível como proteção por daemon durante a limpeza de mídia. A estratégia de fallback e as reservas por conversão negociada seguem pendentes.

O ensaio `lab/verify-rc2-engine-sessions.sh ARCHIVE SHA256SUMS OPENSIPS_MODULES NEW_OUTPUT` usou o Debian 13.7 amd64 sem rede externa, OpenSIPS 3.6.10 e dois RTPengines 12.5.1.31-1 com os ELFs RC.2. Execute no mesmo ambiente isolado da prova de G.729, montando também o módulo candidato. Com teto unitário em cada engine, duas chamadas pendentes coexistiram, uma por conjunto. Quatro tentativas recusadas por quota receberam SIP 503 e nenhuma gerou INVITE no tronco. Na disputa de dois INVITEs pela vaga livre da Optimized, um foi admitido. A vaga permaneceu ocupada no retry após um 503 do tronco primário, com o mesmo ID de sessão NG. Cada engine aceitou nova chamada após 486 e terminou com a lista NG vazia.

O módulo candidato passou no parser e a inicialização real recusou 15 configurações inválidas. Em um ensaio adicional no OpenSIPS com três processos de recepção, a quinta quota saturada deixou as quatro anteriores disponíveis, e o abort permitiu nova reserva. A revisão independente aprovou o ownership e a seção crítica do diff. A medição de custo do vetor na admissão segue pendente. Medições de capacidade continuam reservadas à bancada apropriada. [OpenSIPS 3.6.10 e limite de argumentos](https://github.com/OpenSIPS/opensips/blob/3.6.10/action.c#L1015-L1018)

| Evidência local | SHA-256 |
| --- | --- |
| `.worktrees/rc2-private-artifact/engine-quota-final/call.pcap` | `63521694a0dbfbb6f23ffb764b221fd1b346c810e73c4153621d81033897a256` |
| `.worktrees/rc2-private-artifact/engine-quota-final/result.json` | `75cc8eac4c37861e3c0719cb2fb573f5149aa6bcedf79577f92a0a65fc024e6c` |
| `.worktrees/rc2-vector-local-build/b2b_logic.so` | `d00ffd1fd6dfe111d961a2ff3a3600782bacb44aef53e6504dbe5f8c4e541db0` |

### Liberação de vagas de sessão

O mesmo runner passou com uma chamada SIPp PCMA pela Optimized, usando o módulo candidato da tabela acima. Durante o áudio, as duas pernas tinham pacotes na consulta NG e outra chamada recebeu 503. Após o BYE e sua resposta 200, as listas dos dois daemons ficaram vazias e a próxima chamada Optimized foi admitida. Cada ponta recebeu 200 pacotes sem lacunas ou duplicatas. Os tons esperados de 440 e 880 Hz passaram nas 20 janelas de cada ponta.

Na Optimized, o CANCEL alcançou a tentativa alternativa após o 503 do primário. A verificação correlacionou o CANCEL e o ACK ao INVITE de egresso e confirmou 200 para o CANCEL e 487 para o INVITE na origem. A Standard manteve sua chamada independente. No caso de timeout, o tronco Standard ficou silencioso e a origem recebeu 408 após 2,934 s, com `fr_timeout=3` no perfil de teste. Uma nova tentativa foi admitida após cada encerramento. O ensaio completo registrou seis recusas por quota sem INVITE de saída, zero sessões ao final e ausência de underflow no log do CAC. [Encerramento SIP e CANCEL](https://www.rfc-editor.org/rfc/rfc3261.html#section-9.2)

O log repetiu o erro preexistente `setting PV failed` no local route para perfis sem flags. O setter do OpenSIPS 3.6.10 limpa o valor em caso de atribuição nula e retorna erro nessa ramificação. Os sinais, a afinidade, as respostas e a limpeza observadas passaram nesse cenário. [Implementação fixada do setter](https://github.com/OpenSIPS/opensips/blob/3.6.10/modules/rtp_relay/rtp_relay.c#L667-L725)

| Evidência em `.worktrees/rc2-private-artifact/engine-lifecycle-final` | SHA-256 |
| --- | --- |
| `call.pcap` | `1510650dfbfd365929c73ac78625d6100c4664ef67113637da13ca26aa7c1c1e` |
| `result.json` | `635cb392b9d39368b301ff6983847ac70af9bec8bbf48cfc09ec2ca8b93e461c` |
| `bye-quota.json` | `5666a6a2aff294231153ea4de3c196b55b1596e892268d66c934d34d9084776a` |

## Contrato administrativo de rascunho

No Debian 13.7 offline, Go 1.26.11, OpenSIPS 3.6.10 e PostgreSQL 17.12 descartável, `lab/verify-rc2-admin-draft.py` exercitou os binários reais da Management API e do Node Agent. O teste persistiu as duas escolhas, validou o parser, simulou as rotas legadas e V2 e conferiu a prévia de cabeçalhos. O perfil histórico conferiu byte a byte no fluxo de leitura e manteve o SHA-256 anterior do artefato. O campo novo cabe no perfil armazenado e a compatibilidade é resolvida na leitura e compilação, sem atualização de registros existentes.

Publicação e rollback RC.2 retornaram HTTP 409, preservaram a fila vazia e a solicitação de publicação da revisão legada retornou HTTP 202. O runtime recusou `--prepare` para a RC.2. Um artefato de controle com dois marcadores só passou no parser após instalar o manifesto exigido para Caller ID por retry. As 46 regressões de roteamento, `go test -race ./...` e `go vet ./...` passaram. [Contrato da API](management-api.md#rascunhos-rc2)

| Revisão de ensaio | SHA-256 do perfil | SHA-256 do artefato OpenSIPS |
| --- | --- | --- |
| Legada | `643d2f62be2b1cc52f1c71aadf7ae21e26cdd2c14af2ad7561a52c4f987062da` | `6cadd6ed64ed7403bd17be4c3d869a188c2df0ca19332fa9e021ba4a8e909870` |
| RC.2 | `d317b1abfb54168b3949db1797999983acf6e6451bb111c806aa3f71dc77b527` | `c26963e7d79a5d0630a11f9bf7b384291c0d97913dd014e6756760a1902cf584` |

### Escolha no console Alpha

No Gerenciador de rotas habilitado com `VITE_ROUTING_V2=1`, o administrador escolhe **STANDARD ENGINE** ou **LUMINOR OPTIMIZED ENGINE** por perfil de mídia existente e salva no fluxo Criar rascunho. Perfis históricos sem escolha explícita exibem Standard por compatibilidade. Voltar a essa escolha antes de salvar descarta a edição local e preserva a ausência do campo. A edição preserva codecs, transporte, DTMF, rotas e os demais perfis da revisão. O operador consulta a escolha sem controles de escrita.

O rascunho pode ser compilado, validado, reaberto e simulado. A revisão RC.2 oculta a ação de publicação mesmo em builds com publicação habilitada. O resultado da simulação distingue a engine solicitada. A engine efetiva, a saúde do daemon, o ELF mapeado e a ISA ainda dependem da telemetria de ativação.

`lab/verify-rc2-console.cjs` confirmou o fluxo em Chromium com Management API, Node Agent, parser OpenSIPS e PostgreSQL 17.12 reais no mesmo namespace offline. A simulação V2 retornou o hash do rascunho e a escolha Optimized. A leitura após reabrir a revisão confirmou a alteração de um único perfil e a preservação da base histórica. O build React/TypeScript e os 25 testes Playwright com fixtures passaram. O console persistente da Lightsail não recebeu esse build.

## Diagnóstico de partida e resposta NG

A sonda de partida da unidade RC.2 informa ao systemd a versão e o caminho e SHA-256 do ELF medido, junto com PID, `InvocationID` e namespace de rede. O Node Agent confere a execução e o namespace, consulta a porta NG fixa da instância e volta a verificar a identidade da unidade. O console consulta o resultado em **Perfis de mídia → Consultar diagnóstico das instâncias**. A consulta pode ser atualizada sob demanda. [systemd-notify](https://www.freedesktop.org/software/systemd/man/257/systemd-notify.html)

Na Lightsail, o Node Agent com UID 65534 consultou ambas as instâncias temporárias, identificou o serviço parado e verificou a nova execução após reiniciar Optimized. Um segundo Agent, fora do namespace das engines, retornou `network_namespace_mismatch` para as duas. A limpeza removeu as unidades e o namespace e o Alpha respondeu HTTP 200. O log privado `~/luminor-lab/packages/rc2-systemd.Mm7MHr/rc2-health-final.log` tem SHA-256 `a6e54b2b85c97964418587b0e47a99ec926f43a1e9d76d68add7`.

| Artefato da prova | SHA-256 |
| --- | --- |
| Pacote `0.1.0~rc2health` | `d8e6168423b59465787789e1aed8c426be2b55848409346d54f8eca7b09e0296` |
| Node Agent Linux amd64 | `b8d50595783e6abc467cf726c58915bac2cfb7d6a70f012fa23b0b40b4fa94d2` |

`go test -race ./...` e `go vet ./...` passaram. O Chromium com API, Node Agent e PostgreSQL reais confirmou HTTP 401 sem sessão e diagnóstico das duas instâncias em um ambiente sem systemd ativo. Os 26 testes Playwright com fixtures passaram, incluindo a exibição da biblioteca verificada e do motivo de indisponibilidade. ISA e engine efetiva por chamada ainda exigem medição e correlação no plano de mídia.

## Conversão entre G.711 e G.729

`lab/verify-rc2-g729-accounting.sh ARCHIVE SHA256SUMS OPENSIPS_MODULES NEW_OUTPUT [PCMA|PCMU]` roda como root em um namespace apenas com loopback dentro do contêiner Debian 13.7 amd64. Execute uma vez para PCMA e outra para PCMU, em contêineres com `/opt/luminor` montado em tmpfs executável e com os módulos candidatos do OpenSIPS 3.6.10. O padrão é PCMA. Cada execução usa os mesmos sinais de entrada nas duas variantes e seleciona o conjunto NG pelo perfil compilado. Cada chamada usa seu próprio daemon RTPengine 12.5.1.31-1 em USERSPACE e sua biblioteca verificada em `/proc/PID/maps`.

As quatro chamadas completaram INVITE, ACK e BYE. Cada ponta recebeu 200 pacotes em sequência e quatro segundos de áudio. A ponta G.711 recebeu 880 Hz e a ponta G.729 recebeu 440 Hz em 20 de 20 janelas. Para cada par de codecs, os payloads recebidos nas duas pontas foram idênticos byte a byte entre as variantes.

Antes da chamada, `statistics.transcoders` retornou uma lista vazia. Durante a mídia, cada par direcional tinha `num=1`. Após BYE, a lista NG de chamadas ficou vazia e as duas cadeias baixaram a `num=0`, com 200 pacotes e 32.000 amostras cumulativas em cada direção. O contador de bytes de entrada ficou em 32.000 para G.711 → G.729 e 4.000 no sentido inverso. `num` mede handlers ativos. A admissão por recurso exige reserva própria antes de alterar o plano de codecs. [Implementação dos contadores no RTPengine](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/codec.c#L464-L480)

As capturas e respostas NG foram preservadas em `.worktrees/rc2-private-artifact/g729-accounting/matrix-PCMA` e `matrix-PCMU`. O ensaio cobre uma chamada por variante e por par de codecs, com RTP e tons sintéticos. A matriz pendente inclui SRTP, renegociação e avaliação com fala.

| Captura | SHA-256 |
| --- | --- |
| PCMA, Standard | `3a7ff67f8c264cef8e5f5d47012f2b45fd287870765d5d70982ccef3ef08011a` |
| PCMA, Optimized | `e6c74576b2657cb918847a2ad5e43746b27f75055db2f620d764d2719bdd2b49` |
| PCMU, Standard | `7ccfd1df814c579964cf269fb51606e0be0994ce129e658692455e7b661f7f0e` |
| PCMU, Optimized | `4c1e6a9d049e1cd2f5b242f6d5f79af1403200ea9d92cc6921eb0f31013de008` |

## Operação e pendências

Sobre `d066d63`, a bancada offline repetiu os controles AME-CAC e AME-CODECS com os módulos da correção de BYE. A quota de sessão permaneceu independente entre Standard e Optimized. Houve uma única admissão na disputa pela vaga da Optimized, com retry no mesmo relay e readmissão nas duas engines após as liberações. A captura em `.worktrees/rtpengine-planner-source/goal-d066d63-ame-cac-rc2/call.pcap` tem SHA-256 `72cdd8eb432915f7887a4dec6a318f683e1f2bcd9bec8e15f81ce1abbb8aab12`.

Para PCMA ↔ G.729 e PCMU ↔ G.729, cada ponta recebeu 200 pacotes e confirmou o tom esperado nas 20 janelas. Para cada par de codecs, as duas variantes retornaram payloads idênticos. Todos os PCAPs dessa execução tiveram zero perdas.

| Captura sob `.worktrees/rtpengine-planner-source` | SHA-256 |
| --- | --- |
| `goal-d066d63-ame-codecs-PCMA/reference/call.pcap` | `85378084255e6fb5529e47b021f7ab6173d1035542e16b6c64ad29c3d383da1f` |
| `goal-d066d63-ame-codecs-PCMA/optimized/call.pcap` | `1587dada0cd94e45f7f183de68d5f58bd2557d6d8bf2761fd6402944062f8710` |
| `goal-d066d63-ame-codecs-PCMU/reference/call.pcap` | `8a39b892b5c3e7946a21cb84bb9dcb400563f33934565cb0355b704dee50c38a` |
| `goal-d066d63-ame-codecs-PCMU/optimized/call.pcap` | `b605536d005910e70b8a3b3f865890945cb44869cd77b82499c26ec83db46156` |

A prova de bancada cobre instalação versionada, carga ELF e controle NG em USERSPACE, encaminhamento PCMA simultâneo em KERNEL sob systemd, afinidade SIP nas chamadas diretas e com retry, e conversões G.711 ↔ G.729. Mantenha o serviço legado até validar a migração e observar a drenagem. A ativação persistente depende ainda dos fluxos SIP restantes, rollback, matriz completa de áudio G.729, SRTP e CAC por recurso. Use a fila exclusiva para homologação funcional na Lightsail e bancada dedicada para capacidade e ISA.
