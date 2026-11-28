# API de diagnóstico

Compile em um host de build com Go 1.24 ou compatível:

```bash
GOOS=linux GOARCH=amd64 CGO_ENABLED=0 go build -trimpath \
  -o luminor-management-api ./apps/management-api
```

Na VM Debian 13, instale o binário em `/opt/luminor/sbc/bin/luminor-management-api` e use a unidade `infrastructure/systemd/luminor-sbc-api.service`. Prepare o [Node Agent](node-agent.md) e o grupo `luminor-control`. A API escuta somente em `127.0.0.1:8080`.

Crie um token exclusivo da bancada em `/etc/luminor/sbc/api-token`, com acesso restrito a root. O serviço systemd o entrega ao processo por `LoadCredential`. Gere 32 bytes aleatórios e codifique em base64url sem preenchimento:

```bash
sudo bash -o pipefail -c 'umask 077; set -C; openssl rand -base64 32 | tr "+/" "-_" | tr -d "=" > /etc/luminor/sbc/api-token'
```

Envie o valor no header `Authorization: Bearer`. A API consulta somente o socket Unix do Node Agent. A operação `GET /api/v1/system/status` retorna o diagnóstico disponível, mesmo quando uma engine está inativa. `GET /api/v1/system/health` retorna 503 nesse caso. `GET /api/v1/media/sessions` retorna somente as sessões de mídia observadas pelo RTPengine. Sem token válido, as três operações retornam 401.

Na validação, consulte as operações com token válido, inválido e ausente. Derrube o agente em uma VM isolada e confirme 503, depois reative-o e confira a recuperação. O token é uma credencial operacional desta etapa. A autenticação por usuário e RBAC continuam pendentes. [Chi Router 5.5.0](https://github.com/go-chi/chi/releases/tag/v5.5.0)
