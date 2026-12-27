# Trunks estáticos da P1

O perfil de laboratório usa o endereço e a porta de origem para identificar um trunk de entrada. Para cada trunk de entrada, somente números com rota explícita são encaminhados. O destino é reconstruído com o endereço estático e a porta do trunk de saída. As decisões ocorrem dentro do OpenSIPS.

Na bancada Debian 13, gere primeiro a configuração P0 para obter o RTPengine e o inventário da topologia. Compile o perfil P1 em um arquivo novo e use o resultado como `opensips.cfg` do launcher:

```bash
python3 lab/render-p0.py --uac 192.168.56.10 --sbc 192.168.56.20 --uas 192.168.56.30 \
  --out /tmp/luminor-p1
python3 engines/opensips/compile-trunks.py engines/opensips/templates/p1-trunks.example.json \
  --out /tmp/luminor-p1/opensips-p1.cfg
mv /tmp/luminor-p1/opensips-p1.cfg /tmp/luminor-p1/opensips.cfg
```

Execute o launcher do [laboratório P0](laboratorio-p0.md) com `--config-dir /tmp/luminor-p1` e uma pasta de logs nova. A rota 7000 usa o cenário existente. Para a rota 7001, use cópias dos cenários SIPp com o destino 7001 e execute o UAS em `192.168.56.31:5060`. Permita UDP entre esse participante e o SBC na rede privada.

Valide no PCAP que o INVITE para 7000 chega apenas a `192.168.56.30` e o INVITE para 7001 apenas a `192.168.56.31`. A origem com porta ou IP diferente recebe 403. Um número sem rota ou Request-URI de outro host recebe 404. Nos casos rejeitados, confirme que nenhuma perna de saída foi criada.

## Sondagem e correlação

Na VM Debian 13, repita as chamadas e as rejeições em namespaces isolados com `sudo env LUMINOR_LAB_P1_NUMBER=7000 bash lab/run-p0-isolated.sh pcma /var/tmp/luminor-p1-7000` e `sudo env LUMINOR_LAB_P1_NUMBER=7001 bash lab/run-p0-isolated.sh pcma /var/tmp/luminor-p1-7001`. Use diretórios novos.

### Limite de tentativas por trunk

Defina `"max_caps": 25` no objeto do trunk `inbound` para limitar suas tentativas de chamada por segundo. O valor deve ser um inteiro positivo. Trunks sem o campo operam sem limite individual. O compilador habilita o módulo `ratelimit` quando há limite por trunk ou global. O OpenSIPS mantém os contadores locais em uma janela aproximada de um segundo com slots de 100 ms.

A política conta INVITEs iniciais de trunks identificados e autenticados quando aplicável, com rota e perfil de mídia válidos. O TM reconhece retransmissões antes de debitar o contador. O excesso recebe 503 antes de criar a perna de saída ou reservar mídia. A tentativa recusada conta no seu próprio trunk. Chamadas estabelecidas e retries internos do B2BUA seguem o fluxo existente. [RATELIMIT do OpenSIPS 3.6](https://docs.opensips.org/manual/3-6/modules/ratelimit/) · [Transações TM](https://docs.opensips.org/manual/3-6/modules/tm/)

### Limite global de tentativas

Use `"global_max_caps": 100` na raiz do perfil. O valor é opcional e aceita inteiros de 1 a 2147483647. O contador é compartilhado pelos workers e pelos trunks desta instância OpenSIPS. O excesso recebe `503 Global Call Rate Exceeded` antes de reservar sessão ou oferecer mídia.

Quando os limites coexistem, o compilador verifica o CAPS do trunk, do grupo de rotas selecionado, da direção e da instância, nessa ordem. Uma tentativa admitida por um contador permanece nele mesmo se um limite posterior recusar a chamada. A janela global também conta tentativas que depois encontram a quota de sessões cheia. A janela mede tentativas únicas em ingresso, inclusive quando o estabelecimento falha, e o B2BUA pode usar alternativas dentro da tentativa já admitida.

### Limite de tentativas por grupo de rotas

Defina `"max_caps": 25` no objeto do grupo dentro de `route_groups`. O valor opcional aceita inteiros de 1 a 2147483647. Todos os trunks de ingresso que selecionam o mesmo grupo compartilham uma janela local no OpenSIPS. Cada grupo tem sua própria janela. As rotas que apontam diretamente para um trunk seguem os demais limites aplicáveis.

O excesso gera `503 Route Group Call Rate Exceeded` antes da reserva de sessão, da oferta de mídia e do INVITE de saída. Um retry do B2BUA para outro membro continua dentro da tentativa aprovada. A simulação informa o `max_caps` configurado para o grupo selecionado.

### Limite de sessões simultâneas por grupo de rotas

Defina `"max_sessions": 50` no objeto do grupo dentro de `route_groups`. O limite é opcional e aceita inteiros de 1 a 2147483647. A simulação mostra a quota do grupo selecionado. Os trunks que usam o mesmo grupo compartilham as vagas, e uma rota direta segue as quotas aplicáveis ao seu ingresso.

O módulo `b2b_logic.so` Luminor lab23 ou posterior reserva, em uma única operação, as vagas exigidas pelo trunk de ingresso, pelo IP Group e pelo grupo de rotas. Se algum contador estiver cheio, o SBC responde 503 com o motivo da quota atingida e mantém todos os contadores intactos. Uma chamada usa uma vaga por quota aplicável, incluindo durante um retry dentro do grupo. A quota é local à instância do OpenSIPS.

### Limites por direção da chamada

Use `direction_limits` na raiz do perfil. As chaves são `inbound` e `outbound`. Configure `max_caps`, `max_sessions` ou ambos por direção, com inteiros de 1 a 2147483647. Quando houver um limite por direção, cada rota deve declarar `"call_direction": "inbound"` ou `"call_direction": "outbound"`. A rota classifica o sentido comercial da chamada. Os campos de direção de trunk continuam a identificar a perna de ingresso ou de egresso. Uma direção sem limites próprios segue os demais limites aplicáveis. A simulação mostra a direção da rota selecionada.

O excesso recebe `503 Direction Call Rate Exceeded` ou `503 Direction Session Capacity Unavailable`, conforme o limite atingido. A quota de sessões usa o módulo Luminor lab24 ou posterior e integra a mesma reserva atômica do trunk, do IP Group e do grupo de rotas. A direção escolhida na admissão continua válida durante retry.

### Limite de sessões simultâneas por trunk

Defina `"max_sessions": 50` no trunk `inbound` para reservar uma vaga por chamada pendente ou estabelecida. O valor deve ser um inteiro positivo. Cada trunk configurado tem seu próprio contador. Um INVITE que excede a quota recebe 503 antes de reservar mídia ou abrir a perna de saída. A vaga acompanha a sessão B2BUA durante failover. O limite de tentativas `max_caps` pode ser usado junto.

A opção exige o módulo `b2b_logic.so` Luminor com o patch de reserva e a operação local `db_mode=0`. O compilador usa esse modo. A quota é local a uma instância OpenSIPS e depende da vida da sessão B2BUA. O limite global do RTPengine continua aplicável de forma independente. [Implementação e evidência](lightsail-lab18.md#sessões-simultâneas-por-trunk)

### Limite compartilhado por IP Group

No perfil, indique os IDs dos trunks de ingresso que compartilham a quota.

```json
{
  "ip_groups": {
    "site_a": {
      "members": ["pbx", "pbx_secondary"],
      "max_sessions": 80
    }
  }
}
```

Cada trunk pode pertencer a um grupo de admissão. O grupo usa os trunks que já passaram pela identificação na rota de ingresso. O limite individual `max_sessions` continua opcional. Quando ambos estão presentes, o B2BUA reserva as duas vagas juntas. Uma recusa mantém os dois contadores intactos e informa no 503 qual limite foi atingido. A configuração requer o módulo Luminor que aceita a reserva de duas quotas. [Evidências da Lightsail](lightsail-lab18.md#quota-de-sessões-por-ip-group)

### Evidência de trunks UDP em 29/11/2026

As duas chamadas completaram INVITE, ACK e BYE com Call-IDs distintos por perna. A captura mostrou um INVITE de saída para `192.168.56.30:5060` na discagem 7000 e outro para `192.168.56.31:5060` na discagem 7001. Ambos os testes receberam 200 pacotes PCMA por ponta sem lacunas ou duplicatas e confirmaram os dois tons em 20/20 janelas. A origem `192.168.56.40` recebeu 403 e o número 7999 recebeu 404, sem INVITE de saída nas capturas negativas. Artefatos em `/var/tmp/luminor-p1.o4zv9M`.

| Captura | SHA-256 |
| --- | --- |
| `7000/call.pcap` | `b0b8915252785aef070487f4229865f2d10705611d5f747e893c4b3a6c74d6c7` |
| `7001/call.pcap` | `a3452d87497c014e596acac727abcad099b1cf690e99466a6a84e2422c3f5442` |

### Verificações pendentes

- Envie `OPTIONS` fora de diálogo a partir do IP e da porta do trunk de entrada. Para o IP do SBC, espere 200 local e nenhum encaminhamento. A origem divergente recebe 403 e o destino de outro host recebe 404.
- Repita um INVITE autorizado com `Max-Forwards: 0`. Espere 483 e nenhuma perna de saída. O perfil verifica o valor antes da criação do diálogo e deixa o decremento normal para o B2BUA.
- Compare os INVITEs de uma chamada bem-sucedida. O INVITE gerado tem Call-ID próprio e o header `X-Luminor-Inbound-Call-ID` deve carregar o Call-ID de entrada. Essa exposição é para a bancada privada. O mecanismo de correlação de produção ainda deve usar um identificador opaco.

Referências do OpenSIPS 3.6: [MAXFWD](https://docs.opensips.org/manual/3-6/modules/maxfwd/) e [B2B Logic](https://docs.opensips.org/manual/3-6/modules/b2b_logic/).

## Digest nos trunks de entrada

Para exigir Digest além da identificação por IP e porta, acrescente ao trunk de entrada:

```json
"digest": {
  "username": "pbx",
  "realm": "luminor-p1.lab",
  "secret_env": "LUMINOR_SIP_PBX_PASSWORD"
}
```

No SBC, forneça uma senha exclusiva da bancada no ambiente do launcher. Em Bash, use `read -rs LUMINOR_SIP_PBX_PASSWORD` seguido de `export LUMINOR_SIP_PBX_PASSWORD`. Configure a mesma senha no cliente SIP com Digest RFC 8760 e algoritmo SHA-256. O compilador grava somente o nome da variável. Trunks sem o campo `digest` continuam usando IP e porta.

Na VM, verifique 407 com desafio SHA-256 para a primeira tentativa, sem INVITE de saída. Repita com a senha correta e confirme que só então a perna de saída é criada e que o INVITE gerado não carrega `Proxy-Authorization`. Repita com senha incorreta e verifique ausência de perna de saída. Sem a variável configurada, espere 503. Use um cliente de teste com SHA-256 disponível. [Módulo AUTH do OpenSIPS 3.6](https://docs.opensips.org/manual/3-6/modules/auth/) · [Variáveis do módulo CFGUTILS](https://docs.opensips.org/manual/3-6/modules/cfgutils/)

## REGISTER de saída no laboratório

A opção `--register` ativa o módulo nativo `uac_registrant` e usa PostgreSQL local apenas para carregar os registros. Use um banco dedicado chamado `luminor_registrant`. Aplique, uma vez e nessa ordem, os arquivos `standard-create.sql` e `registrant-create.sql` fornecidos pela **mesma versão 3.6 do OpenSIPS instalada**. Conceda à função PostgreSQL `luminor_registrant` leitura das tabelas `version` e `registrant`. Use outra função para provisionar os registros. Mantenha PostgreSQL em loopback para esta bancada.

Exporte `LUMINOR_REG_REGISTRAR` com a URI do registrador privado, `LUMINOR_REG_AOR` com o endereço de registro, `LUMINOR_REG_CONTACT` com o contato no SBC, `LUMINOR_REG_USERNAME` com o usuário e `LUMINOR_REG_EXPIRY` com o intervalo em segundos, entre 60 e 3600. Forneça `LUMINOR_REG_PASSWORD` por entrada protegida e limpe a variável após a carga. A senha fica armazenada no banco do laboratório, portanto restrinja também acesso a backups e logs SQL.

```bash
read -rs LUMINOR_REG_PASSWORD
export LUMINOR_REG_PASSWORD
psql -X -d luminor_registrant -f engines/opensips/upsert-registrant.sql
unset LUMINOR_REG_PASSWORD
python3 engines/opensips/compile-trunks.py engines/opensips/templates/p1-trunks.example.json \
  --register --out /tmp/luminor-p1/opensips-registrant.cfg
```

Use um arquivo de senha libpq com permissão 0600 para a função de leitura do OpenSIPS, via `PGPASSFILE`, e utilize o arquivo gerado como `opensips.cfg` no launcher. Nesta variante, o PostgreSQL precisa estar acessível na inicialização. Verifique no PCAP o REGISTER inicial, o desafio do registrador, a nova tentativa autenticada, a resposta 200 e uma renovação antes de expirar. Em uma execução separada, valide a resposta a uma senha inválida com um registrador isolado. [Módulo UAC Registrant](https://docs.opensips.org/manual/3-6/modules/uac_registrant/) · [Schema PostgreSQL do módulo](https://github.com/OpenSIPS/opensips/blob/3.6/scripts/postgres/registrant-create.sql)

## SIP sobre TCP

O campo opcional `transport` de cada trunk aceita `udp` ou `tcp`. Para a variante TCP, adicione `"transport": "tcp"` ao trunk de entrada e aos dois trunks de saída do perfil de exemplo. A porta do trunk de saída é a porta de destino. No ingresso TCP, o OpenSIPS verifica o IP e o transporte do socket, pois a porta de origem da conexão do cliente pode ser efêmera. Para UDP, a porta de origem continua obrigatória.

Compile o perfil e inicie o launcher pelo procedimento anterior. Use os cenários PCMA com `-t t1` nas duas execuções SIPp, permita TCP 5060 entre os participantes e preserve as portas UDP de RTP. No SBC, acrescente `tcp port 5060` ao filtro de captura SIP. Verifique as duas pernas em TCP, os dois Call-IDs e a mídia UDP. A tentativa por UDP no perfil exclusivamente TCP não deve abrir uma perna de saída. Para repetir o caso REGISTER, mantenha pelo menos um trunk UDP no perfil. [Módulo PROTO_TCP](https://docs.opensips.org/manual/3-6/modules/proto_tcp/) · [Variáveis de socket](https://docs.opensips.org/manual/3-6/script-corevar/)

### IPv4 anunciado para SIP

Use `listener` para o IPv4 atribuído ao SBC e `advertised_ip` para o IPv4 anunciado em Contact e Via. O compilador mantém os sockets no `listener` e anuncia a porta do transporte, 5060 para UDP/TCP ou 5061 para TLS. O domínio do INVITE e do OPTIONS inicial pode ser um dos dois IPv4 configurados. O endereço anunciado precisa ser distinto dos IPs dos trunks.

Em NAT, configure a tradução externa para entregar a porta anunciada ao bind correspondente. A mídia segue a configuração do RTPengine. O SIP Ladder usa o IPv4 registrado pelo tracer da geração ativa, de modo que o endereço dos eventos HEP acompanha o anúncio da revisão publicada. [Prova de NAT e Ladder](../installation/v0.1.0-qualification-report.md#ip-anunciado-e-sip-ladder-através-de-nat)

## SIP sobre TLS mútuo

Para a variante TLS, use `"transport": "tls"` nas duas pontas de cada rota. A porta de sinalização do SBC é TCP 5061. Configure os trunks de saída com a porta TLS efetiva do endpoint e acrescente ao perfil:

```json
"tls": {
  "certificate": "/etc/luminor-lab/tls/sbc.pem",
  "private_key": "/etc/luminor-lab/tls/sbc-key.pem",
  "ingress_ca": "/etc/luminor-lab/tls/ingress-ca.pem",
  "egress_ca": "/etc/luminor-lab/tls/egress-ca.pem"
}
```

Disponibilize os módulos `tls_openssl`, `tls_mgm` e `proto_tls` da instalação OpenSIPS 3.6. Use certificados da bancada e restrinja a leitura da chave ao usuário do launcher. O certificado do SBC precisa ser apropriado tanto para servidor como para cliente TLS. A CA de ingresso deve emitir somente para os clientes previstos, e a CA de egresso somente para os destinos da bancada. O perfil valida a cadeia de certificados, exige certificado de cliente no ingresso e restringe o egresso aos sockets dos trunks configurados. Essa política de CA privada e endereços fixos ainda precisa de verificação de identidade por nome para implantação com operadoras públicas.

No Debian 13, execute o launcher e confirme TLS 1.2 ou 1.3 com um cliente que valide o certificado do SBC e apresente seu próprio certificado. Use endpoints SIP com verificação de pares configurada para os dois sentidos. Realize uma chamada PCMA e confirme a sinalização nos logs dos endpoints e o áudio nas capturas RTP. Na bancada isolada, repita o handshake sem certificado de cliente, com CA não confiável e com destino TLS cujo certificado não pertence à CA de egresso. Cada variante inválida deve falhar sem completar a chamada. [TLS_MGM](https://docs.opensips.org/manual/3-6/modules/tls_mgm/) · [PROTO_TLS](https://docs.opensips.org/manual/3-6/modules/proto_tls/)

O compilador trata IPv4 privado, UDP, TCP ou TLS e correspondência exata de números. Digest em INVITE de saída, interconexão entre transportes, failover e gerenciamento pela API são etapas posteriores.

## Evidências de OPTIONS, correlação e TCP

No Debian 13.7, em namespace isolado, OPTIONS autorizado retornou 200, origem não autorizada retornou 403, destino incorreto retornou 404 e INVITE com Max-Forwards zero retornou 483. A captura do INVITE de saída mostrou Call-ID próprio e X-Luminor-Inbound-Call-ID igual ao Call-ID de entrada. Arquivos brutos em /var/tmp/luminor-p1-guards.zrorz8/run.

Na variante TCP, as duas pernas de sinalização foram confirmadas por TShark. A mídia UDP PCMA teve 200 pacotes por ponta, sem lacunas, com 880 Hz e 440 Hz confirmados em 20/20 janelas. Arquivos brutos em /var/tmp/luminor-p1-tcp.BItEeO/run. Para reproduzir, acrescente LUMINOR_LAB_P1_TRANSPORT=tcp à chamada do runner.

## Evidência parcial de TLS mútuo

O OpenSIPS abriu TCP 5061 no namespace isolado. Um cliente que validou o certificado do SBC e apresentou certificado próprio negociou TLS 1.3 e recebeu SIP 200 ao OPTIONS. Sem certificado de cliente, o servidor retornou o alerta TLS de certificado obrigatório. A primeira emissão da CA foi recusada pelo cliente por falta de keyUsage. Após corrigir os certificados efêmeros, ambos os casos passaram. Os logs estão em /var/tmp/luminor-p1-tls.ma5hVS. A chamada PCMA sobre TLS, a validação de egresso e o caso de CA não confiável ficam pendentes.

### Retorno pelo fluxo TLS de um PBX atrás de NAT

Para um PBX conectado diretamente ao SBC por TLS mútuo, acrescente `"reuse_tls_flow": true` ao trunk `inbound`. Use como `address` o IP observado pelo SBC após a tradução. O compilador aceita a opção apenas em trunks TLS de ingresso. Ela exige os módulos OpenSIPS com `b2b_pin_tls_flow()` e INVITEs de ingresso sem `Record-Route`.

O PBX mantém a conexão TLS aberta durante o diálogo. O SBC envia os pedidos destinados a esse diálogo pelo identificador da conexão autenticada, mesmo quando o Contact contém o endereço privado do PBX. Uma conexão nova forma outro fluxo. O vínculo fica em memória durante a vida do diálogo local. [Evidências da P2](media-p2.md#oferta-do-tronco-para-pbx-atrás-de-nat)

## Evidência de Digest SHA-256

No Debian 13.7 com OpenSIPS 3.6.10-1, o INVITE sem credencial e a tentativa com senha incorreta receberam 407 com desafio SHA-256 e sem tráfego no trunk de saída. Com a credencial correta, o INVITE chegou ao trunk previsto sem Proxy-Authorization. Ao reiniciar as engines com a variável de ambiente ausente, o INVITE recebeu 503 sem encaminhamento. Os resultados, a configuração e os logs estão em /var/tmp/luminor-p1-digest.q4gEE6. A execução usou senha efêmera e a evidência textual omite credenciais.

Para reproduzir, configure o perfil Digest descrito acima e inicie o launcher no namespace isolado com os IPs padrão. Dentro do mesmo namespace, execute `python3 lab/sipp/check-p1-digest.py` com a mesma variável de ambiente. Reinicie o launcher sem a variável e execute o verificador com `--secret-missing`. Deixe a porta 5060 do destino livre para o verificador receber o INVITE.

## Evidência de REGISTER e renovação

No OpenSIPS 3.6.10-1, o intervalo padrão de 100 segundos impediu carregar o registrante com expiração de 60 segundos. A opção de compilação --register agora define o intervalo de 10 segundos. Após a correção, o registrador isolado respondeu 401 ao REGISTER inicial em ambos os testes. A credencial incorreta recebeu 403. A válida recebeu 200 e foi aceita novamente 59,48 segundos depois, antes da expiração anunciada de 60 segundos. O verificador conferiu o Digest MD5 de interoperabilidade do registrador sem imprimir a credencial. O Digest dos INVITEs de ingresso continua em SHA-256.

Os logs brutos estão em /var/tmp/luminor-p1-register.D0Blrf. O PostgreSQL temporário encerrou ao fim do cenário. Para reproduzir no Debian 13, instale postgresql-17, opensips-postgres-module e opensips-postgres-dbschema da versão correspondente do OpenSIPS. Em um checkout confiável, execute `sudo bash lab/run-p1-register-isolated.sh /var/tmp/luminor-p1-register-novo`. O runner usa namespace sem interface externa e cluster exclusivo de teste.

Na variante de chamada TLS, as tentativas nativa e TLS 1.2 do SIPp falharam no envio antes do primeiro INVITE com SSL_ERROR_WANT_READ. Os logs estão em /var/tmp/luminor-p1-tls-call.QtjsBN e /var/tmp/luminor-p1-tls-call.GrI1wg. O OPTIONS autenticado observado anteriormente permanece válido. A chamada completa e a validação de egresso continuam em aberto.

## Chamada mTLS e validação de certificados nas duas direções

O runner `sudo bash lab/run-p1-tls-isolated.sh /var/tmp/p1-tls-valid` cria certificados efêmeros e completa INVITE, ACK e BYE com dois diálogos SIPp. Um adaptador Python local verifica as cadeias e termina TLS nas pontas do laboratório. As duas conexões com o OpenSIPS negociaram TLS 1.3. Cada ponta recebeu 200 pacotes PCMA sem lacunas ou duplicatas, com 4,00 segundos e o tom esperado nas 20 janelas analisadas. Após o BYE, a lista do RTPengine ficou vazia.

O runner também confirma recusa de cliente sem certificado e de cliente com certificado fora da CA. Com `sudo bash lab/run-p1-tls-isolated.sh /var/tmp/p1-tls-invalid invalid-egress`, o OpenSIPS recusou o certificado autoassinado do destino, com erro de verificação no log e sem entrega de INVITE ao UAS. Os adaptadores e os endpoints SIPp ficam no mesmo namespace sem interface externa.

| Captura em /var/tmp/luminor-p1-mtls.QIdDW1 | SHA-256 |
| --- | --- |
| valid/call.pcap | ee4b0b745d4378094adb36f94dd7af9bbd7155921e637c021f760dbb7d485953 |
| invalid-egress/call.pcap | 7e2ee1a054e793d6fc584872457c16b05a276651cf09a679e61dba96c939e933 |
