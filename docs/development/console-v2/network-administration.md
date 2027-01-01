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

O estado fica em `/var/lib/luminor-network-admin/journal.json` e a auditoria local em `/var/lib/luminor-network-admin/audit.jsonl`, com identificação do administrador, proposta e resultados. O arquivo de auditoria roda com uma geração arquivada de até 4 MiB. A Management API exige a permissão de consulta de rede e restringe a escrita ao papel de administrador. A comunicação com o executor usa um socket Unix dedicado ao grupo `luminor-network-api`.

## Ativação em ambiente qualificado

A instalação Alpha traz o inventário e a interface em modo de consulta. Para disponibilizar escrita, valide um Debian 13 com `systemd-networkd`, confirme que o nó tem acesso de recuperação fora dos links gerenciados e execute `bash /opt/luminor/sbc/alpha/current/network-admin/install.sh` como root. Esse instalador valida os hashes do executor e da unidade e prepara o grupo e a configuração da API. Crie `/etc/luminor/sbc/network-admin.enabled`, habilite a unidade com `systemctl enable --now luminor-network-admin.service` e reinicie somente a API para que ela adquira o grupo do socket.

Antes de um retorno de versão do Alpha, consulte a operação em andamento e aguarde a conclusão ou o retorno. Para voltar a uma versão sem executor, primeiro retire e confirme os objetos gerenciados no Console, depois pare e desabilite a unidade e retire a marca de habilitação. Preserve o registro de auditoria. Em instalações sem executor habilitado, a página segue em modo de consulta.
