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

O compilador trata IPv4 privado, UDP e correspondência exata de números. Digest de saída, REGISTER, TLS, failover e gerenciamento pela API são etapas posteriores.
