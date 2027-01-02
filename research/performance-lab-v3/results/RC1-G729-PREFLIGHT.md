# RC.1 · preflight offline da candidata G.729

O pacote c1640 da revisão 2c57e292 foi comparado com o pacote da fixture executada na VM. O SHA-256 é idêntico. Foram verificados os 19 arquivos do payload interno, a sintaxe do prerm e os três relatórios da prova systemd. A instalação experimental, a transição, o rollback e a purga têm evidência funcional. A medição de capacidade disponível refere-se ao executor nativo do laboratório. [Verificação do pacote](./rc1-c1640-package-release-integrity.json)

**Estado PROMISING.** O maior par aprovado no Ryzen é c624/300 s a 10 CAPS. O 4×1 reduziu em 22,95% a CPU do SBC por pacote NG e usou 98,28 MiB de RSS a mais. A candidata também passou c1500/300 s a 10 CAPS em ensaio individual. A promoção depende do ensaio de ativação opt-in e rollback e das janelas de homologação. A tabela a seguir mantém as identidades do preflight original baseado em c600/90 s. [Par aprovado](CONSOLIDACAO-FINAL.md#g729-c624-por-cinco-minutos-no-ryzen) · [Gates](../COMPLETION_CRITERIA.md)

| Entrada congelada | Identidade |
| --- | --- |
| Revisão do executor de ambos os braços | `548b0a455e14bd6a83104fe0abc18251b7a5c0fe` |
| RTPengine SHA-256 | `702e6f7fd98f1827bcea8fa7256316cd95bd05b7c9be1dbebc9282506a0356f8` |
| OpenSIPS SHA-256 | `29f2d909bf0d4443dd74f71d53913f2881d7866cae97d4376575114327534087` |
| SIPp SHA-256 | `d903da291250c18eaad8ae3f06bc2783797c00af65c5a7f8024aa70264ff58a8` |
| Relatório do par SHA-256 | `3e96035dbe05e5f8ae93db3d0ef7a84f20e799967d76dab7c9774f1111e9a357` |

O [planejador de laboratório](../multi-instance/plan.py) reproduziu os quatro campos observados por daemon no `result.json` dos dois braços. Foram usadas as vCPUs `16,18,20,22`, reserva de portas de 25% e sockets de controle NG em loopback.

| Perfil | vCPU por daemon | Porta NG | Pool RTP/RTCP |
| --- | --- | ---: | --- |
| Controle 1×4 | 16, 18, 20, 22 | 22250 | 32000–34999 |
| Candidata 4×1 | 16 | 22250 | 32000–32751 |
| Candidata 4×1 | 18 | 22251 | 32752–33503 |
| Candidata 4×1 | 20 | 22252 | 33504–34255 |
| Candidata 4×1 | 22 | 22253 | 34256–35007 |

A faixa efêmera observada no namespace padrão do WSL foi `32768–60999`. Ela sobrepõe o pool do controle e três pools da candidata. Antes de usar um layout persistente, confira a faixa efêmera efetiva e as reservas no namespace de destino, os sockets já ocupados e a cobertura da política nftables. Valide endereços de bind e mantenha o controle NG local. Essa checagem pertence ao ambiente de destino.

## Revalidação c1500 e faixa de portas para o ensaio de instalação

O planejador reproduziu a topologia 4×1 de c1500/300 s, com maior evidência sustentada no Ryzen a 10 CAPS. O artefato bruto tem SHA-256 `3b98d99415441047989b65bb964580f94a5e5a3e1e22ceb6d9da69de4ab2a283`, e o replay monotônico tem SHA-256 `192feee35c0cbc04b6335cfbef59fb19a47b16be3c98739eea4801b9fd9b74df`. O artefato mostrou afinidade por trunk, 375 chamadas por instância, reserva de 94 chamadas e zero sessões e portas em uso no fechamento em cada porta NG. O perfil medido aplicou `nice=5` ao spool CDR. [Carga e auditoria](CONSOLIDACAO-FINAL.md#confirmação-c1500-por-cinco-minutos)

| Set | vCPU | Porta NG | Pool observado c1500 | Pool alternativo para instalação local |
| --- | ---: | ---: | --- | --- |
| 50 | 16 | 22250 | 32000–33875 | 24000–25875 |
| 51 | 18 | 22251 | 33876–35751 | 25876–27751 |
| 52 | 20 | 22252 | 35752–37627 | 27752–29627 |
| 53 | 22 | 22253 | 37628–39503 | 29628–31503 |

A faixa efêmera do WSL observado permanece em 32768–60999, sem reservas de portas. Os quatro pools medidos incluem portas dessa faixa. O plano alternativo fica abaixo dela e foi conferido em namespace descartável, com 7.508 binds UDP simultâneos em loopback, dos quais 7.504 correspondem aos pools e quatro ao NG. O teste de bind comprova a disponibilidade no namespace criado. Na instalação é preciso conferir endereços de mídia, faixas efêmeras, reservas e sockets da máquina de destino. O ensaio com SBC, chamadas ativas, publicação da revisão e rollback ainda precisa de validação.

Para reproduzir o plano no namespace com a mesma faixa efêmera:

```sh
python3 research/performance-lab-v3/multi-instance/plan.py \
  --cpus 16,18,20,22 --instances 4 --calls 1500 \
  --first-port 24000 --last-port 32767 --reserve-pct 25
```

## Canário no SBC completo

A revisão `45f106f6` ativou os pools fixos de c1500 sob o canário funcional de 32 chamadas por 30 s a 10 CAPS. O Debian descartável usou as quatro vCPUs do SBC, um poller por instância, quatro shards SIPp e `nice=5` no spool CDR. A execução manteve média de 33 chamadas ativas e concluiu 384. SIP p99 de 1,862 ms e RTP p99 direcional máximo de 0,198 ms. Os quatro daemons registraram zero sessões e zero portas RTP em uso após a drenagem. Seus listeners desapareceram ao encerrar o ensaio.

O replay confirmou 245.762 registros de cabeçalhos RTP, 626 direções estáveis, o vínculo SIP/NG e os CDRs. As capturas verificadas registraram 21 números de portas usados tanto em endpoints SIPp quanto em endpoints RTPengine, sempre em IPs distintos. O SBC negociou o IP de mídia 192.168.56.20 nas duas pernas. O auditor passou os três recortes de payload. O perfil medido mantém o alcance de c32 para os pools fixos. O consumo de CPU desse canário funcional não é uma estimativa de capacidade. [Manifesto](../EXECUTION_STATE.json)

Use `LUMINOR_NATIVE_RC1_PORTS=1 LUMINOR_NATIVE_SHARD_COUNT=4 LUMINOR_NATIVE_CDR_NICE=5` na chamada do executor nativo com `passthrough_g729 32 30 4 10` e monitor externo. O guard reforçado em [8fcb9341](https://github.com/rafaelvalquer/Luminor_SBC/commit/8fcb9341) valida no gerador o modo nativo e a faixa efêmera efetiva. O comparador identifica a configuração de pools separadamente do perfil histórico.

## Retorno funcional à referência

O executor voltou a 1×4 com o opt-in desligado, após a remoção dos listeners da candidata. A primeira tentativa foi recusada antes da carga pela trava compartilhada, que uma regressão QEMU mantinha. O relançamento aguardou a saída da regressão e as verificações do WSL. A revisão `8fcb9341` usou apenas NG 22250, pool 32000–32159 e as quatro vCPUs no mesmo daemon. O OpenSIPS executou a configuração SHA-256 `e0465ab7d112da518ea3162ccbdcb8f534a5d2ccc6f6a37a26659fb64c6bb45f`.

A rodada c32/30 s a 10 CAPS concluiu 384 chamadas. O p99 SIP foi de 2,147 ms e o p99 RTP direcional máximo, de 0,101 ms. O replay conciliou 245.762 registros RTP, 626 direções estáveis, SIP/NG e CDR. O número de sessões, portas em uso e listeners remanescentes foi zero após o encerramento. A revisão da candidata e a de retorno tiveram pools distintos e foram qualificadas individualmente. O diretório histórico do braço candidato contém `1x4` no rótulo do executor. Seu manifesto e a configuração em execução comprovam quatro instâncias e quatro sockets NG. [Hashes](../EXECUTION_STATE.json)

## Fronteira com a publicação administrativa

O artefato bruto do canário contém `udp:127.0.0.1:2223` e tem SHA-256 `4823abdb403f116e693049154cdc5c1c9df0b0f0701cce75fde9b78fdf5c4ffd`. Após o renderizador P4, o artefato com os sets 50–53 tem SHA-256 `4e39b9b7b051eb6e01b351d8de60bcbadbf073006b34858f4d17f3e2bf0323b3`. O mesmo executor instalou os sockets NG e os pools e removeu os processos no teardown. O serviço de mídia empacotado valida apenas o socket padrão, e o deploy da API reinicia e verifica o OpenSIPS. [Compilador administrativo](../../../apps/node-agent/compiler.go) · [Serviço de mídia](../../../infrastructure/systemd/luminor-sbc-media.service) · [Readiness do deploy](../../../apps/config-deploy/readiness.go)

O contrato a implementar na branch experimental precisa ligar o perfil de mídia e os dois artefatos à mesma revisão, validar seus hashes e verificar por NG cada socket configurado antes de reabrir admissões. A mudança estrutural deve passar pela autorização de reinício já exigida pelo executor. A validação deve recusar a aplicação com sessões em curso e preservar o conjunto ativo até a drenagem autorizada. Se a prontidão de qualquer set falhar após a troca, o teste deve conferir a compensação das duas partes e a equivalência da revisão restaurada, incluindo chamadas funcionais após o rollback. O WSL do canário inicializa sem systemd em PID 1. Esse teste integrado exige o Debian descartável com systemd e o pacote experimental com cumprimento do contrato.

## Revisão selada e validação da fila administrativa

A branch experimental gera um manifesto determinístico a partir do perfil, do OpenSIPS antes do renderizador, dos hashes dos binários e do codec, da prioridade do spool e do plano G.729 c1500 com sets de 50 a 53. O auditor regenera o artefato e compara o manifesto com o hash vinculado ao resultado. O overlay CDR introduz dados por execução. Seu SHA-256 fica registrado separadamente, e o lançador confere o arquivo entregue ao OpenSIPS e o roteamento de mídia após o overlay. O selo identifica a revisão. A autorização de publicação continua a cargo do fluxo administrativo. [Implementação](https://github.com/rafaelvalquer/Luminor_SBC/commit/03c85e2c)

O canário da revisão selada concluiu 384 chamadas em c32/30 s a 10 CAPS. O replay aprovou os sete gates, a mídia em 626 direções estáveis, 245.762 registros RTP, SIP/NG e CDR. O p99 SIP foi de 1,995 ms e o maior p99 RTP direcional, de 0,222 ms. O manifesto tem SHA-256 `64d78c005d2609c0e684ca033be5d2b0a28c771eeece97214243931ecc51a432` e o OpenSIPS efetivo tem SHA-256 `297462755a959c466fe826e091c734e559c7b56bef765e2f42fcfb8cf2e0021b`. [Manifesto de evidências](../EXECUTION_STATE.json)

A fixture autenticou a API em loopback e usou o OpenSIPS efetivo do canário, com aprovação pré-semeada em PostgreSQL descartável para testar a trava. Publish e rollback responderam `409 rc1_media_draft`. O controle comum entrou em `pending` com HTTP 202. O banco registrou uma solicitação, pertencente ao controle, e zero solicitações RC.1. A regressão de geração com PostgreSQL também confirmou que recusar a revisão RC.1 preserva a geração ativa do controle. O ensaio verifica a recusa administrativa. A aplicação e a compensação coordenadas dos serviços em systemd continuam pendentes. [Fixture HTTP](https://github.com/rafaelvalquer/Luminor_SBC/commit/1e31a2ef)

## Observação de drenagem antes da troca

A sonda experimental consulta `b2be_list`, `b2b_list` e `tm:inuse_transactions` no MI privado antes e depois dos sockets NG. Para cada set, exige a lista NG completa e confere o contador de sessões. A fixture confere PID, instante de início e inode do socket antes e depois da consulta. Timeout, resposta incompleta, troca de identidade ou inventário não vazio impedem a conclusão de drenagem. A sonda preserva as chamadas e o plano de mídia e usa somente consultas locais. [Código](https://github.com/rafaelvalquer/Luminor_SBC/commit/46024691)

A leitura vazia deve ocorrer com admissões já fechadas, e o fechamento precisa sobreviver à substituição do processo e à compensação. O código local do OpenSIPS 3.6.10 mostra que `t_newtran()` torna a transação visível ao TM antes de retornar. A variável `$shv` de `cfgutils` é lida e escrita sob o mesmo lock. A proposta de gate para o INVITE inicial deve verificar o estado após registrar sua transação, sem repetir a criação caso a política CAC já a tenha feito. Os casos de aceitação incluem INVITE concorrente no fechamento, CANCEL e ACK em andamento, preservação de re-INVITE e BYE, arranque do sucessor com admissões fechadas e abertura só depois de verificar todos os NG da revisão. A prova atual observa a drenagem, enquanto o gate SIP e a transição systemd permanecem pendentes.

No Debian descartável do Ryzen, a fixture Bridge PCMA 4×1 nas portas NG 22230–22233 confirmou o estado inicial vazio e recusou drenagem com quatro diálogos ativos. Foram observadas oito entidades, quatro tuplas, 12 transações TM e uma sessão por NG. O ciclo passou CANCEL, re-INVITE e BYE, e terminou sem processos residuais. O snapshot final mostrou zero em TM, B2BUA e todos os NG. As gerações dos daemons e os inodes dos sockets se mantiveram. A prova usa as portas da fixture Bridge. O canário G.729 com pools de c1500 permanece registrado em sua seção. [Hashes da prova](../EXECUTION_STATE.json)

O rascunho em [b683f90b](https://github.com/rafaelvalquer/Luminor_SBC/commit/b683f90b) renderizou o gate fechado sobre a configuração RC.1 pré-CDR. O `opensips -C` aprovou o resultado em Debian, com o `cfgutils.so` empacotado no ambiente. A primeira tentativa buscou o módulo no runtime selado e falhou. O caminho explícito do módulo corrigiu o preflight. O rascunho preserva o marcador que impede publicação administrativa e modifica os bytes do artefato selado original. A ativação desse rascunho ainda exige validá-lo no ciclo SIP concorrente e incluí-lo no selo da revisão. [Hashes do rascunho](../EXECUTION_STATE.json)

## Primeira tentativa do bloqueio de admissões

Na fixture Bridge PCMA 4×1, a revisão `677d78ad` iniciou fechada, devolveu 503 ao INVITE inicial e recebeu o ACK. Ao abrir, a primeira chamada normal emitiu NG OFFER, mas a resposta 200 propagou o SDP do UAS sem âncora RTP. A captura não registrou NG ANSWER. A fixture abortou antes do INVITE concorrente e da drenagem.

O OpenSIPS 3.6.10 registra o callback de resposta local no `TMCB_REQUEST_IN` quando já existe contexto de mídia. A correção moveu `t_newtran` para depois de `rtp_relay_engage`, que prepara o contexto local, e antes de `b2b_init_request`, preservando a recusa inicial e a segunda checagem antes de encaminhar. A correção também verifica CANCEL antes de iniciar o B2BUA. Resta validar o caminho aberto com OFFER e ANSWER, a fronteira com 503 e ACK sem OFFER e a drenagem na mesma execução. Passaram 12 testes unitários RC.1 e 51 Bridge. [Correção](https://github.com/rafaelvalquer/Luminor_SBC/commit/109e1d32)

Evidências no diretório privado de laboratório `/var/tmp/luminor-rc1-admission-live.OPLxZDtM/proof`. SHA-256 da captura `2ea9f2f0554ed4e7de3df785e9bfd82b203a74a3cdc424aea0c41ea331581ab5`. SHA-256 do OpenSIPS efetivo `267d85706c1f27aeb4d0562d5fe50416f33c24a4c08c2db97ae6ed2507a5af12`.

## Fechamento com quatro diálogos ativos

Em Debian descartável no Ryzen, a revisão `109e1d32` restaurou OFFER e ANSWER NG. O ensaio abortou porque a fixture comparou listas com conjuntos. O replay da captura confirmou o 503 e o ACK do novo INVITE sem encaminhamento ou oferta, e os mesmos quatro identificadores NG antes e depois da recusa. A revisão `057d213d` usou a mesma representação de inventário no ciclo SIP, conferiu a geração das sessões e acrescentou uma amostra de mídia após fechar a admissão. [Manifesto](../EXECUTION_STATE.json)

O ensaio corrigido passou com Bridge PCMA 4×1. A admissão começou fechada e recusou um primeiro INVITE. Após a abertura, quatro chamadas foram estabelecidas, uma por NG 22230–22233. As quatro passaram CANCEL de uma tentativa paralela e re-INVITE dos diálogos ativos. A fixture fechou a admissão após testemunhar a transação TM de um novo INVITE, obteve 503 com ACK da mesma transação e verificou zero INVITEs de saída e zero ofertas NG desde a tentativa até o fim da captura. Cada chamada anterior recebeu oito pacotes com payload íntegro por direção após o fechamento, preservou sua sessão e completou o BYE. A leitura final encontrou zero entidades B2BUA, tuplas, transações TM e sessões NG sob as mesmas gerações de daemon. O namespace ficou vazio ao terminar. A captura teve 2.535 pacotes e zero descartes. [Executor](https://github.com/rafaelvalquer/Luminor_SBC/commit/057d213d) · [Hashes](../EXECUTION_STATE.json)

A prova funcional usa a fixture Bridge com uma pausa deliberada para reproduzir a concorrência. A próxima etapa é incluir o gate sem a pausa no selo G.729, validar o artefato efetivo e vincular a transição aos serviços do Debian descartável.

## Selo G.729 com admissão fechada

O renderizador vincula o bloqueio sem pausa ao selo G.729 opt-in e registra o SHA-256 do módulo cfgutils requerido. Sem a opção, o selo e o artefato do canário anterior foram reproduzidos byte a byte. Com a opção, o compilador CDR reutiliza a declaração única de cfgutils, e a verificação do OpenSIPS efetivo confere o caminho do módulo, o estado inicial e os dois blocos de admissão antes do B2BUA. Testes negativos rejeitaram a troca do hash, o arranque aberto e a remoção ou o deslocamento das checagens. Passaram 13 testes RC.1 e 51 Bridge. [Código](https://github.com/rafaelvalquer/Luminor_SBC/commit/92edfa23)

Em Debian descartável, o `opensips -C` aprovou a configuração G.729 efetiva com o overlay CDR. O preflight reutilizou o perfil e o OpenSIPS pré-overlay do canário de 384 chamadas e conferiu o hash do cfgutils diretamente no sistema de arquivos do Debian. O ensaio foi de sintaxe e reprodutibilidade do selo. A abertura do gate via MI privado após a prontidão dos quatro NG permanece como próxima prova em execução. [Hashes](../EXECUTION_STATE.json)

## Canário G.729 com abertura após prontidão

A revisão `b5dd2cc1` executou c32/30 s a 10 CAPS no Ryzen com o Perfil F completo, os pools 24000–31503 e o MI privado do mesmo UID do OpenSIPS. O executor confirmou o arranque fechado, enviou um INVITE G.729 que recebeu 503, verificou os quatro NG vazios e prontos em 22250–22253 e abriu a admissão via MI. O canário completou 384 chamadas, com média de 33 ativas, p99 SIP de 2,078 ms, p99 RTP direcional de 0,362 ms, RSS de 380,73 MiB e drenagem a zero. Passaram os sete gates convencionais e a cobertura da bancada. [Executor](https://github.com/rafaelvalquer/Luminor_SBC/commit/b5dd2cc1) · [Hashes](../EXECUTION_STATE.json)

A captura monotônica também registrou o INVITE de partida, o 503 e o ACK. O replay validou a transação completa sem INVITE de saída ou OFFER NG e conciliou integralmente os 4.224 datagramas SIP, 1.152 pedidos NG e 1.152 respostas NG da carga com o PCAP original. Foram auditados 245.762 registros RTP, os três recortes de payload e as origens CDR. O replay publicado reproduziu o relatório byte a byte. A prova estabelece o arranque fechado e a abertura do artefato selado no laboratório. [Auditor](https://github.com/rafaelvalquer/Luminor_SBC/commit/b1cc0853)

## Bancada systemd e perfil 1×4 de retorno

Uma VM Debian descartável com kernel 6.12.122 iniciou systemd 257 como PID 1 sob QEMU 10.0.13. A VM iniciou sem NIC, a unidade de prova usou somente loopback em sua rede privada e os serviços de produto estavam ausentes. O marcador passou no console serial e a VM desligou normalmente. O primeiro boot gravou o mesmo resultado no disco, mas o lançador saiu com erro porque a saída da unidade estava no journal e não no console. A repetição incluiu as duas fontes de evidência. Depois dela, a revisão independente restringiu os nomes de entrada para evitar ambiguidades no `debugfs` e no QEMU. [Lançador](https://github.com/rafaelvalquer/Luminor_SBC/commit/d6872d17) · [Hashes](../EXECUTION_STATE.json)

O perfil de retorno G.729 1×4 recebeu um selo próprio com arranque fechado. Os quatro trunks usam set 50 e NG 22250, com quatro CPUs e pool RTP 24000–31499. O `opensips -C` aprovou a configuração com CDR e o selo 4×1 anterior foi reproduzido byte a byte. Os pools e o NG 22250 se sobrepõem, então a troca precisa confirmar que as unidades da revisão anterior pararam antes de iniciar a nova. A prova 1×4 nesta etapa cobre o artefato e o parser. [Código](https://github.com/rafaelvalquer/Luminor_SBC/commit/546093d2) · [Hashes](../EXECUTION_STATE.json)

## Troca e compensação sob systemd

Na VM Debian descartável sem NIC, o controlador registrou cada intenção antes de agir, fechou e drenou o 1×4, parou sinalização antes da mídia e selecionou a geração 4×1. A falha injetada em `ExecStartPre` do set 53 interrompeu a partida antes de abrir admissões na candidata. A compensação parou a geração incompleta, restaurou o 1×4 fechado e reabriu após verificar a invocação do OpenSIPS e o socket NG correto. Depois, a ativação saudável do 4×1 e um retorno explícito para 1×4 também passaram. A primeira tentativa da fixture parou em `217/USER`, antes de iniciar mídia. A repetição provisionou as duas contas somente na VM. [Controlador](https://github.com/rafaelvalquer/Luminor_SBC/commit/fedad793) · [Ensaio](https://github.com/rafaelvalquer/Luminor_SBC/commit/1b2cfef7)

Foram sete diálogos G.729 concluídos, com oito pacotes de áudio íntegros por direção em cada um. A fixture verificou os quatro sets na geração ativa, sete origens SIP em 35 registros do journal CDR, inventários SIP e NG vazios no final e liberação dos listeners. O ensaio cobre a falha de partida e a volta com processos reais sob systemd. A retomada após interrupção entre abertura e confirmação durável passou nos testes de controlador. A prova em VM desse ponto, a drenagem com diálogos ativos na troca systemd e a publicação pela API e PostgreSQL ainda estão pendentes. [Evidência e hashes](../EXECUTION_STATE.json)

## Retomada com chamada G.729 ativa

Na VM Debian, o primeiro controlador abriu o 4×1 pelo MI e saiu com código 77 antes de confirmar a abertura no diário. A fixture estabeleceu uma chamada G.729 enquanto a intenção de abertura ainda estava pendente. Um novo processo de recuperação fechou a admissão, devolveu 503 a um INVITE de outro trunk e registrou uma sessão em NG 22250, duas entidades B2BUA, uma tupla e três transações TM. A chamada anterior recebeu oito pacotes íntegros por direção antes e depois do fechamento. As invocações do OpenSIPS e dos quatro RTPengines permaneceram as mesmas durante a espera.

Depois do BYE, o recibo comprovou inventários SIP e NG vazios antes da parada. O controlador restaurou e reabriu o 1×4, que concluiu outra chamada G.729 com áudio bidirecional. A suíte completa conciliou nove origens em 45 registros do journal CDR e liberou todos os listeners. A prova cobre a perda do processo controlador com o guest em execução. [Ensaio](https://github.com/rafaelvalquer/Luminor_SBC/commit/33bd0c4d) · [Hashes](../EXECUTION_STATE.json)

O controlador experimental também passou nas regressões de identificação por deployment. A geração anterior esperada é verificada antes dos efeitos, o mesmo ID identifica o recibo durável e a retomada recusa outro ID. A associação ainda precisa chegar da fila do PostgreSQL e do ator autorizado pela API. [Contrato local](https://github.com/rafaelvalquer/Luminor_SBC/commit/a003fe5e)

## Autorização pela API e fila PostgreSQL

A rota de laboratório, ativada explicitamente por `--rc1-lab-deploy`, recebeu a geração alvo, a autorização de reinício e o ID da aplicação ativa esperada. O Node Agent recompilou o perfil e validou o artefato base real. Os selos derivado 1×4 e 4×1 passaram no parser OpenSIPS e foram registrados pelo provisionador local. O PostgreSQL vinculou o ID da nova operação à validação, ao ator autenticado e aos dois selos no mesmo slot de deployment. A migração usa `00024`; as versões 21–23 já aparecem no histórico da main. [Implementação e lançador](https://github.com/rafaelvalquer/Luminor_SBC/commit/d78e173b)

Em Debian descartável, viewer e operator receberam 403 para publicar ou reverter. A ausência de autorização, a aplicação ativa obsoleta, a validação desatualizada e um pedido concorrente receberam 409. A API aceitou o pedido admin com 202, e uma única reivindicação ganhou a fila. O executor genérico recusou a reivindicação e a conclusão RC.1. A rota genérica manteve 409 para rascunhos RC.1. Após atualizar a aprovação do mesmo perfil base, o rollback para a geração 1×4 anteriormente aplicada recebeu 202 e foi reivindicado com o novo ID de validação. O ensaio simulou no banco a conclusão de runtime para preparar o cenário de rollback. [Evidências do ensaio](../EXECUTION_STATE.json)

## Execução administrativa integrada

O executor experimental já reivindica a operação no PostgreSQL, revalida a aplicação ativa, a aprovação e os hashes dos dois artefatos e passa a identidade ao controlador systemd. Para concluir no banco, exige um recibo terminal e confere novamente a geração, a admissão e as invocações em execução. O controlador mantém a trava administrativa durante os efeitos, e o executor a mantém até gravar a conclusão. A opção da fixture `--leave-applying` deixa a conclusão no banco pendente após validar o recibo local, para que um processo novo exerça a reconciliação sem reaplicar a troca. [Executor e fixture](https://github.com/rafaelvalquer/Luminor_SBC/commit/2ab0fec9)

A primeira VM integrada iniciou o 1×4 e chegou à falha injetada no set 53. Na compensação, o systemd já marcava alguns dos outros processos como ativos antes de seus sockets NG estarem prontos. O executor preservou `recovery_required`. A correção espera a prova dos sockets antes de continuar, mantendo o prazo de espera limitado. A repetição também usa um papel PostgreSQL dedicado ao executor. Passaram as regressões Go de configuração, API e executor e 23 testes Python da RC.1. [Checkpoint](../EXECUTION_STATE.json)

A repetição passou na VM Debian do Ryzen. A falha programada do set 53 na operação 2 restaurou o 1×4. A operação 4 ativou o 4×1 e gravou o recibo. O executor saiu no ponto previsto pela fixture antes da conclusão no PostgreSQL. Outro processo reconciliou a operação 4 e verificou que todas as invocações do systemd permaneceram iguais. A operação 5, autorizada após a revalidação 3, voltou ao 1×4. A prova conciliou sete diálogos G.729 e 35 registros CDR, com liberação dos listeners no teardown. A saída controlada cobre a fronteira entre o recibo local e a conclusão no banco. As regressões de instalação do pacote, reinício completo da VM e capacidade seguem pendentes. [Manifesto e hashes](../EXECUTION_STATE.json)

## Pacote Debian experimental

O auditor `candidate/audit_rc1_native_sip_config.py DIRETORIO_BRIDGE DIRETORIO_DA_GERACAO_INSTALADA` comparou as configurações selada e efetiva do c1640 nativo e do pacote instalado. Após normalizar os oito campos operacionais documentados, os arquivos efetivos coincidiram byte a byte. Os campos cobrem caminhos de módulos e sockets, journal e identificadores de nó e boot do CDR. A mudança de `udp_workers` foi recusada no controle negativo. A auditoria cobre a configuração SIP arquivada e complementa a prova de binários, pools e argumentos. [Resultado](ryzen-rc1-native-sip-config-parity.json)

O executor `888abc88` aceita opcionalmente `run-rc1-transition-native.sh ROOTFS STAGE NOVA_EVIDENCIA CONSOLE SONDA`. Use a fixture com `--sipp SIPp_SELADO`, o diretório do Console que contém `dist` e `node_modules` do c1640 e a sonda `p4_console_probe.cjs` da mesma rodada. O executor verifica os hashes dos arquivos do frontend, da sonda, do wrapper e do Playwright antes de montar os insumos em modo somente leitura. A prova verificou nove processos Chromium na CPU 6, login, telemetria de zero a quatro sessões e logout. O PCAP teve 2.075 registros e zero descartes de kernel. Os quatro shards conciliaram 400 pares RTP e a fila completou o rollback e a purga. Os timeouts do WSL foram transitórios. A sonda histórica passou com suas opções originais, após a remoção da opção de timing que ela recusava. [Código](https://github.com/rafaelvalquer/Luminor_SBC/commit/888abc88) · [Evidência](ryzen-rc1-native-console-preflight.json)

Acrescente `--sipp SIPp_SELADO` ao `prepare-fixture.py` para reproduzir o canário de quatro shards contra o pacote nativo instalado. O executor confere o mesmo hash do SIPp usado no c1640, usa os cenários G.729 do gerador e recebe e origina uma chamada por shard. Cada par UAC/UAS usa uma das CPUs 24, 26, 28 e 30. O replay do PCAP fechado concilia exatamente 50 pacotes RTP por direção em cada shard, com os bytes de sequência, timestamp, SSRC e payload preservados. Os quatro Call-IDs observados no SIPp integram o conjunto exigido pelo journal CDR. [Código](https://github.com/rafaelvalquer/Luminor_SBC/commit/3a7d8860) · [Resultado](ryzen-rc1-native-installed-sipp-canary.json)

A repetição commitada conciliou 400 pares RTP, 13 sessões e 65 eventos e marcos no PostgreSQL. Houve 2.039 registros na captura, zero descartes do kernel e zero sessões NG após os BYEs. O primeiro preflight recusou a guarda da fixture com finais de linha diferentes dos bytes do pacote. A preparação atual confere a equivalência da fonte e copia a guarda diretamente do payload validado. A repetição também aguardou a liberação da trava por uma VM QEMU concorrente. Os PCAPs permanecem privados.

O executor `5aa293c2` usa o pacote nativo existente e separa PostgreSQL e tcpdump em unidades transitórias de uma slice auxiliar. A unidade do PostgreSQL fica na CPU 4, e a da captura fica na CPU 14. Cada uma usa o mesmo loopback isolado do SBC. O PID 1 e a slice do SBC ficaram em 16/18/20/22. A prova guardou o `InvocationID` e a afinidade dos processos na partida e na drenagem. O CDR conciliou 9 sessões, 45 eventos e 45 marcos, e a purga liberou os listeners e o socket do banco. [Resultado](ryzen-rc1-native-auxiliary-cpus.json) · [Executor](https://github.com/rafaelvalquer/Luminor_SBC/commit/5aa293c2)

O PCAP foi lido em modo estrito. O total de 1.083 registros coincide com o contador de captura, sem descartes de kernel. O payload type 18 apareceu em 72 registros por sentido em cada perna. As chamadas são do canário funcional. Para a campanha de capacidade, ainda precisam ser reproduzidos o SIPp em 24/26/28/30, o navegador em 6 e a observação externa da bancada.

O pacote `luminor-sbc-rc1-native-lab` da revisão `f5400661` passou no systemd Debian 13 sobre o kernel nativo do Ryzen WSL2. A fixture usou overlay descartável, rede restrita ao loopback e cpuset 16/18/20/22. O preflight privilegiado validou os cgroups, e os launchers sem privilégios verificaram os próprios namespaces e a afinidade. A fila validou a falha injetada, a transição 4×1, CDR, retorno 1×4, recusa de purga ativa e remoção posterior. A geração ativa vinculou os mesmos insumos, admissão, CPUs e pools da rodada c1640 nativa. A configuração efetiva SIP permanece específica à fixture. [Código](https://github.com/rafaelvalquer/Luminor_SBC/commit/f5400661) · [Resultado](ryzen-rc1-native-installed-transition.json)

Para reproduzir, exporte `git archive f5400661` e normalize para LF os arquivos listados em `normalize_source_lf` do laudo `rc1-c1640-source-bundle-reproducibility.json`. Use Go 1.26.12, dpkg-deb 1.22.22, `SOURCE_DATE_EPOCH=1798557613`, `GOFLAGS=-buildvcs=false`, `GOPROXY=off` e `GOSUMDB=off`. Execute `bash installer/packages/build-rc1-lab-deb.sh 0.1.0+rc1lab.native.f5400661 NOVO_DIRETORIO native`. Duas builds produziram o mesmo SHA-256 `20b707f2c4bcdc7d09718e886531f7717bc71b9db34336fe84b0fe28aa229297`. O build com alvo padrão preservou a condição de VM.

Com os insumos Debian selados do c1640, use `prepare-fixture.py STAGE RUNTIME MI_MODULE G729_LIBRARY RODADA/bridge CFGUTILS --admin-binaries BINARIOS --lab-deb PACOTE --cdr-spool SPOOL --expand-g729`. Execute `run-rc1-transition-native.sh ROOTFS STAGE NOVA_EVIDENCIA`. O canário usa chamadas funcionais e a fila administrativa dentro do sandbox. Para uma rodada comparável de capacidade, aloque gerador, captura, PostgreSQL e observação do host como no controle histórico.

A pré-admissão nativa confere a requisição de CPUs contra o cpuset efetivo e a afinidade do PID 1 e do serviço. Os identificadores dos namespaces do host vêm de um descritor regular, de root e aberto em montagem somente leitura. O verificador confere que o PID 1 e a unidade estão fora dos namespaces do host e que só existem loopback e rotas locais. Essa é uma validação do ambiente confiável preparado pelo executor do laboratório.

Use `sudo bash candidate/check-native-systemd-isolation.sh ROOTFS 16,18,20,22` para repetir a prova. Os argumentos opcionais `reject-net`, `reject-cpuset` e `reject-writable` exercitam a recusa em `ExecStartPre`. A unidade de prova só iniciou no caso positivo. O pacote RC.1 de VM conservou sua guarda. A integração com as unidades instaladas do perfil nativo requer um ensaio próprio. [Evidência](ryzen-rc1-native-admission.json)

A prova nativa `sudo bash candidate/check-native-systemd-isolation.sh ROOTFS CPU` iniciou systemd 257 como PID 1, com namespaces de PID, rede, montagem, UTS, IPC e cgroup, rootfs somente leitura e uma unidade `oneshot`. O processo e o cgroup do serviço ficaram restritos à CPU escolhida, em execuções separadas nas CPUs 16 e 22. A CPU ausente 999 foi recusada. Depois de mover os supervisores de tempo e namespace para fora do cgroup delegado, o systemd habilitou o controlador cpuset na unidade. Montagens e grupos temporários foram liberados ao encerrar.

Dentro do namespace, a condição `ConditionKernelCommandLine=luminor.rc1_fixture=1` do pacote atual continuou recusando a ativação. Para avançar, use um perfil de laboratório específico para a execução nativa, com admissão que verifique o isolamento e o pacote instalado antes de subir os serviços. O teste atual exercitou apenas o init e uma unidade de prova. [Evidência](ryzen-native-systemd-isolation.json)

A revisão `f78b1b84` aplica os timeouts 60/1113/1173 e SHM de 2.048 MiB à geração expandida selecionada pelo opt-in c1640. O rollback 1×4 mantém o argv anterior, inclusive SHM de 128 MiB. Passaram 38 testes Linux, revisão independente e duas builds idênticas. A VM TCG Debian 13 sem NIC usou quatro vCPUs e 4.096 MiB. O ensaio instalou, ativou, compensou a falha injetada, validou mídia G.729, drenou, voltou ao 1×4 e purgou o pacote. Foram conciliadas nove sessões, 45 eventos e 45 marcos no PostgreSQL. O auditor com `--aligned-package --require-launch-parity` retornou 0 com a prova vinculada ao hash do .deb. Afinidade, perfil e configuração renderizada continuam diferentes entre a fixture e a bancada. [Evidência](rc1-c1640-aligned-package-binding.json) · [Código](https://github.com/rafaelvalquer/Luminor_SBC/commit/f78b1b84)

Reproduza a build a partir do `git archive f78b1b84`. Normalize para LF os arquivos listados em `normalize_source_lf` de `rc1-c1640-source-bundle-reproducibility.json`. Use Go 1.26.12, dpkg-deb 1.22.22, `SOURCE_DATE_EPOCH=1798557613`, `GOFLAGS=-buildvcs=false`, `GOPROXY=off` e `GOSUMDB=off`. Execute `bash installer/packages/build-rc1-lab-deb.sh 0.1.0+rc1lab.f78b1b84 NOVO_DIRETORIO`. Prepare uma cópia da fixture c1640 com o pacote verificado e rode `run-rc1-transition-vm.sh`.

Acrescente `--check-launch` ao auditor de equivalência para extrair o pacote conferido em um diretório temporário, vincular as unidades ao launcher e executar apenas os construtores de argumentos. O perfil nativo registrou `--offer-timeout=60`, `--silent-timeout=1113` e `--timeout=1173` na partida e na janela sustentada dos quatro RTPengines. O pacote omite essas três opções e usa 128 MiB de SHM no OpenSIPS contra 2.048 MiB no nativo. A comparação cobre os argumentos explícitos e a SHM. [Resultado](rc1-c1640-package-launch-comparison.json)

O auditor `candidate/audit_rc1_c1640_package_binding.py RODADA_NATIVA DIRETORIO_DA_VM PACOTE_DEB EXECUTION_STATE.json` verifica a geração 4×1 selecionada pelo systemd contra o selo da rodada G.729 c1640/600 s. O auditor usa os hashes publicados para vincular a prova da instalação, o recibo da fila, a geração ativa e o resultado nativo. A verificação aprovou o pacote e a rodada de 600 s, recusou o bundle Git no lugar do pacote e recusou a rodada de 300 s no lugar do resultado esperado. A equivalência cobre os insumos selados, a admissão, os trunks, os pools e o spool CDR. A VM usou CPUs 0–3 e a rodada nativa usou 16/18/20/22. A prova de capacidade permanece vinculada à rodada nativa. Com `--require-launch-parity`, o preflight também publica as diferenças e retorna 2 quando a SHM ou os argumentos explícitos do RTPengine divergem. O pacote atual retornou 2 no Linux. [Resultado](rc1-c1640-package-component-binding.json)

O pacote experimental `2c57e292` prepara o opt-in c1640 com os quatro pools e o mapa de trunks da carga nativa. A guarda exige o marcador no disco de entrada, a admissão selada e o spool em nice 5 com o executável, os argumentos e o socket EVI verificados. A mesma invocação deve atravessar a partida e a abertura. O perfil 1×4 de retorno continuou idêntico na comparação byte a byte. Passaram 46 testes Linux e duas builds Debian idênticas. A VM ainda precisa comprovar instalação, transição, CDR e rollback. SHA-256 do pacote `2bda54b37ae6ac8fe3344ce90b6b761179a6e6f41bf0f8dc651556c33b78b841`. [Implementação](https://github.com/rafaelvalquer/Luminor_SBC/commit/2c57e292)

A fixture opcional da RC.1 foi preparada com o mesmo binário do spool CDR da campanha nativa. A unidade de laboratório é configurada em nice 5, usa identidade peer dedicada no PostgreSQL e prevê conferir a mesma invocação durante a troca e o retorno, além de reconciliar journal, eventos, marcos, sessões e cursor após a drenagem SIP. Os dois selos antigos foram reproduzidos byte a byte. Os dois selos novos registram nice 5 com os mesmos pools. Passaram 38 testes Python e os testes Go do spool. A prova integrada na VM permanece pendente. [Fixture](https://github.com/rafaelvalquer/Luminor_SBC/commit/1bc65825)

A revisão `09be772d` verifica a faixa efêmera IPv4 na troca antes de fechar a admissão, na partida da mídia e antes de reabrir. Uma colisão conclusiva gera recibo terminal com zero efeitos e a identidade da geração anterior. Na reconciliação, o controlador recalcula a interseção entre a faixa histórica e os pools autorizados, verifica a mesma geração aberta e o executor conclui a operação como failed. A validação estática continua disponível durante drenagem e recuperação, inclusive quando a faixa muda. Passaram 38 testes Python em Linux, o pacote Go config-deploy e a revisão independente. Duas builds Debian idênticas passaram nos 19 hashes de payload. SHA-256 do pacote `09aaa4a6a5811484d2eceb7b95ef2c3a88ce43711096169c5817f8773719b2d7`. O cenário com PostgreSQL e systemd reais foi acrescentado à fixture e aguarda a bancada. [Implementação](https://github.com/rafaelvalquer/Luminor_SBC/commit/09be772d)

O plano c1640 da carga nativa usa os quatro pools 24000–26051, 26052–28103, 28104–30155 e 30156–32207. O manifesto sela CDR em nice 5, verificado nos TIDs do spool no arranque e na janela sustentada. A VM atual comprova origens e fases no journal do OpenSIPS. Para aprovar o perfil expandido no pacote, valide o consumo do journal pelo spool real e a entrega PostgreSQL, a prioridade efetiva, os quatro pools exatos, o orçamento de CPU e os argumentos de mídia e sinalização. O OpenSIPS da VM usa 128 MiB de SHM, enquanto a campanha nativa usa 2.048 MiB. O pacote `09be772d` conserva o teto 31503 e o 1×4 de retorno.

A revisão `c0189c18` corrigiu a enumeração das cinco unidades no `prerm`. O teste com `systemctl` e PID 1 simulados reproduziu o argumento literal `+` na revisão anterior. No script corrigido, passaram 18 cenários, incluindo recusa com marcador ativo, unidade ativa, job pendente e erro de consulta, além dos caminhos permitidos. A extração com `dpkg-deb` verificou a sintaxe do script embarcado e os 19 hashes de payload. Duas compilações offline com Go 1.26.12, dpkg-deb 1.22.22, `GOFLAGS=-buildvcs=false`, `GOPROXY=off` e `SOURCE_DATE_EPOCH=1798555965` produziram arquivos idênticos para `luminor-sbc-rc1-lab_0.1.0+rc1lab.c0189c18_amd64.deb`, SHA-256 `9cf4e240e1c714c57a8cfde0d8863d0c31cf27305557c315cbba881632d3889e`. A evidência desta revisão cobre build e checagem offline. A regressão instalada com a nova build aguarda a bancada. [Correção](https://github.com/rafaelvalquer/Luminor_SBC/commit/c0189c18)

A revisão `f267cb03` gera `luminor-sbc-rc1-lab` para Debian 13 amd64, com o controlador, o executor administrativo e as unidades systemd. O pacote reutiliza o runtime G.729 verificado da fixture. OpenSIPS, RTPengine, módulos e biblioteca do codec permanecem na imagem privada da bancada. As unidades exigem o marcador da VM descartável e a execução continua restrita ao loopback. O ensaio confere a origem das unidades e omite a cópia antiga do controlador para verificar que o pacote está em uso. Depois do retorno autorizado ao 1×4, o ensaio drena as sessões, para as unidades e purga o pacote. O script de remoção recusa a operação enquanto a fila possui a RC.1 ou as unidades permanecem ativas. [Implementação](https://github.com/rafaelvalquer/Luminor_SBC/commit/f267cb03)

Em Linux com Go e `dpkg-deb`, use `bash installer/packages/build-rc1-lab-deb.sh 0.1.0~dev1+rc1lab1 NOVO_DIRETORIO`. Confira `SHA256SUMS` e passe o arquivo via `prepare-fixture.py --lab-deb`, junto de `--admin-binaries` e dos demais insumos do canário selado. Execute a imagem com `run-rc1-transition-vm.sh` na fila do Ryzen. A prova exige o resultado da fila, a recusa de purga durante a atividade, a chamada seguinte com áudio, o rollback e a remoção final dos arquivos e das unidades. A bancada usa Linux descartável com systemd e PostgreSQL. A medição de capacidade usa outra janela de bancada.

O pacote `0.1.0~dev1+rc1lab1` passou na VM com systemd 257. O script de remoção recusou a primeira purga enquanto a sinalização 1×4 estava ativa. O SBC completou nova chamada G.729 depois da recusa. A troca e a reconciliação ocorreram pela operação 4, sem mudança das invocações durante a reconciliação. A operação 5 restaurou o 1×4. Oito diálogos produziram 40 registros CDR e o teardown liberou os listeners. A purga final removeu o pacote, o executável e as unidades. A prova cobre o pacote de laboratório e seu perfil isolado. Instalação integrada ao serviço genérico de produção e homologação de capacidade continuam pendentes. [Hashes e ambiente](../EXECUTION_STATE.json)

## Retorno da RC.1 ao executor genérico

A revisão independente do pacote `2c57e292` confirmou que o rollback 1×4
termina com a operação `rc1_rollback`. A fila deriva o executor da última
operação aplicada e o pedido genérico permanece recusado. O teardown e a
purga da VM comprovam a retirada das unidades de laboratório. O retorno
integrado ao executor genérico segue pendente.

A rechecagem do JSON privado confirmou o SHA-256 publicado
`a83ee2d59833c49db900e89784145a323f6c80159e786294a802e18671a6d2d8`.
A baseline é o deployment 1, a ativação RC.1 é o deployment 5 e o rollback
RC.1 é o deployment 6, com execução em systemd e evidência de CDR, drenagem
e teardown. A revisão do código da fixture identificou o pedido genérico
recusado antes do rollback e a ausência do handback depois dele.

A regressão `TestRC1RollbackRetainsQueueOwnership` executou as operações
reais do Store em PostgreSQL 17.12 descartável e sem rede. Depois de aplicar
uma baseline genérica, uma publicação RC.1 e um rollback RC.1, o teste
confirmou que as duas ações ordinárias foram recusadas, que o worker
genérico não recebeu um novo trabalho e que o registro ativo permaneceu
`rc1_rollback`. A conclusão de runtime é simulada nessa regressão do banco.
Para repetir, aplique o patch da fixture a `2c57e292`, prepare um banco vazio
com as seções Up de 00001–00006 e 00024 e aponte
`LUMINOR_LAB_RC1_HANDOFF_DSN` ao banco. Execute
`go test -count=1 -run '^TestRC1RollbackRetainsQueueOwnership$' ./internal/configuration`.
[Patch](../candidate/rc1-rollback-queue-ownership-test.patch) · [Evidência](rc1-rollback-queue-ownership.json)

O estágio seguinte implementa `rc1_return_to_generic` na fila experimental
e passou no PostgreSQL 17.12 com revisões distintas. A operação ganhou
reivindicação própria, ocupa o mesmo slot da fila e libera o fluxo genérico
somente após registrar estado aplicado e digest do recibo na mesma transação.
O teste injeta o recibo no Store. A prova de runtime precisa produzi-lo e
verificá-lo, vinculado à origem, ao alvo e à operação. Um ACK idempotente
confirma a operação histórica e a limpeza local ainda deve confirmar o
deployment ativo atual.

Aplique a migração 00025 antes do binário. Para repetir o teste do Store,
use o patch completo no checkout `2c57e292` e inclua a seção Up de 00025
no PostgreSQL descartável além das migrações acima. A rechecagem de
aprovação e ator pela transação terminal observa um snapshot. A regra para
revogação concorrente e a retomada autorizada do mesmo pedido precisam
ser definidas com o executor de runtime antes da integração.
[Patch da fila](../candidate/rc1-generic-return-queue.patch) · [Evidência](rc1-generic-return-queue-contract.json)

O comando experimental `rc1-lab check-return ID` verifica um retorno já
reivindicado na VM isolada. Mantém os locks dos dois executores durante a
checagem, compara snapshots da autorização, pede ao Node Agent a validação
do artefato ordinário e consulta o controlador RC.1 dentro do mesmo prazo.
O controlador confere a geração selada, a admissão, as invocações e o
listener SIP IPv4 em 192.168.56.20:5060. A saída registra as identidades
observadas. O preflight apenas verifica as condições para a troca.

Passaram os testes Go de configuração e do executor, 14 testes Python
do controlador e o teste com PostgreSQL 17.12 descartável. Os negativos
cobrem autorização pendente, recuperação, bytes alterados, cancelamento,
admissão fechada e divergência de listener ou invocação. O comando completo
ainda precisa ser exercitado com o Node Agent e systemd na VM. Aplique
primeiro o patch da fila e, em seguida, o patch incremental do preflight.
[Patch de preflight](../candidate/rc1-generic-return-preflight.patch) · [Evidência](rc1-generic-return-preflight.json)

A fixture Debian com `--return-preflight` prepara o banco com a migração
00025, disponibiliza o socket do Node Agent no caminho do executor e
reserva um retorno pela fila descartável. Uma mesma chamada G.729 deve
entregar RTP bidirecional antes e depois de `check-return`, com as mesmas
invocações. A fixture encerra essa chamada por SIP, confirma o CDR e fecha
apenas o pedido de prova, conservando o deployment RC.1 ativo.

O pacote experimental `0.1.0+rc1lab.a742df62` passou na VM sem NIC, com
systemd 257 e Node Agent real. O mesmo diálogo G.729 na NG 22250 entregou
oito pacotes por direção antes e depois da checagem. A sinalização e a
invocação da mídia permaneceram estáveis e o spool conciliou 50 eventos
e 50 marcos de 10 sessões no PostgreSQL. O pedido 7 terminou com o
deployment RC.1 6 ainda ativo. Instalação, recusa de purga durante o uso e
purga após parada também passaram. A transferência efetiva do runtime
genérico e sua validação de capacidade seguem pendentes.
[Patch da fixture](../candidate/rc1-generic-return-vm-fixture.patch) · [Admissão](rc1-generic-return-vm-admission.json) · [Resultado](rc1-generic-return-vm-live-dialogue.json)

O diário experimental vincula a aprovação, o deployment ativo, o destino
genérico e os hashes dos artefatos. Grava em disco as intenções antes da
parada RC.1 e da partida genérica. Se a partida ocorreu e a confirmação
faltou, a retomada consulta o runtime e confirma o mesmo recibo sem
iniciar serviços de novo. Um recibo divergente ou a reativação da origem
impede a confirmação. A presença do diário bloqueia a reentrada RC.1 e
a remoção do pacote até o desligamento administrativo.

Passaram 48 regressões Python e quatro casos do `prerm`. O backend de
transição é simulado nessa etapa, com injeção de falhas e uso real de
arquivos e locks. A conexão ao backend systemd deve comprovar jobs,
listeners e hashes do serviço genérico e da RC.1 parada antes de a fila
aceitar o recibo. Aplique o patch sobre a revisão da fixture Debian.
[Patch do diário](../candidate/rc1-generic-return-runtime-journal.patch) · [Evidência](rc1-generic-return-runtime-journal.json)

O backend systemd experimental liga o diário aos comandos `return-runtime`
e `recover-return-runtime`. Ambos exigem o marcador da VM e os locks dos
dois executores. A origem RC.1 é drenada e a parada deve liberar os jobs,
cgroups e listeners. O genérico usa as unidades ordinárias desabilitadas
no boot, com drop-ins selados e `Restart=no` durante a prova. A condição de
partida lê a intenção durável e verifica a origem parada.

O manifesto da fixture vincula os binários, os scripts de ativação, os
módulos, as unidades, o ambiente, a configuração de mídia e o hash SIP
efetivo. O backend só escreve o artefato ordinário se o arquivo de destino
estiver ausente. Se já existir, exige os mesmos bytes e propriedades. Após
a partida, confere as invocações, os listeners SIP e NG, o arquivo SIP
efetivo e o ping NG. A recuperação lê a identidade observada antes de
confirmar o recibo. O teste em VM precisa exercitar a chamada SIP/RTP, o CDR,
a conclusão no PostgreSQL e um novo deploy pelo executor ordinário.

Passaram 55 testes Python e quatro casos do `prerm`. O systemd foi simulado
nessa verificação. A fixture precisa fornecer as unidades e seu manifesto
`return-runtime.json` na entrada imutável da VM. Aplique o patch sobre
o commit do diário.
[Patch do backend](../candidate/rc1-generic-return-systemd-backend.patch) · [Evidência](rc1-generic-return-systemd-backend.json)

Os comandos experimentais `rc1-lab return-apply` e
`rc1-lab return-reconcile ID` conectam a fila ao controlador. O worker
mantém as duas travas locais até conferir o recibo do runtime, persistir
o resultado e gravar a confirmação local do último retorno aplicado.
O executor ordinário verifica essa confirmação antes de reivindicar ou
recuperar uma implantação. A prova no PostgreSQL descartável usa uma
role restrita que pode gravar o digest do recibo.

Se o PostgreSQL já aplicou a operação e o runtime muda antes do ACK,
o estado permanece `applied` com confirmação local pendente. O executor
ordinário continua bloqueado e o recibo histórico é preservado.
O teste do Store entregou ao worker ordinário uma revisão distinta após
o retorno. A prova de VM ainda precisa provisionar o runtime genérico,
exercitar a transferência com os serviços reais e comprovar que a revisão
ordinária seguinte altera a configuração efetiva e preserva SIP, RTP e CDR.
Essa fixture deve dar prazos separados à troca de runtime e ao ACK.
[Patch do worker](../candidate/rc1-generic-return-worker.patch) · [Evidência](rc1-generic-return-worker.json)

A alternativa em revisão usa uma operação explícita na fila compartilhada,
reivindicada pelo executor RC.1. O pedido fixa o ID ativo esperado e uma
revisão genérica aprovada e aplicada anteriormente, com seu vínculo de
validação e hashes. A operação conserva seu tipo no histórico. Só um
recibo verificável e a confirmação durável no banco permitem que a nova
linha ativa seja tratada como genérica. Uma entrada RC.1 posterior exige
vínculo explícito da baseline. Reutilizar o rollback ou mudar diretamente
a linha ativa perderia a distinção entre prova de runtime e propriedade
da fila.

O diário existente pressupõe duas gerações RC.1. A transferência exige
registrar as fases de drenagem e parada da RC.1, intenção de ativar o
genérico, verificação do runtime, confirmação do banco e limpeza local.
O slot da fila e os locks locais devem ordenar a troca com a implantação
genérica. As políticas de autostart precisam obedecer à propriedade após
reinício da VM. Durante a transição ou recuperação, preserve a guarda de
execução local e a recusa de purga. A remoção do pacote tem seu próprio
gate após confirmação da propriedade genérica e do desarme da RC.1.
O ensaio inicial pode manter o pacote instalado para provar a transferência
com as guardas atuais.

Se o genérico já estiver atendendo e o resultado do commit for incerto,
reconcilie o mesmo pedido pelo ID ativo, recibo, revisão e invocações
observadas antes de qualquer novo efeito. O teste deve manter uma chamada
genérica em andamento nessa reconciliação e confirmar que a invocação do
serviço e a mídia da chamada sobrevivem. Uma troca incompleta ou um
runtime sem identidade comprovada mantém a fila em `recovery_required`.
Restaurar a RC.1 depois de o genérico admitir chamadas exige a drenagem
do genérico. Revogação da aprovação durante essa janela também deve
preservar os diálogos enquanto o estado é reconciliado.

O gate funcional exige Debian descartável com PostgreSQL e systemd reais.
Comece pelo executor genérico em serviço, ative a RC.1 pela fila e execute
o retorno. Verifique a drenagem, a parada das unidades RC.1 e os hashes,
invocações e listeners da sinalização e mídia genéricas. Confirme uma chamada
G.729 com RTP bidirecional e CDR e reaplique uma revisão ordinária com mudança
observável pelo executor genérico. Inclua concorrência, pedido com ativo
obsoleto, perda de confirmação do banco, falha parcial e reinício entre a
ativação genérica e a confirmação da fila. Preserve as guardas de autorização
e o recibo do mesmo pedido durante a recuperação. A revisão descrita aqui é
pré-diff. Esse ensaio e a medição de capacidade do pacote continuam pendentes.

### Prova do retorno instalado

O ensaio com Debian 13 sem NIC aplicou primeiro o perfil ordinário pelo
worker real, validou SIP e RTP G.729 e ativou a RC.1. Depois da passagem
por 4×1 e pelo rollback interno, o retorno da origem 1×4 liberou as
unidades RC.1 e iniciou os serviços ordinários em SIP 5060 e NG 2223.
O executor ordinário foi recusado enquanto o pedido estava em
`applying`. A reconciliação preservou as duas invocações observadas,
confirmou o recibo no PostgreSQL e gravou o ACK local. Uma nova revisão
mudou os hashes SIP do artefato e da configuração efetiva e reiniciou a
sinalização pelo fluxo ordinário.

Quatro diálogos genéricos distintos aprovaram oito quadros RTP por
direção e drenaram o NG após o BYE. O spool CDR da RC.1 preservou sua
invocação e conciliou 45 eventos e 45 marcos de nove chamadas. CDR das
chamadas genéricas, a rota alterada e a interrupção depois do commit no
banco e antes do ACK local continuam fora desta evidência. O `prerm`
preservou o pacote enquanto o diário estava vinculado ao controlador.

Aplique o patch da fixture sobre `de02beb8`, prepare os mesmos insumos
Debian e o pacote experimental e sele a entrada. A montagem somente
leitura recebe as unidades `luminor-sbc-signaling.service` e
`luminor-sbc-media.service`, os launchers ordinários e os marcadores
`return-runtime` e `return-runtime.json`. A fixture sela o manifesto
efetivo depois da primeira ativação ordinária. Execute
`run-rc1-transition-vm.sh` com a imagem descartável. A evidência está
vinculada aos hashes do pacote, do manifesto e do resultado da fila.
[Patch](../candidate/rc1-generic-return-installed-fixture.patch) ·
[Laudo](rc1-generic-return-installed-vm.json)

### Reconciliação com diálogo G.729 ativo

A repetição confirmou oito quadros por direção antes e depois, usando o
mesmo diálogo e a mesma sessão NG. O BYE drenou o inventário e os serviços
genéricos preservaram suas invocações durante o reconhecimento da fila.
Depois, outra revisão atualizou os hashes e iniciou nova invocação SIP.
A coleta RTP ocorreu em amostras antes e depois da reconciliação. A prova
de CDR cobriu os nove diálogos RC.1. O cenário de interrupção após o commit
e antes do ACK local permanece um gate separado.

Para reproduzir, aplique o patch complementar sobre `256565d1` e use
`prepare-fixture.py --return-runtime` com `--admin-binaries`, `--lab-deb`
e `--cdr-spool`. Os geradores SIP usam 15060 nos aliases de loopback
dos trunks, enquanto o SBC mantém a porta 5060. O preparo conferiu os
quatro arquivos de serviço e launchers contra a entrada da prova.
Use o mesmo runner Debian sem NIC e conserve as provas privadas.
[Patch complementar](../candidate/rc1-generic-return-live-reconcile.patch) ·
[Laudo](rc1-generic-return-live-reconcile.json)

### Commit no banco antes do ACK local

A fixture aplicou o recebimento real pelo mesmo método do Store e com a
role restrita do worker, deixando o diário local em `generic_ready`.
Uma revisão ordinária distinta entrou na fila e permaneceu pendente
quando o worker foi chamado. A reconciliação confirmou o recibo local,
preservou a invocação SIP e entregou os oito quadros RTP esperados por
direção no mesmo diálogo antes e depois do ACK. O BYE drenou o NG e a
revisão seguinte só foi aplicada após a confirmação. A injeção representa
a interrupção lógica no ponto de commit. Reinício do host e interrupção
por energia permanecem fora da prova.

A checagem Go do retorno reutiliza a política de observabilidade do
executor ordinário. Confirma os consumidores antes dos efeitos e o
runtime efetivo antes do commit e do ACK. A releitura pós-commit confere
os hashes do perfil e do artefato. O controlador sela o drop-in
`integrated.conf` quando presente e verifica o OpenSIPS filho do
supervisor `flock` no mesmo cgroup quando o lock foi configurado. O
perfil integrado EVI direto conserva a verificação do MainPID.
Os gates de componentes estão separados da prova funcional da fila.

Para o ensaio do CDR durável v1, o histórico deve ter um alvo ordinário
aprovado com observabilidade `essential` e uma base distinta para selar a
RC.1. A captura de hash efetivo deve partir do launcher `--activate` do
destino com mount, journal v1 e spool próprios. As chamadas no destino
genérico devem ser conciliadas no PostgreSQL pela origem SIP, mantendo a
instância do spool durante a troca. V2, Routing r2 e RTCP W2 têm gates
separados.
[Patch da falha entre commit e ACK](../candidate/rc1-generic-return-ack-gap.patch) ·
[Laudo da VM](rc1-generic-return-ack-gap.json) ·
[Patch de observabilidade](../candidate/rc1-generic-return-observability.patch) ·
[Regressões de componentes](rc1-generic-return-observability.json)

### Retorno com CDR genérico Essential v1

A VM aplicou o alvo ordinário histórico com spool e journal v1 próprios.
A base ordinária do selo RC.1 permaneceu sem o overlay do destino. O
retorno usou as unidades OpenSIPS e RTPengine reais e o launcher de
ativação com a trava de escrita. O spool genérico preservou a invocação e
o journal preservou dispositivo e inode. O PostgreSQL conciliou 15
eventos e 15 marcos, com as cinco fases esperadas para cada uma das três
origens SIP. O cursor alcançou o byte 3.598 com fila vazia. A origem
RC.1 conciliou outros 45 eventos de nove chamadas em separado.

A rodada usa journal v1 em tmpfs dedicado e comprova drenagem antes do
desligamento. O mesmo diálogo G.729 atravessou a reconciliação e a
revisão nova foi aplicada após o ACK. O replay posterior, os gates v2,
Routing r2, RTCP W2 e a capacidade do pacote têm escopos separados.

Aplique o patch sobre `ef4e1aaa` e use `prepare-fixture.py --return-runtime
--return-observability-v1` com Debian 13 e os insumos verificados da VM.
[Patch v1](../candidate/rc1-generic-return-ordinary-cdr-v1.patch) ·
[Laudo da VM](rc1-generic-return-ordinary-cdr-v1.json)

### Retorno direto 4×1 e replay após desligamento

A tentativa `fdc89c37` detectou RTP incompleto no canário após o
rollback interno para 1×4 e foi encerrada antes do retorno ao CDR
genérico. A tentativa seguinte partiu diretamente da candidata 4×1.
Os quatro trunks tiveram oito quadros por direção antes do retorno. A
reconciliação confirmou o mesmo diálogo genérico e a revisão seguinte.
O spool genérico conciliou 15 eventos de três chamadas. O spool RC.1
conciliou outros 30 eventos de seis chamadas.

O journal v1 foi gravado no disco ext4 de evidências. Depois do
desligamento, `verify-ordinary-cdr-v1-proof.py` reconferiu os hashes, as
cinco fases por origem, o inode e o cursor ao fim do journal. O controle
com uma cópia alterada do cursor foi rejeitado. Aplique o patch
complementar sobre `42d195aa` para reproduzir a trilha direta. A prova
cobre a retenção e o replay após desligamento. A recuperação do spool
após reboot continua separada.

[Patch complementar](../candidate/rc1-cdr-v1-4x1-replay.patch) ·
[Laudo](rc1-cdr-v1-4x1-replay.json)

## Confirmação nativa c1500 com admissão selada

A primeira execução G.729 4×1 a 10 CAPS abriu a admissão somente após os quatro NG prontos e registrou SIP 503 no arranque fechado. Estabeleceu 1.626 chamadas, das quais 124 concluíram antes do encerramento. A observação externa marcou `unknown` no começo da janela e o guardião encerrou a carga. A classificação é `INVALID_MEASUREMENT`. A revisão seguinte dá até oito segundos por consulta do WSL e registra separadamente qual consulta falhou. O limite de 15 segundos de cobertura e a invalidação por qualquer observação desconhecida continuam aplicados. [Manifesto](../EXECUTION_STATE.json) · [Monitor](https://github.com/rafaelvalquer/Luminor_SBC/commit/f9671e11)

Preserve a revisão ativa, os hashes dos artefatos, o mapa de trunks e sets e a configuração de serviços do controle. No Debian descartável, gere e valide a revisão candidata com o compilador de trunks e `opensips -C`. Confirme as interfaces, as portas e a afinidade efetiva antes de admitir chamadas. O opt-in deve selecionar a topologia por revisão e manter o mesmo set para as pernas do diálogo.

Para testar o rollback, suspenda novas admissões na fixture e drene os diálogos da candidata. Verifique BYEs, saldos NG e CDR. Restaure o artefato selado do controle, confira seu hash e valide a publicação pela API, pelo banco e pelo Node Agent. Rode o canário SIP/RTP e confirme que os listeners exclusivos da candidata foram liberados. Os testes de rollback, a continuidade de sessões e as regressões de NAT, RTCP, RFC 4733 e transcoding permanecem como gates da promoção.

### Partida pelo alvo de boot após o retorno ao genérico

A fixture Debian 13 de rollback iniciou pelo `multi-user.target` em uma cópia sem NIC. Esse alvo acionou a preparação da fixture, a mídia e a sinalização como dependências do teste. O RTPengine ficou ativo em 39,519 s, o OpenSIPS em 42,510 s e a sonda iniciou em 42,543 s no relógio monotônico do guest. A sonda não deu partida nas duas units. O par de execuções preservou os discos originais, verificados por SHA-256.

A primeira tentativa habilitou diretamente as duas units no alvo. O ExecCondition rejeitou ambas porque o selo da fixture exige `UnitFileState=disabled`. Na repetição, as dependências do alvo acionaram as units preservando o estado selado, os hashes e a ordem esperada. O auditor confirmou que o teste manual anterior e a primeira tentativa não satisfazem o gate de partida automática.

A sonda concluiu uma chamada G.729 com oito pacotes por sentido, zero sessões NG residuais e as identidades de mídia e sinalização esperadas. A projeção CDR passou de 3 para 4 sessões e de 15 para 20 eventos e marcos. O PostgreSQL foi reconstruído do journal retido. O diretório de dados original em `/tmp/rc1-queue-pg/db` não está na imagem arquivada. O guest reportou falha da unit de carregamento de módulos. O SBC de userspace passou o canário.

Use `run-rc1-handback-reboot-state.sh IMAGEM_VM_ENCERRADA DIRETÓRIO_EVIDÊNCIA --automatic-media` para reproduzir a prova. A partida foi comprovada para a fixture de laboratório. A inicialização autônoma pelo pacote de produção e o reuso de um banco persistente estabelecido antes do reboot exigem prova própria. [Resultado e hashes](rc1-handback-reboot-automatic-media.json)

### Retomada do banco e do cursor em disco persistente

A fixture de rollback Debian 13 passou por duas inicializações da mesma cópia de VM sem NIC. Na primeira, um cluster PostgreSQL novo reconstruiu os CDRs arquivados. O verificador encerrou o PostgreSQL de forma limpa após o canário. Na segunda, a fixture retomou esse mesmo cluster do disco, sem executar `initdb` nem reaplicar as migrations. O identificador do cluster e os hashes ordenados das três tabelas, do journal e do cursor corresponderam exatamente ao checkpoint final do primeiro boot.

| Boot | Sessões antes → depois | Eventos antes → depois | Marcos antes → depois |
| --- | ---: | ---: | ---: |
| 1 | 3 → 4 | 15 → 20 | 15 → 20 |
| 2 | 4 → 5 | 20 → 25 | 20 → 25 |

Cada boot iniciou mídia e sinalização pelo alvo do systemd e concluiu uma chamada G.729 com oito pacotes RTP íntegros por direção e zero sessões NG residuais. Os dois encerramentos do PostgreSQL foram limpos. Os discos arquivados foram conferidos por SHA-256 após a execução.

A tentativa com o journal no dispositivo raiz ativou a proteção do OpenSIPS e deixou a configuração efetiva fora do selo esperado. O ensaio aprovado usa um disco ext4 dedicado ao PostgreSQL, ao journal e ao cursor, com a proteção preservada. O guest reportou falha da unit de carregamento de módulos nos dois boots. O canário usa media em espaço de usuário.

Reproduza com `run-rc1-handback-reboot-state.sh IMAGEM_VM_ENCERRADA DIRETÓRIO_EVIDÊNCIA --persistent-media`. Use `audit_rc1_reboot_state.py DIRETÓRIO_DA_RODADA --require-persistent` no resultado privado para revalidar a continuidade. O cluster é o da fixture persistente criada no primeiro boot da prova. A retomada de um banco de produção preexistente e a instalação do pacote de produção continuam com gates próprios. [Resultados e hashes](rc1-handback-reboot-persistent-cdr.json)
