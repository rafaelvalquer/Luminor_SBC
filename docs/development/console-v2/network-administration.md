# Administração de rede no Console 2.0

## Topologia e fontes

A tela Rede exibe links, endereços IPv4 e IPv6, VLANs e rotas do namespace do Node Agent. O agente consulta o kernel por meio do inventário Go e do `iproute2`. As rotas padrão IPv4 e IPv6 aparecem separadas das demais rotas observadas. Rotas IP do Linux e rotas SIP do SBC têm páginas e fluxos distintos.

Na Hostinger, o diagnóstico identificou Netplan gerado pelo cloud-init em `/etc/netplan/50-cloud-init.yaml` e `systemd-networkd` ativo. As rotas padrão IPv4 e IPv6 e os endereços públicos pertencem à `eth0`. O WireGuard foi criado por `wg-quick@lum-v010`. O painel público e o enlace de gestão compartilham o SBC, e o acesso SSH de suporte foi conferido durante a auditoria somente leitura.

## Escopo de escrita

A camada gerenciada coexiste com o `systemd-networkd` no Debian 13. O executor utiliza `iproute2` para links virtuais explicitamente gerenciados e rotas vinculadas a eles. O IPv4 privado e o IPv6 ULA podem ser configurados em interfaces dummy e VLAN criadas pelo Console. VLANs usam um pai Ethernet elegível e ID entre 1 e 4094. Os nomes gerenciados começam com `lum-` e têm até 15 caracteres. O servidor recusa colisões com redes, rotas, nomes e VLANs existentes. Caso a rede externa já tenha uma rota padrão, o Console admite somente uma alternativa com métrica superior à rota externa. A rota padrão do provedor, os endereços físicos, o loopback e o WireGuard ficam protegidos.

Uma alteração que exige recriar o link ou suas rotas pode interromper temporariamente o tráfego daquele link gerenciado. As demais interfaces gerenciadas são preservadas quando suas configurações e rotas não mudam. Netplan, DNS, firewall, WireGuard e arquivos das engines são administrados pelos seus mecanismos existentes.

## Aplicação e recuperação

1. Em **Rede**, edite os objetos no painel lateral. A proposta fica em rascunho até a revisão. A API compara a revisão enviada com a configuração confirmada e revalida o conjunto contra o inventário real.
2. Ao aplicar, o executor local grava e sincroniza um registro com checksum da configuração anterior e da proposta antes de alterar o kernel. Apenas uma operação pode ocupar a janela de confirmação. O executor verifica links, endereços, VLANs e rotas observados e aguarda a checagem de duplicidade dos endereços IPv6 ativos.
3. A confirmação deve partir do mesmo administrador, em sessão válida, com o identificador da operação e dentro de 90 segundos a partir da aplicação solicitada. O executor verifica novamente o estado do Linux antes de persistir a nova configuração.
4. Ao expirar a janela ou detectar falha parcial, o executor remove os recursos temporários de propriedade comprovada e tenta recompor a configuração anterior. O serviço roda de forma independente do navegador e da API. Em novo boot ou reinício do executor, qualquer proposta ainda pendente retorna à configuração anterior. Configurações confirmadas são reaplicadas após a rede de base.
5. Se o Linux divergir do retorno esperado, o estado fica **Desconhecido**. Uma dependência externa indisponível, como um pai VLAN removido fora do Console, pode impedir a recomposição. Consulte a unidade `luminor-network-admin.service` por um acesso independente e restaure a dependência externa. O executor tenta verificar novamente o retorno.

O estado fica em `/var/lib/luminor-network-admin/journal.json` e a auditoria local em `/var/lib/luminor-network-admin/audit.jsonl`, com identificação do administrador, proposta e resultados. A auditoria gira em 4 MiB e mantém uma geração arquivada. A Management API exige a permissão de consulta de rede e restringe a escrita ao papel de administrador. A comunicação com o executor usa um socket Unix dedicado ao grupo `luminor-network-api`.

## Ativação em ambiente qualificado

A instalação Alpha traz o inventário e a interface em modo de consulta. Para disponibilizar escrita, valide um Debian 13 com `systemd-networkd`, confirme que o nó tem acesso de recuperação fora dos links gerenciados e execute `bash /opt/luminor/sbc/alpha/current/network-admin/install.sh` como root. Esse instalador valida os hashes do executor e da unidade e prepara o grupo e a configuração da API. Crie `/etc/luminor/sbc/network-admin.enabled`, habilite a unidade com `systemctl enable --now luminor-network-admin.service` e reinicie somente a API para que ela adquira o grupo do socket.

Antes de um retorno de versão do Alpha, consulte a operação em andamento e aguarde a conclusão ou o retorno. Para voltar a uma versão sem executor, primeiro retire e confirme os objetos gerenciados no Console, depois pare e desabilite a unidade e retire a marca de habilitação. Preserve o registro de auditoria. Em instalações sem executor habilitado, a página segue em modo de consulta.

## Evidências da revisão 62bc47ef

- Três boots de uma VM Debian 13 com `systemd-networkd` e NICs restritas ao hub virtual verificaram dummy, criação e edição de VLAN, IPv4 e IPv6, rota direta, rota por gateway e rotas padrão IPv4 e IPv6 com métrica maior que a externa. Passaram a confirmação pelo administrador que enviou a proposta, a persistência no segundo boot, o retorno após 90 segundos sem cliente, a restauração de uma proposta pendente após reboot e a exclusão de endereços, rotas e interfaces. O teste recusou VLAN inválida, interface externa em conflito, prefixo que desviaria uma rota protegida, corpo incompleto e publicação concorrente.
- Em dois namespaces ligados por veth, uma duplicidade IPv6 do outro lado de uma VLAN provocou falha parcial. O executor removeu as duas interfaces que já havia criado e preservou o vizinho externo.
- Em namespace descartável com PostgreSQL 17 e os binários reais, o administrador validou e aplicou a proposta, e o operador consultou o inventário e recebeu 403 na validação e aplicação. O reinício da API preservou a operação e a sessão. A API ficou desligada durante o vencimento, o Linux removeu a interface temporária, e depois do segundo reinício a API reportou o retorno e o inventário anterior.
- TypeScript, build Vite, Go com detector de concorrência e `go vet` passaram. No Chrome passaram 20 cenários, incluindo cinco da página Rede. O teste opcional de publicação SIP ficou desabilitado na execução padrão.
- A Hostinger recebeu o pacote Alpha `62bc47ef`, SHA-256 `33eb950b5ef2d4c5785b0a3e1620472a5fd32f61e3f496049a844d836d055cd7`. O retorno aponta para `bd1ebaf5`. O checkpoint e o dump administrativo ficam em `/root/luminor-network-readonly-62bc47ef.beKZYvxe`, na VPS. A troca verificou ausência de chamadas ativas e preservou PIDs SIP/RTP, redes IPv4 e IPv6, rotas, firewall, Netplan e WireGuard. O HTTPS pelo enlace WireGuard respondeu antes e depois.
- Em desktop e celular, a página instalada exibiu `lo`, `eth0`, `lum-v010` e dois gateways padrão do Linux. Seis serviços responderam às sondas, e a API recusou leitura e validação anônimas. A revisão automática de autorização bloqueou a ativação do executor privilegiado na VPS. A implantação disponibilizou o inventário em modo de consulta, e nenhum parâmetro real de rede foi alterado.

## Ativação do executor na Hostinger

Após autorização explícita do proprietário, o executor do Alpha `62bc47ef` foi habilitado com `CAP_NET_ADMIN` e perfil vazio. O socket ficou restrito ao grupo `luminor-network-api`. A Management API reiniciou para obter a permissão do socket. O executor ficou ativo e habilitado para os próximos boots. O Chrome confirmou o editor de VLAN, incluindo a interface pai elegível, e a presença dos controles de gateways e rotas. A criação de rotas depende de uma interface gerenciada habilitada no rascunho.

As verificações no navegador não enviaram requisições de escrita. O inventário e o perfil gerenciado conferiram antes e depois. IPs, rotas, Netplan, WireGuard, firewall e PIDs das engines SIP/RTP também conferiram. O registro privado da ativação está em `/root/luminor-network-enable.4fCU6aqG`.

## Rotas estáticas por interfaces existentes

Uma rota estática administrada pode usar um enlace Ethernet observado ou um WireGuard existente. Preencha destino CIDR, interface de saída, gateway ou rota direta e métrica. No WireGuard, deixe o gateway em branco e use um destino coberto pelos `AllowedIPs` de um peer existente. O executor recusa conflito com rotas externas, prefixos conectados e endereços protegidos, inclusive endereços da tabela local. O protocolo reservado pelo executor é conferido junto com a identidade exata da rota. A edição e a retirada dessas rotas preservam o enlace e suas configurações. Rotas preexistentes administradas por outras ferramentas continuam apresentadas com sua origem.

## Endereços e gateways de base

O formulário de IP separa endereço, máscara ou prefixo e gateway. O gateway do formulário só cria ou substitui uma rota padrão quando a caixa **Usar como gateway padrão** está marcada. A interface apresenta a mudança no rascunho. Se a última rota padrão IPv4 ou IPv6 for retirada, o backend exige uma alternativa válida da mesma família no mesmo conjunto de alterações.

O executor salva antes da aplicação o IP original, seu broadcast quando presente e a identidade das rotas padrão estáticas simples removidas. As alterações confirmadas são reaplicadas depois da rede de base no boot. O retorno de 90 segundos restaura os recursos anteriores mesmo sem a Management API. O executor recusa endereços dinâmicos e rotas ou endereços de base com atributos que não consegue restaurar. A troca de um IPv4 primário dentro do mesmo prefixo depende de a interface estar preparada para promover endereços secundários sem removê-los.

A escrita em endereços e gateways externos depende da qualificação local. O executor só oferece a edição de links Ethernet incluídos no inventário aprovado da instalação. Para a troca do IP de gestão, a API precisa ter dois listeners HTTPS concretos e um certificado válido para os dois endereços. A confirmação precisa chegar pelo novo endereço local TLS e pelo mesmo administrador. O executor arma o retorno antes da alteração. A habilitação de rotas estáticas sobre a eth0 e o WireGuard é independente dessa qualificação.

## Validação de rotas e gateways em 89d566fb

A escrita de rotas estáticas pelas interfaces `eth0` e `lum-v010` ficou disponível na Hostinger. O Chrome verificou os controles em desktop e celular, sem gravar alterações. Seis serviços responderam às sondas e as duas consultas anônimas retornaram 401. Rotas, regras, endereços, firewall, Netplan, WireGuard e PIDs das engines conferiram antes e depois. O IP público e os gateways atuais permanecem protegidos até a qualificação da transição HTTPS nessa instalação.

Em Debian 13 isolado, os testes verificaram criação, edição, exclusão e retorno de rotas via Ethernet e WireGuard. A API confirmou a troca do IP principal pelo novo endereço HTTPS e recusou confirmação pelo endereço anterior. Passaram a preservação de IP secundário, a substituição de defaults IPv4/IPv6, a persistência após reboot e a restauração após timeout com a API desligada ou reboot com alteração pendente.

O pacote é `luminor-alpha-89d566fb5791d8777ab80da3c94b8f4d734712f9.tar.gz`, SHA-256 `824cd53751a6129ff16396906cf8206c74ad6a13e64551e61b91e3fa2d5f81f7`. O ponto de retorno na VPS é `/root/luminor-network-routes-89d566fb.GrForYo0`, para o Alpha `9a4c3256`.

## Edição de interfaces, DNS e rotas estáticas

Em **Interfaces → Ações → Editar**, a página apresenta IP, máscara, gateway e **Usar como gateway padrão** para endereços elegíveis. O seletor de endereço permite atuar sobre o IP escolhido. Os demais endereços são preservados. A tabela de rotas mostra **Endereço IP** com o prefixo da rede. Os botões **Editar** e **Excluir** operam sobre rotas estáticas gerenciadas pelo Console. Rotas externas continuam disponíveis para consulta.

Em **DNS da máquina**, o modo **Manual** recebe de um a três servidores IPv4 ou IPv6 e usa exclusivamente a ordem informada. A aplicação faz parte do rascunho de rede e segue o prazo de confirmação. O modo **Automático** volta à fonte da instalação. Reordenar, editar ou remover servidores altera apenas o rascunho até a aplicação.

### Qualificação do resolvedor

A escrita está disponível em instalações Debian cujo NSS resolve DNS pelo arquivo local e que tenham integrado a fonte automática ao executor. A leitura continua disponível sem essa integração. O Console mostra a configuração observada e o motivo quando a edição estiver indisponível.

- `/etc/resolv.conf` deve apontar para `/var/lib/luminor-network-resolver/resolv.conf`. O diretório deve pertencer ao root, com modo `0755`. O resolvedor precisa estar acessível para consultas de serviços sem privilégios.
- O mecanismo de rede da instalação publica a lista automática em `/var/lib/luminor-network-resolver/automatic.conf`, arquivo regular do root, legível pelos serviços. Se a origem for dinâmica, a publicação precisa acompanhar as atualizações da origem. O executor não grava nesse arquivo.
- Em Automático, o `resolv.conf` gerenciado aponta para `automatic.conf`. Em Manual, o executor troca atomicamente o arquivo gerenciado pela lista manual. A instalação deve conferir consultas e rejeitar fontes incompatíveis antes de disponibilizar a escrita.
- A seleção confirmada fica no journal do executor e é revalidada depois do boot. A seleção anterior é restaurada se o prazo vencer ou se a máquina reiniciar durante uma alteração pendente.
- Antes de retornar a um Alpha anterior ao suporte de DNS, aplique e confirme o modo Automático, confira a resolução pela fonte da instalação e encerre qualquer operação pendente. O executor antigo não interpreta o modo DNS gravado no journal.

### Evidências da revisão bc16261b

A VM Debian 13 confirmou consultas reais de DNS em três boots. Passaram o modo manual exclusivo mesmo com atualização da fonte automática, a persistência, a reversão de uma alteração pendente após reboot, o retorno ao modo automático e a recuperação por timeout sem a Management API. O ensaio HTTPS autenticado, em namespace com PostgreSQL 17 descartável, comprovou a aplicação e confirmação por administrador, leitura e recusa de escrita ao operador e preservação de DNS quando o campo é omitido. TypeScript, Vite e 19 testes Playwright passaram.

A Hostinger usa `systemd-resolved`, com `/etc/resolv.conf` ligado ao stub e NSS consultando `resolve`. O painel instalado mostra os três servidores observados em modo de consulta. O Chrome verificou desktop, celular, autenticação, disponibilidade dos controles de rotas e seis serviços saudáveis. Endereços, rotas, firewall, WireGuard, servidores e domínios DNS e os PIDs das engines conferiram antes e depois.

O pacote `luminor-alpha-bc16261be1f9a00350aa6b2f73db5e7897f0a01d.tar.gz` tem SHA-256 `11795eb4ff8fd51f841c9d6fc0b5dfc9420804c6338428440996261cf48f6086`. O checkpoint na VPS é `/root/luminor-dns-update.T5eN1xmv` e permite o retorno ao Alpha `89d566fb`.
