# Integração controlada e rollback

A composição do candidato com `f4639a0cf49a8b17a38a402c99dd11d9744b44b8` está registrada nas [evidências de aceite](TEST_MATRIX.md#aceite-do-candidato-na-composição-f4639a0). A aplicação ao instalador e a ativação nas instalações seguem a janela aprovada pelo responsável.

Baseline `23607c93ea07e87cc304cb52302a78a7d91e04ad`. Uma comparação anterior em 15/12/2026 verificou `origin/main` e `origin/feature/luminor-sbc-v0.1` em `78e6dd617ac8a3a2562507a533c22741913a91e3`. A série da CLI foi aplicada em uma exportação temporária dessa revisão, reproduziu os mesmos bytes do candidato e passou pelos testes Go e pelo ensaio dos contratos reais com a API e o Node Agent daquela revisão. Revalide os clientes no ambiente de instalação após escolher o commit de integração.

## Candidato

Use Go 1.26.12 e confira o arquivo [SHA256SUMS](artifacts/SHA256SUMS). Na raiz do monorepo, a compilação reproduzível usa:

```bash
CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -mod=readonly -trimpath -buildvcs=false \
  -ldflags '-s -w -X main.version=0.1.0-cli-v2' \
  -o luminorctl-linux-amd64 ./apps/luminorctl
```

Para o instalador oficial, mantenha `/opt/luminor/sbc/bin/luminorctl`, escolha a versão da distribuição via linker e valide os arquivos da nova release com o manifesto do pacote. As dependências de execução das consultas locais incluem systemd, iproute2, coreutils e, conforme o comando, journalctl, pg_isready, psql e nftables. Os módulos Go mantêm as versões fixadas no monorepo. Preserve a licença do repositório e os avisos de dependências no empacotamento escolhido.

## Welcome

1. Em uma bancada Debian 13 autorizada, guarde o binário instalado e confira sua versão e hash. Instale o candidato de forma reversível como root e teste `version`, `doctor` e `banner --mode simple`.
2. Revise [banner.conf.example](banner/banner.conf.example) e instale-o em `/etc/luminor/sbc/banner.conf` com proprietário `root:root` e modo 0644. Preserve qualquer configuração existente. Habilite pelo campo `ENABLED=yes`. Defina `OPERATIONS=no` ou `MODE=simple` conforme a exposição permitida.
3. Confira que o perfil Linux da bancada carrega `/etc/profile.d` em shells de login. Instale [99-luminor-banner.sh](banner/99-luminor-banner.sh) com modo 0644 no caminho próprio `/etc/profile.d/99-luminor-banner.sh`. Verifique novo login interativo, execução remota com e sem TTY, SCP, SFTP e rsync.
4. Para o pré-login opcional, instale [issue.luminor](banner/issue.luminor) como `/etc/luminor/sbc/issue.luminor`. No console virtual, examine o suporte a `--issue-file` no agetty e integre o arquivo à configuração local aprovada. Em SSH, avalie a diretiva `Banner` existente e só inclua o [exemplo de drop-in](banner/sshd-banner.conf.example) se aprovado. Valide com `sshd -t` e confira a opção efetiva em `sshd -T` antes de planejar a ativação. [Manual do OpenSSH](https://man.openbsd.org/sshd_config.5#Banner)
5. Rode [verify-terminal.sh](banner/verify-terminal.sh) em contêiner Debian descartável com checkout somente leitura, e depois a matriz de PuTTY, Windows Terminal e console virtual na bancada. O hook depende dos arquivos de inicialização do shell de login. [Manual do Debian sobre shells de login](https://www.debian.org/doc/manuals/debian-handbook/sect.shell-environment.en.html)

Para desativar a apresentação pós-login, defina `ENABLED=no` e retire o fragmento próprio durante manutenção. Para desativar o pré-login, reverta apenas a referência Luminor que foi adicionada ao getty ou ao drop-in do SSH e valide a configuração anterior. Para rollback do binário, recoloque a versão guardada, verifique o hash e rode `version`, `health` e a consulta administrativa. O responsável pelo projeto decide a integração, o empacotamento e a janela de ativação.

## Verificação local com systemd

Prepare uma imagem Docker Debian 13 amd64 de bancada com QEMU, kernel Debian e initramfs, e2fsprogs, systemd, OpenSIPS, RTPengine, PostgreSQL 17, iproute2, Python 3, SIPp, tcpdump, tshark e FFmpeg. O executor [verify-systemd-vm.sh](verify-systemd-vm.sh) copia os componentes de teste para um disco transitório, verifica o hash do candidato e exige QEMU, systemd, marcador do guest e somente loopback antes de executar operações. Use um checkout montado em modo somente leitura.

Monte o diretório privado de artefatos RC.2 somente quando autorizado. Para incluir o ciclo administrativo, monte também um diretório com os executáveis Go existentes do mesmo commit de integração, `luminor-admin-bootstrap`, `luminor-management-api`, `luminor-node-agent` e `luminor-config-deploy`. Para `--cdr`, adicione `luminor-cdr-spool`. Para `--ladder`, adicione `luminor-sip-trace-collector`. Para `--tls`, inclua na imagem os módulos tls, tls-openssl e tlsmgm da mesma versão do OpenSIPS. A VM de teste roda com `-nic none`. O contêiner também roda com rede desativada:

```bash
docker run --rm --network none \
  -v "$PWD:/src:ro" -v "$RC2_ASSETS:/private:ro" -v "$GO_FIXTURES:/fixture:ro" \
  "$DEBIAN_VM_IMAGE" sh /src/docs/development/cli-v2/verify-systemd-vm.sh /src /private /fixture
```

A prova PCMA verifica continuidade e limpeza em duas chamadas comparáveis. Use uma bancada dedicada para homologar capacidade, estabilidade e custo de diagnósticos sob carga.
### Prova gráfica do SSH

Em um contêiner Debian descartável com iproute2, Python 3, OpenSSH, PuTTY, putty-tools, Xvfb, x11-utils, fontes monoespaçadas e ImageMagick, use `--ssh --putty` no verificador. O candidato e as chaves são locais ao ensaio. Para guardar a captura, passe o caminho de um arquivo em um diretório montado somente para evidências:

```bash
docker run --rm --network none -v "$PWD:/src:ro" -v "$TERMINAL_EVIDENCE:/evidence" \
  "$DEBIAN_TERMINAL_IMAGE" sh /src/docs/development/cli-v2/banner/verify-terminal.sh \
  /src/docs/development/cli-v2/banner --ssh --putty /evidence/luminor-putty-linux.png
```

No aceite dos clientes Windows, registre a versão de cada cliente e a configuração de caracteres, use um perfil com 80 colunas e abra uma sessão SSH interativa com chave de host validada. Compare a tela anterior à autenticação com a sessão após o login. Verifique o logotipo em Unicode, as cores, a tabela operacional e o prompt. Repita com a opção ASCII e com cores desativadas. Use apenas o host de teste aprovado.
## Comparação de desempenho da CLI

O verificador da VM aceita `--parallel` para repetir duas chamadas PCMA sobrepostas com taxa configurada de 4 chamadas por segundo e limite de duas sessões concorrentes. Ele exige respostas ao INVITE e ao BYE, duas portas SDP distintas em cada ponta, áudio íntegro por fluxo e zero sessões NG depois da drenagem. A janela entre o último 200 do INVITE e o primeiro BYE mede a sobreposição das chamadas estabelecidas. Os tempos INVITE–200 são observações do ensaio funcional.

A campanha de capacidade usa um SBC dedicado e geradores externos. Fixe versões e hashes do SBC e da CLI, CPU e afinidade, topologia, configuração SIP/SDP, porte da fila, parâmetros do PostgreSQL, transporte, codec, duração das chamadas, concorrência e taxas oferecidas. Confirme primeiro que os geradores conseguem sustentar a taxa e que a captura preserva os pacotes. Compare separadamente PCMA em userspace e kernel e o perfil com transcodificação. Use a rampa e os critérios do plano mestre para as metas de 500 chamadas simultâneas, 100 sessões com transcodificação, 50 chamadas atendidas por segundo e estabilidade por 72 horas.

Em cada degrau comparável, alterne janelas sem diagnósticos da CLI e com `health`, `doctor` e `media sessions` na cadência de operação registrada. Mantenha a observabilidade das engines no mesmo estado nas duas condições. Repita em ordem A/B/B/A com aquecimento e drenagem equivalentes. Registre chamadas oferecidas, atendidas e encerradas, falhas e retransmissões, p50/p95/p99 entre INVITE e 200, perdas e duplicatas RTP por direção, CPU e memória do SBC e dos geradores, tempo e códigos dos diagnósticos e sessões NG antes e depois. Identifique separadamente a primeira falha de cada condição e a recuperação após voltar à carga anterior.

O piloto externo P0 e o ensaio de estabilidade da frente principal têm seus próprios recortes de evidência. A qualificação da CLI requer medições com e sem estes diagnósticos sobre a mesma carga. [Evidências de carga P0](../evidence-p0-debian13.md)

### Amostragem da CLI durante a carga

Use [sample-cli-load-window.py](sample-cli-load-window.py) no SBC dedicado, dentro do mesmo namespace e com a mesma afinidade nos quatro blocos. Mantenha a instrumentação das engines e do gerador igual entre as condições. Prepare o binário em staging somente leitura. Defina no plano do gerador o identificador de cada bloco e o início da janela útil em segundos Unix UTC, depois do aquecimento e antes da drenagem. Use os mesmos valores no amostrador.

```bash
python3 -B docs/development/cli-v2/sample-cli-load-window.py \
  --binary "$CLI_CANDIDATE" --sha256 "$CLI_SHA256" \
  --window-id "$WINDOW_ID" --condition "$CONDITION" \
  --start-at "$START_UTC_EPOCH" --duration "$MEASURE_SECONDS" \
  --interval "$DIAGNOSTIC_INTERVAL_SECONDS" --timeout "$PROBE_TIMEOUT_SECONDS" \
  --output "$NEW_WINDOW_JSONL"
```

Execute em ordem `baseline`, `diagnostics`, `diagnostics`, `baseline`. O baseline guarda os limites da janela sem executar a CLI. O modo de diagnóstico invoca em série `health`, `doctor` e `media sessions`, com JSON solicitado e as saídas dos processos descartadas. O JSONL registra início previsto e observado, duração monotônica, código ou motivo de encerramento de cada comando, rodadas de amostragem omitidas e verificação do binário. Use o identificador e os horários para cruzar os eventos com a captura SIP/RTP e com os contadores do gerador e das engines.

A sequência perde validade quando o gerador não mantém a carga prevista dentro da janela útil, quando o relógio da bancada impede correlação ou quando a saída confirma janela perdida ou candidato alterado. O estado `completed` confirma o encerramento da janela. Para interpretar a janela, confira também o resultado de cada `probe`, os códigos de saída e `skipped_slots`. Mantenha o inode em staging somente leitura durante todo o ensaio. A homologação de capacidade e estabilidade exige a série de carga na bancada.

### Ensaio do amostrador com chamadas em VM

Use `--sample-window` no [verificador QEMU](verify-systemd-vm.sh) para acrescentar duas rodadas de PCMA com duas chamadas sobrepostas, uma de referência e uma com diagnósticos. Essa opção seleciona a prova com amostrador se estiver junto de `--parallel`. O guest isolado compara os eventos do JSONL com os timestamps SIP da captura, desde o último 200 dos INVITEs até o primeiro BYE. A prova confere o áudio em cada perna ao longo das chamadas e a drenagem NG. O escopo funcional da VM é distinto da campanha de capacidade em bancada.

### ACL e limite de ingresso no fio

A opção `--security-wire` do verificador QEMU habilita a prova SIP após aplicar a revisão de teste pelo executor existente. Ela mantém o tráfego no loopback e as operações dentro da VM descartável. O ensaio usa dois trunks de teste, com limite de uma tentativa por segundo no primeiro e limite global de duas tentativas por segundo. Confere a recusa 403 para origem fora da ACL e distingue o 503 individual do 503 global. A saída informa separadamente a sessão preservada, a limpeza após CANCEL e a admissão após a janela.

Para usar os módulos Luminor lab26, monte o pacote amd64 autorizado como arquivo somente leitura em `/engine-proof/lab26.deb`. O verificador confere o SHA-256 registrado para lab26, extrai os módulos apenas no disco transitório da VM e valida o manifesto interno antes da ativação. O perfil de referência sem esse arquivo usa os módulos Debian da imagem. Registre qual composição executou cada prova. [Evidência do pacote lab26](../media-p2.md#cancel-e-failover-com-quota-de-transcoding)

No pacote lab26 conferido, a prova completou a limpeza pós-CANCEL e a readmissão. A execução com módulos Debian confirmou as recusas e manteve uma sessão listada durante a janela da checagem de limpeza. Use a [matriz de evidência](TEST_MATRIX.md#acl-e-limite-de-ingresso-no-fio) ao comparar as duas composições.

Quando o manifesto lab26 está presente na VM, o executor também aplica uma vaga de sessão no trunk primário. O ensaio mantém uma chamada pendente durante a janela de CAPS, exige a recusa específica de quota para a tentativa seguinte e confirma nova admissão depois do CANCEL. [Prova da quota de sessões](TEST_MATRIX.md#quota-de-sessões-por-trunk-no-fio)

A repetição com lab26 verifica a outra forma de encerramento da tentativa pendente. O destino devolve `486 Busy Here`, o teste confere as transações nas duas pernas e exige lista NG vazia e nova admissão pelo trunk. [Prova da liberação após 486](TEST_MATRIX.md#liberação-de-sessão-após-486)

A repetição aplicou a série até `85e099f0d5f5471b4eee0ea639967a25a5caec65` a uma exportação descartável de `918ed7a9afd8c58a6368d10f5bd3e5710cfc41ab`, revisão comum às duas branches do projeto na consulta. O binário continuou idêntico byte a byte e o Doctor conferiu os estados da fila com o spool CDR recompilado dessa composição. [Prova de integração](TEST_MATRIX.md#revalidação-da-composição-com-o-spool-cdr)

Para repetir a prova de transporte do Windows, execute `pwsh -File docs/development/cli-v2/banner/verify-windows-openssh.ps1` com PowerShell 7.4 ou posterior, o OpenSSH do Windows instalado e a imagem Debian de teste disponível localmente. O parâmetro `-Image` seleciona a imagem preparada. O verificador usa o loopback do contêiner e chaves descartáveis. [Matriz do OpenSSH nativo](TEST_MATRIX.md#openssh-nativo-do-windows)

Instale o aviso institucional [issue.luminor](banner/issue.luminor) como texto simples. O agetty aplicou cor na amostra ANSI de teste. OpenSSH e PuTTY transformaram os controles antes da autenticação, com resultados dependentes do cliente e do modo de captura. [Comparação do pré-login](TEST_MATRIX.md#cores-antes-da-autenticação)

Para reproduzir o comparativo, compile `./apps/luminorctl` da baseline `23607c93ea07e87cc304cb52302a78a7d91e04ad` com as flags da seção Candidato e grave a saída como `luminorctl-legacy`. Monte o diretório resultante somente para leitura em `/legacy-proof` e use `--legacy-cli` no verificador QEMU. O seletor confere o hash fixado da referência antes de copiá-la ao guest. Forneça também os binários da fixture de contratos para reproduzir as consultas administrativas. [Comparação com a baseline](TEST_MATRIX.md#comparação-com-a-cli-da-baseline)

## Verificação local de integridade para upgrade

Execute `luminorctl --json upgrade --check --release-dir DIRETÓRIO --manifest-sha256 HASH` no Linux. Use o digest do manifesto raiz publicado em canal confiável. A CLI confere os dois manifestos SHA-256 e os arquivos de distribuição e de pacote esperados. O campo `verified_files` inclui os dois manifestos. A fixture histórica de sete pacotes Debian retornou 14 arquivos verificados.

O bootstrap `installer/install-v0.1.sh` fica fora do manifesto raiz do formato legado. Identidade, arquitetura e dependências declaradas pelos pacotes têm validação própria no instalador oficial. O campo `observed_platform` descreve o sistema e a arquitetura de execução da CLI. Use `upgrade --apply --alpha-only` para acionar o executor empacotado de atualização do Alpha. A troca dos três pacotes W2 segue o procedimento de manutenção documentado. [Atualização no Debian 13](../../installation/unified-debian13.md#atualização-do-plano-administrativo)

## Verificação local do conjunto de recuperação

Em Linux, execute `luminorctl --json restore --check --backup-dir DIRETÓRIO --manifest-sha256 HASH --target-revision COMMIT`. Use um diretório privado com modo 0700 e o digest do manifesto raiz recebido por canal confiável. Informe o commit Alpha do ambiente de destino com os 40 dígitos hexadecimais minúsculos.

O código 0 confirma os oito arquivos do formato de laboratório, o manifesto e a igualdade da revisão. A CLI faz a comparação com o commit que o operador informa. A inspeção do servidor de destino, do schema do PostgreSQL e da prontidão operacional faz parte da preparação. Os modos `backup`, `restore --apply` e `restore --recover` executam o fluxo de recuperação para a VM Debian 13 isolada. A restauração usa serviços parados e substitui o banco, as credenciais e as configurações incluídas no snapshot. [Procedimento exercitado em Debian descartável](../../installation/restored-clean-debian13.md#prova-da-cli-instalada-no-ryzen)

### Inspeção nos clientes Windows nativos

Com Docker Desktop em modo Linux, PowerShell 7.4 ou superior e os clientes Windows Terminal e PuTTY já instalados, rode na raiz do checkout exclusivo:

```powershell
pwsh -NoProfile -File docs/development/cli-v2/banner/verify-windows-openssh.ps1 -Visual
```

O verificador confere o SHA-256 do candidato, inicia o SSH em um contêiner Debian sem rede e imprime os comandos para os dois clientes. O transporte passa por `docker exec` até o loopback do contêiner, sem publicar porta. O PuTTY recebe a chave de host explícita, usa o arquivo PPK descartável e desativa agente e compartilhamento de conexão. O OpenSSH usa o arquivo de configuração temporário com verificação estrita. A fixture dura até 15 minutos. Feche as sessões e pressione Enter no verificador para descartar o contêiner e as chaves. [Opções de linha de comando do PuTTY](https://www.putty.be/0.83/htmldoc/Chapter3.html)

Em cada cliente, registre a versão, ajuste UTF-8 e 80 colunas e confira o aviso institucional, logo, hierarquia das cores, tabela operacional e prompt. `stty size` informa a largura em colunas na segunda posição. Capture a sessão padrão e a saída do comando ASCII sem cores impresso pelo verificador. Registre o SHA-256 mostrado, o cliente, a largura e o resultado de cada cenário. A fixture usa apenas dados sintéticos.

### Revalidação sobre a revisão 0505cd9

Em 15/12/2026, o GitHub confirmou `main` e `feature/luminor-sbc-v0.1` em `0505cd990d10a5a29d189106a15b48bbdfb30e6b`. A exportação descartável dessa revisão recebeu os 78 arquivos adicionados ou modificados entre a baseline e `475ce754f77257086179578ca410c83296bf12bb`. A comparação de caminhos confirmou ausência de sobreposição com as duas branches consultadas. A compilação com Go 1.26.12 reproduziu o candidato byte a byte.

A mesma composição forneceu os binários do bootstrap, Management API, Node Agent, executor de configuração e CDR Spool. O ensaio dos contratos em contêiner e a VM Debian com `--legacy-cli --parallel --cdr` passaram. [Evidência da composição e recorte da prova](TEST_MATRIX.md#revalidação-da-composição-sobre-0505cd9)
