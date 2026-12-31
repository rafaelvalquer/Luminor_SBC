# Primeiro acesso web e suporte SSH

## Primeiro acesso web

Em uma instalação nova, configure o IP privado da interface de gestão em `LUMINOR_ALPHA_MANAGEMENT_ADDRESS` e a estação de ativação em `LUMINOR_ALPHA_ACTIVATION_SOURCE`. Com os dois valores, o instalador abre `https://IP_DO_SBC:8080` na rede de gestão. Distribua a confiança do certificado HTTPS à estação de ativação antes de digitar as credenciais. O acesso inicial usa `admin`, `luminor` e o código individual gerado no SBC. Entregue esse código por um canal distinto, somente ao responsável pela ativação.

O painel solicita a troca de senha antes de liberar a configuração. A API aplica o mesmo limite. Depois da troca, o cliente usa a senha nova. A rotina legada sem os parâmetros de exposição mantém o acesso local com senha aleatória, inclusive para usos de bancada. Consulte o [manual de instalação](unified-debian13.md).

## Pré-requisitos do suporte SSH

- Autoridade X.509 dedicada ao suporte da Luminor. Entregue somente a parte pública ao SBC e ao instalador Windows. A autoridade deve emitir certificados individuais P-256 com `digitalSignature` e `clientAuth`, validade de até sete dias e folha DER de até 690 bytes. Mantenha a associação entre a pessoa, o certificado emitido e sua impressão digital SHA-256.
- Windows com .NET Framework 4.8. Provisione no repositório pessoal do técnico um certificado de suporte vinculado a chave P-256 não exportável em TPM ou smart card. A autoridade da Luminor deve validar a identidade e registrar o provisionamento. Configure o provedor e o PIN para exigir confirmação de uso conforme o equipamento homologado.
- IP de gestão ou VPN autorizada para a porta 22, console de recuperação disponível e impressão digital Ed25519 do host confirmada por canal confiável. O portal e a ferramenta exibem o SHA-256 em hexadecimal dos bytes da chave pública SSH para conferência com o inventário da Luminor.

## Preparar o Debian

1. Em ambiente Debian 13 com Go do projeto, toolchain C e `libpam0g-dev`, execute `bash installer/support-ssh/build-debian.sh DIRETORIO_DE_SAIDA`. Confira o `SHA256SUMS` produzido.
2. Instale `luminor-support-ssh` e `pam_luminor_support.so` em `/usr/local/libexec` e `luminor-support-sshd` em `/etc/pam.d`, como root, sem permissão de escrita para outros usuários. Registre a autoridade pública em `/etc/luminor/support-ssh/authority.pem` e uma lista `revoked` inicialmente vazia no mesmo diretório, com controle de escrita exclusivo de root. Preserve a chave de host Ed25519 gerada individualmente pelo OpenSSH.
3. Faça backup da configuração do SSH e valide o acesso de recuperação por console. Adapte `sshd_config.example` à rede de gestão. Incorpore-o à configuração efetiva do OpenSSH, com `UsePAM yes` global. Verifique a posição das regras e das inclusões existentes antes de ativar. Mantenha `LoginGraceTime` compatível com os 90 segundos do desafio.
4. Execute `sshd -t` e confira `sshd -T -C user=root,host=SBC,addr=IP_DO_TECNICO,laddr=IP_DE_GESTAO,lport=22`. Para root na origem autorizada, confirme serviço PAM dedicado e `keyboard-interactive:pam` como método obrigatório. Repita com origem não autorizada, IPv6 quando aplicável e com um usuário de operação existente. Fora da origem autorizada, root deve ficar desabilitado, e os métodos dos demais usuários devem permanecer conforme o contrato do ambiente.
5. Faça a primeira ativação somente após o ensaio integrado em bancada. Mantenha a sessão administrativa atual e o console enquanto testa uma segunda sessão. Em caso de falha, restaure a configuração validada pelo console, rode `sshd -t` e recarregue o serviço antes de encerrar a sessão existente.

## Compilar e operar a ferramenta Windows

A partir de Windows, execute `apps/support-windows/build.ps1` com `-AuthorityCertificate`, `-SigningThumbprint` e `-TimestampUrl` corporativos. O empacotamento de distribuição usa Inno Setup licenciado para uso comercial e SignTool do Windows SDK. O script verifica a assinatura do instalador em `apps/support-windows/dist`. O modo `-CompileOnly` produz somente o aplicativo de bancada, sem atestar autoria ou preparar o instalador.

Após o provisionamento, o técnico acessa `ssh root@IP_DE_GESTAO` com verificação de host ativa. Copia a linha inteira iniciada por `LSC1.`, confere o equipamento e gera a contrachave. Cola a linha `LSR1.` na mesma sessão. Os seis dígitos funcionam como referência visual. A resposta pode ser gerada inteiramente offline no notebook, desde que ele alcance o SBC pela rede local. O SBC registra a impressão digital do certificado usado. Preserve a hora correta no SBC mesmo durante isolamento.

Para revogar uma credencial, distribua sua impressão digital SHA-256 hexadecimal sem separadores ao arquivo `revoked` em cada SBC, com substituição atômica, e retire as permissões online do operador. Em equipamento isolado sem acesso à atualização, a credencial deixa de ser válida ao expirar. Não distribua a chave privada da autoridade, chaves de técnicos ou chaves de assinatura de código no pacote.

## Portal e assinador

O portal e a função Netlify estão em `apps/support-portal`. O serviço de assinatura está em `apps/support-signer` e deve ficar atrás de um proxy HTTPS que aceite apenas o tráfego autorizado para o gateway. O portal usa Netlify Identity com registro por convite. A função verifica a conta confirmada e o papel atual `luminor-support`. A conta do proprietário recebe `luminor-owner` e `luminor-support` separadamente, e o proprietário define sua senha no convite. A função emite uma asserção EdDSA de até 30 segundos vinculada ao usuário e à operação. O gateway verifica a asserção e o cadastro individual. A chave que assina contrachaves fica no KMS.

Configure o gateway por arquivo indicado em `SUPPORT_SIGNER_CONFIG` e use `SUPPORT_GATEWAY_TOKEN` com entropia alta como autenticação entre os serviços. O portal deve usar o mesmo token na configuração privada de Functions. Configure `portalOrigin`, `identityBridgeKey` (chave pública Ed25519 no formato SPKI PEM), `region`, `authority` e `operators`. No Netlify, providencie a correspondente `SUPPORT_BRIDGE_PRIVATE_KEY` no formato PKCS#8 PEM. A autenticação da equipe utiliza conta individual e senha. Em `operators`, associe o UUID do Netlify Identity de cada técnico a `key` (ARN da chave KMS P-256 individual), `certificate` (arquivo da folha correspondente) e `fingerprint` (SHA-256 hexadecimal da folha).

O gateway usa a identidade AWS do serviço com acesso restrito a `kms:Sign` para as chaves cadastradas e leitura da versão do instalador em S3. Configure `artifact` com `bucket`, `key`, `version`, `sha256` e a `origin` HTTPS do bucket. O bucket deve bloquear acesso público. Sirva apenas o instalador que passou na verificação Authenticode e registre seu hash antes de habilitar o download. Antes de associar uma credencial ao operador, execute `luminor-support-ssh check-credential authority.pem certificado.pem` para validar finalidade, prazo, assinatura da autoridade e tamanho. Use a impressão digital retornada no mapa do gateway. Renove certificados individuais antes do vencimento.

## Critérios de liberação

Valide instalação nova e atualização do painel, troca obrigatória pela API, login válido e recuperação por console. Para SSH, faça um ensaio entre notebook e SBC sem internet e confirme que resposta expirada, reutilizada em novo desafio, revogada ou pertencente a outro SBC é recusada. Confirme também o acesso de um operador autorizado pelo portal real, a recusa de usuários fora da equipe e a assinatura do instalador. Registre quais componentes passaram pelo laboratório e quais dependem de infraestrutura ou credenciais de produção.


## Evidência de integração local

- O bundle Debian de bancada de `d23479cb` instalou com systemd em VM Debian 13. A prova confirmou HTTPS na porta 8080, recusa da origem incorreta, troca obrigatória, revogação da sessão inicial e acesso válido após o reinício da API.
- PostgreSQL 17.12 isolado confirmou migração aditiva, limite da sessão inicial, concorrência de troca, recusa da sessão inicial pela consulta de autorização anterior e restauração da senha trocada. A API real passou também em HTTPS na rede isolada com recusa da origem incorreta e liberação do painel após a troca. Os oito casos de sessão reportaram sucesso no Chrome antes de o executor ficar retido no encerramento do servidor Vite.
- OpenSSH Debian 13 aceitou `keyboard-interactive:pam` como root na origem de gestão dentro de namespace sem enlace externo. A mesma resposta foi recusada em nova sessão, e root foi recusado em outra origem. O ensaio usou certificados temporários e confirmou `id -u` igual a `0` no acesso permitido.
- O aplicativo Windows compilou com o .NET Framework. A instalação e a desinstalação de bancada passaram com uma CA efêmera e um pacote sem assinatura. Um teste usou a mesma lógica do aplicativo com uma chave individual não exportável no TPM do Windows e assinou o desafio real do OpenSSH na rede isolada. O acesso autorizado abriu uma sessão root e os controles recusaram resposta reutilizada e origem fora da gestão. O teste removeu a chave temporária. A emissão das credenciais da equipe e a distribuição Authenticode aguardam o provisionamento de produção.
- As suítes Node exercitaram a validação da identidade por convite, o papel atual, a restrição de origem, o vínculo da asserção à operação, o formato da contrachave e a emissão de links. A validação de emissão online depende das credenciais da equipe, do gateway KMS e do armazenamento privado.
