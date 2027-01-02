# SIP Trunks no Console 2.0

A página usa a revisão aplicada como referência. A edição cria um rascunho que passa pelo compilador, validação, publicação autorizada e auditoria já usadas pelo produto. Quando ainda não existe revisão aplicada, a página identifica a revisão cadastrada. O rascunho e a aplicação continuam sendo etapas distintas.

## Campos e efeitos

| Campo | Comportamento |
| --- | --- |
| Nome | Identificador em minúsculas de até 32 caracteres. IDs usados pelas rotas são preservados ao adicionar uma direção ao trunk. |
| Domínio e porta | IPv4 ou FQDN com IPv4 aprovado para UDP e TCP. TLS usa IPv4 literal. A porta remota vai de 1024 a 65535. No ingresso UDP, a porta participa da identificação do peer. No ingresso TCP/TLS, o OpenSIPS identifica IP, transporte e listener. Para a saída, a porta define o destino. O listener local continua sendo selecionado separadamente. |
| Direção | **Entrada** identifica chamadas de um peer autorizado. **Saída** permite selecionar o peer como destino em uma rota. **Bidirecional** associa duas entradas do perfil ao mesmo peer. Em qualquer direção, é preciso configurar a rota SIP correspondente. O cadastro permite escolher qualquer um dos três sentidos. Na edição, a direção existente é preservada e pode ser complementada em UDP ou TCP. TLS mantém trunks separados. |
| Limite de canais | Aplica-se à chamada lógica admitida pelo trunk de entrada. O OpenSIPS mantém a reserva até término ou falha. Sem limite configurado, outras políticas de admissão continuam aplicáveis. |
| Keep Alive | **SIP OPTIONS** testa o peer de Entrada, Saída ou Bidirecional. O intervalo individual aceita de 1 a 60 segundos. O valor anterior do intervalo compartilhado continua válido em perfis legados. Entradas TLS ficam sem sonda. |
| Origem e listener | O listener e o transporte precisam ser compatíveis. O grupo de origens, onde admitido, continua sujeito aos controles de rede, porta e autorização do compilador. |

## Disponibilidade das configurações

- O transporte de mídia é definido pelos perfis de mídia das rotas. RTCP mux pode ser negociado no egresso com o conjunto descrito nesta página. RTP sobre TCP permanece indisponível. Os transportes e perfis TLS/SRTP existentes continuam sujeitos às políticas configuradas.
- A NAP pode selecionar uma interface RTP lógica por perna quando o mesmo nome e bind estão provisionados nos dois relays. O anúncio SIP fixo fica no listener. O IPv4 externo de mídia é provisionado na interface lógica do relay. Consulte [seleção da interface RTP](#seleção-de-interface-rtp-no-cadastro-da-nap) e [anúncio SIP fixo](#novo-listener-com-anúncio-sip-fixo-na-nap).
- O proxy de ingresso admite uma origem autorizada e a opção de egresso pode incluir o proxy no cabeçalho Route. O compilador aceita pools de próximos saltos em [rotas diretas](#pools-de-egresso-para-rotas-diretas) e [grupos prioritários com sondas](#pools-em-grupos-prioritários-com-sondas). O editor permite cadastrar o pool e consultar a saúde de cada proxy na revisão aplicada. Os grupos de rotas continuam selecionando trunks distintos.
- STUN permanece indisponível. Habilitar esse modo exige descobrir e atualizar o anúncio a partir do socket SIP que será usado e verificar a alcançabilidade do RTP/RTCP do relay. Uma descoberta isolada em outra porta não comprova o mapeamento da chamada.
- As políticas de transferência por REFER, o repasse de parâmetros do Refer-To e seu temporizador permanecem indisponíveis por NAP. A inatividade SIP por NAP requer o runtime nap9 ou equivalente. From no destino e User-Agent por perna dependem dos módulos B2BUA compatíveis.

### Criar grupo de admissão IP na NAP

Em **Identificação de origem**, escolha **Criar grupo de admissão IP**. Informe um nome único e um limite de 1 a 2.147.483.647 sessões. Salve e revise a proposta antes da publicação. O grupo em `ip_groups` compartilha a quota entre as pernas de entrada associadas. A autorização de endereços continua em **Grupos de rede**.

Se a NAP já pertence a um grupo, a movimentação preserva a quota e os demais membros do grupo original. O editor protege o último membro de um grupo contra remoção implícita.

As regressões do Console passaram em 57 testes de desktop e dois casos da edição em celular com API simulada. Em uma instância descartável, a Management API autenticou o administrador, compilou a revisão e confirmou o grupo após leitura do PostgreSQL. A validação recusou a associação de um trunk de saída.

No OpenSIPS 3.6.11 nap9, duas NAPs de entrada compartilharam uma vaga. Durante a primeira tentativa, a segunda recebeu SIP 503 sem INVITE no destino. A resposta 486 encerrou a primeira tentativa e liberou a vaga. A segunda foi então admitida e a contagem final no relay W2 foi zero. SHA-256 do log `5425db363cf5728a4c393c05f51a442f220fbae776047eda915da990b48262a6`.

### Limite individual de canais e opção Ilimitado

Em **Limites e timeouts**, marcar **Ilimitado** retira `max_sessions` da perna de entrada no rascunho. O limite de CPS e as referências a grupos permanecem na revisão. Ao desmarcar antes de salvar, o formulário volta a exibir o valor individual anterior. Uma reserva de canal representa uma chamada lógica e é liberada no término ou na falha.

Em Chromium com API simulada, o rascunho preservou o limite de CPS, o grupo e o restante do perfil. A suíte passou 53 cenários em desktop e o caso novo passou também em 390 px.

Em QEMU Debian 13 sem NIC, o Node Agent da composição `894bb39d` compilou e aprovou dois perfis com o mesmo limite de CPS e uma quota de duas vagas no grupo. Com `max_sessions=1`, a segunda tentativa recebeu SIP 503 sem INVITE no destino. A chamada ativa preservou RTP 8/8 e encerrou com BYE. A tentativa seguinte foi admitida e recuperou RTP/RTCP. Com o campo ausente, duas tentativas do mesmo trunk coexistiram e o grupo recusou a terceira com SIP 503, sem egresso. Os dois casos terminaram com zero sessões de mídia. O roteiro restaurou a configuração SIP anterior e preservou os PIDs dos relays.

O log `nap-alpha-integrado-894bb39d/channel-retry-nap8-894bb39d.2yDeCpox/channel.log` tem SHA-256 `74381a7124e50314e4a3122c32bd5f6fe55034e3e2909d0f71d1049c6ea2d410`. A primeira rodada recebeu HTTP 503 durante a validação do OpenSIPS. Na repetição, o agente retornou HTTP 200 para os dois perfis. O limite de CPS permaneceu configurado durante a prova. A saturação de CPS tem ensaios próprios.

### Tempo de inatividade SIP por NAP

O campo **Inatividade SIP após atendimento (s)** aceita de 1 a 43.200 segundos na perna de entrada, inclusive em uma NAP bidirecional. Deixe em branco para desativar. A duração máxima e o timeout de estabelecimento continuam independentes. O compilador grava `sip_idle_timeout_seconds` como uma política do ingresso e compartilha a cadência de coleta de um segundo com os temporizadores existentes.

O relógio monotônico começa depois da publicação do 2xx inicial. Uma requisição SIP nova e processada no diálogo renova o prazo quando pertence a uma das duas pernas atuais e tem Call-ID, tags e CSeq válidos. São elegíveis INVITE, UPDATE, INFO, OPTIONS, MESSAGE, REFER, NOTIFY, SUBSCRIBE e PRACK quando encaminhados ou respondidos localmente com 2xx. RTP, RTCP, respostas, ACK, CANCEL, sondas fora do diálogo e retransmissões ficam fora da renovação. Um prazo vencido permanece vencido. O coletor usa o encerramento B2B existente para enviar BYE e liberar as sessões.

A política admite o runtime local em memória, com `db_mode=0` nos dois módulos e replicação desativada. A revisão de configuração e seus backups preservam a opção. A capacidade requer o pacote OpenSIPS 3.6.11 construído com `LUMINOR_OPENSIPS_NAP_SIP_IDLE=1` e versão base com `+napidle1`. Versões sem esse parâmetro recusam o artefato ativo. A atualização deve preservar o par de pacotes, e uma volta para o pacote anterior exige antes restaurar um perfil compatível. Retire o patch quando o OpenSIPS oferecer prazo ocioso independente por diálogo com renovação por perna. [OpenSIPS 3.6 B2B_LOGIC](https://docs.opensips.org/manual/3-6/modules/b2b_logic/#cleanup_period-int)

O laboratório executou quatro chamadas em cada relay com os módulos extraídos do Debian nap9. Confirmou o controle desativado, toque maior que a janela ociosa, expiração mesmo com RTP, renovação nas duas pernas com re-INVITE, retransmissão sem renovação, vida máxima apesar de atividade, BYE bilateral e zero sessões residuais. O parser nap8 recusou a configuração com o campo. A suíte do compilador passou 103 casos, e o navegador passou 55 casos desktop e dois cenários específicos em celular.

O módulo Debian tem SHA-256 `14d19ce8eca22e1d5e7cfff797fb19aaea13199e88345f89ec6dccb43776b8aa`. Os logs ficam no LuminorP7Recovery, em `/var/tmp/luminor-nap-idle-deb-proof.pG3TDjkJ/result.log` (Standard, SHA-256 `4ab9ecc81b273302e7f5f1aec473a0c06815950f9600636b0a74b0349aeaf11c`) e `/var/tmp/luminor-nap-idle-deb-proof.YZTQSyud/result.log` (W2, SHA-256 `dcde880954f3c43a6df2135af608366ba953cf85bc1e2cb07881d6914ed90115`).

## Validação em laboratório

Em Debian 13, o OpenSIPS 3.6.11 aceitou as configurações de teste e encaminhou a sinalização em ambos os sentidos do trunk em UDP e TCP. Os receptores retornaram SIP 486 de controle. Um peer não autorizado recebeu 403 e o teste conferiu a ausência de novo encaminhamento. As sondas OPTIONS no fio seguiram cadências de 1 e 4 segundos e recuperaram o estado após o peer voltar a responder.

Os negativos cobrem incompatibilidade de transporte, endpoints distintos no par, sobreposição sem pareamento e retorno pela saída do mesmo trunk, inclusive por grupos. O ensaio de direção exercitou sinalização, com RTPengine 12.5.1.31 no laboratório. A prova de áudio permanece separada.

O REGISTER local usa o [UAC Registrant](https://docs.opensips.org/manual/3-6/modules/uac_registrant/). A interface de controle NG do RTPengine e o transporte da mídia são interfaces distintas. [RTPengine 12.3 NG Control Protocol](https://rtpengine.readthedocs.io/en/mr12.3/ng_control_protocol.html).

## Implantação na Hostinger

O Alpha `ad73f32d` foi instalado a partir do pacote com SHA-256 `ac2c36fde0abc6d6698ea1359eeb210affae3d537f0eda5ea10efc32b56bfbad`. O checkpoint `/root/luminor-sip-trunks-update.WsUorExK` referencia o Alpha anterior `bc16261b`. Pelo HTTPS público, os dois trunks e a revisão ativa conferiram em desktop e celular. As engines e as configurações de rede, firewall e DNS foram preservadas.

O reteste de controle com a rota existente do laboratório recebeu 200 no INVITE e no BYE pelo WireGuard. A busca autenticada confirmou um CDR encerrado. O teste não aplicou alterações aos trunks. A prova de qualidade do áudio do cenário bidirecional permanece pendente.

O pacote unificado `luminor-sbc-ad73f32d-debian13.tar.gz` inclui o SIP Trunks e o utilitário de inicialização do HTTPS legado. O SHA-256 do arquivo é `e2cec190ea0cf6b71cd74f08382b564547b31010af48886cfd165d55afdc2cc4`. O SHA-256 do manifesto raiz é `343e3427a3bd23ff231eaec25d1ebe16a9739bfab542f7b69848a1a6706117bb`.

## REGISTER gerenciado no Console

### PostgreSQL compartilhado com REGISTER

A instalação limpa com REGISTER usa 100 conexões no PostgreSQL compartilhado. Os processos do OpenSIPS abrem suas próprias conexões, além das usadas pela Management API e pelos coletores. A instalação limpa só com Alpha mantém o limite de 16 conexões. Ao atualizar uma instalação que já usa REGISTER, os perfis canônicos de 16 e 100 conexões são preservados integralmente. Uma divergência do arquivo ou do processo do cluster interrompe a atualização antes de escrever ou reiniciar o cluster. A ativação do REGISTER em instalações antigas é um fluxo separado e deve conferir a capacidade disponível antes da mudança.

Um trunk UDP de saída ou bidirecional pode ter um REGISTER depois de publicado. No trunk bidirecional, o SBC envia o REGISTER pela perna de saída. As chamadas que chegam da operadora são tratadas pela perna de entrada, conforme sua identificação de origem e a rota de entrada configurada.

Em **SIP Trunks**, abra **Registro SIP** em um trunk UDP de saída já aplicado. Para um trunk bidirecional, a tela usa a perna de saída. Cadastre o usuário SIP, o usuário de autorização, a senha e a expiração entre 60 e 3600 segundos. A senha aparece apenas como entrada e o campo vazio preserva a senha atual. O usuário que identifica uma inscrição ativa permanece vinculado ao AOR existente.

A alteração exige administrador e HTTPS. A API valida o pedido, serializa a gravação com as publicações SIP e envia o corpo a um serviço local por socket Unix. A senha fica na base dedicada do registrante, com acesso por identidade Unix e permissões do PostgreSQL. As revisões, a auditoria e as respostas do Console não incluem a senha. A engine consulta o registro real pelo UAC Registrant e a tela distingue cadastro, autenticação, registro e falhas.

Para uma instalação já habilitada com o provisionamento de REGISTER por PostgreSQL Unix, o pacote Alpha traz o instalador do serviço local.

```bash
sudo bash /opt/luminor/sbc/alpha/current/registrant-admin/install.sh
```

O comando verifica os arquivos do release e valida o runtime antes de preparar o serviço. A API e a sinalização adotam a integração em uma reinicialização planejada dos serviços. Faça o retorno ou a atualização sem chamada ativa, preserve o banco de registros e o contrato de endpoints e mantenha a sinalização fora do nível de depuração. A tela informa a indisponibilidade quando o serviço ou o runtime ainda não está provisionado.

No reteste offline, o Alpha `5c03be67` foi aplicado sobre o trio nap2 e corrigiu a recusa de um launcher Debian que já continha o controle de REGISTER. Depois da etapa de ativação, o broker ficou ativo com o socket privado e os quatro serviços principais continuaram ativos. A atualização conferiu 46 arquivos do bundle. O manifesto tem SHA-256 `5c21bd710064ce7a2dfe3659b588ea41e8b5c141fc0b6a445db55c5256e8a286`. A evidência está em `LuminorP7Recovery:/var/tmp/luminor-nap-installed-retest.xkYU61oU/guest.log`. O roteiro de chamada posterior parou ao receber uma sonda OPTIONS entre as mensagens da chamada. Esse resultado comprova a ativação do broker.

## Qualificação do REGISTER em 90c5d79f

Em Debian isolado, o executor local cadastrou uma conta com usuário SIP e usuário de autorização distintos. OpenSIPS 3.6.11 trocou SIP 401 e 200 com o registrador de teste, informou estado registrado e renovou em 40,69 segundos para uma expiração negociada de 45 segundos. A edição sem senha preservou a credencial. A tentativa de mudar o AOR foi recusada e a senha inválida produziu falha de registro na engine. O SHA-256 do log é `f76248849943938ba87df29cb3b852fa63c1c1c8c6a78c6a3f6dc81e2ff9cfba`.

A suíte Go completa, os testes unitários do executor, TypeScript e o build de produção passaram. Os quatro cenários de REGISTER no Playwright incluem a reconsulta após resposta inconclusiva e verificam uma única gravação.

O pacote `luminor-alpha-90c5d79f29b2fcbd1cd619b764846396ee9f4bf9.tar.gz` passou na conferência do manifesto. O SHA-256 é `9c9a71d430861a943923b879f8753c6364b3ab16889fa0d5f2628272f837fc67`.

O instalador interrompeu a atualização da Hostinger porque a operação de publicação 2, para a revisão SIP 3, está em `pending`. O retorno registrou `HOSTINGER_ROLLBACK_OK` no ponto privado `/root/luminor-register-console-update.EOqhiCwf`. O Alpha `ad73f32d` voltou a servir o Console. A revisão SIP 2 confere com o hash ativo do OpenSIPS. O firewall está ativo, o HTTPS público retornou 200 e a API anônima retornou 401. A operação pendente foi preservada. O banco dedicado e o runtime de REGISTER da VPS aguardam provisionamento.

## Atualização da Hostinger em 4433cd39

Após autorização do proprietário, o operador encerrou a operação pendente 2, vinculada à revisão 3, sob o bloqueio do executor e o bloqueio transacional de publicação. O esquema registra esse encerramento em `failed`, com evento `config.publish.cancelled_locally` para identificar o descarte. O registro da operação e a revisão 3 foram preservados. A revisão SIP 2 e seu hash ativo conferiram antes e depois da atualização.

O pacote Alpha `luminor-alpha-4433cd39f0b3b3d9ba3fd50f1759390faa2f6e61.tar.gz` passou na conferência do manifesto. Seu SHA-256 é `2d5bea93276278eca4f2c72fe941732327525462c3500786b0f922a66e22051b`. O ponto de retorno fica em `/root/luminor-register-console-update.7UaNlUxK`. A rotina comparou rotas, firewall, WireGuard, configuração e PIDs das engines. O teste autenticado em Chrome conferiu os dois trunks, a revisão ativa 2 e os estados saudáveis de OpenSIPS, Standard, W2, API, Node Agent e PostgreSQL.

A API retornou `not_provisioned` e o Console exibiu a indisponibilidade do cadastro. Em Debian isolado, `registrant.py check` recusou `{"registrations":[]}` com o código 1. O instalador atual exige uma inscrição inicial. A ativação sobre o nó existente também exige uma transição do artefato OpenSIPS com histórico e retorno coordenados, pois o executor só publica e restaura revisões compatíveis com o modo local vigente. Nenhum registro ou configuração SIP foi gravado durante essa verificação.

## Proxy no cabeçalho Route de saída

Em **Avançado**, a opção **Incluir proxy no cabeçalho Route** usa o endereço e a porta SIP remota cadastrados na perna de saída, inclusive em um trunk bidirecional. Quando o cadastro usa FQDN, o cabeçalho usa o IPv4 aprovado, igual ao destino de rede já selecionado pelo compilador. A opção vale para UDP e TCP. A Request-URI conserva a política da rota. O INVITE inicial leva um único `Route: <sip:IP:porta;lr>`, com `transport=tcp` para TCP. O campo ausente ou falso preserva a configuração anterior.

A opção acompanha a tentativa selecionada pelo B2BUA. Após Digest, o INVITE refeito usa o mesmo proxy. Em failover, a nova tentativa usa a configuração do trunk alternativo, inclusive quando a opção estiver desligada nele. Depois da resposta de sucesso, os pedidos dentro do diálogo seguem o Route Set negociado por Record-Route. Uma origem de chamada não pode escolher o proxy por meio de cabeçalhos SIP.

O TM do OpenSIPS 3.6.11 já copia o Route transmitido no CANCEL local. No ACK local de uma resposta a partir de 300, o construtor descartava o Route. Com o parâmetro `luminor_local_route_ack` ativo, o patch copia os campos Route exclusivamente do INVITE armazenado naquela transação e mantém o construtor original para o ACK de 2xx. A configuração com a opção exige a versão preparada do módulo TM. Retire o patch quando a versão upstream fixada passar no mesmo ensaio de ACK. [RFC 3261](https://www.rfc-editor.org/rfc/rfc3261.html#section-17.1.1.3)

O ensaio UDP de aprovação usou o OpenSIPS nap6 com o TM recompilado e RTPengine Standard. Passaram controle desativado, INVITE com Route, resposta 407 com ACK e reenvio autenticado, ACK de 486, failover com Route próprio e failover com o alternativo desativado para essa opção. Os casos atendidos mantiveram mídia bilateral, Route Set no ACK e BYE e drenagem. O teste TCP com o mesmo TM e RTPengine W2 confirmou listener, acesso, failover, ACK de 503, entrega RTP e drenagem. Os registros em `LuminorP7Recovery:/var/tmp` têm SHA-256 `8cad07cb43ff7fba093ce58d1ca3ad673bfa6c65a9789ecdec4d92b73d06d79b` para `luminor-nap-proxy-route.FhbQxw62/result.log` e `2bd3a995fd795d0d3c5b2c762d6b1fed5a0ee7e46318fb938cff1c65379a52c7` para `luminor-nap-proxy-route.JEaJy4Az/result.log`. A prova TCP também guardou a captura em `proof/stream.pcap`.

O Console passou tipagem, build e oito testes Chromium com API simulada. Os casos novos cobriram cadastro UDP/TCP e conversão para trunk bidirecional em desktop e celular. O log `nap-evidence/egress-proxy-route-final-steps.jsonl` tem SHA-256 `ce610d1472c74cd0fbd0080b42eca840d0f8cd8b99c04197a53f4ea2cf0f8992`.

O trio Debian nap7 repetiu as provas nos binários extraídos. O manifesto `PAIR.sha256` tem SHA-256 `1a201558b21d6cd89038d1dea8099a6578ec5f61bb7a0fa077813a6626170ae9`. O SHA-256 do pacote OpenSIPS é `601ff192e99221262899749e4c2d01e36c1311af01d4314eb0144d96d9d22b5e`, o do W2 é `cd7e3ed76811ea28825c151e824f9439a0eccc3d2de66fe9fc10bef07b1efab5` e o da configuração é `c1d60cf24871f0a79506069d0af6aed31fca901cb87e9d5def87db869df9c851`. O PCAP TCP tem SHA-256 `8d0e88060e87578442f1d8d7c328b3eef22d71a0f45dac6f5aef6c38518c2d41`. Os registros ficam em `LuminorP7Recovery:/var/tmp/luminor-w2-proxy-route-package.D1R1qi1q/qualification.arvSh7MD`.

O Alpha `c5d726c66822b44786d009d4b17ec9b28234db73` e o trio nap7 passaram no instalador offline com o perfil integrado e o inventário Debian intacto. O SHA-256 do Alpha é `46f2c2e16101c691bc2d2dc2705a5958512a8671bd0b51718e483d662124e3b5` e o do manifesto unificado é `fdc91d9a582cb782cfe9ae16dfec57a4a2476e3538a46995328ee0787c6ef6cc`. A evidência está em `LuminorP7Recovery:/var/tmp/luminor-w2-proxy-route-package.D1R1qi1q/installer-preflight.Qc6ICszv`. Esse Alpha inclui o Gerenciador de Rotas e as melhorias de NAP desse commit. A configuração global e o perfil VoIP por NAP seguem como trabalho da composição integrada.

### Ponto de partida para as áreas VoIP

Na configuração atual, **Bridge** usa OpenSIPS B2BUA com sinalização em duas pernas e RTPengine ancorando SDP, RTP e RTCP sem converter o áudio. O perfil de passagem filtra e prioriza codecs sem gerar um codec ausente na oferta. Hoje a transcodificação seleciona pares fixos por perfil de rota. O Standard e o W2 têm capacidades e atribuições diferentes. A seleção de mídia ou de codec por rota ou tentativa também pode alterar o perfil efetivo.

A associação de mídia na NAP hoje edita o perfil de uma rota direta. Os grupos preservam o perfil da rota e suas substituições por membro. A inclusão de um perfil padrão na NAP deverá manter esse comportamento nas revisões existentes. A ausência de modo global mantém o regime por rota durante a migração. A publicação futura de um modo explícito deverá mostrar incompatibilidades antes de alterar o perfil efetivo.

As faixas RTP e interfaces pertencem às instâncias Standard e W2. A revisão SIP atual não publica mudanças nos arquivos de configuração dos relays. A alteração dessas faixas depende de validação de sobreposição, ativação e procedimento de retorno próprios. A transcodificação automática ainda precisa escolher o codec comum das duas pernas quando ele existir, antes de habilitar um par de conversão suportado. [Comportamento homologado de mídia](../media-p2.md)

O compilador passou a aceitar listeners sem NAP associada. O OpenSIPS abre o socket, mas a ACL de ingresso só associa mensagens que chegam no listener configurado no trunk. A bancada abriu UDP 5050 e 5060 no mesmo IP e recebeu SIP 403 em OPTIONS e INVITE nas duas portas sem associação. Nos listeners ativos, as chamadas de controle preservaram roteamento, failover, áudio bilateral e drenagem. A tentativa de duplicar o mesmo bind foi recusada pelo compilador. A evidência está em `LuminorP7Recovery:/var/tmp/luminor-nap-proxy-route.FtYbRKXQ/result.log`, SHA-256 `798047c44e54392851d5ebc2a5b68c581d1a67d08477b7de3b7562d1673d29cf`.

### Prova nativa de encaminhamento por dois proxies

A bancada usa OpenSIPS 3.6.11 nap10 e dois proxies OpenSIPS em rede descartável. As sondas OPTIONS mantêm estado separado por proxy. A seleção usa o Call-ID de ingresso e considera somente proxies com estado UP. O SBC define o próximo salto antes de criar a perna B2B e mantém a Request-URI da NAP. Quando o cabeçalho Route inicial é habilitado, o contexto da tentativa fornece o mesmo endereço selecionado. [Contrato do cliente B2B no OpenSIPS 3.6](https://docs.opensips.org/manual/3-6/modules/b2b_logic/)

Passaram oito chamadas UDP. A captura confirmou quatro diálogos por modo com o mesmo salto físico para INVITE, ACK de 2xx e BYE. Houve RTP 8/8, RTCP bilateral e drenagem. A perda de um proxy preservou a chamada que usava o outro. O SBC encaminhou chamadas novas ao proxy restante, devolveu 503 sem egresso direto na ausência dos dois e voltou a usar o proxy que recuperou as sondas.

Execute `lab/verify-nap-proxy-b2b.py` em um namespace Linux novo com `--opensips`, `--modules`, `--rtpengine` e `--pcap`. Para o segundo recorte, acrescente `--route-header` e use outro namespace. As evidências estão em `LuminorP7Recovery:/var/tmp/luminor-nap-proxy-native.hYZihNuz`. SHA-256 do PCAP com Route · `5db01d691ae8a8182a22be20538d6049a28b4150954924a416bac157989dd5de`. SHA-256 do PCAP sem Route · `ebaf5ce25ecb68aed5e77c98116b410cff642e991c173923da28a10b1f5e9ba0`.

A prova usa Record-Route do próprio proxy inicial. O cadastro no Console, o contrato compilado de pools por NAP e os ensaios com TCP, Digest, Record-Route em endereço distinto, failover entre NAPs e CDR seguem pendentes.

### Pools de egresso para rotas diretas

O perfil pode declarar `egress_proxy_pools`, um objeto indexado pelo ID da perna de saída. Cada entrada aceita `interval` de 1 a 60 segundos e `endpoints` com dois a oito objetos `address` e `port`. Os endereços são IPv4, distintos do peer terminal e dos endereços locais. O transporte UDP ou TCP é herdado da NAP. O compilador limita a configuração a 32 endpoints. Para desativar o pool, remova a entrada da NAP.

O OpenSIPS mantém uma sonda em andamento por proxy e correlaciona as respostas por Call-ID, endereço, porta, transporte e listener quando nomeado. A sonda sem resposta expira após duas cadências. A escolha usa um retrato dos proxies UP e o Call-ID de ingresso. Sem proxy disponível, o OpenSIPS devolve SIP 503 antes de criar a perna de saída. O simulador preserva o trunk, a URI e os números e identifica a política `active_egress_proxy_pool`. A consulta real dos estados usa OPTIONS no listener de prontidão em loopback.

Quando o firewall gerenciado do projeto está ativo, os IPv4 dos proxies precisam constar em `sip_peers`. O teste de UDP comprovou 503 com as respostas bloqueadas e recuperação após incluir apenas os dois endereços no namespace. A configuração do pool preserva as ACLs do OpenSIPS, do Linux e do provedor. O registro SIP mantém o destino da conta configurada.

Passaram seis recortes com quatro chamadas cada, em rotas diretas legadas e V2. O ensaio cobriu SIP UDP e TCP, Route inicial opcional, retirada e recuperação de proxy, sondas de 1,2 segundo com cadência de um segundo, RTP/RTCP bilateral e drenagem. As capturas confirmaram o mesmo próximo salto para INVITE, ACK e BYE. O simulador V2 concordou com o trunk e os números observados no INVITE. Evidências em `LuminorP7Recovery:/var/tmp/luminor-nap-proxy-native.CVSCYB2d`, `LuminorP7Recovery:/var/tmp/luminor-nap-proxy-native.peP9A0gT` e `LuminorP7Recovery:/var/tmp/luminor-nap-proxy-native.dBbdVVaq`. Use `--transport tcp`, `--slow-probes`, `--nftables` e `--v2` conforme o recorte.

Em **SIP Trunks**, abra a seção **Avançado** da perna de saída e marque **Balancear chamadas entre proxies disponíveis**. Cadastre os IPv4, as portas e a cadência. O rascunho preserva os demais pools e a revisão apresenta a lista de endereços propostos. O controle permanece disponível para desativação ao mudar a direção. Em grupos com modalidade incompatível, o editor continua permitindo desativar o pool existente.

O endpoint `GET /api/v1/config/egress-proxy-health` exige `config:read` e associa os estados do loopback à revisão aplicada no PostgreSQL. Durante aplicação e recuperação a API omite a revisão observada. Se a troca de publicação cruzar a consulta SIP, a resposta descarta as observações. O editor mostra o horário da leitura, repete a consulta a cada 30 segundos enquanto o campo está aberto e deixa de mostrar as sondas anteriores se o rascunho mudar de transporte.

A prova com PostgreSQL e OpenSIPS reais confirmou 401 sem sessão, 403 sem permissão, horário da sonda, UP e DOWN após parada de um dos proxies e a supressão durante aplicação. O log está em `LuminorP7Recovery:/var/tmp/luminor-proxy-health-api.dLUx1vuS/result.log`. Na VM Debian 13 sem NIC, `lab/verify-proxy-installed-lifecycle.py` confirmou rascunho, validação, hashes do simulador, publicação pelo systemd, queda de proxy e rollback ao artefato anterior. O ensaio usou uma cópia da instalação com os binários e o compilador em teste. SHA-256 do log `4063224497a55f2ed33cdad8f075d2c36ef8b80755434b1fc9eeba31c612cfa2`. A validação reproduzível está em `LuminorP7Recovery:/var/tmp/luminor-voip-publication-retest.jjJLXn8n`.

Tipagem, build e a suíte de 49 cenários de configuração passaram com API simulada. As seis regressões específicas da versão final passaram em desktop e celular, com cadastro, edição, permissão, transporte, estado observado e restrição para grupos. As capturas do editor representam dados simulados.

### Pools em grupos prioritários com sondas

O compilador aceita pools em grupos com estratégia `priority` e disponibilidade `probe`, sem tarifas por prefixo. Para cada candidato, exige a sonda SIP do trunk UP e pelo menos uma sonda UP no pool, quando a NAP possui pool. A primeira NAP elegível recebe a chamada. O grupo usa o mesmo retrato de saúde para montar a fila respeitando a ordem, o limite de tentativas e os códigos SIP configurados. Uma NAP com pool indisponível fica fora da fila. A resposta 503 de uma tentativa já enviada segue as regras de fallback da rota.

Cada entrada da fila carrega o URI lógico. Nas NAPs com pool, carrega também o próximo salto escolhido e o Route inicial, se habilitado. A mudança de próxima tentativa conserva as políticas do trunk, o listener de saída e a manipulação de A/B. O próximo salto de proxy é fixado para a tentativa, inclusive se a sonda mudar enquanto o INVITE estiver pendente. O simulador lista os candidatos sem aplicar os estados das sondas em tempo real.

O ensaio [verify-nap-proxy-group.py](../../../lab/verify-nap-proxy-group.py) executou três chamadas V2 com OpenSIPS 3.6.11 e W2 em namespace Debian sem rede externa. O destino de teste respondeu diretamente no endereço do próximo salto selecionado. O fallback de proxy para destino direto retornou 503 e depois 486, sem carregar o Route do primeiro trunk. O caminho inverso retornou 503 e depois 200, com Route no INVITE alternativo, RTP/RTCP bilateral, BYE e drenagem. A tentativa alternativa saiu do listener 5062 com A 6001 e B 87100, conforme o simulador. Com ambos os proxies indisponíveis, o destino direto elegível foi selecionado e manteve os números esperados. Evidências em `LuminorP7Recovery:/var/tmp/luminor-proxy-group.iCkxdKel`. SHA-256 de `calls.log` · `176f722b1ad8b7182b188d57958a1e163dbac283a37c05cbfa827800c2fdc8ad`.

A tipagem e o build do Console passaram. Cinco cenários em desktop e cinco no celular, com API simulada, confirmaram a disponibilidade do controle, a restrição em grupos estáticos e a preservação de outros pools. Seguem pendentes os ensaios de grupo em TCP, demais estratégias, Digest de egresso e Record-Route com endereço diferente do primeiro salto.

## Configurações VoIP, Listeners e Perfis VoIP

As três áreas editam a revisão de configuração usada pelo Gerenciador de Rotas e por SIP Trunks. O rascunho preserva os demais campos, o Node Agent compila a configuração, e a aplicação e o retorno usam o histórico existente. A ausência de `voip_mode` mantém a política legada por rota, inclusive conversões já instaladas. A ausência de `voip_profile` mantém os codecs definidos pela rota naquele trunk. A atualização dispensa uma migração de banco.

Ao editar um perfil já vinculado a NAPs, o Console valida a mesma elegibilidade usada na associação. A revisão exige RTP nas duas pernas, codecs explícitos, DTMF padrão e perfil sem conversão fixa. Para uma rota que precisa de SRTP ou outro DTMF, copie o perfil e associe a cópia à rota. A revisão mostra as NAPs e rotas vinculadas, e a criação da cópia preserva o perfil original e seus vínculos.

### Configurações VoIP

**Bridge** mantém duas pernas SIP no B2BUA e mídia ancorada no RTPengine, sem converter codecs de áudio. **Pass-through** conserva a ancoragem e negocia os codecs autorizados em comum. Ao escolher um desses modos, o compilador recusa conversão fixa em rotas alcançáveis, inclusive em alternativas de grupo. Perfis fixos sem rota ativa podem continuar cadastrados. DTMF continua seguindo o perfil de rota. O modo legado permite voltar à política anterior por uma revisão explícita.

O suporte atual cobre os modos sem conversão, o perfil RTP de codecs por NAP e a validação de ofertas/respostas INVITE com SDP. O modo de Transcoding sob demanda tem um recorte homologado em laboratório na composição Standard/W2. As faixas RTP e interfaces pertencem a cada instância do relay. A tela mostra as faixas observadas por NG e aponta para os indicadores operacionais de mídia. A edição desses recursos e a operação com respostas SIP sem SDP após negociação antecipada ainda exigem validação própria.

### Transcoding sob demanda

A seleção de `voip_mode=transcoding` exige uma composição pareada com W2 negotiated-v5. O compilador conserva as revisões legadas e recusa conversões fixas de rota no modo novo. Para a seleção sob demanda, as duas NAPs precisam declarar seus codecs e a conversa precisa ser RTP/RTP. A oferta inicial deve ter uma única seção de mídia de áudio RTP. Depois de escolher o trunk, o SBC verifica os codecs comuns declarados que realmente aparecem na oferta e seleciona um deles conforme a ordem efetiva do perfil. O relay entrega o mesmo codec nas duas pernas.

Quando a oferta não traz codec comum, a W2 pode usar PCMA ou PCMU na perna que iniciou a chamada e G.729 no destino. Os dois codecs precisam ser autorizados pela política da rota e pelos perfis das pernas, e o perfil da rota precisa desativar DTMF para esse caso. O par vale até o encerramento, inclusive em re-INVITE e nas alternativas de failover com a mesma política efetiva. O modo não habilita qualquer conversão na instância Standard nem uma nova chamada iniciada em G.729 com destino apenas G.711. Rotas antigas e perfis fixos permanecem utilizáveis no modo legado.

O simulador mostra os codecs comuns previstos e a conversão elegível sem presumir o conteúdo do SDP recebido. A escolha do INVITE real alimenta o perfil de mídia do trace. Uma oferta sem caminho de mídia ou uma resposta sem o codec selecionado é recusada com SIP 488.

O ensaio `lab/verify-voip-automatic-codecs.py` comprovou passagem PCMA, conversão bilateral PCMU/G.729 e PCMA/G.729, preservação do par nas reofertas das duas pernas e conversão após failover por 503. Os casos convertidos entregaram 200 pacotes por lado, com frequências de 440 Hz e 880 Hz confirmadas nos 20 intervalos analisados e RTCP nos dois sentidos. A instância Standard ficou sem sessões nesse recorte. Os casos de SDP incompatível foram recusados. O registro `LuminorP7Recovery:/var/tmp/luminor-voip-automatic.PvYfHQrj/result.log` tem SHA-256 `b3d9e98682d6fb95d6205817587bf3af29537be7c26fb64ba3b02f89cd969935`.

A recomposição offline do perfil anterior em Pass-through produziu o mesmo artefato no compilador `94048a18` e no atualizado. O SHA-256 das duas configurações é `67889c1d8f4022bc179ac7a7a6a950343c750ff3ba6106e1d183dcb4e877bfcf`. Os arquivos estão em `LuminorP7Recovery:/var/tmp/luminor-voip-prior-compiled.9TatmHLc`. Tipagem, build e dez ensaios de Console no Chromium com API simulada passaram em desktop e celular. O relatório `nap-evidence/voip-automatic-frontend.json` tem SHA-256 `2f6c7959a135fec8b83e1e6a825436a29ef6e9f1dd5f0d6836ac25c504d86075`.

O Alpha `f1c0ad3bb437dc67aa2210c5ec23f063bddada7c` passou no instalador offline do trio nap7 com modo automático, perfis por NAP e rotas V2. O arquivo Alpha tem SHA-256 `26ee2c2a7bc266bafd9349ab976d0181ea0723a17d1fb9ffd97c812c2ba6cedd`. O manifesto unificado em `LuminorP7Recovery:/var/tmp/luminor-w2-proxy-route-package.D1R1qi1q/installer-preflight.Cn4LeXYy/bundle` tem SHA-256 `3ec9a690616bb85372e900ec196bfb63dbd411176e3c674ac558dbe8fe53cbfc`. O inventário Debian permaneceu idêntico.

### Gate de IP RTP externo por perna

A bancada `lab/verify-nap-named-media.py` executa o OpenSIPS 3.6.11 nap9 com os pacotes Standard e W2. O namespace descartável configura as interfaces lógicas interna e externa. A perna interna recebe `192.168.56.20` no SDP. A outra recebe `198.51.100.20`, com tradução local pelo nftables para o bind `192.168.57.20`. O endereço SIP continua no listener `192.168.56.20:5060`. [Interfaces do RTPengine](https://rtpengine.readthedocs.io/en/mr12.5/rtpengine.html#interfaces) · [Variáveis do rtp_relay](https://docs.opensips.org/manual/3-6/modules/rtp_relay/#pv_rtp_relay)

Sem seleção explícita, as duas pernas usaram a interface padrão e as reofertas de ambos os sentidos passaram. A seleção experimental no primeiro ramo confirmou INVITE, 200, ACK, RTP PCMA e RTCP nos dois sentidos. O re-INVITE iniciado na entrada recebeu SIP 503 antes do egresso. O log do OpenSIPS registrou `no established RTP leg for local re-INVITE`. O RTP/RTCP original continuou bilateral e o BYE deixou zero sessões nas duas engines.

A reprodução original usou a seleção numérica. A versão atual do laboratório requer `--indexed` para esse controle. O resultado da alternativa nativa está na seção seguinte.

Os PCAPs ficam em `LuminorP7Recovery:/var/tmp/luminor-nap-named-media-proof.u0Ft9utW/proof/sip-rtp.pcap` (Standard, SHA-256 `6a7272aa3063688246a305cabbe413e7f8d3570be7a1b30bf0847ed6d4d0e7c6`) e `LuminorP7Recovery:/var/tmp/luminor-nap-named-media-proof.HBZ6xCei/proof/sip-rtp.pcap` (W2, SHA-256 `7ca25f3a662240ecef031c90214730bd4b3e021be999186aa8a542adca496983`). Ambos registraram o IP anunciado no INVITE, o SIP 503 da reoferta, 18 datagramas de mídia no bind externo e zero descartes na captura. SHA-256 do resultado estruturado em ambos os casos `ef1f9d69bcd055a30239ebbc824fbda2d51d70946ea5f27dd0932e333eaa8bc7`.

### Seleção nativa da interface de egresso

O seletor numérico do OpenSIPS 3.6.11 usa o índice também como tag provisória da perna. A resposta inicial preserva uma tag já preenchida, o que explica a recusa do re-INVITE quando a busca exige a tag SIP real. A seleção no `local_route` do INVITE inicial calcula o índice sem atribuir uma tag numérica. O callback pode associar a tag SIP recebida. A regra do laboratório escolhe a interface com base no destino de cada tentativa. [Código do seletor OpenSIPS 3.6.11](https://fossies.org/linux/misc/opensips-3.6.11.tar.gz/opensips-3.6.11/modules/rtp_relay/rtp_relay.c) · [Variáveis do rtp_relay](https://docs.opensips.org/manual/3-6/modules/rtp_relay/)

O ensaio `--reinvite named --failover` usa SBC, roteador NAT e destino em namespaces distintos sem rota padrão. No failover, o primário recebeu o IP interno no SDP e respondeu 503. O alternativo recebeu o IP público de teste no SDP, com Call-ID distinto. Na chamada direta e no failover, os re-INVITEs originados nas duas pernas mantiveram endereço e porta RTP e completaram o ACK. Cada amostra entregou oito pacotes PCMA por sentido e RTCP nos dois sentidos, inclusive durante a oferta. O BYE deixou zero sessões. O controle `--indexed --reinvite default --expect-named-reoffer-refusal` voltou a reproduzir a recusa específica do índice.

Os resultados estruturados têm SHA-256 `7ae06aa014ff35e3e7611d6779c83e10459d1a576e03f0b3f1cadf445fbbbcd5`. PCAP Standard em `LuminorP7Recovery:/var/tmp/luminor-nap-named-media-proof.VoQXvYZn/proof/sip-rtp.pcap`, SHA-256 `c4676bea429443690eeb07a1f47c3e4f41f8522c7a97e20074bc325973cf5883`. PCAP W2 em `LuminorP7Recovery:/var/tmp/luminor-nap-named-media-proof.9K5dY2eO/proof/sip-rtp.pcap`, SHA-256 `cbe099819ddb279768b0d8208a6ebb76f7fdb143986d0be2d4ab7daae980cef4`. As capturas registraram zero descartes.

A configuração está restrita ao laboratório. A habilitação por NAP ainda requer integração no compilador, confirmação das interfaces em Standard e W2 no instalador e validação da revisão real no Console e no Node Agent.

### Seleção de interface RTP no cadastro da NAP

Em **Mídia**, a opção **Automática** usa a primeira interface dos relays. As demais opções apresentam os nomes válidos observados nos dois relays no mesmo bind. Um inventário parcial conserva a seleção existente. Cada perna de um trunk bidirecional tem um vínculo próprio em `media_interface`. A revisão precede a publicação. O anúncio externo é definido na interface lógica provisionada. [Instalação do par](../../installation/config-deb.md#interfaces-rtp-nomeadas-no-par-standardw2)

O Node Agent usa a ordem dos nomes dos dois arquivos de mídia provisionados. O compilador recusa nomes fora dessa lista, gera a decisão para cada tentativa e grava a ordem no artefato. O launcher compara a decisão com a configuração instalada. Sem associações explícitas, o compilador preserva os bytes do artefato legado. Na reoferta deferida W2, o módulo OpenSIPS aceita o metadado de interface sob opt-in e mantém a geração, o diálogo e os sockets já estabelecidos. Esse ajuste é específico do OpenSIPS. A condição de retirada é uma versão compatível que aceite a interface vinculada na reoferta deferida com a mesma regressão.

O pacote de OpenSIPS com o ajuste tem SHA-256 `dca48360335942b34c9743f5f0d8561fde640951ecbd929c997f6df1178f8569`. Na bancada PCMA, o compilador montou o par e escolheu um IP RTP externo para o destino alternativo após SIP 503 do primário interno. Reofertas nas duas direções preservaram endereço, portas, RTP 8/8 e RTCP bilateral antes e depois do failover. Todos os diálogos foram drenados. PCAP em `LuminorP7Recovery:/var/tmp/luminor-nap-named-media-proof.C6cTWY4t/proof/sip-rtp.pcap`, SHA-256 `4ad0aa708f86d6718f7cf71a41fa7ad8c0c524681fb452f0a054b06f8483cb22`. O escopo desta evidência é PCMA com a W2 conduzindo a mídia e a Standard ativa como parte do par.

### Faixas RTP observadas

Em **Mídia** no cadastro e nos detalhes da NAP, o inventário identifica interface lógica, endereço e faixa RTP por instância. Esses dados descrevem os relays disponíveis no nó. A escolha para uma chamada depende da rota, do perfil e da negociação. A lista de perfis conta separadamente referências de destinos de rota e de pernas de NAP, incluindo vínculos compartilhados.

A regressão com o Node Agent do bundle `e636aa3a` voltou a observar ambas as faixas. Após interromper o Standard no namespace, o resultado da W2 permaneceu idêntico. As respostas têm os mesmos hashes da prova anterior e estão em `LuminorP7Recovery:/var/tmp/luminor-nap-relay-read.v5XRIZdE`.

A página consulta o Node Agent pela rota `GET /api/v1/media/relays`, sob a autorização de leitura de mídia. Cada instância configurada é observada separadamente por NG em loopback. A resposta contém somente metadados das interfaces e dos pools de portas. A CLI usa o mesmo parser. Se um relay estiver indisponível, a tela mantém as medições do outro. Se faltarem informações do pool, a faixa aparece como não observada.

O Node Agent em laboratório identificou W2 em `20000–20999` e Standard em `22000–22999` no mesmo IPv4. Após parar somente o Standard no namespace, manteve a faixa da W2 e devolveu a ausência de observação do Standard. Os SHA-256 de `both.json` e `primary.json` são `61d25955a09bfc0541e7916647a2139f69d052e901be9a2db4c2b79bca394606` e `de96fe0105e0746056dd59a9fe6f77933faa531da2c14bf13a1eb74fada90f35`, em `LuminorP7Recovery:/var/tmp/luminor-voip-relay-inventory.wnKbzCrS`. O relatório dos 12 testes Chromium em desktop e celular com API simulada é `nap-evidence/voip-relay-inventory-frontend.json`, SHA-256 `e3af721695a95e1c0aaaf3139666484fd171a043a90c8390a86e277178729c71`.

A mudança de intervalo ainda depende de aplicação e retorno próprios. Os arquivos de configuração pertencem às unidades de mídia. A publicação SIP mantém esses arquivos. O reinício exige drenagem dos diálogos e sessões, com novas chamadas bloqueadas pela operação de manutenção, além de verificação da faixa restaurada em caso de retorno.

### Novo listener com anúncio SIP fixo na NAP

Em **Rede, listeners e NAT**, selecione **Criar listener** para mover uma NAP UDP ou TCP para um novo socket. O editor usa os endereços locais observados e obriga a revisão da proposta. Em **Anunciar endereço e porta SIP**, informe o IPv4 e a porta do anúncio quando houver NAT fixo. A revisão preserva os listeners existentes e altera a associação da NAP editada. Se o socket anterior deixar de ter vínculos, ele permanece no inventário até uma remoção explícita. O compilador conserva as restrições de bind, anúncio e autorização SIP. Perfis legados e listeners TLS continuam sujeitos aos seus procedimentos de configuração. O endereço e a porta externos de mídia continuam configurados no relay.

Em Chromium com API simulada, a nova regressão rejeitou o bind duplicado e conferiu o rascunho com o novo anúncio. Os dois listeners anteriores, o trunk de saída, as rotas e os demais recursos preservaram seus valores. A suíte passou 52 casos em desktop. O caso novo também passou em 390 px.

Na VM Debian 13 sem NIC, o Node Agent nap8 compilou e aprovou um perfil equivalente. O OpenSIPS 3.6.11 recebeu o INVITE no novo listener UDP 5063 e anunciou `192.0.2.20:6063` no Contact. O socket anterior UDP 5062 continuou presente e a saída manteve UDP 5072. A chamada confirmou RTP 8/8, RTCP bilateral e drenagem. O roteiro restaurou a configuração SIP original da cópia. A prova observou os campos SIP no fio e usou conexões diretas aos sockets da VM. O ensaio de travessia NAT tem evidência própria.

O log `nap-alpha-integrado-894bb39d/listener-fixed-nap8-894bb39d.kPys0PLI/listener.log` tem SHA-256 `67a4080c3390927e797147a552f1c4270c5250b0fd21f1abeae737eb4d2e9a19`.

### Listeners SIP e Perfis VoIP

**Listeners SIP** usa o inventário da máquina para selecionar interface e IPv4 de bind. Endereço e porta anunciados são opcionais. A tela mostra as NAPs vinculadas, exige a revisão de impacto antes de alterar um socket compartilhado e impede remover um listener vinculado ou o último bind primário. Instalações legadas sem listeners nomeados podem consultar a configuração e precisam de migração explícita para editar o inventário. Do formulário da NAP, é possível abrir as áreas de listeners e perfis em outra aba.

**Perfis VoIP** permite criar, editar e copiar perfis reutilizáveis. Transportes, lista e ordem de codecs e política DTMF usam campos da mesma revisão que a rota. Ao editar um perfil compartilhado, a tela lista as NAPs, rotas e membros afetados. As opções de uma conversão fixa existente são preservadas na edição ou cópia. Novas NAPs podem associar perfis de capacidade RTP com codecs explícitos em Entrada e Saída. A associação atua sobre codecs. A rota ou o membro mantém transporte, DTMF e demais parâmetros de mídia da chamada.

### Precedência e evidências

O compilador cruza os codecs permitidos pela rota ou membro com os perfis das NAPs de ingresso e egresso. Quando há restrições, a preferência aplicável vem primeiro da rota, depois do egresso e por último do ingresso. Um perfil efetivo privado só existe no artefato compilado. Para decisões simuladas, a API expõe os codecs efetivos. Grupos com seleção dinâmica conservam a política de cada candidato. Nova associação com políticas efetivas diferentes entre tentativas da mesma rota de failover é recusada enquanto o relay compartilhar o contrato de mídia da primeira tentativa. Se o usuário mantiver uma conversão fixa no modo legado, os codecs de origem e destino previstos pela rota devem ser permitidos pelas NAPs associadas.

Em Standard e W2 nap7, a chamada com a rota V2, o modo global e os perfis distintos enviou o codec PCMA mesmo quando a oferta também levava PCMU. O simulador e a sinalização conferiram trunk, perfil efetivo e números A e B. Uma oferta somente PCMU recebeu SIP 488, assim como uma resposta com somente PCMU a uma oferta filtrada para PCMA. O re-INVITE incompatível foi recusado e o compatível manteve RTP e RTCP bilaterais. As sessões foram drenadas no encerramento.

| Modo | Evidência do Debian de laboratório | SHA-256 |
| --- | --- | --- |
| Bridge no Standard | `/var/tmp/luminor-nap7-called-number.LDORf1sR/result.log` | `e5abff14044d4724cbb5e16a1d482286a83545575ceffa6ae11b12835fcd3740` |
| Pass-through no W2 | `/var/tmp/luminor-nap7-called-number.pSSEDI5H/result.log` | `466ef15f3890c90cfd9043d1342be9fb60d2ce023d1c592e77123b0856e21ee9` |

As regressões incluíram 48 testes Python de trunk, 28 de rota V2 e a suíte Go da Management API sem cache. No Chromium, 16 testes com API simulada cobriram as telas de VoIP e Listeners em desktop e celular. O relatório `nap-evidence/voip-integration-frontend.json` tem SHA-256 `a8424cb9b996cf427a4de3787ce182cf537f23e086505b02b37dbe296504bd0f`. As capturas ficam em `nap-evidence/voip-integration-frontend`.

## Proxy obrigatório na entrada

Em **Opções SIP**, **Forçar chamadas de entrada pelo proxy configurado** exige uma única origem em **Origens autorizadas**. Informe um IPv4, um prefixo /32 ou um FQDN associado a um IPv4 aprovado. O endereço precisa ser diferente do peer direto. Com a opção ativa, o OpenSIPS aceita a origem do proxy e recusa o acesso direto. A porta UDP, o protocolo, o listener, o domínio local, o Digest e as políticas da rota continuam valendo. O cadastro da saída segue a perna de saída.

O Alpha `20eb53bc` e o trio nap6 passaram na conferência offline do instalador com proxy obrigatório, Keep Alive, ingresso UDP/TCP e os perfis Standard/W2. O inventário Debian permaneceu idêntico. O SHA-256 do Alpha é `2b97c654a941aa5f4324472f2db0933daa3ce8a868de84fd484f41700926e9a8` e o do manifesto é `98ef543275c324b279df2d03afb7564a8ca20961eb53a6c31491fe71d25c68e0`. A evidência está em `LuminorP7Recovery:/var/tmp/luminor-w2-pin-source-package.KoWkp48F/installer-preflight.8HuKEnaI`.

Em trunks somente de Entrada UDP ou TCP, o Keep Alive consulta o proxy na porta cadastrada. Em Bidirecional, a sonda continua usando o destino da perna de saída. Em Entrada TLS, o Keep Alive permanece indisponível.

Os ensaios com OpenSIPS nap6 e relays Standard e W2 confirmaram oito chamadas via proxy com Digest, RTP e RTCP PCMA bilaterais, BYE e drenagem. Outros 28 casos verificaram, conforme a condição, SIP 403 ou 404 sem egresso. As sondas UDP e TCP passaram por SIP 200, SIP 503, silêncio e recuperação com SIP 200. O endereço direto ficou sem sondas. O perfil com a opção desativada conservou os bytes do artefato anterior.

Os logs Standard ficam em `LuminorP7Recovery:/var/tmp/luminor-nap-force-proxy-calls.NhzxVyR9` (UDP principal) e `LuminorP7Recovery:/var/tmp/luminor-nap-force-proxy-calls.9qaxREQG` (TCP principal). Os logs W2 ficam em `LuminorP7Recovery:/var/tmp/luminor-nap-force-proxy-calls.omZGDMCM` e `LuminorP7Recovery:/var/tmp/luminor-nap-force-proxy-calls.Eq3NRwOS`. Os SHA-256 dos resultados de cada composição são `9815f927990f24b96d4db78e3c71b8c4daddc55f57e6ec4a7fb00a3fa12914b9` para UDP principal e `bf5b0b4f3bf471bc23222e1e47d133cd384f9216777e60bdb21a7e62d1328d22` para TCP principal.

Os logs das sondas estão em `LuminorP7Recovery:/var/tmp/luminor-nap-force-proxy-probes.opErWdbm/result.log` (UDP, SHA-256 `23e0c90895c46e41fd3f7e217ae3c73d0f0a3a25c27229b3ff3f5b385d144f6e`) e `LuminorP7Recovery:/var/tmp/luminor-nap-force-proxy-probes.aBQUe29E/result.log` (TCP, SHA-256 `1f5e323a27174a6429826cb218e5f9c8f1b49464eed2abcbfc931020d1b46755`).

Em TLS mútuo, o SBC aceitou duas chamadas do proxy com certificado válido e recusou com SIP 403 uma chamada do peer direto usando um certificado válido da mesma CA. O controle sem certificado também foi recusado. As chamadas aceitas completaram RTP PCMA nos dois sentidos e encerraram sem sessões. O log tem SHA-256 `1083c3a4cd4628896b3be299763397f29326818bdaae6b6e68e48089456b42f1` em `LuminorP7Recovery:/var/tmp/luminor-force-proxy-mtls.Rj7dD7/result.log`.

O Console passou 13 testes Playwright com API simulada, incluindo configuração, revisão, validação de origens e desativação.

## Entrada SIP em UDP e TCP

Em **Transporte**, marque **Aceitar entrada por outro transporte SIP** e selecione um listener existente do protocolo oposto. A opção vale em Entrada e Bidirecional. O listener principal permanece obrigatório, e a perna de saída usa seu listener e transporte configurados. Os dois listeners de entrada aplicam a mesma origem autorizada, os mesmos limites e o mesmo Digest, quando configurado. Cada um confere o próprio bind e o destino SIP local ou anunciado.

O ingresso UDP confere a porta remota cadastrada, exceto quando **Ignorar porta de origem** está marcado. O TCP admite a porta efêmera da conexão. Desativar a opção remove o vínculo adicional. O listener pode permanecer cadastrado e sem vínculo, sujeito às mesmas ACLs. A opção se limita a UDP e TCP. TLS continua em sua configuração de trunk própria. A sonda OPTIONS segue o listener principal. O limite global de estabelecimento de failover continua restrito às rotas com trunks UDP estáticos. As políticas de mídia mantêm os transportes já definidos pelos perfis.

O OpenSIPS nap5 aceitou quatro chamadas em cada relay, combinando ingresso UDP ou TCP e saída UDP ou TCP. O teste verificou Digest, Via do egresso, áudio PCMA e RTCP nos dois sentidos, BYE e drenagem. Dez controles negativos em cada relay recusaram entrada extra desabilitada, origem desconhecida, porta UDP incorreta, listener não associado ou destino SIP inválido, sem egresso. Nove testes Playwright com API simulada cobriram configuração, proteção dos listeners compartilhados, desativação e revisão.

Os SHA-256 do resultado com UDP principal são `ab62d37d43219dfe66f377bcfa4a3ec2c4a84b9570d2825cbf134aa6f692b3f2` em `LuminorP7Recovery:/var/tmp/luminor-nap-ingress-transports.D7rxybRu/result.log` (Standard) e `LuminorP7Recovery:/var/tmp/luminor-nap-ingress-transports.0JD442V7/result.log` (W2). Com TCP principal, o hash é `f6dda913383976dff5fecd68ae06784d12a743958cdc23a08bd266a6d6a61495` em `LuminorP7Recovery:/var/tmp/luminor-nap-ingress-transports.hZOEsjtX/result.log` (Standard) e `LuminorP7Recovery:/var/tmp/luminor-nap-ingress-transports.HoObBYpn/result.log` (W2).

O Alpha `34ea26d9` com o trio nap5 passou na conferência offline do perfil integrado com listeners UDP e TCP. O SHA-256 do Alpha é `99d9921beaed16363926cb515a65d31ae13b27e4fb96269e201292731deedcc9` e o do manifesto é `17161481b14c597ef0bbc6e9422d3784dd5f0535d283a735212fb7346092fe5f`. O instalador preservou o inventário Debian. As evidências estão em `LuminorP7Recovery:/var/tmp/luminor-w2-duration-package.6serl7YQ/installer-preflight.simJPuIv`. A instalação dessa revisão ainda exige prova própria.

## Origem do número chamado

Em **Opções SIP**, **Utilizar número chamado da Request-URI** vem marcada em Entrada e Bidirecional. Ao desmarcar, a parte de usuário do cabeçalho To fornece o número B em um INVITE inicial. A mudança é aplicada após o controle de origem e Digest. O SBC verifica o destino local pela Request-URI recebida, usa normas de numeração e HMR sobre o número selecionado e envia ao endereço previsto pela rota configurada. O domínio no To serve apenas como parte da identidade SIP recebida. [Semântica do cabeçalho To na RFC 3261](https://www.rfc-editor.org/rfc/rfc3261.html#section-8.1.1.2)

A opção aceita números em URI SIP, SIPS ou TEL conforme os formatos de numeração do SBC. To inválido, ambíguo ou duplicado recebe SIP 400. Se o número extraído ficar sem rota no trunk autorizado, a chamada recebe SIP 404. O perfil legado e o padrão explícito `request_uri` geram o mesmo artefato. A prévia HMR de INVITE também extrai o número do To quando configurado. A simulação por número e a prévia de resposta recebem o número efetivo como entrada.

O roteiro executou seis casos em cada combinação de roteamento legado ou V2 com Standard ou W2. As chamadas de controle e as chamadas com To em SIP e TEL confirmaram o destino e o cabeçalho HMR no fio, RTP e RTCP PCMA bilaterais, BYE e drenagem. Os negativos confirmaram SIP 400 e 404 sem egresso. A prova usou OpenSIPS nap5 extraído do pacote e Digest no trunk com To. Cinco cenários Playwright passaram com API simulada, incluindo a troca de origem e a restauração do padrão.

Os logs de rota legada estão em `LuminorP7Recovery:/var/tmp/luminor-nap-called-number.Fsnlmz4T/result.log` (Standard) e `LuminorP7Recovery:/var/tmp/luminor-nap-called-number.7rdkvXPK/result.log` (W2), ambos com SHA-256 `a1febab9eeb7dcd556aaa31c069b148200428708f57930ebb6554303438cc777`. Os logs de V2 estão em `LuminorP7Recovery:/var/tmp/luminor-nap-called-number.wRzaJNyt/result.log` (Standard) e `LuminorP7Recovery:/var/tmp/luminor-nap-called-number.dap9LYa7/result.log` (W2), com SHA-256 `9f508908b607d315f99271ba7ec0902d41dab6371cd11716a160972f1e54ae7f`.

O Alpha integrado `1b58f23e` tem SHA-256 `cf9663e95b17e958d65776f4e3cdc3391b796b2a9b03d541a948c388bed05c1d`. Com o trio nap5, o instalador conferiu o perfil integrado e preservou o inventário Debian. O SHA-256 do manifesto é `f910fe3d191c5f7753a2cdb472f97bd760e14555a9025b0b5017889a0bcc7a16`. A evidência está em `LuminorP7Recovery:/var/tmp/luminor-w2-duration-package.6serl7YQ/installer-preflight.jKg7OZTX`. A regressão integrada somou 35 testes do Console com API simulada. As suítes Go da Management API e da configuração também passaram.

A instalação limpa do Alpha `1b58f23e` com o trio nap5 ativou as engines e o broker REGISTER em Debian 13 offline. Na primeira chamada, uma sonda OPTIONS intercalada interrompeu o receptor da bancada durante o re-INVITE. O reteste na cópia da VM roteou pelo número do To, confirmou RTP e RTCP PCMA, completou a reoferta, recebeu BYE nas duas pernas após o limite configurado, drenou os relays e observou o Keep Alive UP após SIP 200. O log do instalador tem SHA-256 `c24b7469291fce980c9fcb4944218d5c14219e9880a74741d1ddc31aad2e593d` e fica em `LuminorP7Recovery:/var/tmp/luminor-nap5-installed.L3RQi1ve/install.log`. Os logs do reteste estão em `LuminorP7Recovery:/var/tmp/luminor-nap5-installed-retest.wXNTBj0f`: `guest.log`, SHA-256 `51132bbd47096f71365bb20e902640605c6611c3eb812aa87b714bd6fa0cc140`, e `nap.log`, SHA-256 `24e458567f8f8fc3abcf80e992335cbc538565971f9192dafea0bd09790924cc`.

## Contratos da configuração integrada

O endereço remoto e a porta do domínio identificam o destino SIP da perna de saída. Para uma perna de entrada UDP, a porta configurada restringe a porta de origem por padrão. O listener determina bind, protocolo e destino local. Em saída, o compilador escolhe o socket SIP e a rota do Linux determina o caminho de rede. O compilador exige listeners compatíveis com o transporte e impede binds incompatíveis. Um listener sem trunk associado pode abrir o socket. As mensagens recebidas por ele continuam sujeitas à ACL e não são associadas a um trunk de outro listener.

O IP do pacote identifica a origem SIP. Grupos de rede adicionam IPs, prefixos IPv4 e domínios com IP previamente aprovado. O compilador rejeita sobreposição entre origens de trunks de entrada e entre essas origens e destinos de saída ou endereços locais. As quotas de grupos em `ip_groups` são um recurso distinto dos grupos de redes em `network_groups`. O limite de sessões do trunk é aplicado na entrada pelo mecanismo de admissão do B2BUA.

A política `source_user_match` aplica-se ao INVITE inicial de um trunk de entrada, depois do controle de rede e do Digest quando configurado. Ela exige um usuário URI não vazio em From, To, Request-URI ou From ou To, conforme a opção escolhida. Em **Sempre**, a autorização de origem continua valendo e o teste de presença é omitido. A política não compara senha, usuário Digest nem o nome exibido no cabeçalho. A escolha do trunk continua determinada pela origem de rede autorizada, transporte e listener. `ignore_source_port` remove apenas a condição da porta UDP em trunks de entrada explícitos. Em TCP e TLS, a porta efêmera já fica fora do filtro. O simulador de rotas parte de um trunk informado e não comprova a admissão de uma mensagem SIP.

O perfil da rota determina a mídia. Um membro de grupo pode substituir esse perfil apenas quando o compilador comprova a compatibilidade de política e transporte, os codecs permitidos e a ausência de novas tentativas nessa combinação. O modo e o transporte de mídia são conceitos distintos. Os endereços anunciados do listener controlam a sinalização. A interface e o endereço de mídia continuam sujeitos à configuração do relay. O limite total de estabelecimento é global. O [timeout de fallback por trunk](#timeout-de-fallback-por-trunk) controla a espera pela primeira resposta em rotas com alternativa para SIP 408.

As provas incluem 25 INVITEs de admissão no OpenSIPS 3.6.11, com 403 por falta de usuário ou origem não autorizada e 404 de roteamento para números sem rota que passaram pela admissão. Uma chamada adicional negociou PCMA no SDP, confirmou oito pacotes RTP por sentido e RTCP bilateral, encerrou com BYE e drenou o relay. O tcpdump registrou zero descartes. O SHA-256 da captura é `2f3fd17935f8ad12fa4a1c44eeb4083166613de361efe92c87250231692b76af`. O ensaio separado de REGISTER inicial compilou um contrato vazio, iniciou o OpenSIPS com banco PostgreSQL 17 vazio e gravou a primeira conta pelo executor. O registrador desafiou por Digest, aceitou o REGISTER e confirmou renovação em 40,69 segundos. A prova também confirmou edição sem senha, recusa de mudança de AOR e falha com credencial inválida. Base vazia e ausência de provisionamento são estados distintos.

A ativação numa instalação existente depende de provar diferença restrita ao bloco REGISTER, backup, prontidão de OpenSIPS e PostgreSQL, revisão auditada e retorno coordenado. A inspeção atual da Hostinger encontrou o Alpha `4433cd39`, a revisão 2 com seu hash aplicado, OpenSIPS 3.6.11 e seu driver PostgreSQL da mesma versão, PostgreSQL 17.12 e sinalização com usuário estático `opensips`. O banco dedicado, a seleção do runtime e o contrato de vínculos estavam ausentes. O firewall, o HTTPS, o agente e a sinalização responderam. A inspeção não alterou o servidor. A instalação limpa pode passar um JSON privado com `{"registrations":[]}` ao provisionador. Se houver registros armazenados, a proteção continua recusando uma entrada que os omita.

O [Route de saída](#proxy-no-cabeçalho-route-de-saída) e a [inatividade SIP](#tempo-de-inatividade-sip-por-nap) têm contratos e evidências próprios. O pool de proxies em rota direta está disponível no perfil compilado. A transferência por NAP, STUN e RTP sobre TCP permanecem indisponíveis no Console.

## Editor completo do SIP Trunk

A lista em **SIP Trunks** abre a página completa por **Adicionar SIP Trunk** ou **Editar**. O formulário começa em **Geral** e reúne os controles em dez seções na mesma página. O nome do trunk existente permanece como identificador de referência. O rascunho é produzido a partir da revisão selecionada e preserva campos fora do formulário. Revise a proposta, salve o rascunho e acompanhe a validação e a publicação. Uma publicação pendente ainda aguarda o executor local conforme o procedimento da instalação.

Em **Rede, listeners e NAT**, selecione um listener compatível ou configure um bind usando endereços IPv4 observados. O formulário distingue endereço local, endereço anunciado e porta remota. Quando outros trunks usam o mesmo listener, a edição preserva o recurso compartilhado. O anúncio SIP acompanha o listener. Em **Identificação de origem**, as entradas de rede e o grupo de admissão mantêm contratos separados. Uma origem compartilhada com conflito continua sujeita ao compilador.

Em **Mídia**, a tela mostra o perfil efetivo por rota e suas substituições por tentativa. Para uma rota direta no escopo do trunk, o usuário pode selecionar um perfil existente ou criar uma cópia para editar, preservando os demais vínculos. Os cenários de grupo e failover exibem a precedência existente. A alteração de perfil nesses grupos ocorre no gerenciador de rotas. O Keep Alive usa sondas SIP OPTIONS, de 1 a 60 segundos. A lista apresenta a observação da engine quando a exibição estiver habilitada para a revisão aplicada.

Em **Registro**, o editor consulta a perna de saída UDP da revisão publicada. A suspensão preserva AOR, usuário de autorização, senha e expiração. O executor verifica a convergência da configuração durável com o estado lido no OpenSIPS. O teste isolado confirmou retirada com Digest e SIP 200, ausência de renovação durante a suspensão, preservação no export e no reprovisionamento, e nova inscrição com a mesma senha. O SHA-256 do log é `431650c3311d48ef2f3e2e00532999483ea2ad82b137f465baefa917cfafbbfd`. A confirmação apresentada pelo editor descreve o estado local. A aceitação remota depende do registrador.

No cadastro de Saída ou Bidirecional com UDP, **Enviar registro** abre os campos no próprio formulário. Mantenha a aba aberta durante a publicação para que o Console envie as credenciais à perna de saída efetivamente criada. Se fechar a aba antes do envio, o trunk pode ser publicado e a conta deve ser preenchida novamente no editor. A senha permanece somente na memória da aba até o envio por HTTPS e fica fora do rascunho, da comparação e do armazenamento do navegador. A API exige a geração ativa da publicação e o broker recusa criar a conta se outra já existir no trunk. O estado de registro continua vindo da engine.

No editor de Entrada a seção **Registro** fica oculta. No editor somente de Saída, **Opções SIP** e **Limites e timeouts** ficam ocultas. HOLD e RTCP mux de saída ficam em um controle recolhido em **Avançado**.

Os 74 testes de Chrome usam fixtures e cobrem os fluxos de desktop e celular, inclusive editor, rascunho, status e permissões. Os ensaios em namespace verificam SIP e mídia reais. A atualização na Hostinger e a migração instalada exigem suas próprias verificações.

### From no destino

Em **Avançado**, a perna de saída de um trunk pode usar uma identidade como `sip:551140001234@operadora.example`. O campo aceita URI SIP ou SIPS com usuário, domínio DNS em minúsculas ou IPv4 e porta opcional. O módulo conserva o nome de exibição que já seria aplicado e gera a tag da entidade de saída. Com o campo vazio, a identidade segue a política da rota ou a mensagem recebida.

As ACLs, Digest, autorização de Caller ID e regras de privacidade são verificadas antes da criação da perna de saída. Se o ingresso exige uma lista de Caller ID, o usuário configurado para saída precisa estar na lista. O campo atua sobre a identidade do destino selecionado, inclusive após failover. Se a alternativa estiver sem sobrescrita, a engine usa a identidade base. As regras HMR de cabeçalhos `X-*` e o Contact mantêm seu processamento normal.

Na composição de laboratório, cinco cenários passaram com o OpenSIPS 3.6.11 e o módulo B2BUA recompilado. O ensaio `lab/verify-trunk-egress-from.py` conferiu From e tags no INVITE, ACK, re-INVITE, BYE e respostas, failover por SIP 503 nas duas direções da política, HMR, recusa de privacidade obrigatória e credenciais Digest inválidas. Todas as chamadas encerraram sem sessões no relay. O SHA-256 de `LuminorP7Recovery:/var/tmp/luminor-from-composition.cUBez7Wf/result.log` é `5bfcc5757e54158e7649baeb8ab6569f5248f04b6b7a8a6e7aeccd0f7d30f16f`. As estratégias ponderada, tarifada e por sondas foram conferidas no compilador. O módulo anterior recusou a configuração habilitada em `opensips -C`.

O pacote Debian OpenSIPS `0.1.0~sipinventory2.rtporder1.sec2.nap3+w2pcma2+w2deferred5` tem SHA-256 `058db5d1ac103b8bb779e7cc51947e553dd0e49e35fa1cbef2e3570520df9209`. O manifesto interno conferiu e os executáveis extraídos repetiram os mesmos cinco casos, com o mesmo SHA-256 do resultado em `LuminorP7Recovery:/var/tmp/luminor-from-nap3-proof.pLJZuEY0/result.log`.

O trio Debian nap3 tem manifesto pareado em `LuminorP7Recovery:/var/tmp/luminor-w2-from-package.sgypVKqa/qualification.X53q72oa/PAIR.sha256`. A configuração tem SHA-256 `de98956d983f7cd02088574894d0f9d12236ce883a65e28290f8ee6f243ecdbc` e o pacote W2, `6a504f0f2d5746ff13e2faca88a63e92b6d933af5f1b6fe766a94603441e59db`. O executável W2 conferiu byte a byte com o nap2. Os cinco casos de From passaram com o W2 extraído. Os seis casos de RTCP mux com reofertas diferidas também passaram e reproduziram o hash anterior.

O Alpha `795bd53b` tem SHA-256 `ba413f24b33074a271c770505ce292c4bca9d327440eee2b48f893cd44814edc`. O instalador conferiu o bundle offline com From, RTCP mux, Keep Alive de Entrada e base inicial de REGISTER vazia. O manifesto do bundle tem SHA-256 `1a11db47b1c8b0b963312252c8d5d55c679d674daeae2fee7a4446677e04455e`. A evidência está em `LuminorP7Recovery:/var/tmp/luminor-w2-from-package.sgypVKqa/installer-preflight.5afE5Lkx`.

### User-Agent por perna

Em **Avançado**, configure a cópia ou a sobrescrita do User-Agent para cada perna. Nas requisições encaminhadas entre as pernas, prevalecem, em ordem, o valor de envio do destino, o valor de recebimento da origem e o único cabeçalho válido recebido, se a cópia estiver habilitada. Os valores explícitos aceitam até 128 caracteres ASCII imprimíveis. Sem política efetiva, o OpenSIPS usa a assinatura padrão. Cabeçalhos duplicados ou inválidos no tráfego recebido não são copiados. As regras HMR `X-*` e a seleção da rota mantêm seu processamento normal.

O failover usa o cabeçalho original da chamada e a política do novo destino. Os ACKs encaminhados seguem a política de cada requisição. Quando o SBC gera um ACK sem referência ao INVITE enviado, recorre à assinatura padrão. CANCEL mantém o fluxo da transação. As sondas OPTIONS e os REGISTER gerados localmente usam sua assinatura habitual.

No OpenSIPS 3.6.11 de laboratório, `lab/verify-trunk-user-agent.py` passou nove casos, incluindo UPDATE e re-INVITE nas duas direções, ACK e BYE, cabeçalho duplicado, Digest, sonda OPTIONS e 503 com From, listener nomeado, proxy e RTCP mux. O replay Digest foi verificado sem âncora de mídia. A composição anterior, com a âncora e sem a nova política, já interrompia esse replay com `unknown session`. As demais chamadas do ensaio usaram o relay Standard e encerraram sem sessões residuais.

Os nove casos passaram novamente com os binários extraídos do trio Debian nap4, em Standard e W2. O resultado de cada relay tem SHA-256 `912c7b9102537627b0ce150399a7ed5bd90f3c4953f2646d87e239097121244c`. Os seis casos de RTCP mux com reoferta diferida reproduziram a evidência nap3. O manifesto pareado está em `LuminorP7Recovery:/var/tmp/luminor-w2-ua-package.60AGpKdm/qualification.i6eu3q61/PAIR.sha256` e tem SHA-256 `b88d8f6b7304aef7437a20bb2b7fcf3ea60270a09083405a9bd8a46be9015e07`.

O Alpha `1c2804ef` tem SHA-256 `811a5100d8ee9a3f2340f994e67de243cfea78b1ffee94bf147f12305cc32416`. O instalador offline conferiu o bundle com User-Agent, From, RTCP mux, Keep Alive de Entrada e REGISTER inicialmente vazio. O SHA-256 do manifesto é `a0fa8e78bdeb42594491f59d50e4399097fca3403cb8fdcdac876a88d031a074`. A evidência está em `LuminorP7Recovery:/var/tmp/luminor-w2-ua-package.60AGpKdm/installer-preflight.2yCW9Xdv`.

### P-Asserted-Identity na entrada

Em **Opções SIP**, habilite **Usar P-Asserted-Identity como número de origem** somente para um peer autorizado a afirmar identidades. O trunk precisa ter Digest de entrada ou TLS mútuo. Preencha a lista de números autorizados, um por linha, incluindo os números permitidos em From e os que o peer pode afirmar. A lista de Caller ID permanece como configuração do trunk se a opção de PAI for desativada. [RFC 3325, seção 5](https://www.rfc-editor.org/rfc/rfc3325.html#section-5)

A ACL, a autenticação e a autorização do From são verificadas primeiro. No INVITE inicial, um PAI com um único valor numérico em URI SIP, SIPS ou TEL pode fornecer o número A após conferência na mesma lista de autorização. Sem PAI, vale o From. Valores múltiplos ou inválidos são recusados. Pedidos de privacidade incompatíveis com a política de Caller ID são recusados antes de escolher um destino. [RFC 3325, seções 7 e 9.1](https://www.rfc-editor.org/rfc/rfc3325.html#section-7)

A normalização, os filtros e a manipulação do plano V2 continuam aplicáveis ao número A efetivo. A substituição explícita de Caller ID e o From configurado no destino mantêm precedência quando previstos pela rota. O cabeçalho PAI de entrada fica fora da mensagem de saída. As mensagens do diálogo de entrada e o CDR de ingresso conservam o From recebido.

O ensaio com Digest passou em doze casos com Standard e W2, incluindo SIP e TEL, recusa de número não autorizado, identidade ambígua, privacidade, desativação, HMR e seleção V2. Ambos os logs têm o SHA-256 `24286d88a613e16ecd4a0cbf19c9c675095dabb1d00abbfbaa892bef49733ebd` em `LuminorP7Recovery:/var/tmp/luminor-nap-pai-proof.9NbsDhhf` e `LuminorP7Recovery:/var/tmp/luminor-nap-pai-proof.iHsHyKaz`. O mTLS rejeitou o cliente sem certificado e o PAI não autorizado. As duas chamadas autorizadas tiveram PCMA bidirecional, BYE confirmado e zero sessões residuais. O SHA-256 do log é `4a99fdb5ed141f38f4f877befa380490f6a896a96f860812ca35cbc18e372476` em `LuminorP7Recovery:/var/tmp/luminor-pai-mtls.c3rrdR`.

### Recuperação da ativação inicial

O executor de ativação para um nó existente preserva os bytes do perfil da revisão aplicada, confere uma compilação idêntica pelo Node Agent e abre uma publicação auditada para o artefato com REGISTER. Execute a ativação em janela de manutenção depois de drenar o ingresso e confirmar a ausência de chamadas. O pacote valida os dois schemas SQL oficiais do OpenSIPS 3.6.11 que acompanham a distribuição unificada.

No Alpha legado, o cluster pertence ao ciclo de vida do target administrativo. Na ativação, o executor desvincula o drop-in gerado pelo instalador e confirma o PID do PostgreSQL antes e depois do reinício da sinalização e da API. A composição com REGISTER mantém o cluster independente. Na recuperação, o executor restaura o vínculo original após reverter a configuração de acesso ao banco. Topologias systemd diferentes da composição do instalador precisam de validação própria.

Antes da reserva, o executor compara as conexões ordinárias livres no PostgreSQL com as tarefas atuais da unidade de sinalização e uma margem de dois slots para a inicialização. A consulta desconta as conexões em uso e as reservas do cluster. O OpenSIPS abre a conexão do registrante por processo. A estimativa considera também as threads que aparecem em TasksCurrent, por isso é conservadora. A recusa inicial mantém a configuração e os processos ativos. A recusa na segunda medição, antes do restart de ativação, aciona a compensação existente. Essa recuperação pode reiniciar a sinalização para restaurar a composição anterior. O executor não redimensiona o PostgreSQL. [OpenSIPS 3.6.11](https://github.com/OpenSIPS/opensips/blob/3.6.11/modules/uac_registrant/registrant.c) · [PostgreSQL 17](https://www.postgresql.org/docs/17/runtime-config-connection.html)

Se a ativação for interrompida antes de concluir, mantenha a janela de manutenção e execute localmente o recuperador específico.

```bash
sudo python3 -IB /opt/luminor/sbc/alpha/current/registrant-admin/activate-existing.py recover
```

O diário privado em `/var/lib/luminor-registrant-transition` identifica os arquivos anteriores, os arquivos da ativação e a operação reservada. O retorno valida o artefato antigo, a prontidão da sinalização e a restauração das permissões PostgreSQL antes de encerrar a operação. Uma interrupção entre a criação do banco e a gravação do comentário de propriedade exige inspeção local. O recuperador preserva um banco cuja procedência não consegue comprovar. A compensação é para ativação incompleta. Um downgrade após concluir a ativação exige uma versão com suporte ao modo REGISTER instalado e à base vazia ou preenchida.

### Ativação do REGISTER em Debian 13 isolado

O bundle `894bb39d` nap8 de SHA-256 `741ca17a29559091df2227982cefc0b3fb35e6014f536a8d62f17818a154efa0` foi instalado em QEMU sem NIC. Com 16 conexões configuradas, o executor encontrou 11 livres para 22 necessárias e recusou a ativação, preservando os processos, a configuração SIP, o histórico e a ausência de banco e diário do REGISTER. Após ajuste de capacidade em manutenção da VM, a operação 2 foi aplicada com PID do PostgreSQL e hash das configurações preservados. Os bytes do perfil SIP permaneceram iguais nas duas revisões.

Após reboot, a API, o Node Agent, o OpenSIPS, Standard, W2 e o broker ficaram ativos. O simulador do agente e a chamada confirmaram `provider`, A `6001` e B `97100`, com RTP e RTCP bidirecionais e drenagem. A restauração do vínculo do cluster na compensação foi coberta pelas regressões do executor.

Os registros locais ficam em `nap-alpha-integrado-894bb39d`. SHA-256 de `refusal.log` · `7b2f19966c08f0a608ac430c17981e592515d480ae8d9e18cd92478bb497e887`. SHA-256 de `postconditions.log` · `845b5a30a92f2677f1f285f396596306df2c68b4e14dfd882e2469486d2869a9`. SHA-256 de `sip.log` · `5b7b5cbb8e91155af1df9c80089caf4b452125639b58cf40ceca9f78aaa8b0c8`. A revisão SIP 5 da Hostinger segue preservada na fila de publicação.

### Atualização da Hostinger em d3d79eb0

O Alpha `d3d79eb0fd9df99f1750dea68b93fe44390bbcdf` passou no manifesto e foi instalado por SSH. O SHA-256 do pacote é `5c1e4c21144bd9defdc4ddf8cf3757fc742e39106250f8ef2ccf7042bab24a6e`. O ponto anterior para retorno ficou em `/root/luminor-register-console-update.hN4RRzhp`.

O HTTPS público autenticado apresentou a lista, a página de adição e o editor em desktop e celular. A prova confirmou dois trunks na revisão SIP 2, seis serviços saudáveis, ausência das três abas separadas e nenhuma gravação de configuração durante a navegação. Rotas, firewall, WireGuard, arquivos SIP e de mídia e PIDs das engines conferiram no roteiro de atualização. O REGISTER foi observado como `not_provisioned` nesta etapa. A primeira chamada de controle remota recebeu SIP 100 e expirou aguardando SIP 200. No reteste, com receptor efêmero pela rota existente do WireGuard, o chamador e o receptor confirmaram SIP 200 no INVITE e no BYE. A API autenticada retornou um CDR encerrado e zero chamadas ativas. O reteste na VPS comprova sinalização e CDR. A mídia PCMA e RTCP bidirecionais têm prova separada em laboratório isolado.

### Prontidão do REGISTER em Debian 13

O executor considera o REGISTER pronto depois de o broker autenticar no PostgreSQL via socket Unix e consultar o OpenSIPS pelo FIFO local. No primeiro ensaio instalado, o socket HTTP abriu, mas o serviço perdeu a capacidade necessária para selecionar o usuário PostgreSQL. O teste em VM confirmou o retorno do artefato SIP e a remoção da base de registro vazia após a falha.

O Alpha `67c41788` preserva o UID padrão da unidade systemd, o grupo privado do socket, `NoNewPrivileges` e a lista de capacidades. O cliente PostgreSQL 17 é executado com a identidade `postgres` e sem grupos suplementares. A API distingue falha de comunicação do estado sem provisionamento. O build, os testes Go e as regressões Python passaram. A ativação na Hostinger foi realizada após a prova funcional instalada. [Relato de CAP_SETUID no systemd em Debian 13](https://github.com/systemd/systemd/issues/44778)

O teste instalado do mesmo Alpha `67c41788` confirmou a compensação de uma falha forçada e, na tentativa seguinte, registrou a ativação com a mesma configuração de trunks. O broker respondeu `available=true` e `status=not_configured` com a base vazia. Na primeira checagem depois de reiniciar a sinalização, a unidade ainda estava iniciando. O reteste aguardou a leitura efetiva pelo socket e confirmou o retorno do REGISTER ao estado disponível após reiniciar a sinalização.

O pacote administrativo `luminor-alpha-67c4178854ba79059a963037f1fa31755e8c6b23.tar.gz` foi instalado na Hostinger. O SHA-256 é `210fdc48cdb76c7d99a920ec2288f3efb506359779611c69601352ef8a4b5053`. O ponto de retorno administrativo é `/root/luminor-register-console-update.WtWaLZwf`. O HTTPS público autenticado confirmou a revisão SIP 2, dois trunks e seis serviços saudáveis. O REGISTER seguiu indisponível nesta checagem, que antecedeu o provisionamento.

### Cadastro REGISTER habilitado na Hostinger

A operação local 3 instalou os módulos e a base vazia de REGISTER com o mesmo perfil SIP, SHA-256 `15b310d6460bf354a34c7b76c4f929bce122955bf40dcd1f208c808dd715d5fd`. A revisão técnica 4 contém a seleção do REGISTER. Os dois trunks e seus vínculos foram preservados. A conferência cotejou os processos Standard e W2, suas configurações, as rotas, o firewall e o WireGuard.

A navegação autenticada em desktop e celular confirmou seis serviços saudáveis e o botão **Configurar registro SIP** para a perna UDP de saída. A API retornou `available=true`, `configured=false` e `status=not_configured`. O provisionamento deixou a base sem contas. As provas de registro remoto, suspensão e renovação usaram credenciais de laboratório.

O ponto privado de backup do provisionamento é `/root/luminor-register-activation-backup.hjBE0w85`. O manifesto interno do pacote administrativo tem SHA-256 `d4c59703066ad833b65461c2e9b16b5b03ee21472ae8f1dd7b825221c825bc43`. Os logs do retorno forçado e da retomada após reinício têm SHA-256 `003d545f092a5a59bf65daf4e985cc67d4bce65b33f9d1b73ba82f8b71fde9af` e `d5291315a7d199ac250cb50a6ed8ede6c64b71ae366f5b74c0b67a51b83be7af`, respectivamente.

Depois do provisionamento, uma chamada de controle usou a rota existente entre Lightsail e Hostinger pelo WireGuard. O chamador e o receptor confirmaram SIP 200 no INVITE e no BYE. A sinalização drenou as sessões e a API autenticada retornou um CDR encerrado, com atendimento SIP 200 e zero chamadas ativas no painel. A prova pós-ativação cobre sinalização e CDR. A prova de mídia bilateral usa o ensaio isolado já descrito.

## Timeout de fallback por trunk

Em **Limites e timeouts**, informe o prazo em milissegundos no trunk de Entrada ou Bidirecional, em passos de 1000 ms, entre 1000 e 120000 ms. Por exemplo, 5000 ms concede cinco segundos para a primeira resposta SIP de uma tentativa. O trunk precisa ter rota com alternativa e política de fallback para SIP 408. As demais rotas e a última tentativa usam seus temporizadores normais. Em branco mantém os temporizadores da engine.

Quando o destino fica silencioso, o OpenSIPS usa o timeout da transação inicial e a política de 408 da rota. Ao receber uma resposta provisória, o OpenSIPS passa ao temporizador de espera pela resposta final. O campo não encurta uma chamada que já está tocando. Se houver um limite global de estabelecimento, o valor do campo precisa ser menor que esse limite.

O ensaio real usou 2000 ms. Standard e W2 iniciaram a alternativa após 1958 ms de silêncio. Com SIP 180 a tentativa original prosseguiu além do prazo, com 2818 ms no Standard e 2768 ms no W2. Os quatro casos completaram RTP e RTCP PCMA nos dois sentidos e encerraram sem sessões de mídia. Um reteste isolou SIP 100 Trying, sem 180, e confirmou que a tentativa original prosseguiu por 2815 ms com os dois relays. Também repetiu o silêncio e o SIP 180, com mídia bilateral e drenagem.

Os logs ficam em `LuminorP7Recovery:/var/tmp/luminor-nap-fallback-proof.NBDt8Ahy/result.log` (Standard, SHA-256 `c5cd52d30c02ca0a489176d2931a4a36205660b9f8d03aa69a916a151b45d47d`) e `LuminorP7Recovery:/var/tmp/luminor-nap-fallback-proof.iJjCtqdj/result.log` (W2, SHA-256 `ff4d290da9d2ae667a4f44e7472ca277c1964037c8d0c7834aece92f9afade55`).

Os logs do reteste ficam em `LuminorP7Recovery:/var/tmp/luminor-nap-fallback-proof.4vUC4EVD/result.log` (Standard, SHA-256 `a5218a980a8acd29c253316c37e34418ac2aaba9fd2de8375bb33f60174f8341`) e `LuminorP7Recovery:/var/tmp/luminor-nap-fallback-proof.UiUdwu2L/result.log` (W2, SHA-256 `2434270b1d423762a154d0c30e0061a443547402172018bfd8b102c8cedd6aa3`).

O Alpha `402b1c82` consolida Keep Alive, PAI e timeout de fallback com o trio Debian nap4. O instalador offline verificou o bundle, o par Standard/W2 e o perfil integrado, preservando o inventário de pacotes. O SHA-256 do Alpha é `1f37394fcc5596c7b5b736928ffe4a1279702a8afcc6096304a0413db19317ee` e o do manifesto é `1d51833eba3f73e6b64cfb6da813e2b50efc80b8af58df8c48b66ff7a2cc6409`. A evidência está em `LuminorP7Recovery:/var/tmp/luminor-w2-ua-package.60AGpKdm/installer-preflight.gTLvtm4D`. A instalação dessa composição ainda exige teste próprio.

### Limite de vida da sessão SIP

Em **Limites e timeouts**, **Duração máxima após atendimento (s)** aceita de 1 a 43.200 segundos em Entrada ou Bidirecional. Em branco mantém a duração global da engine. O limite acompanha a chamada lógica a partir do atendimento, inclusive quando uma alternativa atende após failover. A engine envia BYE às duas pernas quando a duração expira. O prazo de estabelecimento e o timeout de fallback continuam separados.

O compilador usa o contexto do B2BUA para entregar o valor, e o módulo Luminor aplica o prazo uma única vez ao confirmar o diálogo inicial. A varredura de expiração passa para um segundo no processo OpenSIPS quando há pelo menos um limite por trunk. Os valores dos outros trunks permanecem os mesmos e passam a ser conferidos com essa cadência. O parser do pacote nap4 recusa a opção, que exige o novo módulo. O patch pode ser retirado quando o OpenSIPS oferecer duração por chamada na inicialização do B2BUA com semântica equivalente.

Com 4 s configurados, Standard e W2 terminaram chamadas PCMA diretas e após fallback por SIP 503 entre 4630 e 4632 ms do atendimento. O teste deixou o destino tocar por mais de 4 s antes do atendimento, fez re-INVITE na chamada estabelecida e verificou RTP e RTCP nos dois sentidos, BYE nas duas pernas, um CDR lógico final com SIP 200 por chamada e drenagem de mídia. A chamada de controle de outro trunk permaneceu ativa após o mesmo intervalo até o BYE normal.

Os logs de rota direta têm SHA-256 `b18c11df05e9044481e81c08131e3c535b8bdf4e6756005c7b0922887d4ca9bd` em `LuminorP7Recovery:/var/tmp/luminor-nap-duration-proof.EDyhV9mx/result.log` (Standard) e `LuminorP7Recovery:/var/tmp/luminor-nap-duration-proof.NjNTjW0L/result.log` (W2). Os logs de fallback estão em `LuminorP7Recovery:/var/tmp/luminor-nap-duration-proof.YSOWv4R4/result.log` (Standard, SHA-256 `733cf383e2c545be4a91641c34435b3b5a4530eb1fdf64a0920c25ef58ca4397`) e `LuminorP7Recovery:/var/tmp/luminor-nap-duration-proof.Iy9s6gWo/result.log` (W2, SHA-256 `adb921a9df7feb6df60078f8b836987f0bbb0a3bdce65465e58ca48a260713af`). O módulo de bancada tem SHA-256 `2787ab0219a3a39b9fa5acd375eba2cdb7377d492be7923ec3b6e718cdfd20d8`.

#### Composição Debian nap5

As quatro provas passaram novamente com os binários extraídos dos pacotes Debian `0.1.0~sipinventory2.rtporder1.sec2.nap5+w2pcma2+w2deferred5`. Os logs e o inventário do trio ficam em `LuminorP7Recovery:/var/tmp/luminor-w2-duration-package.6serl7YQ/qualification.jcPWbuAI`. O manifesto `PAIR.sha256` tem SHA-256 `b61e691dfe0017d785e33feb6a858151eedfdc970993a00d38f7cdcdc120b02f`.

O Alpha `5d65fe6a` tem SHA-256 `91bf276dd07514ab22073b5620d3e4f0481b7eb93fc97f16bbe34bfbc78262e3`. O instalador verificou offline o perfil de Keep Alive, identidade afirmada, fallback e duração máxima, junto com o par Standard/W2 e os hashes do bundle. O SHA-256 do manifesto é `c1244f55935889e30652090f7ad183c837a6724f9af730be5f9ba9b5e6820849`. Os registros ficam em `LuminorP7Recovery:/var/tmp/luminor-w2-duration-package.6serl7YQ/installer-preflight.XdWOCwNO`. O teste preservou o inventário Debian. A instalação e o teste na Hostinger seguem pendentes.

#### Controle anterior do temporizador global

O OpenSIPS 3.6.11 oferece `max_duration` global. A inicialização por chamada aceita `setup-timeout` para o estabelecimento. O limite após o atendimento precisa de suporte próprio no ponto em que o B2BUA confirma o diálogo. [Parâmetros e inicialização do OpenSIPS](https://docs.opensips.org/manual/3-6/modules/b2b_logic/#b2b_init_requestid-flags-req_route-reply_route)

Em bancada isolada com OpenSIPS nap4, o controle global de 4 s e a varredura de 1 s enviaram BYE às duas pernas a 4963 ms no Standard e 4962 ms no W2, contados após o atendimento. As duas chamadas confirmaram RTP e RTCP PCMA nos dois sentidos e drenaram o relay. Esse controle foi executado antes da implementação por trunk descrita acima.

Os logs estão em `LuminorP7Recovery:/var/tmp/luminor-nap-lifetime-baseline.Q0NdgyHC/result.log` (Standard, SHA-256 `0171e8ec3a1c8460dd9b195c8456dc959d7e0a6801394273e7027dd2b1ff9d22`) e `LuminorP7Recovery:/var/tmp/luminor-nap-lifetime-baseline.1ZBaJ55v/result.log` (W2, SHA-256 `f20b7f44e2bc431f71f31dd6aabdee357dce43c9ec01b13651d4b5be6833c423`).

## Estado operacional do Keep Alive

Em **SIP Trunks → Editar → Keep Alive**, selecione **SIP OPTIONS** e marque **Mostrar estado das sondas no Console**. A preferência de exibição pertence à revisão e abrange todos os trunks com SIP OPTIONS. A mudança segue o fluxo de rascunho, validação e publicação. Os intervalos e as pernas das NAPs continuam definidos pela configuração do Keep Alive.

A engine observa o status antes de qualquer processamento do Console. O estado inicial é **Aguardando sonda**. SIP 2xx confirma **Respondendo**, uma resposta final 3xx ou superior marca **Falha na sonda** e a ausência de resposta marca falha após o prazo de dois intervalos, avaliado no envio periódico. Um novo 2xx após a falha restabelece o estado.

Em Entrada UDP ou TCP, o OpenSIPS envia a sonda ao IP cadastrado ou ao IPv4 aprovado do FQDN, na porta configurada e pelo listener correspondente. O destino permanece o mesmo quando **Ignorar porta de origem** está marcado. Grupos de origem e portas observadas em chamadas não geram destinos de sonda. Em Bidirecional, as duas pernas compartilham o mesmo endereço, porta, transporte e listener. Uma única sonda usa o identificador interno da saída. A observação mede a resposta do peer ao OPTIONS. As ACLs, a autenticação e as rotas de chamadas continuam definidas pelas políticas do trunk.

No reteste da composição nap6 com o compilador de `20eb53bc`, o perfil **Bidirecional** enviou uma única sonda ao endereço compartilhado em UDP e em TCP. A consulta retornou somente o identificador da perna de saída. Nos dois transportes, o estado começou pendente, passou a UP com SIP 200, caiu com SIP 503, recuperou, caiu por silêncio e voltou a UP com uma resposta nova. O teste também confirmou ausência de sessões de mídia. A prova de Saída confirmou que dois trunks mudam de estado independentemente. Entradas exclusivas UDP e TCP já haviam passado na mesma composição, com o proxy obrigatório.

| Prova | Registro no Debian de laboratório | SHA-256 |
| --- | --- | --- |
| Bidirecional UDP | `/var/tmp/luminor-nap-force-proxy-probes.8V0Drrer/result.log` | `0df7fe43423bfd999b0847e57ff4199b13ddec082e958c9a2a70aa6a315aab49` |
| Bidirecional TCP | `/var/tmp/luminor-nap-force-proxy-probes.iwJe7ijB/result.log` | `6a1cc09bab14afd982c5c49f7e372aedae985a08ce632b7f174d4eb777249636` |
| Saída com dois trunks | `/var/tmp/luminor-nap6-egress-probes.E78ZAtF0/result.log` | `8bafe8d776c5381d8737c20df1274e413b44d3456ea36771e5b5bbce328531c2` |

O ensaio `lab/verify-ingress-trunk-probes.py` passou para Entrada UDP e TCP no OpenSIPS 3.6.11 extraído do pacote Debian `nap2`. Foram confirmados IPv4 aprovado, Via e From do listener esperado, SIP 200, SIP 503, timeout, retorno a UP e zero sessões de mídia. Para TCP, a conexão iniciada usou uma porta local efêmera e o Via anunciou o listener configurado. As evidências estão em `LuminorP7Recovery:/var/tmp/luminor-ingress-probes.skZAsJzz`. Os SHA-256 dos logs UDP e TCP são `bdbd58bf47a5ec53179a481c8eae232b32e6d057f2564a28ccf315413efa2308` e `e2f1b13d4d5a6d899a8ce71c5aa2a44fb09b4621d07e32af726c4fade36bdcc2`.

O controle de Saída com `lab/verify-named-sip-listeners.py --probe-observations` passou na mesma composição. Confirmou estados independentes dos dois peers, timeout, recuperação e exposição restrita da observação. O log tem SHA-256 `8bafe8d776c5381d8737c20df1274e413b44d3456ea36771e5b5bbce328531c2`.

O instalador offline validou o bundle do Alpha `fbcbbb6d` com uma sonda de Entrada, RTCP mux no egresso e base inicial vazia de REGISTER. O SHA-256 do Alpha é `5a8ddb47db97207c48bb0fa80bf463dcdf5d6c53da22d4c829b74d45ea97a877` e o do manifesto é `4f022df5efe24c9f6e2d452c9fabc6d4de22e73c9e675c4a4820085226e20b7a`. Os logs e o bundle estão em `LuminorP7Recovery:/var/tmp/luminor-w2-mux-package.KjtkKp3s/installer-preflight.CeINhhpu`. A validação de entrada deixou o inventário de pacotes Debian intacto.

A VM Debian 13 sem interface de rede instalou o Alpha `fbcbbb6d`, executou as migrações e respondeu HTTP 200. A API, a sinalização e os dois relays estavam ativos. O roteiro inicial parou antes das chamadas ao exigir o broker Console de REGISTER, que requer a etapa de ativação descrita acima. Os registros dessa instalação estão em `LuminorP7Recovery:/var/tmp/luminor-nap-installed.2LEXsxwn`.

No reteste da instalação nap2 com o Alpha `5c03be67`, o broker permaneceu ativo. A chamada comprovou RTCP mux, RTP e RTCP nos dois sentidos, reofertas diferidas e drenagem pelo BYE. Em seguida, o OpenSIPS enviou OPTIONS ao peer de Entrada e publicou o estado UP após SIP 200. As evidências estão em `LuminorP7Recovery:/var/tmp/luminor-nap-installed-retest.iyG6Sube`. Os SHA-256 de `guest.log` e `nap.log` são `d68d59854d3934867e3ce790932246039e2197751d969b5dc170e9d789de9f45` e `26301dddc92e759736c8eaef4e01b3ff7eb954e54f4b33c1750290ee8bcc5f99`.

O reteste com o OpenSIPS nap4 extraído do pacote confirmou Entrada UDP e TCP e observação independente de dois peers de Saída, incluindo SIP 200, SIP 503, silêncio e recuperação. As evidências estão em `LuminorP7Recovery:/var/tmp/luminor-nap4-probes.ZbXcwxji`. Os SHA-256 são `c92a17f7826c0c8e509e1adc6f59d51d32a2087357c5479b96192d5fe19fed69` (UDP), `62de1d4899418e3af9fea0ea38c40e1ed275011a21a6d777f9fb8ac16fdcfc9e` (TCP) e `8bafe8d776c5381d8737c20df1274e413b44d3456ea36771e5b5bbce328531c2` (Saída).

Na instalação limpa do trio nap4 com Alpha `1c2804ef`, a VM iniciou os serviços e o broker. O primeiro roteiro parou porque faltava a dependência de teste `check-p1-digest.py`. Em uma cópia da VM, após corrigir o roteiro e a ordem de inicialização da bancada, a prova confirmou o executável OpenSIPS empacotado, From e User-Agent, RTCP mux e Keep Alive de Entrada após SIP 200. O log do instalador tem SHA-256 `3f09cbe09dca74c838618e75e5a6d91e4f14c6690b61bd8b3eeb3126e84beaf4` e fica em `LuminorP7Recovery:/var/tmp/luminor-nap4-installed.d7vvlkU4/install.log`. O reteste está em `LuminorP7Recovery:/var/tmp/luminor-nap4-installed-retest.mA14vYGf`. Os SHA-256 de `guest.log` e `nap.log` são `59aa96b5931a48250988bfc02384e15155e151b93746e97e2e6dde3c88a35a9d` e `9dc4db1bb3d9f630af437e6f6dcf9a1e5668033f574dbfc74aec57c003088af3`.

O coletor consulta o relatório pelo socket de loopback de prontidão do OpenSIPS. Destino fixo, Call-ID da consulta, entradas limitadas às NAPs com sondagem e verificação da última publicação delimitam a leitura. O Console usa somente observações da revisão exibida e mostra **Sem observação** quando falta uma resposta válida. O listener SIP externo e o OPTIONS local de prontidão ordinário omitem os estados.

Os testes com OpenSIPS 3.6.11 confirmaram estado inicial, isolamento do listener externo, resposta e falha em peers distintos, timeout e recuperação isolada. O comando `lab/verify-named-sip-listeners.py --probe-observations` reúne as asserções da engine. Os artefatos sem `report_state` e com `report_state=false` coincidiram com o compilador anterior, SHA-256 `afebd05b7af49883b2e3ebe0afb47578fb586198e06c46a8bd9df2f9379c1b15`. O tipo textual para esse campo foi recusado. A suíte Go passou. A suíte Configuration do Chrome, com API simulada e cobertura desktop e celular, teve 14 aprovações e um cenário opt-in não executado.

### Implantação do Keep Alive na Hostinger

O Alpha `8bfa2e76cf1256b9590f12d9b11863d695b56c3d` foi atualizado a partir do pacote SHA-256 `88d6670d297ec4e9dbe78e43d2346a108c692c183b72fd01fc52d9ed5721f84c`. Na VM Debian com REGISTER provisionado, o instalador preservou o artefato SIP e os PIDs de sinalização e mídia. O Node Agent compilou o perfil legado com o mesmo resultado e aceitou o opt-in em uma cópia. O log da atualização em VM tem SHA-256 `98d579242cefa2d217276791906613921b7465010fc858bb0daf1ed5f6b65ec3`.

Na Hostinger, a primeira tentativa retornou a `67c41788` ao detectar que a recompilação diferia do artefato ativo. A checagem seguinte comprovou a mesma diferença de duas linhas com o compilador anterior e resultados idênticos entre os compiladores anterior e novo. O arquivo ativo, o hash da revisão SIP 4, os processos SIP e mídia, a rede, o firewall e o WireGuard conferiram antes e depois. O pacote também compilou o opt-in em uma cópia do perfil, sem publicar a cópia. O ponto privado de retorno é `/root/luminor-register-console-update.hPmfZlLZ`.

O HTTPS autenticado mostrou a opção de exibição em desktop e celular, os dois trunks existentes, seis serviços saudáveis e o REGISTER disponível para cadastro. A operação preservou o estado SIP dos trunks. A prova de transição das sondas usou os dois peers de laboratório.

## Opções SIP por NAP e dependências de validação

| Opção solicitada | Estado e critério restante |
| --- | --- |
| Encaminhar HOLD | O editor ajusta a política por perna. OpenSIPS 3.6.11 com o módulo Luminor recusa o HOLD localmente quando desmarcado. O bundle nap8 instalado confirmou recusa, encaminhamento e retomada nas duas pernas. [Resultados](#hold-nas-duas-pernas-na-composição-instalada-nap8) |
| Usar o IP do pacote como origem | A autorização atual usa o IP observado, o listener, o transporte e Digest quando configurado. Uma alternativa exige uma associação autenticada equivalente. |
| Forçar entrada por proxy | Trunks de Entrada e Bidirecionais podem exigir um proxy cadastrado em Origens autorizadas. [Contrato e provas](#proxy-obrigatório-na-entrada) |
| Ignorar porta de origem | Disponível em ingresso UDP. A origem, o listener e o transporte continuam obrigatórios. O laboratório confirmou a porta alternativa e recusou IP e socket incorretos. |
| Usar IP de origem em vez de Contact | Disponível para requisições do diálogo na perna de entrada UDP, com precedência de Record-Route. [Provas e limites](#controle-de-destino-das-requisições-no-diálogo) |
| Usar número chamado da URI | Em Entrada e Bidirecional, a Request-URI é o padrão. Ao desmarcar, o número B vem do usuário do To após autorização de origem. [Provas](#origem-do-número-chamado) |
| Solicitar RTCP mux na saída | O editor ajusta a política da perna de saída. As chamadas Standard e W2 passaram em laboratório, com aceite, recusa, failover e reofertas nos dois sentidos. A instalação tem validação própria. |
| Adicionar proxy ao cabeçalho Route | Disponível na perna de saída UDP ou TCP. O laboratório confirmou o cabeçalho no fio com Digest, failover e o próximo salto. [Contrato e provas](#proxy-no-cabeçalho-route-de-saída) |
| Balancear entre proxies ativos | Depende do cadastro de proxies e de evidências de sondagem, seleção, falha e recuperação. A seleção de trunks por grupos permanece no gerenciador de rotas. |
| Aguardar timeout de desconexão da transferência | Depende de identificar e acompanhar a perna que concluiu a transferência. |
| Repassar parâmetros de Refer-To | Depende de preservar o destino autorizado, validar os parâmetros aceitos e comprovar o INVITE resultante. |
| Usar P-Asserted-Identity como número de origem | Disponível na perna de entrada com confiança explícita, Digest ou TLS mútuo e números autorizados. |

O prazo global do B2BUA limita o tempo total de estabelecimento em segundos. A expiração encerra o estabelecimento. O campo em milissegundos trata o [fallback por silêncio do destino](#timeout-de-fallback-por-trunk) em rotas habilitadas para SIP 408. [Flags de inicialização do B2BUA](https://docs.opensips.org/manual/3-6/modules/b2b_logic/#b2b_init_requestid-flags-req_route-reply_route)

### Controle de destino das requisições no diálogo

Em **Opções SIP**, **Enviar requisições ao IP e porta de origem** aplica-se à perna de entrada UDP, inclusive quando UDP é o listener adicional. O OpenSIPS grava o endereço IPv4 e a porta observados no INVITE inicial autorizado. Para o diálogo UDP direto, o TM usa esse endereço como próximo salto e conserva o Contact na Request-URI. O Record-Route tem precedência quando presente. As chamadas TCP/TLS e as respostas ao INVITE continuam nas políticas já configuradas.

Standard e W2 confirmaram re-INVITE, ACK e BYE com Contact na URI e próximo salto na porta realmente observada `5077`, diferente da porta cadastrada `5060`. O Contact usava um domínio de teste e a porta `5098`. Com a opção desligada, as requisições chegaram ao Contact na porta `5098`. Com Record-Route, chegaram à porta `5099`. Os casos com a opção ativa usaram Digest. Todos tiveram RTP e RTCP PCMA bidirecionais e drenagem. O Console passou 12 testes Playwright com API simulada, incluindo limpeza do campo ao retirar o último ingresso UDP.

O módulo B2BUA de bancada tem SHA-256 `9230e5db1a470ba4707d11266ea5ed46ed3215ffe40f4ed6b7b02a916150e419`. Os logs têm SHA-256 `20fb35c156d1865cbe98d85a6f04ddde85259a0136b62caa5833501c2929dccf` em `LuminorP7Recovery:/var/tmp/luminor-nap-pin-udp.cXahA14O/result.log` (Standard) e `LuminorP7Recovery:/var/tmp/luminor-nap-pin-udp.xXyDg6X5/result.log` (W2). O parser nap5 recusou o novo comando. O patch pode ser retirado quando houver suporte equivalente no módulo upstream.

A regressão TLS mútuo com o módulo de bancada passou em Standard. Foram confirmados a recusa de cliente sem certificado, a recusa de identidade fora da lista, o uso de PAI autenticado, a chamada com From na ausência de PAI, mídia PCMA e drenagem. O SHA-256 do log é `5c14ab83f5f26639e9a02ce1bc68b797bb6fd7156cf51df259bd293120c925d1` em `LuminorP7Recovery:/var/tmp/luminor-pin-source-regression-mtls.UrCIZZ/result.log`.

#### Composição Debian nap6

As seis chamadas passaram em Standard e W2 com a sinalização extraída do trio Debian `0.1.0~sipinventory2.rtporder1.sec2.nap6+w2pcma2+w2deferred5`. O diretório `LuminorP7Recovery:/var/tmp/luminor-w2-pin-source-package.KoWkp48F/qualification.Wrva6IGd` contém o manifesto `PAIR.sha256`, de SHA-256 `7308c726b8ef1db6a1b54058c3578c11d213909c7ca3cea08c73afacc481ab93`, e os logs `standard.log` e `w2-calls.log`, ambos de SHA-256 `20fb35c156d1865cbe98d85a6f04ddde85259a0136b62caa5833501c2929dccf`.

O Alpha `1e4c284a` tem SHA-256 `1b8105937c37b8092d00182e3f3003520f0d88b74231942b2360fe36819138b8`. O instalador validou offline o perfil integrado, incluindo ingresso UDP/TCP e próximo salto UDP, e preservou o inventário Debian. O SHA-256 do manifesto é `ef007d371e16cb36f9679ba3220e9c971f5f4149a2550e8b045239872d2164c8`. A evidência está em `LuminorP7Recovery:/var/tmp/luminor-w2-pin-source-package.KoWkp48F/installer-preflight.0RZZwI9f`. A instalação dessa revisão ainda exige prova própria.

#### Controle anterior de destino pelo Contact

No comportamento atual, o teste enviou o INVITE de `192.168.56.10:5060` com Contact na porta `5098`. Em Standard e W2, um BYE iniciado pela outra perna chegou à porta do Contact e conservou o Contact na linha inicial da mensagem. As chamadas tiveram RTP e RTCP PCMA nos dois sentidos, responderam SIP 200 ao BYE e drenaram a mídia. Esse ensaio estabeleceu a referência com a opção desligada.

Os resultados estão em `LuminorP7Recovery:/var/tmp/luminor-nap-contact-baseline.Wtv0FgZP/result.log` (Standard) e `LuminorP7Recovery:/var/tmp/luminor-nap-contact-baseline.QSh4f82O/result.log` (W2). Ambos têm SHA-256 `4da4c1e86f2d8402f1f457a042036ef96dc358e9fc79d95399b248ef8eb1ffb5`.

### Encaminhamento de HOLD por perna

Em **Opções SIP**, **Encaminhar HOLD iniciado pela perna de entrada** e **Encaminhar HOLD iniciado pela perna de saída** aparecem conforme a direção do trunk. As duas opções são independentes em um trunk bidirecional. O padrão permite o encaminhamento. O campo `hold_forwarding` aceita booleano por perna física. A omissão e a permissão explícita geram o mesmo artefato SIP. A política de saída de um grupo precisa ser igual em todos os membros elegíveis. O compilador recusa a configuração mista.

O OpenSIPS registra as pernas quando estabelece o diálogo. Se a política da perna de origem bloquear o HOLD, a engine retorna SIP 488 para a oferta de áudio de um re-INVITE ou UPDATE estabelecido, antes de guardar o SDP ou chamar o relay. O detector cobre `sendonly`, `inactive` e o endereço IPv4 zero. A mídia pode definir sua própria direção em vez de herdar a direção da sessão. A publicação que desabilita o encaminhamento requer o módulo Luminor para OpenSIPS 3.6.11. O parser do módulo original recusa a configuração com essa política.

O ensaio `lab/verify-trunk-hold.py` usou duas pontas UDP e RTP PCMA em namespace isolado. Com W2, o bloqueio em cada perna retornou SIP 488 local, sem nova oferta na outra ponta. Foram conferidas seis formas por perna, incluindo `sendonly` e `inactive` no nível da sessão, e, depois de cada recusa, oito pacotes em cada sentido e RTCP bilateral. Com o HOLD permitido, o áudio parou no sentido esperado e voltou a oito pacotes em cada sentido após a retomada. Os diálogos mantiveram os identificadores e foram drenados após BYE. Os 65 testes Python dos compiladores e os 15 cenários Playwright de Configuration passaram. Um cenário Playwright opt-in ficou sem execução.

As evidências estão em `LuminorP7Recovery:/var/tmp/luminor-hold-w2-1798838236685`. O módulo de laboratório teve SHA-256 `b3056c303f1a08c5da1d87af8e8e454230ea5301568a331395a0cb2199c591af`. O controle de bloqueio também passou com o upstream e a guarda isolada. Nessa base upstream, com a política desligada, o HOLD permitido originado na saída retornou SDP sem ancoragem no relay. A prova de retomada bilateral se aplica à composição W2 ensaiada. A validação do pacote instalado e a atualização da Hostinger exigem verificação própria.

No ensaio adicional com direção de mídia `sendrecv` e direção de sessão `sendonly`, a guarda encaminhou a oferta, mas a projeção SDP do W2 enviou `sendonly` ao destino. A precedência descrita acima se aplica à classificação da guarda. A prova de áudio não cobre ofertas com essas duas direções simultâneas.

### Pacotes Debian do controle de HOLD

O build gerou o trio `0.1.0~sipinventory2.rtporder1.sec2.nap1+w2pcma2+w2deferred5` em Debian 13.7 isolado. O pacote W2 foi recomposto com a nova versão Debian exigida pelo par. O arquivo de dados e os outros campos de controle são idênticos aos do pacote da distribuição de referência. O pacote de configuração fixa a versão dos dois pacotes de engine e verifica seus hashes.

| Pacote | SHA-256 |
| --- | --- |
| `luminor-sbc-opensips-modules` | `f85463ff4406e10c53913d7123e058bcdc13a0d1b6a0501d148993f59955d18c` |
| `luminor-sbc-rtpengine` | `53c5f5f82eae4c65f8a069c5fede7a0a559b1bd3bbc07d7fbe414cd4453187f3` |
| `luminor-sbc-config` | `bfa570d9b8164ae565025048c34372d200564d88f7c454edb23da122b785b6d0` |

Os índices internos do OpenSIPS, dos módulos e do inventário SIP conferiram. O OpenSIPS empacotado foi testado em namespaces separados com o RTPengine Standard `12.5.1.31-1+deb13u1` e o W2 da distribuição. Os quatro casos passaram em ambos os relays, com os mesmos resultados de RTP, RTCP e drenagem descritos acima. As duas saídas estruturadas têm SHA-256 `d991f4968c5ec936038bc1e132f6d7f727818bb8c6277df3cd508f630a03e10c`. Os logs e os pacotes ficam sob `LuminorP7Recovery:/var/tmp/luminor-hold-package.JyKdUKcP`. O ensaio usou executáveis extraídos e deixa a instalação por systemd e a publicação da Hostinger com verificação própria.

O instalador offline com Alpha `04d8abaf` e coletor CDR de números v1 aceitou o perfil de HOLD com a composição Standard/W2, tanto sem REGISTER quanto com um armazenamento de REGISTER inicialmente vazio. A verificação de manifesto e o comparativo do inventário Debian passaram. O SHA-256 raiz do bundle de laboratório é `2854fb426906e2c7fc0e0f3fb8ec6fed5be4ef6d3a9d10e8244848089774d21a`. Os ensaios estão nos subdiretórios `installer-preflight.MJ0m5b5s` e `installer-preflight.uHWpV8sz`. O bundle foi montado sem provisionamento de suporte SSH para esse preflight local.

### HOLD nas duas pernas na composição instalada nap8

O ensaio retomou uma cópia QEMU do bundle `894bb39d` sem NIC. Foram usados OpenSIPS `3.6.11-1` e o `luminor-sbc-config` nap8. A configuração de observabilidade Standard exigida pelo nó foi incluída nos perfis. O Node Agent instalado compilou e validou os três artefatos pelos endpoints locais `/v1/config/compile` e `/v1/config/validate`, com conferência do SHA-256. O roteiro aplicou cada artefato somente à cópia da VM e reiniciou o serviço de sinalização. O fluxo de publicação pela Management API tem evidência própria.

| Perfil | Resultado no OpenSIPS instalado |
| --- | --- |
| Padrão | Aceitou HOLD iniciado no ingresso. O RTP passou de 8/8 para 0/8 e voltou a 8/8. |
| Bloqueio no ingresso | Seis ofertas de HOLD receberam 488 local, e a outra perna ficou sem a oferta. O RTP ficou em 8/8. O HOLD iniciado no egresso passou com 8/0 e voltou a 8/8. |
| Bloqueio no egresso | Seis ofertas de HOLD receberam 488 local, e a outra perna ficou sem a oferta. O RTP ficou em 8/8. O HOLD iniciado no ingresso passou com 0/8 e voltou a 8/8. |

As recusas cobriram re-INVITE, UPDATE, `sendonly`, `inactive`, atributo no nível da sessão e endereço IPv4 zero. O ensaio confirmou RTCP bilateral, BYE e zero sessões. A configuração original foi restaurada na cópia da VM e os PIDs de Standard e W2 ficaram iguais. O log `hold-observed-nap8-894bb39d.kILY4Iak/hold.log` tem SHA-256 `10d347c204c82209fe0a654c00c2e64eac6f5cd44ef7e80f9ae3e5ddf9d187a9`. Os inventários de PID antes e depois têm SHA-256 `ccadb4311ef662019efa4e1a6546db63ffc44565f11fbe3084bdb56cae1942e8`.

### Instalação offline do controle de HOLD

Uma VM QEMU Debian 13 sem interface de rede instalou o bundle de laboratório com o Alpha `04d8abaf`. O procedimento usou o cache Debian de segurança existente e a opção de REGISTER com base inicialmente vazia. A sinalização, os relays Standard e W2 e a API estavam ativos. O SHA-256 do processo OpenSIPS no cgroup da sinalização conferiu com o binário empacotado.

Na primeira tentativa da chamada após a instalação, o verificador reutilizado consultou o mesmo socket NG ao tentar enumerar os dois relays. O teste viu o mesmo Call-ID duas vezes e parou antes do HOLD. O resultado dessa tentativa comprova a instalação e a ativação dos serviços. As evidências da VM estão em `LuminorP7Recovery:/var/tmp/luminor-hold-installed.PO9UFsND`.

O reteste abriu uma cópia da VM instalada, reiniciou os serviços e aguardou o binário e o listener SIP. O verificador consultou separadamente as portas NG 2223 e 2224. A chamada permaneceu no W2. As seis ofertas de HOLD do ingresso receberam 488 local e preservaram RTP 8/8 e RTCP bilateral. O HOLD do egresso foi aceito e interrompeu o fluxo esperado, com RTP 8/0. A retomada voltou a 8/8, e o BYE deixou os dois relays sem sessões. O SHA-256 de `hold.log` é `40e21884f0a509f4850580a427ffd73767152ba4fc1a749b0094c49da44c2bfa`. O log dos serviços tem SHA-256 `83ceec2db2437e9e2998a606eacf9eb1e5220c890237aadc4d79e58c4756126e`. Os arquivos estão em `LuminorP7Recovery:/var/tmp/luminor-hold-installed-retest.VQBcA7Qw`.

### Negociação RTCP mux no relay

O ensaio `lab/verify-rtcp-mux-relay.py` testou RTPengine Standard da revisão Debian `12.5.1.31-1+deb13u1` e o W2 pareado. O roteiro compara o modo desativado, uma oferta aceita e uma oferta recusada. A oferta habilitada solicita multiplexação na saída e mantém RTP e RTCP em portas separadas no ingresso. Quando o destino aceita, RTP e RTCP usam a mesma porta de saída. Quando o destino responde sem multiplexação, as duas portas continuam separadas. Nos seis casos houve RTP e RTCP nos dois sentidos e zero sessões após o DELETE.

A prova usa SDP e tráfego UDP real dentro de um namespace descartável e chama diretamente o controle NG.

No ensaio SIP com OpenSIPS 3.6.11 e W2, colocar `rtcp-mux-offer rtcp-mux-demux` nas flags gerais ou nas flags da perna de origem fez o relay oferecer multiplexação também em um re-INVITE da saída para a entrada. As flags da perna remota não enviaram a oferta inicial. A integração precisa distinguir a perna de destino em cada oferta. O log SIP desse ensaio local está em `LuminorP7Recovery:/var/tmp/luminor-sip-mux-flag-probe`.

### RTCP mux na saída do SIP Trunk

Em **Opções SIP**, **Solicitar RTCP mux na saída** aparece na perna de saída, inclusive em trunks bidirecionais e quando a sinalização usa TCP. A opção negocia o transporte de RTCP na mídia. A marcação solicita que RTP e RTCP compartilhem a porta na perna de saída. Se o destino recusar, a chamada usa portas separadas. Desativar a opção ou omitir `rtcp_mux` conserva o comportamento anterior.

O compilador leva a configuração da NAP selecionada para a primeira oferta e para cada tentativa alternativa. O módulo do OpenSIPS escolhe os flags conforme a direção da oferta no B2BUA. Um re-INVITE iniciado no egresso mantém a negociação do peer no retorno e deixa o ingresso com RTP e RTCP separados no perfil ensaiado. A configuração habilitada exige o trio Debian com os módulos OpenSIPS 3.6.11 e o W2 `negotiated-v5` corrigidos, identificado abaixo. As variantes W2 anteriores a `negotiated-v5` não incluem o controle.

O ensaio SIP `lab/verify-trunk-rtcp-mux.py` conferiu a igualdade do artefato legado com a opção explicitamente desativada, o aceite e a recusa do destino, os re-INVITEs nas duas direções e a alternância da política em failover por SIP 503. Os seis casos passaram separadamente com os relays Standard e W2 usando a reoferta comum. A chamada levou RTP PCMA e RTCP nos dois sentidos e encerrou sem sessões residuais. A prova de compilação abrange grupo ponderado, listeners e ordem da autorização Digest. No Console com API simulada, 17 cenários passaram e um opt-in preexistente ficou sem execução.

O primeiro ensaio com reofertas diferidas do W2 retornou SIP 503 porque o preparo de SDP recusava mídia multiplexada. A correção no W2 mantém as portas, os sockets e o estado de mux já negociados por perna durante o preparo e a confirmação, com as transações de codec ativas. Quando o peer recusa mux no estabelecimento, a reoferta diferida conserva as portas separadas. Uma nova tentativa de failover negocia conforme a política do destino alternativo. O reteste passou nos seis casos com identidade B2B ativa e confirmou a continuidade da mídia após um SIP 488 ao re-INVITE. O caso combinado de failover conferiu também a URI do proxy, o listener nomeado e o cabeçalho HMR no fio.

O trio Debian `0.1.0~sipinventory2.rtporder1.sec2.nap2+w2pcma2+w2deferred5` foi conferido em `LuminorP7Recovery:/var/tmp/luminor-w2-mux-package.KjtkKp3s/qualification.3AIPUkGw/PAIR.sha256`. Os SHA-256 do OpenSIPS, do W2 e do pacote de configuração são, respectivamente, `6d0f33e6893de6f8056c843db5f52c6f7e67ef3d310a5c5eff69e3416f6642e3`, `b2a819050b2a53b120540fc0ae20c78023a342ca194f5e18f910040910e50a3d` e `f300fd30df44b156503f4e7486dc183adea1b34aab737e15b83a7caf469dd414`. As chamadas dos relays Standard e W2 diferido foram repetidas com os executáveis extraídos dos pacotes. Cada saída estruturada teve SHA-256 `2260f07449557cb41c3d8a8929389789720ce9e3f451e6235010d33dcacd8000`. Em `opensips -C`, o módulo anterior recusou o perfil habilitado ao encontrar a propriedade de contexto desconhecida.

Com o Alpha `722b4b09`, o instalador em modo `--offline --validate-input` aceitou o perfil de RTCP mux, a identidade B2B, o par Standard/W2, o listener e os intervalos RTP. O manifesto do bundle teve SHA-256 `b273cfdf0240ec83b0d354761aebbdadc6bbff35c5e9b4f87809b8c1aff9736b`. Os arquivos estão em `LuminorP7Recovery:/var/tmp/luminor-w2-mux-package.KjtkKp3s/installer-preflight.grz3g9XQ`. A lista de pacotes do ambiente conferiu antes e depois da verificação.
