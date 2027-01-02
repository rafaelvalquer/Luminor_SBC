# Gerenciador de rotas do Console 2.0

## Editar, simular e publicar

A lista abre pela configuração aplicada. Antes da primeira aplicação, usa a revisão disponível mais recente. Busque por nome, identificador, origem ou destino. As rotas V2 podem ser adicionadas e editadas. As rotas legadas ficam disponíveis para consulta porque usam outro contrato de seleção e manipulação. A migração de um ingresso legado exige confirmação explícita e revisão do conjunto que será substituído.

Uma rota nova começa inativa, com prioridade 50, direção comercial de saída, período sem limites e failover herdado. Os números originais entram com filtro livre e sem manipulação. O identificador é gerado a partir do nome. Em edições, o formulário conserva identificador, descrição, direção comercial e período. O destino pode ser um trunk ou um grupo. O perfil de mídia, o failover e as políticas de egresso seguem o contrato existente.

**Salvar no rascunho** atualiza a lista da edição. **Compilar e criar rascunho** executa a validação de contrato e grava a revisão e o artefato compilado. Nesse ponto, é possível simular a decisão. **Validar com a engine** verifica o artefato pelo Node Agent. **Publicar revisão** solicita a aplicação pelo executor. O acompanhamento distingue a solicitação pendente, a aplicação concluída, a falha e a restauração. Diferenças no artefato podem exigir reiniciar a sinalização, com autorização explícita. A geração ativa protege contra aplicar um perfil antigo sobre outra publicação. O último rascunho compilado pode ser retomado na mesma aba enquanto a geração de origem estiver vigente.

## Precedência e numeração

O backend do editor aceita prioridades inteiras de 0 a 99. A configuração aceita conservar a prioridade histórica de uma rota existente até que o operador escolha outro valor. A importação geral e o compilador mantêm a faixa histórica para que revisões existentes possam ser verificadas e reaplicadas.

O OpenSIPS percorre as rotas ativas do ingresso em prioridade crescente, após reconhecer o ingresso e avaliar os períodos. Em empate, vem primeiro o filtro B mais específico e, depois, o filtro A mais específico. A ordem em cada número é exato, prefixo mais longo, faixa de comprimento mais estreita, expressão regular e qualquer número. Seletores ativos idênticos são recusados quando seus períodos se sobrepõem. O compilador também recusa empates de precedência quando os filtros se sobrepõem ou a disjunção não pode ser estabelecida.

A entrada passa pela autenticação e pela autorização do Caller ID. B vem do usuário da Request-URI por padrão. Se a NAP de entrada selecionar To, o compilador usa o número autorizado desse cabeçalho antes da normalização e do filtro da rota. A usa a identidade de origem validada, incluindo P-Asserted-Identity quando autorizado pela política do ingresso. O normalizador do trunk produz as representações de A e B para uso quando selecionadas. Os filtros escolhem a representação de cada número independentemente. A escolha da rota precede a manipulação de saída.

Para o destino direto ou cada tentativa do grupo, a numeração de egresso parte da mesma entrada e combina a manipulação da rota com as políticas do trunk escolhido. A escolha do membro respeita a estratégia, a configuração de fallback e os controles de admissão aplicáveis. O B resultante vai à Request-URI. O A alimenta o From, após autorização do Caller ID de egresso e conforme a política de identidade do trunk. O HMR atua na etapa de cabeçalhos conforme o perfil. A simulação mostra rota, prioridade, tentativas, motivo de descarte e valores originais, normalizados e de egresso. Disponibilidade e capacidade em tempo real dependem da observação da engine.

## Modo Fácil e Expressão regular

Os dois modos mantêm rascunhos de numeração durante a edição. Voltar ao Fácil restaura os campos anteriores e avisa sobre expressões alteradas. Um filtro ou manipulação originalmente em ERE inicia no Fácil com valores de edição livres, e o aviso informa a substituição antes de salvar. Cancelar descarta a sessão de edição. Reabrir a rota recupera as regras efetivamente salvas.

O modo Expressão regular usa o subconjunto POSIX ERE aceito pelo compilador. Os filtros exigem âncoras, classes e literais compatíveis com números SIP e até 128 caracteres. As substituições usam `/expressão/substituição/`, até nove grupos e referências `$1` a `$9`, sem flags. O compilador valida a gramática e os limites. O OpenSIPS executa a correspondência e substituição POSIX. O simulador usa o mesmo plano lógico e GNU sed no ambiente administrativo. Exemplo para transformar B de `22040303` em `1122040303`: filtro `^[0-9]{8}$` e substituição `/^([0-9]{8})$/11$1/`.

As prévias de conversão Fácil para ERE usam a semântica de numeração aceita pelo backend. Um filtro salvo como ERE passa a usar a precedência de ERE. Operações como retirar uma quantidade fixa de dígitos podem rejeitar entradas para as quais uma substituição ERE sem correspondência manteria o número. Nesses casos o formulário pede uma expressão explícita. Em revisões históricas mistas, as operações fáceis retidas no modo ERE são indicadas no campo e podem ser substituídas explicitamente.

## Evidências e pendências

- **QG1, QG2, QG6, QG8 e QG9.** Revisão independente, TypeScript e build do Console 2.0, 27 cenários Playwright com API simulada no commit integrado e `go test ./...` em Linux. O recorte `LUMINOR_VERIFY_ROUTING_EDITOR_ONLY=1` confirmou edição, recusa de prioridade, persistência e simulação com API, Node Agent e PostgreSQL reais.
- **QG3.** OpenSIPS 3.6.10 em namespace sem acesso externo. Passaram 41 INVITEs de comparação POSIX, controles de repetição e 15 comparações com GNU sed. O ensaio Digest comparou 12 decisões e a sinalização enviada aos destinos diretos e em grupo, com encerramento das sessões NG. Após integrar `82dd68e`, a primeira execução recebeu uma retransmissão de INVITE enquanto esperava o ACK. A repetição isolada passou. SHA-256 do PCAP da repetição `97bf29b6560fe7ab7a1975ea7834ff5e870d12b70c2a8487f43d61a3c6ddc431`.
- **QG4 e QG7.** Fora do escopo da edição e do contrato administrativo. Nenhum teste de carga ou pesquisa de performance foi executado.
- **QG5 e QG10.** O navegador confirmou a transição de publicação e a geração esperada com API simulada. Em PostgreSQL descartável migrado até a versão 25, passaram `TestDeploymentGeneration` e `TestDeploymentTransitions`. A prova confirmou o retorno à revisão anterior no histórico, a recusa de uma solicitação com geração vencida, a exclusividade de pedidos e de reivindicações concorrentes e a persistência da falha após reconexão. Esse recorte executa o armazenamento de publicação. A prova do executor instalado e a chamada de controle ficam pendentes da ativação do bundle.

A regressão anterior do Alpha passou 16 cenários. A suíte ampla de roteamento passou 90 de 91 testes. O teste de hash legado em `test_routing_provenance.py` produziu `8e42fdb2…` em vez do hash esperado `a70220a7…` no commit base `402b1c82` e na candidata integrada.

O bundle administrativo de `bd39dab33a0b7e63676c5d167e712959055841e7` passou a conferência do `SHA256SUMS` após extração. SHA-256 do arquivo compactado `9cd73fa02c819bf7fc1f11e940939b81eb2bdd37256d266e1c77e5568a76e626`.

## Integração com SIP Trunks

Os commits `bd39dab`, `bcdb56d`, `09a8c6a`, `91f9f87` e `e9d6a3a` estão na ancestralidade da `develop`. A prova `lab/verify-trunk-called-number.py --v2 --compare-simulator` usou os binários OpenSIPS e W2 nap7 extraídos dos pacotes. O OpenSIPS usou A original 6000 e B do To na NAP opt-in, aplicou o filtro V2 e enviou A 6001 e B 97100 ao trunk escolhido. No controle com B da Request-URI, enviou A 6001 e B 97000. Nos três casos atendidos, o simulador retornou o mesmo trunk, números e perfil RTP, e as chamadas confirmaram RTP/RTCP bilateral e drenagem. Os três casos negativos retornaram SIP 404 ou 400 conforme a regra aplicada.

Os resultados e as decisões do simulador estão em `LuminorP7Recovery:/var/tmp/luminor-nap7-called-number.p1oGOnXC`, com SHA-256 `ffcf51d0f8ba2c143481f720774b75237ca142f0125bd361955a0e3a3884d2f9` para `result.log`. A suíte da Management API rodou sem cache no Linux e passou. Esse ensaio usou o perfil de mídia existente da rota. A revisão de produto ff81eeae49c8c03dab0eeb9f35769a1e55dc3305 acrescenta as Configurações VoIP e os perfis por NAP ao mesmo fluxo e expõe as faixas RTP observadas. Os cinco commits de rotas continuam na ancestralidade. A integração preserva o formato de perfil e das revisões existentes.

A repetição com os binários nap7 em namespaces Debian executou 32 casos, distribuídos entre Bridge e Pass-through, cada modo em Standard e W2. Em cada combinação, três chamadas tiveram RTP/RTCP bilateral e drenagem, e cinco controles foram recusados. Para To, o simulador e o INVITE de saída concordaram em trunk provider, A 6001 e B 97100. No controle por Request-URI, concordaram em A 6001 e B 97000. Quando PCMU e PCMA foram ofertados, o perfil efetivo selecionou PCMA. O recorte também verificou reoferta, HMR, Digest e rejeição de SDP incompatível. Os relatórios estão em LuminorP7Recovery:/var/tmp/luminor-voip-routes-final.SphMdZRw. O SHA-256 dos resultados por modo é e5abff14044d4724cbb5e16a1d482286a83545575ceffa6ae11b12835fcd3740 em Bridge e 466ef15f3890c90cfd9043d1342be9fb60d2ce023d1c592e77123b0856e21ee9 em Pass-through. Os resultados de cada modo são iguais nos dois relays.

A verificação de tipagem e build do Console passou. O ensaio de edição e o de configurações VoIP com dados simulados são independentes da prova com Management API e PostgreSQL reais. A repetição sem cache passou em apps/management-api, apps/node-agent e internal/configuration, além dos 49 testes Python do compilador. O fluxo de publicação e retorno no PostgreSQL está registrado em ROUTES-DEPLOY-DB. A atualização na Hostinger continua separada, com a revisão SIP 5 preservada. O staging bd39dab pertence ao pacote anterior.

## Preparação na Hostinger

A autenticação SSH interativa foi concluída com a credencial Luminor confirmada no Windows. O bundle foi transferido por SFTP e passou a conferência do arquivo compactado e do manifesto no servidor. Migrações, unidades, sysusers e ambiente do frontend conferiram entre a candidata e o Alpha instalado `8bfa2e76cf1256b9590f12d9b11863d695b56c3d`.

O ponto de retorno reúne o Alpha instalado, os ajustes locais do SBC, systemd e PostgreSQL e os dumps do Alpha e do REGISTER. Os dumps foram lidos integralmente pelo `pg_restore` e o índice SHA-256 passou em duas verificações. O digest do índice é `f70afb75cb3af0b5f6c10b095ca6948f54b303e2e48c7a9350412f2913b7063b`. HTTP local e HTTPS público com o certificado do nó responderam 200. A consulta de mídia observou zero chamadas naquele instante.

A revisão SIP 4 segue aplicada. A publicação 4 da revisão SIP 5 segue pendente e altera o trunk de saída `teste`, com artefato SIP diferente. O proprietário optou por preservar o pedido, e o instalador administrativo exige que a fila esteja livre. A candidata ficou em staging. O estado dos serviços conferidos, seus PIDs e o hash do OpenSIPS ativo conferiram após a preparação.
