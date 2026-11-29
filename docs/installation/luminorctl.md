# luminorctl

Compile em um host de build com Go 1.24 ou compatível. Na raiz do monorepo:

```bash
GOOS=linux GOARCH=amd64 CGO_ENABLED=0 go build -trimpath \
  -ldflags '-X main.version=0.1.0-dev' -o luminorctl ./apps/luminorctl
```

Copie o binário para a VM Debian 13 que executa as [unidades do SBC](config-deb.md). Consulte o estado com:

```bash
./luminorctl version
./luminorctl status
./luminorctl --json health
./luminorctl sip status
./luminorctl media status
./luminorctl --json media sessions
```

`status` consulta as duas unidades no systemd. `health` também exige que elas estejam ativas e que o RTPengine responda ao ping NG em loopback. `media sessions` consulta até 64 identificadores e indica quando alcança esse limite. O código 0 indica execução bem-sucedida, 1 indica falha de consulta ou saúde, e 2 indica uso inválido.

Quando a bancada estiver disponível, verifique o código de saída e o JSON com as engines ativas, com uma unidade parada e com a porta NG indisponível. Em uma chamada, compare a lista de sessões antes, durante e depois do BYE.

## Configuração

Na VM Debian 13, salve somente o `access_token` da [API administrativa](management-api.md) em um arquivo de modo `0600`. Passe seu caminho por `LUMINOR_TOKEN_FILE` ou pela opção `--token-file` de cada comando. Use os IDs retornados pela API em lugar dos valores de exemplo.

```bash
export LUMINOR_TOKEN_FILE=/caminho/privado/token
./luminorctl config versions
./luminorctl --json config validate 12
./luminorctl config apply --restart 12
./luminorctl config deployment 7
./luminorctl config rollback --restart 11
```

`apply` e `rollback` registram uma solicitação. O executor no host aplica a solicitação em janela de manutenção. `--restart` concede autorização explícita de reinício do OpenSIPS. `deployment` consulta o estado pelo ID da operação. No Debian 13, confirme que um token de operador pode listar versões e recebe 403 ao solicitar publicação. Com um token de administrador, valide a revisão, registre a solicitação, execute o serviço local e confira a transição da operação.
