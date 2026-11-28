# Node Agent local

O Node Agent consulta somente as unidades do OpenSIPS e do RTPengine e o controle NG local. Ele oferece `GET /v1/health` e `GET /v1/media/sessions` por HTTP sobre socket Unix. A saúde retorna 200 quando as duas unidades estão ativas e o RTPengine responde, ou 503 quando essas condições falham.

No host de build com Go 1.24 ou compatível, gere o binário:

```bash
GOOS=linux GOARCH=amd64 CGO_ENABLED=0 go build -trimpath \
  -o luminor-node-agent ./apps/node-agent
```

Na VM Debian 13, provisione o usuário de sistema `luminor-agent` e o grupo `luminor-control`. Instale o binário em `/opt/luminor/sbc/bin/luminor-node-agent` e a unidade `infrastructure/systemd/luminor-sbc-agent.service` no systemd. A unidade cria `/run/luminor-sbc-agent` com permissão 0750. O agente abre o socket com modo 0660. Conceda acesso ao grupo somente às contas que devem consultar o estado operacional.

Durante a validação na bancada, inicie as engines e o agente e consulte com uma conta autorizada:

```bash
curl -i --unix-socket /run/luminor-sbc-agent/control.sock http://localhost/v1/health
curl --unix-socket /run/luminor-sbc-agent/control.sock http://localhost/v1/media/sessions
```

Repita a consulta de saúde com uma engine indisponível e verifique 503. Confirme que um usuário sem acesso ao grupo não consegue abrir o socket. O agente opera apenas com leitura nesta etapa. A API administrativa e as ações privilegiadas continuam pendentes.
