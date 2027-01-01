# SIP Trunks no Console 2.0

A página usa a revisão aplicada como referência. A edição cria um rascunho que passa pelo compilador, validação, publicação autorizada e auditoria já usadas pelo produto. Quando ainda não existe revisão aplicada, a página identifica a revisão cadastrada. O rascunho e a aplicação continuam sendo etapas distintas.

## Campos e efeitos

| Campo | Comportamento |
| --- | --- |
| Nome | Identificador em minúsculas de até 32 caracteres. IDs usados pelas rotas são preservados ao adicionar uma direção ao trunk. |
| Domínio e porta | IPv4 ou FQDN com IPv4 aprovado para UDP e TCP. TLS usa IPv4 literal. A porta remota vai de 1024 a 65535. No ingresso UDP, a porta participa da identificação do peer. No ingresso TCP/TLS, o OpenSIPS identifica IP, transporte e listener. Para a saída, a porta define o destino. O listener local continua sendo selecionado separadamente. |
| Direção | **Entrada** identifica chamadas de um peer autorizado. **Saída** permite selecionar o peer como destino em uma rota. **Bidirecional** associa duas entradas do perfil ao mesmo peer. Em qualquer direção, é preciso configurar a rota SIP correspondente. O cadastro permite escolher qualquer um dos três sentidos. Na edição, a direção existente é preservada e pode ser complementada em UDP ou TCP. TLS mantém trunks separados. |
| Limite de canais | Aplica-se à chamada lógica admitida pelo trunk de entrada. O OpenSIPS mantém a reserva até término ou falha. Sem limite configurado, outras políticas de admissão continuam aplicáveis. |
| Keep Alive | **SIP OPTIONS** sonda o destino de saída. O estado do cadastro e o estado da sonda são distintos. O intervalo individual aceita de 1 a 60 segundos. O valor anterior do intervalo compartilhado continua válido em perfis legados. |
| Origem e listener | O listener e o transporte precisam ser compatíveis. O grupo de origens, onde admitido, continua sujeito aos controles de rede, porta e autorização do compilador. |

## Configurações com integração pendente

- O transporte de mídia é definido pelos perfis de mídia das rotas. RTP sobre TCP e RTCP mux por trunk exigem negociação e suporte da composição Standard/W2. Os transportes e perfis TLS/SRTP existentes continuam sujeitos às políticas configuradas.
- Interfaces de mídia, STUN, endereços externos, seleção de proxies e balanceamento precisam de contrato e prova próprios para configuração por trunk. O roteamento por grupos, a escolha de perfis de mídia e o NAT já existente mantêm seus fluxos próprios.
- Regras de identificação por usuário de From, To ou URI, alterações de Contact, P-Asserted-Identity, HOLD, REFER, temporizadores e sobrescritas de User-Agent e From precisam de semântica e ensaios específicos para controle por trunk. A configuração existente de identidade, HMR e temporizadores continua em vigor.

## Validação em laboratório

Em Debian 13, o OpenSIPS 3.6.11 aceitou as configurações de teste e encaminhou a sinalização em ambos os sentidos do trunk em UDP e TCP. Os receptores retornaram SIP 486 de controle. Um peer não autorizado recebeu 403 e o teste conferiu a ausência de novo encaminhamento. As sondas OPTIONS no fio seguiram cadências de 1 e 4 segundos e recuperaram o estado após o peer voltar a responder.

Os negativos cobrem incompatibilidade de transporte, endpoints distintos no par, sobreposição sem pareamento e retorno pela saída do mesmo trunk, inclusive por grupos. O ensaio de direção exercitou sinalização, com RTPengine 12.5.1.31 no laboratório. A prova de áudio permanece separada.

O REGISTER local usa o [UAC Registrant](https://docs.opensips.org/manual/3-6/modules/uac_registrant/). A interface de controle NG do RTPengine e o transporte da mídia são interfaces distintas. [RTPengine 12.3 NG Control Protocol](https://rtpengine.readthedocs.io/en/mr12.3/ng_control_protocol.html).

## Implantação na Hostinger

O Alpha `ad73f32d` foi instalado a partir do pacote com SHA-256 `ac2c36fde0abc6d6698ea1359eeb210affae3d537f0eda5ea10efc32b56bfbad`. O checkpoint `/root/luminor-sip-trunks-update.WsUorExK` referencia o Alpha anterior `bc16261b`. Pelo HTTPS público, os dois trunks e a revisão ativa conferiram em desktop e celular. As engines e as configurações de rede, firewall e DNS foram preservadas.

O reteste de controle com a rota existente do laboratório recebeu 200 no INVITE e no BYE pelo WireGuard. A busca autenticada confirmou um CDR encerrado. O teste não aplicou alterações aos trunks. A prova de qualidade do áudio do cenário bidirecional permanece pendente.

O pacote unificado `luminor-sbc-ad73f32d-debian13.tar.gz` inclui o SIP Trunks e o utilitário de inicialização do HTTPS legado. O SHA-256 do arquivo é `e2cec190ea0cf6b71cd74f08382b564547b31010af48886cfd165d55afdc2cc4`. O SHA-256 do manifesto raiz é `343e3427a3bd23ff231eaec25d1ebe16a9739bfab542f7b69848a1a6706117bb`.

## REGISTER gerenciado no Console

Em **SIP Trunks**, abra **Registro SIP** em um trunk UDP de saída já aplicado. Para um trunk bidirecional, a tela usa a perna de saída. Cadastre o usuário SIP, o usuário de autorização, a senha e a expiração entre 60 e 3600 segundos. A senha aparece apenas como entrada e o campo vazio preserva a senha atual. O usuário que identifica uma inscrição ativa permanece vinculado ao AOR existente.

A alteração exige administrador e HTTPS. A API valida o pedido, serializa a gravação com as publicações SIP e envia o corpo a um serviço local por socket Unix. A senha fica na base dedicada do registrante, com acesso por identidade Unix e permissões do PostgreSQL. As revisões, a auditoria e as respostas do Console não incluem a senha. A engine consulta o registro real pelo UAC Registrant e a tela distingue cadastro, autenticação, registro e falhas.

Para uma instalação já habilitada com o provisionamento de REGISTER por PostgreSQL Unix, o pacote Alpha traz o instalador do serviço local.

```bash
sudo bash /opt/luminor/sbc/alpha/current/registrant-admin/install.sh
```

O comando verifica os arquivos do release e valida o runtime antes de preparar o serviço. A API e a sinalização adotam a integração em uma reinicialização planejada dos serviços. Faça o retorno ou a atualização sem chamada ativa, preserve o banco de registros e o contrato de endpoints e mantenha a sinalização fora do nível de depuração. A tela informa a indisponibilidade quando o serviço ou o runtime ainda não está provisionado.

## Qualificação do REGISTER em 90c5d79f

Em Debian isolado, o executor local cadastrou uma conta com usuário SIP e usuário de autorização distintos. OpenSIPS 3.6.11 trocou SIP 401 e 200 com o registrador de teste, informou estado registrado e renovou em 40,69 segundos para uma expiração negociada de 45 segundos. A edição sem senha preservou a credencial. A tentativa de mudar o AOR foi recusada e a senha inválida produziu falha de registro na engine. O SHA-256 do log é `f76248849943938ba87df29cb3b852fa63c1c1c8c6a78c6a3f6dc81e2ff9cfba`.

A suíte Go completa, os testes unitários do executor, TypeScript e o build de produção passaram. Os quatro cenários de REGISTER no Playwright incluem a reconsulta após resposta inconclusiva e verificam uma única gravação.

O pacote `luminor-alpha-90c5d79f29b2fcbd1cd619b764846396ee9f4bf9.tar.gz` passou na conferência do manifesto. O SHA-256 é `9c9a71d430861a943923b879f8753c6364b3ab16889fa0d5f2628272f837fc67`.

O instalador interrompeu a atualização da Hostinger porque a operação de publicação 2, para a revisão SIP 3, está em `pending`. O retorno registrou `HOSTINGER_ROLLBACK_OK` no ponto privado `/root/luminor-register-console-update.EOqhiCwf`. O Alpha `ad73f32d` voltou a servir o Console. A revisão SIP 2 confere com o hash ativo do OpenSIPS. O firewall está ativo, o HTTPS público retornou 200 e a API anônima retornou 401. A operação pendente foi preservada. O banco dedicado e o runtime de REGISTER da VPS aguardam provisionamento.

## Atualização da Hostinger em 4433cd39

Após autorização do proprietário, o operador encerrou a operação pendente 2, vinculada à revisão 3, sob o bloqueio do executor e o bloqueio transacional de publicação. O esquema registra esse encerramento em `failed`, com evento `config.publish.cancelled_locally` para identificar o descarte. O registro da operação e a revisão 3 foram preservados. A revisão SIP 2 e seu hash ativo conferiram antes e depois da atualização.

O pacote Alpha `luminor-alpha-4433cd39f0b3b3d9ba3fd50f1759390faa2f6e61.tar.gz` passou na conferência do manifesto. Seu SHA-256 é `2d5bea93276278eca4f2c72fe941732327525462c3500786b0f922a66e22051b`. O ponto de retorno fica em `/root/luminor-register-console-update.7UaNlUxK`. A rotina comparou rotas, firewall, WireGuard, configuração e PIDs das engines. O teste autenticado em Chrome conferiu os dois trunks, a revisão ativa 2 e os estados saudáveis de OpenSIPS, Standard, W2, API, Node Agent e PostgreSQL.

A API retornou `not_provisioned` e o Console exibiu a indisponibilidade do cadastro. Em Debian isolado, `registrant.py check` recusou `{"registrations":[]}` com o código 1. O instalador atual exige uma inscrição inicial. A ativação sobre o nó existente também exige uma transição do artefato OpenSIPS com histórico e retorno coordenados, pois o executor só publica e restaura revisões compatíveis com o modo local vigente. Nenhum registro ou configuração SIP foi gravado durante essa verificação.
