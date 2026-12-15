# Integração controlada e rollback

Baseline `23607c93ea07e87cc304cb52302a78a7d91e04ad`. Comparação em 14/12/2026 com `origin/main` e `origin/feature/luminor-sbc-v0.1` em `678c8bce2b833f584f7d6ac390ab3dcd293d2fbf`. As branches avançaram em telemetria CDR e journal de roteamento sem sobreposição em `apps/luminorctl` ou neste diretório. Revalide os clientes perante as APIs após escolher o commit de integração.

## Candidato

Use Go 1.26.12 e confira o arquivo [SHA256SUMS](artifacts/SHA256SUMS). Na raiz do monorepo, a compilação reproduzível usa:

```bash
CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -buildvcs=false \
  -ldflags '-s -w -X main.version=0.1.0-cli-v2' \
  -o luminorctl-linux-amd64 ./apps/luminorctl
```

Para o instalador oficial, mantenha `/opt/luminor/sbc/bin/luminorctl`, escolha a versão da distribuição via linker e valide os arquivos da nova release com o manifesto do pacote. As dependências de execução das consultas locais incluem systemd, iproute2, coreutils e, conforme o comando, journalctl, pg_isready e nftables. Os módulos Go mantêm as versões fixadas no monorepo. Preserve a licença do repositório e os avisos de dependências no empacotamento escolhido.

## Welcome

1. Em uma bancada Debian 13 autorizada, guarde o binário instalado e confira sua versão e hash. Instale o candidato de forma reversível como root e teste `version`, `doctor` e `banner --mode simple`.
2. Revise [banner.conf.example](banner/banner.conf.example) e instale-o em `/etc/luminor/sbc/banner.conf` com proprietário `root:root` e modo 0644. Preserve qualquer configuração existente. Habilite pelo campo `ENABLED=yes`. Defina `OPERATIONS=no` ou `MODE=simple` conforme a exposição permitida.
3. Confira que o perfil Linux da bancada carrega `/etc/profile.d` em shells de login. Instale [99-luminor-banner.sh](banner/99-luminor-banner.sh) com modo 0644 no caminho próprio `/etc/profile.d/99-luminor-banner.sh`. Verifique novo login interativo, execução remota com e sem TTY, SCP, SFTP e rsync.
4. Para o pré-login opcional, instale [issue.luminor](banner/issue.luminor) como `/etc/luminor/sbc/issue.luminor`. No console virtual, examine o suporte a `--issue-file` no agetty e integre o arquivo à configuração local aprovada. Em SSH, avalie a diretiva `Banner` existente e só inclua o [exemplo de drop-in](banner/sshd-banner.conf.example) se aprovado. Valide com `sshd -t` e confira a opção efetiva em `sshd -T` antes de planejar a ativação. [Manual do OpenSSH](https://man.openbsd.org/sshd_config.5#Banner)
5. Rode [verify-terminal.sh](banner/verify-terminal.sh) em contêiner Debian descartável com checkout somente leitura, e depois a matriz de PuTTY, Windows Terminal e console virtual na bancada. O hook depende dos arquivos de inicialização do shell de login. [Manual do Debian sobre shells de login](https://www.debian.org/doc/manuals/debian-handbook/sect.shell-environment.en.html)

Para desativar a apresentação pós-login, defina `ENABLED=no` e retire o fragmento próprio durante manutenção. Para desativar o pré-login, reverta apenas a referência Luminor que foi adicionada ao getty ou ao drop-in do SSH e valide a configuração anterior. Para rollback do binário, recoloque a versão guardada, verifique o hash e rode `version`, `health` e a consulta administrativa. O responsável pelo projeto decide a integração, o empacotamento e a janela de ativação.
