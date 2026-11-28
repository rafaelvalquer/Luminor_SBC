# Banco de identidade da P4

Provisione um banco PostgreSQL dedicado para o plano administrativo e uma conta de migração com permissão para criar o schema. O banco de identidade é independente do registrant da sinalização.

No host de build com Go 1.24 ou compatível:

```bash
GOOS=linux GOARCH=amd64 CGO_ENABLED=0 go build -trimpath \
  -o luminor-admin-bootstrap ./apps/admin-bootstrap
```

Na VM Debian, aplique a migração pelo Goose usando um perfil PostgreSQL local previamente configurado. O exemplo usa um serviço libpq registrado no host e mantém a senha do banco fora da linha de comando:

```bash
goose -dir database/migrations postgres 'service=luminor_migrate' up
```

Para provisionar o primeiro administrador, use o mesmo serviço PostgreSQL, ou outro com permissão para inserir em `users` e `audit_events`:

```bash
read -rs bootstrap_password
printf '%s\n' "$bootstrap_password" |
  PGSERVICE=luminor_migrate ./luminor-admin-bootstrap --username admin
unset bootstrap_password
```

O comando recebe a senha pela entrada padrão e armazena um verificador Argon2id com salt aleatório. Use uma senha exclusiva de 15 a 256 bytes. A criação e o registro de auditoria usam a mesma transação e o comando recusa uma segunda criação depois que houver qualquer conta no banco.

Na validação futura, confirme que a migração cria os papéis admin, operator e viewer e que a primeira execução insere uma conta e um evento de auditoria. Repita a execução para verificar a recusa e confirme a integridade das linhas existentes. Em seguida, configure a [API administrativa](management-api.md) para usar o banco de identidade. [pgx 5.7.6](https://github.com/jackc/pgx/tree/v5.7.6)
