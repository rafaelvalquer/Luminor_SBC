# API de diagnóstico

Compile em um host de build com Go 1.24 ou compatível:

```bash
GOOS=linux GOARCH=amd64 CGO_ENABLED=0 go build -trimpath \
  -o luminor-management-api ./apps/management-api
```

Na VM Debian 13, instale o binário em `/opt/luminor/sbc/bin/luminor-management-api` e use a unidade `infrastructure/systemd/luminor-sbc-api.service`. Prepare o [Node Agent](node-agent.md) e o grupo `luminor-control`. A API escuta somente em `127.0.0.1:8080`.

Prepare o [banco de identidade](identity-postgresql.md) e o primeiro administrador. Grave a configuração de conexão da função PostgreSQL da API em `/etc/luminor/sbc/api-db-url`, com permissão 0600 e acesso restrito a root. O systemd entrega o valor ao processo por `LoadCredential`. Para execução manual, informe `-db-url-file`. A credencial de operação anterior deixa de ser aceita.

Use uma função PostgreSQL separada da função de migração. Ela precisa de `CONNECT` no banco, `USAGE` no schema `luminor`, `SELECT` em `users`, `roles`, `role_permissions` e `sessions`, `INSERT` em `sessions` e `audit_events`, `INSERT (username, password_hash, role_name)` em `users` e `UPDATE (revoked_at)` em `sessions`.

Envie `{"username":"admin","password":"..."}` em `POST /api/v1/auth/login` usando um cliente que leia a senha por entrada protegida. O retorno inclui `access_token` e `expires_at`. Use o token em `Authorization: Bearer`. A sessão expira em oito horas, armazena no PostgreSQL somente o hash do token e pode ser revogada por `POST /api/v1/auth/logout`. O login limita a taxa e a quantidade de verificações Argon2 concorrentes no processo.

`GET /api/v1/system/status` e `GET /api/v1/system/health` exigem `system:read`. `GET /api/v1/media/sessions` exige `media:read`. O papel viewer tem acesso apenas aos endpoints de sistema. Um token ausente, inválido, expirado ou revogado recebe 401. Um usuário autenticado sem a permissão recebe 403. A API consulta o Node Agent pelo socket Unix e responde 503 quando ele estiver indisponível.

Com um token de administrador, `GET /api/v1/roles` lista papéis e permissões. `GET /api/v1/users?limit=25` lista usuários sem verificadores de senha. Se houver `next_after` na resposta, informe o valor no parâmetro `after` da próxima consulta. `POST /api/v1/users` recebe um objeto com `username`, `role` e `password`. A senha é enviada pela mesma via protegida do login. O retorno 201 identifica o usuário criado e 409 indica nome duplicado. A criação é gravada junto com o evento de auditoria. As três operações exigem `users:manage`.

Valide o login, a revogação, a criação de usuários, os papéis e os códigos HTTP na VM. A integração com MFA, a edição de contas e a interface web ainda estão pendentes. [Chi Router 5.5.0](https://github.com/go-chi/chi/releases/tag/v5.5.0)
