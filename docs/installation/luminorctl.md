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

Quando a bancada estiver disponível, verifique o código de saída e o JSON com as engines ativas, com uma unidade parada e com a porta NG indisponível. Em uma chamada, compare a lista de sessões antes, durante e depois do BYE. Os demais comandos da CLI seguem no backlog.
