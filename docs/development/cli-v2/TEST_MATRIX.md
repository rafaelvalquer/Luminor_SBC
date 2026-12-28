# Matriz de verificação da CLI & Diagnostics

Os resultados de fixture e contêiner abaixo registram o que foi observado naquele ambiente. A homologação operacional requer o ambiente Debian com as unidades instaladas, chamadas e clientes previstos.

| Casos do plano | Ambiente e controle | Estado |
| --- | --- | --- |
| L0 | `go test ./apps/luminorctl/...` e `go test ./...` em Go 1.26.12 linux/amd64 na baseline | PASS |
| 1–6, 34–35 | TestCLIArguments, regressões globais, build ELF amd64, verificação do SHA-256 e execução no Debian 13.7. Compatibilidade de argumentos, códigos, JSON, texto sem ANSI e esquema legado | PASS em fixture e smoke |
| 7–8 | OpenSIPS 3.6.10-1 em unidade systemd, SIP OPTIONS 200, parada confirmada pela CLI e recuperação | PASS em VM Debian |
| 11.1 | Idade monotônica do processo principal OpenSIPS comparada ao uptime do host, incremento entre medições, null após parada e valor disponível após reinício. A saída textual exibe a seção de Health Intelligence. A fixture confirma o recorte OpenSIPS e o fallback para amostra vencida | PASS em teste Go e VM Debian |
| 9–10 | RTPengine 12.5.1.31-1 ativo, PONG e health 0. Daemon real manteve PID e estado ativo com NG em outra porta, enquanto health retornou 1. Restabelecimento em 2223 retornou 0 | PASS em VM Debian |
| 10.4 | Doctor observou uma sessão durante PCMA, portas em uso e encaminhamento userspace. Com NG inacessível, retornou UNKNOWN e evidência nula. O aviso de pool esgotado foi coberto em fixture | PASS em teste Go e VM Debian |
| 11–12 | Standard e Optimized com bibliotecas RC.2 autenticadas e unidades do projeto. Parada de cada instância retornou not_running e preservou ready na outra. As duas voltaram a ready após reinício | PASS em VM Debian |
| 10.5 | Com sessão `config:read`, Doctor correlacionou o arquivo ativo e a revisão aplicada após rollback. Divergência de bytes produziu FAIL, sessão inválida produziu UNKNOWN, ausência de revisão produziu SKIPPED e a leitura comum ficou sem a checagem adicional | PASS em teste Go e VM Debian |
| 12.1 e 15 | Interfaces, pool de portas e encaminhamento observados pelo NG do RTPengine. Inventário local conferido em loopback e amostra ausente com NG fora da porta esperada | PASS em teste Go e VM Debian |
| 10.4/12.1 em kernel | Sessão PCMA no RTPengine 12.5.1.31-1 com tabela 42 e regra nftables de teste. `media status` e Doctor observaram encaminhamento em kernel. Contadores PT8 positivos nos dois fluxos da sessão e limpeza confirmada | PASS em VM Debian |
| 12.2 | Inventário do binário Debian com suporte completo e unidirecional. Consulta NG de uma sessão preservou somente o codec predominante das duas pernas PCMA. Sessão inexistente devolveu código 1 e preservou o inventário | PASS em teste Go e VM Debian |
| 12.2 conversão | PCMA ↔ G.729 em userspace. SDP, codec predominante por perna, contadores ativos e finais, 200 pacotes por destino e áudio decodificado | PASS em teste Go e VM Debian |
| 12.4 métricas RC.2 | `media status --rc2` atribuiu uma sessão e as cadeias PCMA ↔ G.729 a cada instância durante tráfego local. A parada isolada deixou a amostra nula. A sessão e os contextos voltaram a zero após DELETE, com os contadores da outra instância preservados | PASS em teste Go e VM Debian |
| 10.3 e 15 | Doctor enumerou rotas IPv4/IPv6 sem default e leu contadores do loopback. A comparação autorizada encontrou os sockets UDP 5060 e 15060 após rollback, detectou uma revisão divergente e conservou o inventário ao recusar uma sessão inválida | PASS em teste Go e VM Debian |
| 10.3 e 15 com NAT | Declaração de interface e IP de anúncio, inventário local/NG, SDP de ambas as pernas e 60 pacotes RTP por direção antes e depois da tradução | PASS em teste Go e VM Debian |
| 13–17 | Ausência do Agent no contêiner, servidor Unix de teste com timeout, API 503, renderização de amostra vencida e diagnóstico parcial | PASS em fixture e contêiner |
| 18 | 65 sessões de mídia criadas via NG real. A CLI devolveu 64 identificadores únicos e limit_reached. A lista voltou a vazia após DELETE. Uma chamada SIP em curso também apareceu na lista | PASS em VM Debian |
| 19–21 | Requisições autorizadas e respostas HTTP 401/403. Postgres 17, API e Node Agent reais em Debian 13.7. Login admin e operator, consultas permitidas, recusa de alterações pelo operator, sessão inválida e token revogado no logout. Modo 0600 e recusa de link em fixture | PASS |
| 22–26 | PostgreSQL, API, Node Agent e executor reais. Trunks, simulador, código 409 para geração obsoleta e 422 para perfil inconsistente. Executor recusou mudança sem autorização, preservou o arquivo e registrou failed. Duas publicações e rollback chegaram a applied com hashes ativos conferidos | PASS para API/RBAC/simulação/enfileiramento em contêiner e VM Debian. Publicação, rollback e recuperação pelo executor real na VM |
| 27–33 | Metadados do journal, marcadores sintéticos em campos excluídos, checksums, limite, link, falha de diretório, cancelamento e quatro gravações concorrentes | PASS em fixture e VM Debian. Journal autorizado devolveu apenas horário e prioridade, nobody recebeu falha e a credencial sintética foi excluída do bundle |
| 29.9/1, 11–12 | OpenSSH 10.0p1 em Debian 13.7. Login com TTY, comando sem TTY, comando remoto com TTY, SCP legado, SFTP e rsync | PASS em loopback |
| 29.9/2 | Bash em pseudo-TTY e login via agetty em tty2, com presença do banner confirmada em /dev/vcs2 | PASS em contêiner e VM Debian |
| 29.9/3–6 | SGR ANSI, Unicode Block, fallback ASCII, 80 colunas, TERM=dumb e NO_COLOR | PASS em fixture e pseudo-TTY |
| 29.9/7–10 | TERM=dumb e NO_COLOR, amostra vencida e timeout Unix de 180 ms. Em QEMU, o banner mostrou a parada e a recuperação do RTPengine e continuou disponível sem o Node Agent | PASS em fixture, contêiner e VM Debian |
| 29.9/13–15 | Desativação, ausência de dados do nó no pré-login, guardas em non-TTY e uso do socket condicionado à permissão existente | PASS em fixture e OpenSSH. Revisão do cliente gráfico pendente |
| 29.2 | Aviso pré-login em agetty na tty3 do Debian. A captura de /dev/vcs3 confirmou identidade, site, aviso de acesso e prompt de login. Versão, rede de teste, estado operacional e uptime ficaram fora da tela | PASS em VM Debian |
| PuTTY | PuTTY 0.83 de 64 bits para Linux, GTK/X11, janela de 80 colunas, SSH em loopback e chave de host conferida. Log confirmou aviso e ausência de dados operacionais antes da autenticação. A sessão exibiu ANSI, Unicode e Unknown após o login | PASS em PuTTY para Linux |
| OpenSSH para Windows | OpenSSH_for_Windows 9.5p2, chave de host conferida e divergente recusada, pre-login, TTY, SGR, Unicode, comandos remotos, SCP e SFTP | PASS em transporte e saída do cliente nativo |
| Windows Terminal e PuTTY para Windows | Inspeção visual do login nos clientes nativos Windows | PENDING |
| Continuidade das chamadas | Uma chamada de referência e uma com health, Doctor e media sessions em paralelo. Ambas completaram SIPp, com 200 pacotes PCMA por perna, zero duplicatas e zero amostras ausentes. Tons 440/880 Hz em 20/20 janelas e zero sessões após BYE | PASS funcional em VM Debian |
| Carga operacional | Comparação de CPU/latência com carga em bancada dedicada | BLOCKED |
| Semântica do journal real | Marcador sintético presente na unidade original e ausente da projeção. Journal consultado como root e como nobody, com verificação do hash e dos modos 0600/0700 do bundle | PASS em VM Debian |

## Gates

| Gate | Registro |
| --- | --- |
| QG1, QG9 | PASS. Revisão arquitetural pré-diff e revisão independente dos contratos após L6. Uso de systemd, NG, APIs e coletores do repositório |
| QG2, QG5, QG8 | PASS para a suíte Go, vet e detector de corridas. Testes da CLI cobrem argumentos e formatos, isolamento de saída, limites e concorrência de armazenamento |
| QG3 | PASS funcional nos fluxos exercitados de SIP, SDP, RTP, áudio e liberação de sessão. O aceite operacional depende do ambiente de instalação |
| QG4 | N/A para a alteração consultiva da CLI. O processamento e o ciclo de vida dos recursos das engines pertencem às implementações existentes |
| QG6 | PASS nos controles de código e fixtures executados. Auditoria passiva de dependências no código com testes e no binário via govulncheck. A VM verificou os códigos HTTP 401/403 e o acesso ao journal como root e nobody |
| QG7 | Timeout de 180 ms na consulta de login verificado. Em 30 execuções sem Agent, mediana/máximo de 38,0/57,5 ms para banner completo e 35,6/52,3 ms para version, incluindo spawn no contêiner. A comparação funcional na VM passou em quatro chamadas PCMA, com e sem diagnóstico nos modos userspace e kernel. Capacidade, estabilidade e custo sob carga permanecem BLOCKED sem bancada dedicada |
| QG10 | Build, manifesto, docs e revisão concluídos para o candidato. Homologação depende da matriz de clientes e da bancada de capacidade. Integração depende de decisão do responsável |

O ensaio de contratos pode ser repetido com [verify-contracts.sh](verify-contracts.sh) em imagem Debian 13 descartável com PostgreSQL 17, OpenSIPS 3.6, iproute2, Python 3 e binários Go da mesma revisão para Management API, Node Agent e bootstrap. Ele exige rede Docker desativada e cria banco e usuários exclusivos do ensaio. O executável `config-deploy` e os módulos Luminor de produção não participam dessa verificação.
## Evidência da VM local

O executável verificado foi o candidato de `4ac2625`, SHA-256 `4557e574596657b283231f09f57b68dc51c080a088f8118c1cd66dc31c69416d`. O guest QEMU TCG usou Debian 13.7, kernel 6.12.118+deb13-cloud-amd64, systemd 257.13-1~deb13u1, OpenSIPS 3.6.10-1 e RTPengine 12.5.1.31-1. systemd era PID 1. A VM foi iniciada sem interface virtual de rede depois de o contêiner hospedeiro ser criado com a rede desativada. As únicas rotas exercitadas pertenciam ao loopback do guest.

O [verificador do guest](verify-systemd-vm.sh) usou o [ensaio PCMA](verify-vm-call.sh), as unidades RC.2 do projeto e o [verificador de contratos](verify-contracts.sh). O artefato interno RC.2 autenticado veio da bancada local, por montagem somente leitura. O instalador existente conferiu o tarball, as somas externas e os ELFs antes de ativar as instâncias. O material privado e as capturas sintéticas ficaram no disco temporário do guest.
A execução completa encerrou com `CLI_VM_RESULT=0`. O primeiro ensaio PCMA iniciou OpenSIPS antes de o NG estar pronto e registrou uma chamada sem relay. O executor passou a aguardar PONG antes de iniciar a sinalização. A revisão independente também exigiu marcador do guest, guardas IPv4 e IPv6 independentes, modo 0644 para a configuração de teste do console e códigos HTTP exatos nas negativas. A repetição confirmou as correções.
## Evidência de terminal

O [verificador Debian](verify-systemd-vm.sh) repetiu as provas de sinalização, mídia e journal e conferiu a tela anterior à autenticação em uma tty separada. O processo terminou com `CLI_VM_RESULT=0` e o mesmo SHA-256 do candidato.

O [verificador SSH](banner/verify-terminal.sh) iniciou o PuTTY para Linux em Xvfb sem transporte TCP para o display. O SSH escutou somente em loopback e a chave de host foi comparada com a chave do servidor descartável. O log de sessão separou o aviso institucional e a tela operacional. A revisão visual confirmou o logotipo em azul e ciano, a tabela alinhada, o valor Unknown e o prompt disponível. A captura de teste ficou fora do Git com SHA-256 `df306b75917a70df57a129ab10dc5d087e04319ce521280981471392ebcea45d`. O teste também repetiu OpenSSH interativo e não interativo, SCP legado, SFTP e rsync.
## Revisão de sip status

O candidato Linux amd64 desta revisão tem SHA-256 `d2000de6dd47a6756d9285303d3c98798051eaf393f86caca67ea185beb31e92`. A suíte integrada voltou a encerrar com `CLI_VM_RESULT=0` no Debian 13.7, com a asserção de idade crescente, a parada e a recuperação do OpenSIPS. A leitura adicional é opcional e tem timeout de 300 ms. A apresentação segue o estado funcional que já vem do Health Intelligence. O teste, vet, detector de corridas e a compilação cruzada Linux 386 passaram. A revisão independente levou à conversão explícita dos campos do relógio antes da multiplicação. O govulncheck 1.10.0 no binário retornou zero vulnerabilidades. OpenSSH, SCP, SFTP, rsync e PuTTY gráfico para Linux também passaram neste executável.
A chamada PCMA com o candidato final executou `sip status` durante a sessão estabelecida, antes de consultar `health` e `doctor`. A referência e a sessão com diagnósticos entregaram 200 pacotes por perna, sem duplicatas ou amostras ausentes. Os tons foram recuperados em 20/20 janelas em cada direção e o BYE deixou zero sessões. Uma execução intermediária com compilação concorrente foi interrompida antes do BYE. A repetição isolada verificou o percurso completo.

## Revisão dos diagnósticos de mídia

O candidato Linux amd64 tem SHA-256 `c79efbbadb557b1dc3c191c1d6e4fa6a4bc332feea9df26adc5adb9c44f5527e`. O RTPengine 12.5.1.31-1 em Debian 13.7 informou o pool 31000–31499 com 500 portas livres em repouso, modo `idle` e endereço de mídia presente no inventário local. Durante a chamada, o NG informou modo `userspace`, uso de pelo menos uma porta e nenhum encaminhamento em kernel na amostra. A suíte repetiu a leitura em intervalos de 250 ms para acomodar a atualização periódica dos contadores, conforme a revisão independente. Com o NG fora da porta esperada, a projeção opcional ficou `null`.

A chamada de referência e a chamada com diagnóstico entregaram 200 pacotes PCMA por perna, sem duplicatas ou amostras ausentes. Os dois tons foram recuperados em 20/20 janelas e o BYE deixou zero sessões. O guest encerrou com `CLI_VM_RESULT=0`, incluindo a regressão de publicação e rollback. As regressões Go, vet, detector de corridas da CLI e de mídia, govulncheck 1.10.0 do binário e a suíte SSH com PuTTY gráfico para Linux passaram. Os testes Go cobriram amostras ausentes e inconsistentes, modos adicionais e proteção contra caracteres de controle no texto. A validação em VM é funcional. A observação de encaminhamento real em kernel e a medição sob carga seguem sem evidência nesta rodada.

## Diagnóstico de mídia no Doctor

Candidato Linux amd64 Go 1.26.12 com SHA-256 `783ee49976fdd8f347c9d37ee9067865c9feb095d811fea7369b4b6451ccc496`. A checagem `rtpengine-media-runtime` reutiliza a projeção e o limite de 450 ms da consulta NG de `media status`. A fronteira continua no NG local. A evidência é tipada e os nomes e endereços de interface são escapados no texto do aviso.

O [verificador Debian](verify-systemd-vm.sh) confirmou `UNKNOWN` e evidência nula com o daemon ativo e o NG em outra porta. Durante PCMA, a checagem observou uma sessão, portas ocupadas e modo userspace. As chamadas com e sem diagnóstico entregaram 200 pacotes por perna, sem duplicatas ou amostras ausentes, e recuperaram o tom de cada direção em 20/20 janelas. A suíte voltou a encerrar com `CLI_VM_RESULT=0`, incluindo publicação e rollback conferidos por hash. O aviso de saturação e o comportamento com dados parciais foram testados em Go.

Passaram `go test -mod=readonly ./...`, `go vet -mod=readonly ./...`, `go test -race` para CLI e mídia, a conferência do manifesto e a auditoria `govulncheck@v1.10.0 -mode=binary` com zero vulnerabilidades reportadas. A suíte de terminal do mesmo binário passou em OpenSSH, SCP legado, SFTP, rsync e PuTTY 0.83 GTK/X11. Esta evidência de mídia é funcional e cobre o caso userspace. A prova por fluxo em kernel está registrada na seção seguinte. A medição sob carga continua pendente.

## Encaminhamento em kernel na VM

O [verificador opt-in](verify-systemd-vm.sh) usou o candidato Linux amd64 já publicado, SHA-256 `783ee49976fdd8f347c9d37ee9067865c9feb095d811fea7369b4b6451ccc496`. O guest isolado rodou Debian 13.7, kernel 6.12.118+deb13-cloud-amd64, OpenSIPS 3.6.10-1, RTPengine e DKMS 12.5.1.31-1 e nftables 1.1.3-1. O módulo instalado tinha SHA-256 `233a8b0ee6f6d01e91942d93da26e815159c9ddec2528711c1a9b859a9ef09bb`.

Na execução final, o Doctor reportou modo `kernel` e `media status` confirmou encaminhamento em kernel durante a chamada. A consulta NG associou as duas pernas a portas distintas. A leitura de `/proc/rtpengine/42/list` encontrou 95 e 94 pacotes PT8 nas duas portas no instante da amostra. As quatro chamadas com e sem diagnóstico em userspace e kernel entregaram 200 pacotes por perna, sem duplicatas nem amostras ausentes, e os tons foram recuperados em 20/20 janelas por direção. Após o BYE, a lista NG ficou vazia e a leitura da tabela confirmou zero fluxos. O verificador parou o daemon, removeu a tabela e confirmou a ausência da regra nftables de teste.

O [ensaio PCMA](verify-vm-call.sh) capturou em `lo` com o filtro `udp port 5060 or udp port 21000 or udp port 22000` e extraiu RTP para os endpoints sintéticos 192.168.56.10:21000 e 192.168.56.30:22000. Os hashes dos PCAPs de kernel foram `f0753c704ae63884d2c70f3a66621c27b16b406e822865578f84b828cae7fd8d` na referência e `bde7bff2e6d81d68763710a9182912393591999e01ccb675c1a81972f315b1e5` com diagnóstico. As capturas ficaram no disco temporário do guest.

A revisão independente confirmou os guardas de isolamento e apontou a necessidade de exigir leitura bem-sucedida antes de interpretar a tabela vazia. A suíte revisada passou na sintaxe shell e encerrou com `CLI_VM_RESULT=0`, incluindo publicação e rollback conferidos por hash. QG3 e QG7 funcionais cobrem PCMA nos dois modos. Capacidade, estabilidade sob carga e clientes nativos Windows seguem pendentes.

## Integridade da configuração no Doctor

Candidato Linux amd64 Go 1.26.12 com SHA-256 `677a089233772436d9459dcbb2d672e57cc2a694473d70f0473e108e42016497`. Em Debian 13.7, a Management API retornou a revisão aplicada e seu SHA-256 do PostgreSQL 17. Depois de duas publicações e do rollback pelo executor, a sessão de operador consultou a geração com `config:read` e o Doctor confirmou os bytes do arquivo ativo. Uma divergência deliberada no guest produziu `FAIL` e permaneceu no arquivo até o verificador restaurar a cópia. A credencial e o marcador de teste ficaram fora do relatório. O [verificador de contratos](verify-contracts.sh) também conferiu ausência de revisão e recusa de sessão inválida.

A revisão independente confirmou as fronteiras locais e levou à exigência dos campos `active` e `latest` na resposta. Os testes Go verificaram mudança de geração entre consultas, metadados incompletos, revisão incorreta, rejeição de link simbólico e limite de tamanho. Passaram `go test -mod=readonly ./...`, `go vet -mod=readonly ./...`, `go test -race` de CLI e configuração e `govulncheck@v1.10.0 -mode=binary` com zero vulnerabilidades reportadas.

O guest encerrou com `CLI_VM_RESULT=0`. As quatro chamadas PCMA em userspace e kernel repetiram 200 pacotes por perna sem perdas ou duplicatas, com limpeza após BYE. O teste de terminal do mesmo candidato passou em OpenSSH, SCP legado, SFTP, rsync e PuTTY gráfico para Linux. A conferência de integridade cobre os bytes em disco diante da última revisão aplicada. O verificador de contratos executa a validação da revisão separadamente.

## Capacidades e codec de sessão

Candidato Linux amd64 Go 1.26.12 com SHA-256 `91f9e14eb3ffaa574c49763c6f946b6a2f7b08b1224be5cb93dd768c77e63ee6`. No Debian 13.7, `media codecs` confirmou PCMA, PCMU e G729 na lista de codecs com codificação e decodificação que o binário Debian reportou. QCELP apareceu no inventário detalhado somente como decodificação. A versão consultada do pacote foi 12.5.1.31-1. A primeira execução mostrou que o prazo compartilhado podia deixar a versão do pacote indisponível. A repetição passou com prazos próprios para o inventário do binário e o metadado do pacote.

O NG de loopback reportou PCMA como codec predominante nas duas pernas de cada chamada diagnóstica, em userspace e kernel. A saída deixou o Call-ID e o campo de negociação completa fora da evidência de codecs observados. Uma sessão inexistente devolveu código 1 e preservou o inventário local. As quatro chamadas de referência e diagnósticas tiveram 200 pacotes PCMA por perna, sem duplicatas ou amostras ausentes, tons corretos em 20/20 janelas e zero sessões após BYE. A prova cobre observação de PCMA e capacidades anunciadas pelo binário local. Conversões e a negociação completa exigem outras fontes.

A revisão independente verificou o recorte da projeção e levou à repetição limitada enquanto a sessão estivesse viva. A regressão cobriu codecs ausentes, formatos inválidos, exclusão dos dados das pernas, limites de identificador e separação de suporte só de decodificação. Passaram `go test -mod=readonly ./...`, `go vet -mod=readonly ./...`, detector de corridas da CLI e mídia e `govulncheck@v1.10.0 -mode=binary` com zero vulnerabilidades reportadas. A suíte de terminal passou em OpenSSH, SCP legado, SFTP, rsync e PuTTY gráfico para Linux. O guest encerrou com `CLI_VM_RESULT=0`, com publicação e rollback conferidos por hash.

## Conversão PCMA e G.729

O candidato Linux amd64 Go 1.26.12 tem SHA-256 `c1fd492b4ae93ffc5bf8d50d854ace1250b4441303036969446a89771cf08aab`. Na VM Debian 13.7 isolada, o RTPengine 12.5.1.31-1 iniciou em userspace para uma chamada com PCMA em uma perna e G.729 na outra. O gerador G.729 usou `libbcg729-dev` 1.1.1-3+deb13u1. A captura do loopback filtrou SIP na porta 5060 e mídias nas portas 21000 e 22000. O PCAP sintético permaneceu no guest temporário e teve SHA-256 `88c2de2fabb24c82c265ab322266150f5f158532e868064fea7a35a3f26cd587`.

O SDP confirmou PT8 no trecho PCMA e PT18 no trecho G.729. O RTP entregue ao destino de cada trecho manteve um SSRC por fluxo, 200 pacotes em sequência contínua e passo de 160 amostras no timestamp. As cargas tinham 160 bytes em PCMA e 20 bytes em G.729. O áudio decodificado durou 4 s em cada destino e as frequências esperadas apareceram em 20/20 janelas. A CLI observou os dois codecs por perna na sessão NG.

`media status` retornou lista vazia no daemon recém-iniciado. Durante a chamada, as cadeias PCMA → G.729 e G.729 → PCMA tinham um contexto ativo cada. Depois do BYE, a lista NG estava vazia e ambas as cadeias reportaram zero contextos, 200 pacotes e 32.000 amostras PCM. As entradas acumularam 32.000 bytes no sentido PCMA → G.729 e 4.000 bytes no sentido inverso. A revisão independente reservou as igualdades exatas para depois do BYE, pois a engine atualiza separadamente os contadores durante o tráfego. Na pausa pré-BYE, o Doctor observou contextos ativos com modo de encaminhamento `idle`.

Passaram a suíte Go, vet, o detector de corridas de CLI e mídia e a auditoria `govulncheck@v1.10.0 -mode=binary` com zero vulnerabilidades reportadas. O terminal passou em OpenSSH, SCP legado, SFTP, rsync e PuTTY gráfico para Linux. As quatro chamadas de regressão PCMA em userspace e kernel repetiram 200 pacotes por perna sem perdas. A VM encerrou com `CLI_VM_RESULT=0`, incluindo a regressão de duas publicações e rollback conferidos por hash. A prova de conversão cobre a instância primária usada pela CLI. Conversões por instância RC.2 e desempenho sob carga continuam pendentes nesta frente.

## Contadores por instância RC.2

O candidato Linux amd64 Go 1.26.12 tem SHA-256 `101e6c909fa99ed99b43c5d3139e1368c4f017b1f9e40c56a581aece7d5461d7`. O ensaio usou Debian 13.7, RTPengine 12.5.1.31-1 e as bibliotecas RC.2 verificadas de Standard e Luminor Optimized. O [verificador RC.2](verify-vm-rc2-metrics.py) negociou PCMA e G.729 no NG de loopback, conferiu o SDP e restringiu os destinos RTP aos pools de cada instância. A CLI confirmou uma sessão e um contexto por direção no NG da instância consultada. A instância sem sessão preservou os mesmos contadores antes, durante e depois da prova da outra.

Foram conferidos 200 pacotes em sequência por perna RTP, com timestamp contínuo, SSRC estável e payloads de 160 bytes em PCMA e 20 bytes em G.729. O áudio decodificado teve 4 s nos dois destinos e os tons foram confirmados em 20/20 janelas em cada direção. Os payloads foram idênticos entre Standard e Luminor Optimized. Após DELETE, a CLI observou zero sessões e zero contextos ativos, com 200 pacotes de entrada e 32.000 amostras PCM em cada direção. Os bytes acumulados foram 32.000 no sentido PCMA → G.729 e 4.000 no sentido inverso.

A revisão independente confirmou a atribuição ao mesmo PID e à mesma geração verificada antes e depois da requisição. Os testes Go cobriram mudança de geração, namespace divergente e resposta NG sem agregado legado. A VM conferiu ausência do campo novo sem a opção `--rc2`, parada sem amostra para a instância parada e continuidade da consulta à outra. O contêiner sem rede confirmou que o auxiliar recusa rodar diretamente fora do QEMU, inclusive com o marcador presente.

Passaram a suíte Go, vet, o detector de corridas para CLI, mídia e sistema e `govulncheck@v1.10.0 -mode=binary` com zero vulnerabilidades reportadas. A suíte com `--kernel --g729` encerrou com `CLI_VM_RESULT=0`, incluindo as quatro chamadas PCMA, a chamada mista via OpenSIPS e o rollback conferido por hash. OpenSSH, SCP legado, SFTP, rsync e PuTTY gráfico para Linux passaram no mesmo candidato. A repetição com a guarda revisada, `--g729` e o mesmo binário também encerrou com `CLI_VM_RESULT=0`. A ajuda mostrou `--rc2` e um argumento excedente retornou código 2. A prova RC.2 verifica áudio e atribuição de contadores em sessões sintéticas NG. Workers, quotas, latência e deadlines por instância continuam sem fonte integrada.

## Cotejo de sockets e contadores de rede

O candidato Linux amd64 Go 1.26.12 tem SHA-256 `b822a634885224e1fa7ee0d05873aa0d8c50f0a5065428235892b6384f6b7f27`. No guest Debian 13.7 isolado, o Doctor enumerou as tabelas IPv4/IPv6 do loopback, sem rota padrão, e observou zero nos quatro contadores de erros e descartes RX/TX. A coleta foi repetida no cenário de NG fora da porta esperada.

A sessão de operador, com `config:read`, consultou o artefato OpenSIPS depois do rollback. O cotejo confirmou `192.168.56.20:5060` e `127.0.0.1:15060` no inventário e nos listeners UDP exatos. Uma revisão com `192.168.56.99:5060` produziu código 1 e evidência do endereço e socket ausentes, enquanto o ID da operação ativa permaneceu igual. Uma sessão inválida produziu código 1 e manteve o inventário local disponível, sem a projeção esperada. A revisão independente identificou a restrição RFC1918 do compilador, levou ao ajuste do endereço da fixture e à validação das portas e do ID antes das consultas.

Passaram a suíte Go, vet, detector de corridas da CLI, mídia e sistema e `govulncheck@v1.10.0 -mode=binary` com zero vulnerabilidades reportadas. A VM encerrou com `CLI_VM_RESULT=0`, incluindo as chamadas PCMA, PCMA ↔ G.729 e por instância RC.2, com publicação e rollback conferidos por hash. OpenSSH, SCP legado, SFTP, rsync e PuTTY gráfico para Linux passaram no mesmo candidato. A prova de sockets cobre o namespace local e a revisão selecionada. NAT e endereços anunciados exigem evidência própria.

## Endereço de mídia anunciado e NAT

O candidato Linux amd64 Go 1.26.12 tem SHA-256 `1a1e1c96ed60b681f5e6155da1b74545901131c0e06689e4e505f003878ce0c3`. A [prova opt-in](verify-vm-media-nat.sh) usou Debian 13.7 e RTPengine 12.5.1.31-1 no guest sem interface externa. O roteador e o cliente foram criados em namespaces locais do guest. DNAT e SNAT se limitaram aos endpoints, ao endereço anunciado e à faixa RTP do teste.

O arquivo de configuração declarou `wan/192.0.2.20!198.51.100.20`. A CLI apresentou `192.0.2.20` no inventário Linux e NG e `198.51.100.20` somente como endereço de anúncio declarado. O Doctor confirmou a leitura da declaração. As respostas NG anunciaram `198.51.100.20` no SDP de ambas as pernas. Cada cliente recebeu 60 pacotes do endereço e da porta anunciados, com sequência e payload de referência preservados. Após DELETE, a lista NG ficou vazia.

As capturas filtraram UDP na faixa 31200–31299 em `cli-nat-lan` e `cli-client-wan`. Para cada um dos endpoints 198.51.100.30 e 198.51.100.31, houve 60 pacotes por direção no lado privado, com o relay em 192.0.2.20, e a mesma contagem no lado anunciado, com o relay em 198.51.100.20. Os PCAPs sintéticos ficaram no guest temporário. Os SHA-256 foram `2514c62e48dbe1ea7d24b1c7c8affe317d969180890436dacfe47f73e5eb8c41` no lado interno e `86fd41c8e1d5663e94aa398f4a3f4d505878fddd2bf2a9242401630ce189d365` no lado externo.

A revisão confirmou a separação entre a declaração, a amostra NG e o tráfego traduzido e acrescentou uma guarda para o namespace dedicado. Os testes Go cobrem IPv4/IPv6, alias, seletores dinâmicos, duplicatas e omissão de conteúdo sensível. Passaram a suíte Go, vet, o detector de corridas da CLI, mídia e sistema, a auditoria `govulncheck@v1.10.0 -mode=binary` e o verificador de terminal com PuTTY para Linux. O auxiliar recusou execução fora de QEMU em contêiner separado. A execução combinada com `--nat --kernel --g729` terminou com `CLI_VM_RESULT=0`, incluindo RC.2, publicação e rollback. A evidência NAT cobre dois endpoints RTP IPv4 no cenário isolado.

## Consulta PostgreSQL no Doctor

O candidato Linux amd64 Go 1.26.12 tem SHA-256 `1843aca6dcdda6c7c996a5fee59347e4895bae2b2da14320e7181ee8affdb92c`. O [ensaio de contratos](verify-contracts.sh) obteve `PASS` em `postgresql-query` com autenticação peer, uma role sem privilégios administrativos e PostgreSQL 17 no guest Debian 13.7. Uma identidade sem autorização produziu `FAIL` na consulta enquanto `postgresql-ready` manteve `PASS`. Banco inexistente produziu `FAIL` e um valor no formato de parâmetro do libpq produziu `UNKNOWN`. Sem a opção, o check adicional ficou ausente. O teste injetou variáveis de conexão no ambiente externo e confirmou o socket convencional, sem publicar nome do banco ou marcadores do ambiente.

A revisão independente confirmou a lista de caracteres, a consulta fixa, o prazo e o tratamento de diagnósticos. Ela levou ao uso de flags explícitas de host e porta no wrapper Debian e a uma cópia executável exclusiva da fixture para testar a identidade sem acesso. Passaram a suíte Go, vet, detector de corridas para CLI, mídia e sistema, auditoria de binário com `govulncheck@v1.10.0` e os ensaios em OpenSSH, SCP legado, SFTP, rsync e PuTTY gráfico para Linux.

A execução integrada com `--kernel --g729 --nat` terminou com `CLI_VM_RESULT=0`. Também passaram os ensaios de áudio PCMA em userspace e kernel, transcodificação G.729, isolamento RC.2, NAT IPv4 e publicação com rollback por hash.

## Certificados TLS da revisão no Doctor

O candidato Linux amd64 Go 1.26.12 tem SHA-256 `06b457cb96871ca6bd8075f6d378c2bf0e7214383d0f3946f5fb28f6ad1abf1d`. No Debian 13.7 com OpenSIPS e os três módulos TLS oficiais 3.6.10-1, o [ensaio de contratos](verify-contracts.sh) validou e publicou pelo executor uma revisão TLS com CA efêmera, conferiu o hash ativo e consultou o Doctor usando uma sessão de operador. O check mostrou o período válido do domínio `p1_ingress`. Um cliente da fixture com certificado próprio verificou o servidor pela CA e confirmou igualdade exata entre o certificado recebido e o PEM indicado pela revisão. Ao substituir temporariamente o PEM por um link simbólico, o Doctor registrou `UNKNOWN`. Após restaurar o arquivo regular, voltou a `PASS`. A CLI preservou `SKIPPED` na ausência confirmada de revisão ou de TLS e `UNKNOWN` diante de sessão inválida.

A revisão independente confirmou o contrato do compilador e o gate de autorização, hash e geração. Os testes Go cobriram datas anteriores e posteriores ao período, cancelamento e omissão do artefato quando a integridade falha. Passaram a suíte Go, vet, detector de corridas para CLI, mídia e sistema, auditoria de binário com `govulncheck@v1.10.0` e a regressão de terminal em OpenSSH, SCP legado, SFTP, rsync e PuTTY gráfico para Linux.

A VM com `--kernel --g729 --nat --tls` encerrou com `CLI_VM_RESULT=0`. A prova externa à CLI comparou o PEM com o listener controlado da VM. A operação da CLI continua somente leitura sobre o artefato e os PEMs locais.

## Ocupação da fila CDR no Doctor

O candidato Linux amd64 Go 1.26.12 tem SHA-256 `4b65b902c16e4d37dc5993e667ecc07e42418159da585cd5770676fcbb937838`. O [ensaio de contratos](verify-contracts.sh) usou o spool real em unidade transitória systemd, PostgreSQL 17 e Management API no Debian 13.7 isolado. A fila iniciou vazia. O Doctor confirmou leitura via sessão de operador e credencial de scrape, e omitiu o resultado sem a opção. A API recusou uma sessão inválida e o Doctor preservou `UNKNOWN`, sem evidência de fila.

O spool admitiu um evento em JSON canônico enquanto a role local estava sem acesso às tabelas CDR. Com limite de um evento, o Doctor observou um evento pendente e registrou `FAIL`. Após a concessão de escrita à role descartável, o replay gravou uma sessão comercial no PostgreSQL, a ocupação voltou a zero e o Doctor retornou a `PASS`. Depois de parar a origem, a consulta voltou a `UNKNOWN`. O relatório omitiu credenciais e identidade do evento. A primeira execução confirmou autorização e rejeitou o evento da fixture com espaçamento incompatível com o protocolo. A repetição corrigida encerrou com `CLI_VM_RESULT=0` sob `--kernel --g729 --nat --tls --cdr`.

A revisão independente confirmou que a nova consulta reaproveita o cliente local sem redirecionamentos e conserva o comportamento das rotas JSON. Os testes Go cobriram os dois limites, campos ausentes, duplicatas e estado do replay opcional. Passaram a suíte Go, vet, detector de corridas para CLI, mídia e sistema, auditoria de binário com `govulncheck@v1.10.0` e regressões em OpenSSH, SCP legado, SFTP, rsync e PuTTY gráfico para Linux.

## Fila de implantação no Doctor

O candidato Linux amd64 Go 1.26.12 tem SHA-256 `a72881f0030903b2f1debf67b39dc3f04dfe9ac2741201e64abcc94dbb34d52b`. A [prova de contratos](verify-contracts.sh) em Debian 13.7 usou PostgreSQL 17, a Management API e o executor real. Uma sessão de operador com `config:read` conferiu ausência de solicitações, pendência, falha inicial e rollback aplicado. O verificador confirmou IDs, tipo, horários e o estado do slot. A API recusou uma segunda publicação com HTTP 409 enquanto a primeira estava pendente. Sem token o check ficou ausente. Com sessão inválida ficou `UNKNOWN`, sem evidência administrativa.

Uma divergência deliberada do arquivo ativo levou o executor a registrar recuperação requerida. A API manteve a revisão anterior como aplicada e recusou uma nova solicitação com HTTP 409. O Doctor mostrou `FAIL` e slot ocupado. O verificador preparou uma cópia de segurança da revisão conhecida, restabeleceu os bytes esperados e executou o procedimento real de recuperação. Ao final, a revisão ativa e o hash permaneceram iguais. O Doctor passou a `WARN` para a falha encerrada, com slot livre.

A revisão independente confirmou o uso da mesma consulta autorizada da integridade e a adoção da resposta mais recente quando há reconfirmação. Os testes Go cobriram `applying`, mudanças concorrentes, falha na reconfirmação e metadados contraditórios. Passaram a suíte Go, vet, detector de corridas para CLI, mídia e sistema, a auditoria com `govulncheck@v1.10.0` e a regressão SSH com OpenSSH, SCP legado, SFTP, rsync e PuTTY para Linux. A VM com `--kernel --g729 --nat --tls --cdr` encerrou com `CLI_VM_RESULT=0`.

## Contadores do SIP Ladder no Doctor

O candidato Linux amd64 Go 1.26.12 tem SHA-256 `4bb88d3cb64b07ec1450f2432eaaa6a2fbfb6dc916fcba7df4f7d73fe1108956`. O [ensaio do SIP Ladder](verify-sip-ladder-counters.py) usou o coletor real, journal e PostgreSQL 17 no Debian 13.7 isolado. Com uma amostra, o Doctor mostrou os totais e manteve `UNKNOWN` para a comparação. O verificador submeteu oito datagramas HEP sintéticos do loopback em um intervalo de contenção de escrita, com capacidade de um evento na fila. Entre as duas amostras da mesma execução, o Doctor registrou `WARN`, delta de seis descartes por fila cheia e dois metadados persistidos, conferidos no PostgreSQL. Após reiniciar o coletor, a amostra anterior foi excluída e a resposta voltou a `UNKNOWN` sem evidência. O relatório omitiu o texto do journal, o Call-ID e o identificador do trace.

A primeira execução confirmou a origem, os dois relatórios e a recusa de datagramas vindos da porta efêmera do produtor de teste. A repetição vinculou o produtor sintético à porta de origem reservada. A suíte com `--tls --cdr --ladder` encerrou com `CLI_VM_RESULT=0`, incluindo áudio PCMA em userspace, CDR, TLS e publicação, rollback e recuperação. A revisão independente conferiu os filtros por boot, unidade, PID e invocação, a reconfirmação e os limites de tempo e saída. Passaram a suíte Go, vet, detector de corridas para CLI, mídia e sistema, auditoria de binário com `govulncheck@v1.10.0` e regressão de terminal em OpenSSH, SCP legado, SFTP, rsync e PuTTY gráfico para Linux.

## Regressão consolidada e compatibilidade da integração

O candidato de `fb00b28`, SHA-256 `4bb88d3cb64b07ec1450f2432eaaa6a2fbfb6dc916fcba7df4f7d73fe1108956`, encerrou com `CLI_VM_RESULT=0` sob `--kernel --g729 --nat --tls --cdr`. A regressão confirmou as chamadas PCMA com e sem diagnóstico em userspace e kernel, transcodificação G.729, isolamento RC.2, NAT, contrato de fila CDR e publicação, rollback, recuperação e mTLS. A prova separada `--tls --cdr --ladder` do mesmo SHA-256 registra os contadores reais do SIP Ladder.

A série foi aplicada a uma exportação descartável da referência `78e6dd6`, sem escrever nas branches de origem. A exportação inicial converteu finais de linha para CRLF. A repetição preservou LF nos blobs e a aplicação passou. A suíte Go, vet e o detector de corridas passaram na árvore combinada. O build Go 1.26.12 reproduziu o candidato byte a byte. Em outro contêiner isolado, PostgreSQL, Management API, Node Agent, compilador OpenSIPS, RBAC, trunks, simulador e enfileiramento passaram com os binários construídos dessa exportação.

## Continuidade com duas chamadas sobrepostas

O candidato Linux amd64 mantém o SHA-256 `4bb88d3cb64b07ec1450f2432eaaa6a2fbfb6dc916fcba7df4f7d73fe1108956`. Na VM Debian 13.7 com OpenSIPS 3.6.10-1 e RTPengine 12.5.1.31-1, o [ensaio PCMA](verify-vm-call.sh) repetiu duas chamadas com a taxa SIPp configurada em 4 chamadas por segundo e duas vagas, pelo caminho userspace. As respostas 200 aos INVITEs e BYEs confirmaram dois diálogos completos em cada condição, sem diagnósticos e com `media sessions`, `media status`, `sip status`, `health` e Doctor. A CLI confirmou duas sessões ativas na condição com diagnóstico e zero ao final de ambas.

O [analisador da captura](verify-vm-parallel-audio.py) confirmou as portas 21000 e 21002 no UAC, 22000 e 22002 no UAS, 200 pacotes RTP por fluxo sem duplicatas nem amostras ausentes e quatro segundos de tom em 20/20 janelas por fluxo. A sobreposição dos diálogos estabelecidos foi de 7,262 s sem diagnóstico e 7,296 s com diagnóstico. Os dois tempos de INVITE a 200 foram 14,184 e 17,427 ms na primeira condição e 14,062 e 38,689 ms na segunda. São observações individuais em QEMU.

A revisão independente conferiu os guardas de isolamento e os critérios de sobreposição SIP e áudio por fluxo. O parser aceitou 4,8 s e recusou 2,8 s em entradas de teste. A suíte com `--parallel --kernel --g729` encerrou com `CLI_VM_RESULT=0` e repetiu as provas separadas de encaminhamento em kernel, transcodificação e isolamento RC.2. [Protocolo para a comparação sob carga](INTEGRATION_PLAN.md#comparação-de-desempenho-da-cli)

## Política de segurança compilada da revisão aplicada

O candidato Linux amd64 Go 1.26.12 tem SHA-256 `f80813dbf89a124332a7a04291c8ec4c8205e9e9b2b32006b0eaa951be3100ef`. Em Debian 13.7, a [prova administrativa](verify-contracts.sh) validou e aplicou pelo executor real uma revisão OpenSIPS com limite global de 18 CAPS e limite de ingresso de 7 CAPS. A sessão de operador conferiu a integridade, os dois limites, uma regra de origem e a negativa padrão de ingresso. O verificador excluiu o IP de origem da projeção. A CLI omitiu a projeção sem token e diante de sessão inválida ou divergência de bytes. Sem revisão aplicada, apresentou `SKIPPED`.

A mesma CLI mostrou as datas do PEM público da revisão TLS, sem caminho ou chave. A comparação independente com o certificado servido no listener mTLS também passou. O check projeta as diretivas compiladas. A prova de CAPS cobre a implantação e a leitura das diretivas. Ainda falta medir a aplicação dos limites sob carga da instalação.

A revisão independente levou à omissão de formatos de ingresso desconhecidos e à contagem de grupos por pipe. Os testes Go cobriram regras de origem e Digest, limites globais, de ingresso, direção e grupo, quotas simples e vetoriais e ausência de dados sensíveis. Passaram o teste Go global, vet, detector de corridas para CLI, mídia e sistema, auditoria de binário e regressões SSH. A VM com `--tls --cdr` encerrou com `CLI_VM_RESULT=0`, incluindo áudio PCMA em userspace, publicação, rollback, recuperação e fila CDR.

## ACL e limite de ingresso no fio

O candidato da CLI permaneceu com SHA-256 `f80813dbf89a124332a7a04291c8ec4c8205e9e9b2b32006b0eaa951be3100ef`. O [ensaio SIP](verify-sip-security-policy.py) usou QEMU Debian 13.7 sem rede externa, OpenSIPS 3.6.10-1 e RTPengine Debian 12.5.1.31-1. No controle com lab26, a VM validou o SHA-256 `576dc1311ef56fc2ce7b499b9fd728005b2214fe49634d368db899728e70fca1` do pacote e o manifesto dos cinco módulos extraídos antes de ativá-los apenas na fixture.

O executor aplicou a revisão com 18 CAPS globais e 1 CAPS no trunk de ingresso. O INVITE de origem fora da ACL recebeu 403, sem sinalização recebida no trunk esperado durante a observação e com NG vazio. O primeiro INVITE permitido chegou ao trunk e abriu uma sessão NG. A segunda tentativa dentro da janela recebeu 503 com o motivo de limite do trunk. A única sessão observada continuou sendo a da primeira tentativa. CANCEL completou nas duas pernas, com 200, 487 e ACK correlacionados. A sessão de mídia saiu da lista. Após a janela de limite, outra tentativa válida voltou a sair pelo trunk e foi encerrada com a mesma limpeza.

Nos controles com módulos Debian sem lab26, os códigos 403 e 503 foram observados. A sessão da tentativa admitida permaneceu listada durante a checagem após 486 e também na janela de sondagem de quatro segundos depois de CANCEL. As execuções interromperam o gate de limpeza. Essa observação vale para a composição da fixture e continua registrada separadamente. A execução com lab26, `--tls --cdr --security-wire`, encerrou com `CLI_VM_RESULT=0`. As provas seguintes registram o limite global, a quota de sessões e a limpeza após 486 com lab26. O desempenho sob carga segue pendente da bancada dedicada.

A revisão independente levou à recusa explícita de Python otimizado e à verificação da interface de loopback. A recusa com `-O`, o caminho padrão dos contratos, a suíte Go, vet e o detector de corridas passaram em contêiner. O binário publicado e o código executável da CLI permaneceram iguais nesta rodada.

## Limite global de ingresso no fio

A execução com `--tls --cdr --security-wire` usou o candidato SHA-256 `f80813dbf89a124332a7a04291c8ec4c8205e9e9b2b32006b0eaa951be3100ef`, Debian 13.7, módulos OpenSIPS lab26 com manifesto verificado e RTPengine Debian 12.5.1.31-1. O executor aplicou um perfil descartável de dois trunks de ingresso com 2 CAPS globais e 1 CAPS individual apenas no trunk primário. O relatório da CLI confirmou os dois limites a partir da revisão aplicada. O perfil de regressão sem a opção mantém o limite declarado de 18 CAPS globais e o trunk único.

O [ensaio SIP](verify-sip-security-policy.py) confirmou novamente 403 por origem e 503 por limite individual. Na janela separada do limite global, os dois trunks originaram uma tentativa cada. O novo INVITE no trunk secundário, sem limite individual, recebeu `503 Global Call Rate Exceeded`. O destino esperado ficou sem nova sinalização durante a observação e as duas identidades de sessão NG permaneceram iguais. O CANCEL da segunda tentativa admitida preservou a primeira. Após cancelar a primeira o NG ficou vazio. A origem secundária voltou a ser admitida depois da janela e encerrou sem sessão residual. A VM terminou com `CLI_VM_RESULT=0`.

A revisão defensiva confirmou o isolamento e a distinção das recusas. Os contratos normais em contêiner e a recusa de Python otimizado passaram novamente. A prova confirma o compartilhamento do limite global entre os dois trunks na fixture; a configuração usada, o pequeno número de tentativas e o ambiente QEMU delimitam a evidência.

## Quota de sessões por trunk no fio

A execução QEMU Debian 13.7, sem rede externa, usou o candidato SHA-256 `f80813dbf89a124332a7a04291c8ec4c8205e9e9b2b32006b0eaa951be3100ef`, OpenSIPS 3.6.10-1 com módulos lab26 e RTPengine Debian 12.5.1.31-1. O verificador conferiu o SHA-256 `576dc1311ef56fc2ce7b499b9fd728005b2214fe49634d368db899728e70fca1` do pacote lab26 e o manifesto dos módulos. O perfil `--tls --cdr --security-wire` aplicou uma revisão descartável com uma vaga no trunk primário, 1 CAPS nesse trunk e 2 CAPS globais. A CLI confirmou uma reserva compilada com mínimo e máximo de uma sessão.

O [ensaio SIP](verify-sip-security-policy.py) manteve o primeiro INVITE pendente por 1,2 s para atravessar as janelas dos CAPS. O segundo INVITE recebeu `503 Trunk Session Capacity Unavailable`. Durante 150 ms o destino esperado ficou sem nova sinalização e a lista NG preservou a identidade original. O CANCEL correlacionado recebeu 200 e 487, seguido do ACK. A lista NG ficou vazia. Depois da janela de CAPS, o mesmo trunk voltou a admitir e o cancelamento final deixou a lista vazia. A VM terminou com `CLI_VM_RESULT=0`.

A revisão defensiva verificou o isolamento, as janelas dos CAPS e a correlação das transações. O perfil padrão passou nos contratos em contêiner sem rede e o auxiliar recusou Python otimizado. O ensaio usou chamadas pendentes e observou o destino previsto na fixture. A bancada de capacidade segue pendente.

## Liberação de sessão após 486

Em QEMU Debian 13.7 sem rede externa, a execução `--tls --cdr --security-wire` usou o candidato SHA-256 `f80813dbf89a124332a7a04291c8ec4c8205e9e9b2b32006b0eaa951be3100ef`, OpenSIPS 3.6.10-1 e RTPengine Debian 12.5.1.31-1. A VM conferiu o pacote lab26 por SHA-256 `576dc1311ef56fc2ce7b499b9fd728005b2214fe49634d368db899728e70fca1` e seu manifesto.

O trunk primário admitiu um INVITE e abriu uma sessão NG. O destino devolveu `486 Busy Here` e recebeu do SBC um ACK com o mesmo Call-ID, Via e diálogo do INVITE. O UAC recebeu o 486 com seu Call-ID e CSeq e enviou o ACK na sua perna. Após o 486, a lista NG ficou vazia dentro da janela de quatro segundos. Depois da janela de CAPS, o mesmo trunk de uma vaga admitiu outra chamada. A nova sessão saiu da lista após CANCEL. A VM terminou com `CLI_VM_RESULT=0`.

A revisão independente verificou as guardas e a correlação SIP. A regressão em contêiner sem rede confirmou o perfil padrão e a recusa de Python otimizado. A evidência cobre o perfil lab26 e a resposta de ocupado para uma chamada pendente. [Ensaio SIP](verify-sip-security-policy.py)

## Revalidação da composição com o spool CDR

A consulta remota registrou `main` e `feature/luminor-sbc-v0.1` em `918ed7a9afd8c58a6368d10f5bd3e5710cfc41ab`, que inclui mudanças no spool CDR. A série da CLI até `85e099f0d5f5471b4eee0ea639967a25a5caec65` aplicou sobre uma exportação temporária sem sobreposição de caminhos desde a base comum `23607c93ea07e87cc304cb52302a78a7d91e04ad`. A exportação repetida com `core.autocrlf=false` preservou os hashes dos arquivos do Git. Em contêiner sem rede, Go 1.26.12 reproduziu o candidato publicado byte a byte, SHA-256 `f80813dbf89a124332a7a04291c8ec4c8205e9e9b2b32006b0eaa951be3100ef`. Passaram `go test ./...`, `go vet ./...` e o detector de corridas da CLI, CDR, mídia e sistema.

O executor, o bootstrap, a Management API, o Node Agent e o spool CDR foram construídos dessa mesma exportação. Em QEMU Debian 13.7 sem rede externa, a opção `--tls --cdr --security-wire` confirmou a saturação controlada da fila via socket de admissão, o replay em PostgreSQL e a origem indisponível após parar o spool. A execução também repetiu publicação, rollback, PCMA em userspace, mTLS e as recusas SIP com o lab26 autenticado. O resultado foi `CLI_VM_RESULT=0`. O recorte CDR em VM usou a admissão direta. A campanha de capacidade e estabilidade segue na bancada dedicada.

## OpenSSH nativo do Windows

O [verificador Windows](banner/verify-windows-openssh.ps1) executou `OpenSSH_for_Windows_9.5p2`, com LibreSSL 3.8.2 e os binários do System32. O servidor Debian descartável usou o candidato Linux amd64 SHA-256 `f80813dbf89a124332a7a04291c8ec4c8205e9e9b2b32006b0eaa951be3100ef`. O cliente se conectou ao loopback do contêiner por um proxy de entrada e saída padrão, com rede Docker desativada e sem portas publicadas. A chave de host conferiu e uma chave divergente foi recusada antes da execução de um comando remoto.

O login com TTY recebeu o aviso institucional antes da autenticação e o banner operacional com SGR azul, bloco Unicode e estado Unknown depois do login. Comandos remotos com e sem TTY retornaram apenas o conteúdo esperado em stdout. Upload e download via SCP legado e upload via SCP padrão com download via SFTP conservaram o SHA-256 da carga útil. A regressão Debian confirmou pseudo-TTY, OpenSSH, rsync e PuTTY 0.83 GTK/X11. A inspeção visual no Windows Terminal e PuTTY para Windows segue pendente.

## Disponibilidade e permissões no banner

Em QEMU Debian 13.7 sem interface de rede externa, o [verificador](verify-contracts.sh) habilitou o histórico do Node Agent real e usou o candidato SHA-256 `f80813dbf89a124332a7a04291c8ec4c8205e9e9b2b32006b0eaa951be3100ef`. O usuário comum executou `banner --login` em pseudo-TTY. O socket com modo 0660 inicialmente negou acesso ao usuário e a linha de mídia apareceu como `Unknown / Unknown`. Após atribuir ao socket o grupo da fixture, a permissão foi confirmada e o banner mostrou `Running / Healthy`.

Com o serviço RTPengine 12.5.1.31-1 parado pelo systemd, o mesmo usuário recebeu o banner completo com `Stopped / Unavailable`. A reinicialização do serviço e a atualização do histórico devolveram `Running / Healthy`. Após desligar o Node Agent e remover o socket pelo encerramento normal do processo, a CLI continuou exibindo o banner com `Unknown / Unknown`. Cada etapa exigiu saída com código zero. A VM completa usou `--tls --cdr --security-wire` e terminou com `CLI_VM_RESULT=0`. Os contratos sem executor passaram em contêiner sem rede.

## Cores antes da autenticação

A prova usou o candidato SHA-256 `f80813dbf89a124332a7a04291c8ec4c8205e9e9b2b32006b0eaa951be3100ef` e um aviso sintético com SGR 94 e reset SGR 0. No [console agetty em QEMU Debian 13.7](verify-systemd-vm.sh), a leitura da tty3 de 80 colunas confirmou primeiro plano 9 na amostra e 7 após o reset. A VM sem rede externa executou os testes de mídia e console e terminou com `CLI_VM_RESULT=0`.

Os [ensaios SSH em Docker sem rede](banner/verify-terminal.sh) confirmaram comportamentos distintos. O OpenSSH 10.0p2 do Debian escapou o ESC como a sequência textual `\033` em stderr redirecionado. O PuTTY 0.83 para Linux registrou `[94m` e `[0m` sem ESC na mensagem anterior ao login e registrou SGR com ESC no banner operacional. O [OpenSSH nativo do Windows 9.5p2](banner/verify-windows-openssh.ps1) retornou somente o texto da amostra em stderr redirecionado. Nos dois OpenSSH, stdout continuou reservado à saída do comando remoto. O aviso institucional de distribuição usa texto simples. A inspeção gráfica de Windows Terminal e PuTTY para Windows segue pendente.

## Inventário autorizado do nftables

O [ensaio em QEMU](verify-vm-call.sh) usou a opção `--kernel` e o candidato Linux amd64 SHA-256 `f80813dbf89a124332a7a04291c8ec4c8205e9e9b2b32006b0eaa951be3100ef`. Antes de iniciar as chamadas, a prova consultou o ruleset da fixture com a cadeia de encaminhamento do RTPengine. Como root, `security status` saiu com código zero e informou `inventory_read`. O próprio `nft` recusou a consulta como `nobody`. Nessa identidade, a CLI saiu com código 1 e apresentou `unknown` para o inventário.

A projeção registrou os listeners internos em loopback, respeitou o conjunto de campos previsto e omitiu os nomes da tabela e da cadeia. Os snapshots JSON do ruleset sem contadores, capturados antes e depois das duas execuções, foram iguais. O relatório marcou a efetividade do firewall como controle sem evidência. As chamadas PCMA em userspace e kernel completaram com áudio e drenagem. A VM isolada terminou com `CLI_VM_RESULT=0`.

## Comparação com a CLI da baseline

A [VM Debian 13.7](verify-systemd-vm.sh) sem rede externa executou os dois binários contra o mesmo systemd e RTPengine. A referência Linux amd64 foi compilada da revisão `23607c93ea07e87cc304cb52302a78a7d91e04ad` com Go 1.26.12 e as flags de build do candidato. Seu SHA-256 `73412830bd65aae29d0851dd9285a286e2f4eed674e711d53d2e427b34ea119b` foi fixado no verificador. A montagem do candidato renomeado como referência foi recusada pelo checksum.

O primeiro ensaio identificou a troca da linha inicial de `media sessions`. O candidato corrigido tem SHA-256 `66a9816d335aa34b44a7b03b75b46a3a298c1375c5997fbcbaf4ca3a9ff88e34`. Uma exportação Git normalizada reproduziu o mesmo SHA-256. A repetição confirmou os campos JSON e o prefixo textual de `version`, `status`, `health`, `sip status`, `media status` e `media sessions` com os serviços ativos. Com OpenSIPS parado e depois com NG inacessível, os comandos afetados conservaram os campos e códigos de saída previstos. A comparação normalizou somente a porta UDP efêmera de origem em mensagens NG de erro. Com 65 sessões de mídia, ambos listaram 64 IDs únicos e sinalizaram o limite. A lista ficou vazia depois da drenagem.

A [prova da API real](verify-contracts.sh) comparou versões e resultados de consulta de implantação, e confirmou HTTP 401 para a sessão revogada nos dois binários. A VM retornou `CLI_VM_RESULT=0`. Também passaram os contratos comuns sem a baseline, a suíte Go, vet, detector de corridas da CLI, mídia e sistema, e as regressões SSH em Debian e Windows, SCP, SFTP, rsync e PuTTY GTK/X11.

## Projeção sanitizada do pacote de suporte

O candidato Linux amd64 SHA-256 `057bfb935073a3b7adfa30b019a4f16bc49a619259e61b80ba7ebf870f9078bf` incluiu no pacote as contagens de rotas por família IP e os agregados do RTPengine. Em testes Go, a fixture com zero rotas preservou o zero observado, deixou a família indisponível sem projeção e excluiu campos não permitidos. O teste do tar conferiu as entradas, os hashes, os modos e a ausência dos marcadores privados do journal e da interface. A exportação Git reproduziu o candidato byte a byte.

Em QEMU Debian 13.7 sem rede externa, o pacote real trouxe contagens IPv4 e IPv6, modo e contadores agregados de mídia e manifesto com versão da CLI e política `luminor-support-allowlist-v2`. Os checksums das entradas conferiram. Após publicação e rollback reais, um operador com `config:read` obteve exatamente os IDs da revisão aplicada e da implantação. O pacote omitiu esses IDs sem opção, com sessão viewer cuja consulta de configuração retornou HTTP 403 e com divergência no arquivo local. O comparativo com a CLI legada também passou.

Passaram os testes Go, vet, detector de corridas para CLI, mídia e sistema, os contratos padrão e as regressões SSH e de transferência de arquivos. A VM com `--tls --cdr --security-wire --legacy-cli` encerrou com `CLI_VM_RESULT=0`. [Verificador de contratos](verify-contracts.sh) · [Verificador QEMU](verify-systemd-vm.sh)

## Capacidades do binário no Doctor

Na VM Debian 13.7 sem rede externa, o candidato Linux amd64 SHA-256 `3b021434d937881939ed9f23599b9f77aa85006ceb3defdd22bc4853c6d9336e` apresentou em `doctor --media-codecs` o mesmo inventário de `media codecs`, inclusive PCMA, PCMU e G.729 bidirecionais e QCELP somente decodificável. A execução padrão do Doctor ficou sem o check opcional.

O [verificador](verify-systemd-vm.sh) cobriu a falha ao mascarar o executável somente no namespace de montagem da invocação do Doctor. O check retornou `UNKNOWN` com evidência nula e o ping NG continuou em `PASS`. A consulta feita fora desse namespace recuperou o inventário original. A mesma VM confirmou a conversão PCMA ↔ G.729 no fio, preservou as saídas comparadas com a CLI legada e encerrou com `CLI_VM_RESULT=0`.

Passaram `go test ./...`, `go vet ./...`, o detector de corridas da CLI, mídia e sistema, e as regressões OpenSSH, PuTTY para Linux, SCP, SFTP e rsync. O candidato foi compilado a partir de uma exportação Git com Go 1.26.12.

## Resposta HTTP da Management API no Doctor

O candidato Linux amd64 SHA-256 `89d0e7517aa450e7035ef0950ef9f80b655f0db1c4a5a916166e38d0f890848c` consultou a rota protegida local sem credencial. Em contêiner Debian e na VM QEMU sem rede externa, a Management API real retornou a recusa esperada e o Doctor registrou `PASS` com evidência 401. Após parar o processo da API na VM, o check registrou `UNKNOWN` com evidência nula e o ping NG registrou `PASS`.

Os testes Go verificaram a ausência do cabeçalho de autorização, a recusa esperada, o redirecionamento sem segundo acesso, a resposta 401 com outro conteúdo, o limite do corpo e o prazo da consulta. Uma resposta de sucesso em rota protegida produziu `WARN`, inclusive com corpo acima do limite. O relatório publicou o código HTTP e o resultado da observação.

Passaram a suíte Go, vet, o detector de corridas da CLI, mídia e sistema e as regressões SSH em Debian e Windows. A VM com `--legacy-cli` executou o comparativo com a baseline, a chamada PCMA e os contratos reais e encerrou com `CLI_VM_RESULT=0`. [Verificador de contratos](verify-contracts.sh) · [Verificador QEMU](verify-systemd-vm.sh)

## Auditoria Go do candidato a1637d8

Em 15/12/2026, a exportação Git de `a1637d88232df35ba8bc3781fe518bcdbfb61f8f` foi analisada em contêiner Linux amd64 com Go 1.26.12 e sem interface de rede externa. O binário conferiu pelo SHA-256 `89d0e7517aa450e7035ef0950ef9f80b655f0db1c4a5a916166e38d0f890848c`. O catálogo oficial foi baixado em 15/12/2026 às 06:38 UTC, com índice atualizado em 11/12/2026 às 21:51:05 UTC e SHA-256 do ZIP `67c6de7baab4bbcd65ab825ad0d10bb57ad2e7cca45fa7219fb84b42f568aae2`. [Catálogo oficial do Go](https://go.dev/doc/security/vuln/database)

O `govulncheck`, compilado das fontes em cache de `golang.org/x/vuln@v1.10.0`, usou `-db file:///database`. A análise em modo binário do candidato e a análise de fonte com `-test ./...` terminaram com código zero e zero achados do scanner no catálogo consultado. Na mesma exportação, passaram `go test ./...`, `go vet ./...` e `go test -race ./...`.

Os SHA-256 dos registros locais são `7ef9663cefeaf3416fef3b64e00d312c10688fe843974045a8f433b34ce70c11` para a auditoria e `2f00f731694e7b4f14bb454d274bcf1ee7ec2dd41b83a74c9856b654c4481bf1` para os testes, vet e detector de corridas.

## Integridade local do bundle de upgrade

O candidato Linux amd64 SHA-256 `b2964d798cda0a3db46a713c17c35e3c073ab291f63a90486bc85a00ebd8ea1c` processou em Debian 13, dentro de contêiner sem rede, um bundle produzido por `installer/packages/build-unified-bundle.sh` com conteúdo sintético. A CLI verificou 14 arquivos no escopo `manifest_integrity`, informou `debian_13_amd64_runtime` e registrou o executor como indisponível. Os hashes antes e depois da leitura coincidiram. Um digest raiz divergente e um pacote adulterado retornaram código 1.

Os testes Go cobriram a cadeia dos dois manifestos, entradas duplicadas e caminhos inesperados, links, FIFO, cancelamento e limite de leitura. O teste legado do comando sem opções confirmou código 1. Passaram `go test ./...`, `go vet ./...` e `go test -race ./...` sobre a exportação Git que produziu o candidato. A regressão com a CLI legada em QEMU encerrou com `CLI_VM_RESULT=0`. Passaram também os contratos reais em contêiner e os ensaios SSH e de transferência. O govulncheck em modo binário retornou zero achados no catálogo oficial de 11/12/2026.

## Integridade local do conjunto de recuperação

O candidato Linux amd64 SHA-256 `16efaf410c0aedd3f6eb773bbb56233d34aec9cd12787a95669cbef5d8f9fcbd` verificou o formato de manifesto de [backup integrado](../../../lab/backup-integrated-clean-debian.sh) em Debian 13 sem rede. A fixture tinha um dump em formato custom gerado pelo PostgreSQL 17.12 e dados e credenciais sintéticos. `pg_restore --list` conferiu o catálogo do dump. A CLI verificou nove arquivos, reportou o executor indisponível e preservou o manifesto, seus arquivos e o dado sintético no banco. A revisão divergente e a adulteração da credencial sintética falharam. O ensaio terminou com `RESTORE_PREFLIGHT_RESULT=0`.

A revisão independente conferiu a lista fixa, o diretório privado, a autenticação do manifesto antes da leitura das entradas, a comparação de revisão e o recorte do relatório. Os testes Go exercitaram também revisão malformada, manifesto divergente, diretório compartilhado, link simbólico e exclusão de marcadores sensíveis das saídas textual e JSON. Passaram `go test ./...`, `go vet ./...` e `go test -race ./...`. A checagem comprova integridade e igualdade da revisão informada dentro do formato de laboratório. A prontidão e a execução da restauração dependem de interface de produção homologada.

A VM QEMU com `--legacy-cli` encerrou com `CLI_VM_RESULT=0`, preservou as saídas legadas comparadas e confirmou áudio PCMA nas duas direções com e sem diagnósticos. Passaram também os contratos reais em contêiner e os ensaios de OpenSSH no Debian e Windows, SCP, SFTP, rsync e PuTTY GTK/X11. O govulncheck em modo binário retornou zero achados com o catálogo oficial de 11/12/2026.

## Preparação da inspeção visual no Windows

No candidato Linux amd64 `16efaf410c0aedd3f6eb773bbb56233d34aec9cd12787a95669cbef5d8f9fcbd`, a execução de `verify-windows-openssh.ps1 -Visual` confirmou o hash, recusou uma chave de host divergente e gerou a chave PuTTY da fixture em contêiner sem rede. A finalização removeu o contêiner e o diretório temporário. A revisão independente conferiu o isolamento, as chaves e a limpeza. A preparação visual fixou TERM=xterm mesmo quando a sessão do executor usou TERM=dumb. Passaram o modo padrão com OpenSSH nativo e os ensaios Debian de OpenSSH, SCP, SFTP, rsync e PuTTY GTK/X11. A renderização gráfica em Windows Terminal e PuTTY para Windows permanece pendente. [Procedimento local](INTEGRATION_PLAN.md#inspeção-nos-clientes-windows-nativos)

## Revalidação da composição sobre 0505cd9

A exportação descartável de `0505cd990d10a5a29d189106a15b48bbdfb30e6b` com a série da CLI até `475ce754f77257086179578ca410c83296bf12bb` reproduziu byte a byte o candidato Linux amd64 SHA-256 `16efaf410c0aedd3f6eb773bbb56233d34aec9cd12787a95669cbef5d8f9fcbd`. Passaram `go test ./...`, `go vet ./...`, `go test -race ./...` e os contratos em Debian com PostgreSQL 17, Management API e Node Agent recompilados.

O [verificador QEMU](verify-systemd-vm.sh) em Debian 13.7 terminou com `CLI_VM_RESULT=0` usando `--legacy-cli --parallel --cdr` e somente loopback. O comparativo confirmou saídas anteriores, limite NG e consultas administrativas. O executor validou aplicação, rollback e recuperação com hashes conferidos. A saturação do CDR Spool foi observada pelo Doctor e o replay foi confirmado no PostgreSQL após restabelecer a permissão de escrita da fixture. O diagnóstico voltou a indicar origem indisponível ao parar o spool.

Duas chamadas PCMA se sobrepuseram por 7,272 s no controle e por 7,264 s com os diagnósticos. Os tempos INVITE–200 observados foram 11,794 e 21,637 ms no controle e 18,257 e 21,742 ms com diagnósticos. As quatro pernas de cada condição tiveram áudio íntegro e a lista NG ficou vazia após drenagem. O tamanho da amostra e o QEMU delimitam a prova à continuidade funcional. A comparação de carga em bancada dedicada e a inspeção visual nativa no Windows seguem pendentes.

## Catálogo administrativo de papéis

O candidato Linux amd64 SHA-256 `654746254c44b8e9e22632e9d39bbfb148de102246cb341a7dc69ad79599e0ad` consultou a Management API real, com PostgreSQL 17, em contêiner Debian e na VM QEMU sem interface externa. A sessão administrativa obteve os papéis admin, operator e viewer. A API retornou 403 para o operador e 401 para a sessão inválida. A CLI devolveu código 1 nas duas recusas, omitiu as contagens e preservou o inventário local. O comando sem a opção omitiu a projeção administrativa.

A revisão defensiva conferiu o escopo do bearer token e a lista positiva. Os testes Go cobriram resposta acima de 16 KiB, redirecionamento recusado, resposta inválida e exclusão de campos livres. Passaram a suíte Go, vet, detector de corridas, auditoria de dependências do binário no catálogo Go de 11/12/2026 e os ensaios SSH e de transferência. A VM com `--legacy-cli` encerrou com `CLI_VM_RESULT=0` após o comparativo de compatibilidade, PCMA com e sem diagnósticos e contratos administrativos. [Verificador de contratos](verify-contracts.sh)

## Negociação TLS de um listener local

O candidato Linux amd64 SHA-256 `7f7adf33a08890434fdc4f40fe16d298b00de8276f3b4a840584ccfea22383e2` conferiu o TLS do OpenSIPS 3.6.10 em `192.168.56.20:5061`, endereço de interface da VM Debian 13.7 sem NIC externa. A CLI apresentou versão, cifra, validade e o mesmo SHA-256 do DER público do certificado de servidor configurado no ensaio. A negociação usou a identidade de cliente descartável da fixture. Uma CA divergente, um nome de servidor divergente e um PEM de cliente com modo 0644 retornaram código 1, com o estado específico e sem metadados de negociação.

Os testes Go cobriram endereço de destino fora do namespace, destino por nome, timeout e ausência de payload HTTP no servidor de teste. A revisão defensiva conferiu o IP de origem e a reconfirmação da interface antes do handshake. Passaram os testes Go, vet, detector de corridas, a auditoria defensiva do binário, os contratos em contêiner e os ensaios SSH Linux e Windows. A VM com `--legacy-cli --tls` concluiu com `CLI_VM_RESULT=0` após as provas de compatibilidade e de áudio PCMA. [Verificador Debian](verify-contracts.sh)

## Amostragem da CLI para a bancada dedicada

Os [testes do amostrador](test-sample-cli-load-window.py) passaram em contêiner Debian 13 sem rede. Sete casos conferiram execução serial, saídas descartadas, baseline sem subprocessos, detecção de hash inválido e de evidência preexistente, troca do caminho com descritor preservado, rodadas omitidas e encerramento de descendentes após timeout ou sinal.

O teste de fumaça usou o candidato Linux amd64 SHA-256 `7f7adf33a08890434fdc4f40fe16d298b00de8276f3b4a840584ccfea22383e2`. Duas janelas de cinco segundos confirmaram zero execuções na referência e os comandos `health`, `doctor` e `media sessions` em série na janela ativa. Os três devolveram código 1 com os serviços ausentes no contêiner. O verificador encerrou com `CLI_WINDOW_SMOKE_RESULT=0`. A prova qualifica a preparação e o registro das janelas. QG7 de capacidade depende da série em bancada dedicada com gerador externo. [Procedimento de amostragem](INTEGRATION_PLAN.md#amostragem-da-cli-durante-a-carga)

## Correlação da amostragem com chamadas PCMA

No QEMU Debian 13.7 sem NIC externa, `--legacy-cli --sample-window` testou o candidato Linux amd64 SHA-256 `7f7adf33a08890434fdc4f40fe16d298b00de8276f3b4a840584ccfea22383e2`. A captura SIP confirmou duas chamadas estabelecidas durante toda a janela de referência de 4,072 s, com zero invocações, e durante a janela ativa de 4,071 s, com `health`, `doctor` e `media sessions` em série. O último 200 do INVITE e o primeiro BYE delimitaram cada janela. Os timestamps UTC e os intervalos monotônicos passaram pela checagem de coerência.

Em ambas as condições, cada uma das quatro direções de mídia entregou 200 pacotes PCMA sem duplicação ou amostras ausentes. Os tons esperados foram confirmados em 20 de 20 janelas e a lista NG voltou a zero após o BYE. A VM encerrou com `CLI_VM_RESULT=0`. A suíte do amostrador também rejeitou um probe anterior à janela e dois probes com horários sobrepostos. O ensaio confirma continuidade funcional e correlação da evidência. A comparação de capacidade e custo em bancada dedicada continua pendente. [Procedimento QEMU](INTEGRATION_PLAN.md#ensaio-do-amostrador-com-chamadas-em-vm)

## Prévia de cabeçalhos SIP pelo simulador

O candidato Linux amd64 SHA-256 `cc86950065c9313c5c7fa665171ce460451b0f7f683f049ac24015099140007e` apresentou pela Management API real o INVITE inicial e a resposta 200 OK sintéticos antes e depois das regras de cabeçalho. O operador usou uma sessão com `config:read`, e os dois resultados preservaram os hashes da mesma revisão. A API recusou sessão inválida com 401 e uma resposta enviada como prévia de INVITE com 422. O executor confirmou que as simulações deixaram a fila intacta.

A prova manteve a seleção numérica legada e confirmou a regra V2, o trunk de saída e a transformação de A 6000 para 6100 e B 7000 para 7100. O horário de teste com offset RFC3339 chegou ao simulador em UTC. Os testes Go recusaram link simbólico, diretório, NUL, UTF-8 inválido e arquivo acima do contrato. Passaram Go, vet, detector de corridas, auditoria das dependências do binário e regressões SSH. Em QEMU Debian 13.7 com `--legacy-cli`, os contratos e o áudio PCMA passaram e o executor encerrou com `CLI_VM_RESULT=0`. [Verificador de contratos](verify-contracts.sh)

## Aceite do candidato na composição f4639a0

O GitHub confirmou `main` e `feature/luminor-sbc-v0.1` em `f4639a0cf49a8b17a38a402c99dd11d9744b44b8`. A exportação descartável recebeu os 85 caminhos da série da CLI até `e4018062ab1d9831f972e294c068b0fcb8a99094` sem sobreposição. O Go 1.26.12 produziu o Linux amd64 SHA-256 `cc86950065c9313c5c7fa665171ce460451b0f7f683f049ac24015099140007e`, idêntico byte a byte ao publicado.

| Ambiente | Resultado do candidato |
| --- | --- |
| Go Linux amd64 sem rede | `go test ./...`, `go vet ./...`, `go test -race ./...` e auditoria do binário sem achados do govulncheck |
| Debian 13 em contêiner | Management API, Node Agent e PostgreSQL 17 reais com RBAC, prévia SIP, simulação numérica e fila. Os checks de upgrade e restore verificaram 14 e 9 arquivos das respectivas fixtures e recusaram adulterações |
| QEMU Debian 13.7, `--legacy-cli --tls --cdr --ladder` | Comparativo com a CLI anterior, áudio PCMA, Support Bundle e journal, TLS local e mTLS da fixture, catálogo de papéis, prévia SIP, replay CDR, descartes SIP Ladder, publicação e rollback. `CLI_VM_RESULT=0` |
| QEMU Debian 13.7, `--kernel --g729 --nat --sample-window` | Provas do perfil NAT, PCMA em userspace e kernel, conversão bilateral PCMA ↔ G.729 e liberação dos contextos. As janelas do amostrador registraram zero e três diagnósticos enquanto os dois diálogos estavam estabelecidos. `CLI_VM_RESULT=0` |
| Clientes de terminal na bancada | OpenSSH Debian e Windows, SCP, SFTP, rsync e PuTTY GTK/X11. Console virtual Debian conferido nas VMs |

As verificações RC.2 com os binários internos Standard e Optimized continuam vinculadas aos hashes registrados nas provas anteriores. A inspeção gráfica em Windows Terminal e PuTTY para Windows, a comparação de carga no SBC dedicado com gerador externo e a aprovação da integração seguem pendentes.
