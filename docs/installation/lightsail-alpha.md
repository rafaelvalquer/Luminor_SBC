# Console Alpha no Lightsail

O console React e a Management API compartilham `127.0.0.1:8080` na VM. O Node Agent atende em um socket Unix e o PostgreSQL 17 em `/var/run/postgresql`. O cluster `17/main` desta VM atende ao console Alpha e acompanha o ciclo de vida dos serviços administrativos. O instalador recusa clusters que já atendam a outros bancos de aplicação. O OpenSIPS e o RTPengine seguem com as unidades e configurações da bancada.

## Acesso pelo navegador

Mantenha o cliente SSH aberto e acesse [o console Alpha](http://127.0.0.1:9090/).

```powershell
ssh -o ExitOnForwardFailure=yes -N -L 127.0.0.1:9090:127.0.0.1:8080 luminor-sbc-lab
```

Em um terminal privado, obtenha a senha inicial da conta `admin` com a autorização `sudo` do laboratório. O instalador cria esse arquivo somente no bootstrap de um banco sem usuários. Guarde a credencial em um gerenciador de senhas. O arquivo pertence a `root` e tem modo `0600`.

```powershell
ssh -t luminor-sbc-lab 'sudo cat -- /etc/luminor/sbc/alpha/initial-admin-password'
```

## Atualização a partir de uma revisão integrada

Em hosts com o OpenSIPS pareado, aplique a atualização de pacotes e do Alpha de forma serial sob a fila exclusiva. O instalador verifica os pacotes e a configuração de referência antes de iniciar o PostgreSQL ou trocar a release do console. As duas releases do Alpha usam o launcher Debian no Node Agent. Após reverter os pacotes para o OpenSIPS legado, execute novamente o instalador atualizado com o bundle selecionado para restaurar a projeção legada. [Upgrade e rollback dos pacotes Debian](config-deb.md#variante-com-drenagem-ordenada-do-journal-de-mídia)

Em contêiner Debian offline, os controles de erro fatal no dpkg, módulo ilegível ao Node Agent, launcher alterado, arquivos do par ausentes e downgrade parcial retornaram código 69 antes de iniciar a preparação do PostgreSQL. O caminho íntegro verificou o exemplo do pacote sem privilégios. Os controles com a distribuição legada restaurada e sem engines instaladas chegaram à etapa de PostgreSQL. Evidências em .worktrees/p7-ordered-media-shutdown-20261215-124710/alpha-paired-preflight.VCbfAtaA/.

Use PowerShell 7, Git, Docker Desktop com contêineres Linux, Node.js 22 e npm 10. A compilação usa o lockfile do frontend, Go 1.26.12 e Goose 3.30.2. Escolha um diretório de saída novo para cada build. O empacotador lê os arquivos diretamente do commit indicado, de forma que alterações locais não entrem na publicação.

```powershell
git fetch origin main
$revision = git rev-parse FETCH_HEAD
$output = ".worktrees/alpha-release-artifacts/$revision"
$env:VITE_ROUTING_V2 = '1'
$env:VITE_ROUTING_V2_DEPLOY = '0'
pwsh -NoProfile -File installer/packages/build-alpha-admin-bundle.ps1 -Revision $revision -OutputDirectory $output
$bundle = Join-Path $output "luminor-alpha-$revision.tar.gz"
(Get-FileHash $bundle -Algorithm SHA256).Hash.ToLowerInvariant()
ssh luminor-sbc-lab "install -d -m 0700 ~/luminor-lab/packages/alpha-$revision"
scp $bundle lab/install-alpha-console.sh lab/run-with-alpha-paused.sh lab/verify-alpha-console.py "luminor-sbc-lab:luminor-lab/packages/alpha-$revision/"
ssh -t luminor-sbc-lab
```

Na VM, use a revisão completa e o SHA-256 calculado antes da transferência. Confira os hashes antes de iniciar a instalação. Use um diretório de extração novo ou reutilize a extração já verificada ao repetir a instalação com o mesmo arquivo original.

```bash
read -r -p 'Revisão completa: ' revision
read -r -p 'SHA-256 do arquivo: ' digest
cd "$HOME/luminor-lab/packages/alpha-$revision" || exit
archive="luminor-alpha-$revision.tar.gz"
printf '%s  %s\n' "$digest" "$archive" | sha256sum --check --strict || exit
mkdir -m 0700 bundle || exit
tar -xzf "$archive" -C bundle || exit
flock -n "$HOME/luminor-lab/aws-suite.lock" sudo -n bash install-alpha-console.sh "$revision" "$PWD/bundle"
```

Os artefatos ficam em `/opt/luminor/sbc/alpha/releases/<revisão>` e o link `current` seleciona a versão ativa. Mantenha o arquivo original usado em cada publicação para repetir a instalação da mesma revisão. O instalador guarda o banco e os segredos fora do diretório de releases e executa `pg_dump` antes de migrar uma versão nova. Os backups ficam em `/var/lib/luminor-sbc-alpha/backups`, acessíveis a `root`. Em caso de migração incompatível com uma versão anterior, confira o backup e a compatibilidade do schema antes de restaurar os dados. Reserve disco para o próximo bundle e backup.

Cada bundle atual inclui o compilador e seu validador da mesma revisão. O instalador monta o validador versionado somente no namespace do Node Agent. Ao selecionar um bundle anterior que não contenha esse arquivo, o Agent usa o validador do pacote SBC instalado. O serviço de sinalização usa o runtime do pacote SBC.

Verifique o estado dos serviços, o bind local e a resposta HTTP após publicar.

```bash
systemctl is-enabled luminor-sbc-alpha.target
systemctl is-active luminor-sbc-alpha.target luminor-sbc-api.service luminor-sbc-agent.service postgresql@17-main.service
ss -ltn '( sport = :8080 or sport = :5432 )'
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/
```

### Call Intelligence no Alpha persistente

A revisão `034a85b351db943a9fbea6d303968dc1c4a12210` está ativa. A atualização a partir de `d1b9b9b` aplicou as migrações 8 a 14 após criar um backup PostgreSQL com catálogo legível. Os hashes das contas, dos arquivos de credenciais e das revisões anteriores conferiram. A API, o Node Agent e o PostgreSQL ficaram ativos. O PostgreSQL atende por socket Unix e a API por `127.0.0.1:8080`. O snapshot de rede, firewall, namespaces, listeners e estado das engines ficou idêntico. A fila exclusiva foi liberada.

O smoke `verify-alpha-console.py --call-intelligence` confirmou login e HTTP 200 nas consultas de chamadas, recusas, SIP Ladder e inventário. A revisão de demonstração 24 passou pela validação e pelo simulador `pbx / 7000 → operator_a`. O logout retornou 204 e a consulta de recusas passou a retornar 401 com o mesmo token. O túnel SSH entregou o JavaScript esperado com o mesmo SHA-256 do bundle. As engines persistentes estavam inativas antes e depois. A geração de recusas com tráfego SIP real foi verificada no laboratório descartável. [Evidência da integração](../development/call-health-intelligence.md#recusas-de-admissão-antes-do-b2bua)

| Evidência | SHA-256 |
| --- | --- |
| Bundle Alpha | `7d44c1bda84352da7172d06af1188780102db2164112ed2ddf1b30bb10f97739` |
| Backup anterior | `de3c8b6aa2a4a406ab91a251e296bbc304b69a9f2c6a6c0a37aa3e758da2e012` |
| JavaScript servido | `4cce8574b6b0f338a3e373d93c9d7f673a3538eb83e9bc62f71a1a2b3bc16881` |
| Snapshot do host | `04dc96402baf2b03327cae482627337e4c6bd7eda152aee5612a5fe3f070ff87` |
| `deploy.log` | `eaf0051e3025dabec7f1b88ee87345e9b68923fca79fcae85466e9430ec01007` |

O lote está em `~/luminor-lab/packages/alpha-034a85b351db943a9fbea6d303968dc1c4a12210`.

Para repetir a verificação da API com a conta inicial, execute o comando abaixo no diretório de transferência. O teste usa a credencial local em memória e cria um rascunho de demonstração por release se ele ainda estiver ausente da primeira página do histórico.

```bash
flock -n "$HOME/luminor-lab/aws-suite.lock" sudo -n python3 ./verify-alpha-console.py
```

Para verificar a comparação sem criar um rascunho, execute `verify-alpha-console.py --comparison-only` sob a mesma trava. Esse modo usa duas revisões com artefatos distintos na primeira página do histórico.

### Coexistência com o OpenSIPS pareado

Em 15/12/2026, o guest Debian 13 sem placa de rede iniciou as engines pareadas antes do Alpha. A revisão de2ec9e passou HTTP, login/logout, inventário de rede, validação de revisão pelo Node Agent e simulador. O ensaio recusou deliberadamente a API depois que o instalador selecionou 85e3575. O instalador restaurou de2ec9e e o mesmo banco, com a revisão e as credenciais preservadas. Removido o controle de falha, a repetição promoveu 85e3575 e gravou uma segunda revisão. As duas releases tinham as mesmas 15 migrações. As três fases mantiveram o inode do launcher Debian no namespace do Node Agent e o compilador do bundle selecionado. Os PIDs das engines, os perfis e a rede conferiram. A chamada final levou 200 pacotes PCMA por ponta, com tons de 440 e 880 Hz e zero sessões RTPengine residuais.

O primeiro ensaio em QEMU teve HTTP 000 porque a unidade da API não recebeu a credencial PostgreSQL pelo LoadCredential. A repetição usou um drop-in exclusivo do guest que entregou os arquivos de configuração a um diretório 0700 do UID peer da API. A prova em systemd preservou PostgreSQL, API, Node Agent e engines reais. Em controle separado na Lightsail, a unidade transitória recebeu a credencial fictícia nativamente em namespace isolado. Rotas, listeners e PIDs monitorados conferiram e o Alpha respondeu HTTP 200. Evidências remotas em /home/admin/luminor-lab/p7-alpha-credential.Z2oUsyZu.

A prova QEMU está em .worktrees/p7-alpha-paired-runtime-credentials-proof/evidence/result/. SHA-256 do status 9a3645e7e6935833773b97e889f1f693fac7c0f854b3c93fe87d9ac5df418867, PCAP bac413e86635e31f15d2873e6fbaa75190b0628467ae991e577e24e6420f2df9 e launcher Debian 9dbfd8faf49d3b5d79ee75ada2de772a9cecbfa06054f2610ca145ea04681549. A execução inicial fica em .worktrees/p7-alpha-paired-runtime-proof/evidence/result/. A revisão independente cobriu a seleção do launcher, os caminhos legados e os negativos do preflight. A implantação da engine pareada na Lightsail e a ativação persistente do journal permanecem pendentes.

## Release com comparação de revisões

O Alpha `d1b9b9b7074b57837d807b3bc9ab1c70e7c3f765` foi atualizado na Lightsail com `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=0`. O bundle tem SHA-256 `9ee2a03b59020f29ec7a74e374b142dd50df194097e4adf34135281c14a1cb69`. O CI das duas branches passou. [CI da main](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49137033506) · [CI da feature](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49137033370)

O target administrativo e as unidades da API, do Node Agent e do PostgreSQL ficaram ativos. O console respondeu HTTP 200 em `127.0.0.1:8080`. O procedimento preservou o schema 7, a conta e as 22 revisões existentes. O catálogo do backup foi verificado. Seu SHA-256 é `4fd611346b881d3cb18bc44a2d5cd04c8e34b954b69453d911d1de7fbdbb2bf0`. Os snapshots de interfaces, rotas padrão IPv4 e IPv6, namespaces, listeners, firewall e engines coincidiram em `df09addcfa5c5e47b92d24ca76461caf1d4bc1e43c04dbb9fd7dc2816d671749`.

O smoke criou a revisão de demonstração `#23` e verificou login, inventário, validação, simulação `pbx / 7000` para `operator_a`, logout e revogação da sessão. O modo `--comparison-only` confirmou que o JavaScript servido contém a nova tela. A API comparou a revisão `#22` com a `#23` em HTTP 200 e devolveu hashes iguais aos do histórico, diferença a partir da linha 1, 112 linhas removidas, 98 adicionadas e indicação de reinício. A fila exclusiva foi liberada.

As evidências ficam em `~/luminor-lab/packages/alpha-d1b9b9b7074b57837d807b3bc9ab1c70e7c3f765`. O SHA-256 de `deploy.log` é `55406c2e37fc9aa0e48481654e9f5849d0fc3b7bbcd6e296d68996c297816966`. O de `comparison.log` é `9eb256c8b63a74ce3ef93a7cbb214db8aedcd33fd4c926f289fd7f826a9852f4`.

## Release com perfis e diagnóstico RC.2

Em 08/12/2026 o Alpha da Lightsail passou para `dee31d216a2081e116a63781a7a5e2c92f80acfa` sob a fila exclusiva, com `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=0`. O bundle tem SHA-256 `8eae39f5c10cb4a689900ff963d6c8d6b805885b9569def28b184cd2fed7e1a6`. Os dois checks Quality First passaram antes da atualização. [CI 48075367868](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/48075367868) · [CI 48075367613](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/48075367613)

O SHA-256 do validador montado no namespace do Agent foi `59890f075f427793b2cc0002c404e3e18cbefcb333e5186083d8d014628bf12b`, correspondente ao bundle. O validador usado pela sinalização no host conservou o SHA-256 `041295e70ff568e9de70e97ca08870b6d2deee7c3604f6ca9123566a9d2b743b`. A atualização preservou o schema 7, as contas, os arquivos de credenciais, as revisões anteriores, os listeners e os snapshots de rede, firewall e engines. O catálogo do backup `20261208T135719Z-02a99aa5eb67f02d536f70b0ea1eb6ceea58270d.Ksrps6s5` confirmou usuários e revisões. Seu SHA-256 é `228b052ed53525640fe1a36076fefa91bb9366d7680611f8765761771a717539`.

HTML e JavaScript responderam HTTP 200 no túnel, com o asset `index-g-lAyqHz.js`. A API confirmou login, inventário de rede, validação e simulação da revisão legada #21. O rascunho RC.2 #22 passou na validação e na simulação das duas escolhas com hashes correspondentes. Publicação e rollback retornaram HTTP 409 e o estado da fila permaneceu intacto. O diagnóstico RC.2 respondeu HTTP 200 com sessão, apresentou as duas unidades opcionais como ausentes e devolveu 401 antes do login e após logout. O exportador SIP persistente permaneceu desabilitado.

O log privado está em `~/luminor-lab/packages/alpha-dee31d216a2081e116a63781a7a5e2c92f80acfa/deploy.log`, com SHA-256 `f82c7456d9a28f00a8fab9c022439756dc544dba19b78c8fe2773b21e5f09199`.

## Release com rastreio ERE por tentativa

A release `b6c4828f8ad7482d9890ef66c34d87261e834728` introduziu o rastreio ERE no Alpha da Lightsail. Use `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=0` antes de executar o empacotador para reproduzir o perfil do laboratório. O bundle transferido tem SHA-256 `927608c8ba59be323f9b5a6132b0f091cd9c4097554886600de6f7fffaa9129b`. O CI das duas branches passou antes da instalação. O mesmo frontend e os mesmos binários do bundle passaram no Chromium com banco descartável, incluindo edição de ERE, simulação da revisão e logout.

A atualização de `9a22e44` preservou o schema 7, as contas, os arquivos de credenciais, as revisões e os hashes originais. O catálogo do backup anterior confirmou usuários e revisões. O backup `20261207T211328Z-9a22e4446581c6c62fd426bd087dbbe13d1513db.OyfFHoK5` tem SHA-256 `9ccd8d82ed5aeab39cbe7e986ed7840e33d0584b82bfae76635bdecff5e028f1`. As evidências estão em `~/luminor-lab/packages/alpha-b6c4828`.

O target Alpha ficou habilitado com API, agente e PostgreSQL ativos. O HTTP respondeu 200 em `127.0.0.1:8080` na VM e pelo túnel em `127.0.0.1:9090`. A API confirmou login, inventário, histórico, validação da revisão `#11`, simulação A/B `6000/117000` e logout 204, seguido de 401 com o token revogado. Rota padrão, interfaces, regras nftables, listeners, namespaces e estado das engines conferiram antes e depois. O PostgreSQL continuou no socket Unix. A medição logo após os testes foi de 470 MiB livres para uso de 939 MiB totais, sem swap.

## Release com preservação do rascunho em edição

A release `15bb044d8af51457b13bddd1d23277bd7e6f108c` implantou a correção de atualização da lista de revisões na Lightsail. A build com `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=0` produziu o bundle com SHA-256 `9cfcfc1d63b052182214164fbb92b6cd2d66f8bffcc66ceca6582bd521e43b99`. As duas branches passaram no CI e o bundle passou no [Chromium com banco descartável](../architecture/routing-manager-v2.md#atualização-da-lista-de-revisões).

A instalação sob `aws-suite.lock` preservou os usuários, as credenciais, os hashes das revisões anteriores e o schema 7. O catálogo do backup `20261207T222638Z-b6c4828f8ad7482d9890ef66c34d87261e834728.RoejYKvk` foi lido com `pg_restore --list`. Seu SHA-256 é `7b8aebf195c082ca13df4825c89d24028ba328502f8431622f9025cbec7021de`. Rota padrão, interfaces, nftables, listeners, namespaces, estado e configuração das engines conferiram antes e depois. A VM tinha 583 MiB disponíveis de 939 MiB após a instalação, sem swap.

O target persistente e as três unidades estavam ativos. A API respondeu HTTP 200 no loopback. O smoke validou login, inventário, revisão de demonstração `#12`, simulação `pbx / 7000 → operator_a`, logout 204 e token revogado 401. No túnel SSH, Chromium confirmou que atualizar revisões preserva a origem `#11` e a alteração em edição. A evidência da instalação está em `~/luminor-lab/packages/alpha-15bb044d8af51457b13bddd1d23277bd7e6f108c/deploy.log`.

## Release com perfil de mídia por destino

A release `919a4b7e845f3b645c5f54cddc219df56d6ae6e8` introduziu mídia por destino no Alpha. A build React, os binários Linux amd64 e o compilador foram distribuídos em um bundle com SHA-256 `97d7251140c9942c4d4e40c978d37cb51368cedebe7490d085be368b60500c7a`. O CI passou nas duas branches. A build mantém `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=0`.

Em banco PostgreSQL 17 descartável, a API gravou e retornou o perfil por membro. Na janela da tarifa, a simulação escolheu `operator_b`, B `822040303` e perfil `pcma`. No vencimento, escolheu `operator_a`, B `1122040303` e perfil `plain`. Os hashes coincidiram em ambos os instantes. A API recusou alteração incompatível de filtragem com 422 no campo `routing_v2.routes[0].media_profile`. O Chromium com API e agente reais preservou a ERE aberta durante a atualização do histórico e passou simulação e logout.

A instalação manteve schema 7, contas, credenciais e hashes de todas as revisões anteriores. O backup anterior `20261207T230139Z-15bb044d8af51457b13bddd1d23277bd7e6f108c.XOOiA7Fs` tem SHA-256 `b791efbb9f22887df3f0613364c5a0f30077358d522dfe634615a4b205b85bff` e catálogo legível. O Alpha respondeu 200 em loopback e pelo túnel. A API validou a revisão de demonstração `#13` e o simulador retornou `pbx / 7000 → operator_a`. No Chromium pelo túnel, o editor preservou a revisão `#11` e o nome em edição. O logout devolveu 204 e a sessão revogada recebeu 401. O estado das engines, a rota padrão, as interfaces, os listeners, o firewall e os namespaces conferiram. Havia 560 MiB disponíveis de 939 MiB, sem swap. A instalação está registrada em `~/luminor-lab/packages/alpha-919a4b7e845f3b645c5f54cddc219df56d6ae6e8/deploy.log`.

## Release com telemetria de mídia ao vivo

A release `89ce8d19a81fa5ba0ba4fcb037bc484df74d69a2` introduziu o painel de mídia ao vivo. O bundle tem SHA-256 `5602a73d490d6e10521c3e0d9860a39e89c052cbca8b9d8432690727da9920c8`. Os jobs Go, console e laboratório offline passaram nas duas branches. A build mantém `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=0`.

A visão geral mostra a telemetria de mídia para quem possui `media:read`. No Chromium pelo túnel, a API abriu SSE autenticado e o painel indicou indisponibilidade porque as engines persistentes estavam paradas. O teste isolado com SIPp confirmou a atualização das sessões e o fechamento do stream após logout. A API persistente respondeu HTTP 200 em loopback, reconheceu a revisão de demonstração `#14` e verificou login, inventário, simulação e logout. [Evidências do SSE](../../DEVELOPMENT_PLAN.md#telemetria-ao-vivo-no-console)

A atualização preservou usuários, credenciais, revisões e schema 7. O backup `20261207T232309Z-919a4b7e845f3b645c5f54cddc219df56d6ae6e8.yjf6qdJE` tem SHA-256 `9aa1739c3f05871e01c83d779e5542a2116a45a2ace684b399e4dc02fe77f00b` e catálogo legível. Interfaces, rota padrão, firewall, listeners, namespaces e configuração das engines conferiram. A fila voltou a ficar disponível. A VM tinha 570 MiB disponíveis de 939 MiB, sem swap. Evidência em `~/luminor-lab/packages/alpha-89ce8d19a81fa5ba0ba4fcb037bc484df74d69a2/deploy.log`.

## Release com rastreio ERE por rota

A release `f3c70a0ce2de1d4f32d6c16e4979e3febdf93133` adicionou o rastreio ERE por rota. O bundle tem SHA-256 `ce351b2045b774a3bc387ef656f9b860af50b8f943d2942dd46949c6eecd56ae`. O CI passou nas duas branches. O build usa `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=0`. [Execução 47945121344](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/47945121344) · [Execução 47945121951](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/47945121951)

A atualização preservou usuários, credenciais, hashes das revisões e schema 7. O catálogo de backup foi lido com `pg_restore --list`. O SHA-256 do backup anterior é `3a9b4b392b14ea26262a38903ea8344b999f9907527c88b908688cdfa7894dff`. Rota padrão, interfaces, nftables, listeners, namespaces e estado das engines conferiram antes e depois. A VM tinha 562 MiB disponíveis de 939 MiB, sem swap. A API respondeu HTTP 200 no loopback. O teste validou login, inventário, rascunho `#15`, simulador, logout 204 e recusa do token revogado com 401. [Ensaio do Routing V2 em systemd](../architecture/routing-manager-v2.md#rastreio-dos-filtros-por-rota-avaliada)

No Chromium pelo túnel SSH, o rascunho demonstrativo `#16` derivado de `#11` exibiu o filtro B `^7[0-9]{3}$` sem correspondência para `8000`. O navegador confirmou os hashes da revisão e logout 204. O registro da instalação está em `~/luminor-lab/packages/alpha-f3c70a0ce2de1d4f32d6c16e4979e3febdf93133/deploy.log`.

## Release com credencial de coleta

A release `8bf0983f4bd9fafd7a3e44080ce5bee3c83f6840` adicionou a credencial de mídia. O bundle tem SHA-256 `d660fdf3a6740a36cab4c2831b2523119fd7be62df426f96159db99742f525d1`. O CI passou nas duas branches. O serviço persistente começou com a credencial de serviço desabilitada. A API respondeu HTTP 200 no loopback e HTTP 401 no scrape sem autenticação. O smoke confirmou login, inventário, revisão `#17`, validação, simulação e logout com revogação. [Execução 47946772274](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/47946772274) · [Execução 47946772586](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/47946772586)

Contas, credenciais, hashes das revisões e schema 7 conferiram. O backup anterior tem SHA-256 `8874c9eb02818c1b5950e4e6c44ee0486f4d1fbd719bc1ef193a1a02fbb61c2a` e catálogo legível. O snapshot de rede e das engines conferiu. A VM tinha 563 MiB disponíveis de 939 MiB, sem swap. A instalação está registrada em `~/luminor-lab/packages/alpha-8bf0983f4bd9fafd7a3e44080ce5bee3c83f6840/deploy.log`.

## Release com métricas Linux

A release `81bac4f33774520903667e23a6c62e0f891296ab` introduziu as métricas Linux coletadas pelo Node Agent. O bundle tem SHA-256 `790e8890f434d5082dade4698810fbb9fdbf0b3df31cc6b90e0299e51b62d187`. O CI passou nas duas branches. O Node Agent persistente respondeu no socket Unix com memória e interfaces enquanto as engines estavam paradas. As rotas Linux e de mídia recusaram requisições sem autenticação e a credencial Linux continuou desabilitada. A API respondeu HTTP 200 no loopback e validou a revisão de demonstração `#18`. [Execução 47948485665](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/47948485665) · [Execução 47948485786](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/47948485786)

O sistema manteve usuários, credenciais, hashes de revisões anteriores e schema 7. O backup legível tem SHA-256 `cfbd99096b55961b1fdee698eb99edbbe99a9b0393ec0fdbb1b213ea6a9d39d0`. O snapshot do host conferiu. A VM tinha 564 MiB disponíveis de 939 MiB, sem swap. O log está em `~/luminor-lab/packages/alpha-81bac4f33774520903667e23a6c62e0f891296ab/deploy.log`.

## Release com API de métricas SIP

A release `f1ff88f58d5d6524ad42e2fd841731154cb8854f` introduziu a API SIP no Alpha persistente. O bundle tem SHA-256 `9047e3be14fc67247303bd4fac5f12529edb18203bead4ea4b0e5a7486dab73e`. O CI passou nas duas branches. No Alpha persistente, a rota `/api/v1/sip/metrics` retornou HTTP 503 para a sessão autenticada enquanto o exportador estava desligado e HTTP 401 antes de login e após logout. A instalação validou a revisão de demonstração `#19` e confirmou HTTP 200 em `127.0.0.1:8080` e pelo túnel `127.0.0.1:9090`. [Execução 47955918304](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/47955918304) · [Execução 47955918922](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/47955918922)

O procedimento preservou contas, credenciais, revisões, schema 7, o pacote de configuração `0.1.0-lab18.1+sip1` e as duas engines Luminor `0.1.0-lab18.1`. O snapshot do host conferiu e a fila foi liberada. O backup da release anterior tem SHA-256 `6c40f3ad2625a75abe5551a5ee387f982542eb7448c1620a98ed998d2d673c94` e catálogo legível. A VM tinha 540 MiB disponíveis de 939 MiB, sem swap. O log está em `~/luminor-lab/packages/alpha-f1ff88f58d5d6524ad42e2fd841731154cb8854f/deploy.log`.

## Release com contadores de coleta

A release ativa `02a99aa5eb67f02d536f70b0ea1eb6ceea58270d` usa o bundle SHA-256 `da87d84a967ebda237b3c1c36b6cdfdefbe031ac51ed4f43581df63448c3986f`. O CI passou nas duas branches. A instalação preservou schema 7, contas, credenciais, revisões, configuração e engines. Os snapshots de rede, listeners e serviços conferiram. O backup anterior tem catálogo legível e SHA-256 `d0f554bcecdb36cbbc0eaa6ff5d3b6c75d60ca041398b1002997c43ce9ac3c56`. Após o ensaio, havia 516 MiB de RAM disponíveis e a fila foi liberada. [Execução 182](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/48061303805) · [Execução 183](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/48061304358)

Com `--sip-exporter-offline --collection-metrics`, o smoke verificou HTML, JavaScript, login, inventário, revisão `#20`, validação e simulação de `pbx/7000` para `operator_a`. A rota de contadores retornou 200 com sessão e 401 antes do login e após o logout. A rota SIP retornou 503 com o exportador desligado. A API está no loopback e o PostgreSQL usa socket Unix. O relatório em `~/luminor-lab/packages/alpha-02a99aa5eb67f02d536f70b0ea1eb6ceea58270d/deploy.log` tem SHA-256 `4bf086a5d138a302813ac830f1b4d49551200a63df24d6065b6b2fea46a70114`.

## Coleta de métricas pelo Prometheus

A API pode carregar uma credencial de serviço em `metrics_token` pelo systemd. A credencial aceita somente `GET /api/v1/media/metrics` em `127.0.0.1:8080`. O stream do console mantém a autorização por sessão. A ausência da credencial mantém a coleta restrita às sessões com `media:read`. Uma credencial entregue pelo systemd com formato inválido impede o início da API.

Para habilitar ou rotacionar a credencial, trabalhe sob a fila exclusiva da Lightsail. Entre por SSH, execute o bloco abaixo e use um arquivo protegido para entregar o mesmo valor ao usuário do coletor. O bloco gera 256 bits aleatórios em um arquivo de `root`, sem imprimir o valor. O drop-in `metrics.conf` carrega depois de `alpha.conf` e sobrevive à atualização do Alpha.

```bash
flock -n "$HOME/luminor-lab/aws-suite.lock" sudo -n bash <<'ROOT'
set -eu
umask 077
config=/etc/luminor/sbc/alpha
temporary=$(mktemp "$config/.metrics-token.XXXXXXXX")
trap 'rm -f -- "$temporary"' EXIT
{ printf 'luminor-metrics-'; openssl rand -hex 32; } > "$temporary"
mv -T -- "$temporary" "$config/metrics-token"
dropin=/etc/systemd/system/luminor-sbc-api.service.d
install -d -m 0755 "$dropin"
cat > "$dropin/metrics.conf" <<'UNIT'
[Service]
LoadCredential=metrics_token:/etc/luminor/sbc/alpha/metrics-token
UNIT
chmod 0644 "$dropin/metrics.conf"
systemctl daemon-reload
systemctl restart luminor-sbc-api.service
ROOT
```

No Prometheus, configure a coleta pelo loopback da VM ou pela porta local de um túnel SSH. Restrinja a leitura de `credentials_file` à conta do Prometheus. Se usar o túnel do console, configure o alvo `127.0.0.1:9090` e escolha outra porta de loopback para o listener web do Prometheus.

```yaml
scrape_configs:
  - job_name: luminor-sbc-media
    metrics_path: /api/v1/media/metrics
    scrape_interval: 15s
    follow_redirects: false
    authorization:
      type: Bearer
      credentials_file: /etc/prometheus/luminor-metrics-token
    static_configs:
      - targets: ['127.0.0.1:8080']
```

A rotação passa a valer após reiniciar a API e atualizar o arquivo do coletor. Para revogar a credencial, remova `metrics.conf`, execute `systemctl daemon-reload` e reinicie a API sob a mesma trava. Remova também as cópias da credencial. Se o RTPengine estiver parado, a rota de mídia retorna HTTP 503. [Credenciais do systemd](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html) · [Autorização do Prometheus](https://prometheus.io/docs/prometheus/latest/configuration/configuration/#http_config)

### Métricas Linux

Use um segundo job com `job_name: luminor-sbc-linux`, `metrics_path: /api/v1/system/metrics` e um arquivo de credencial próprio. Para gerar a credencial, repita o procedimento anterior com o prefixo `luminor-system-metrics-`, o arquivo `/etc/luminor/sbc/alpha/system-metrics-token` e o drop-in `system-metrics.conf`. Nesse drop-in, use `LoadCredential=system_metrics_token:/etc/luminor/sbc/alpha/system-metrics-token`. As credenciais de mídia e Linux autorizam somente seus respectivos endpoints. Sessões humanas precisam de `network:read` para a coleta Linux, que inclui nomes de interfaces.

A rota informa ticks agregados de CPU, memória total e disponível em bytes e contadores de bytes por interface no namespace do Node Agent. A CPU e a memória vêm do host Linux. Use a fração de ticks por modo para obter utilização no intervalo. O `iowait` fica em um gauge separado porque seu valor pode diminuir. Para o tráfego, consulte `rate(luminor_sbc_linux_network_bytes_total[5m])`. Remoção, recriação e renomeação de uma interface podem alterar a série. Acima de 128 interfaces, a coleta Linux retorna HTTP 503. A coleta Linux continua disponível quando o RTPengine está parado. [Estatísticas de `/proc` no kernel Linux](https://docs.kernel.org/6.1/filesystems/proc.html)

### Métricas SIP

A rota administrativa `GET /api/v1/sip/metrics` aceita sessão com `system:read` ou uma credencial de serviço SIP própria. A credencial usa o prefixo `luminor-sip-metrics-`, o arquivo `/etc/luminor/sbc/alpha/sip-metrics-token` e `LoadCredential=sip_metrics_token:/etc/luminor/sbc/alpha/sip-metrics-token` no drop-in `sip-metrics.conf`. Para Prometheus, use um job separado e um arquivo de credencial próprio.

O Node Agent só consulta o exportador quando `LUMINOR_SBC_SIP_METRICS=1` está definido no ambiente do serviço. A origem prevista é `http://127.0.0.1:18888/metrics` no mesmo namespace, com `httpd.so` e `prometheus.so` e apenas as dez séries TM do ensaio. A coleta usa cache de cinco segundos. Se o exportador estiver parado ou retornar uma amostra incompleta, a API responde HTTP 503.

Na prova de latência, API e Node Agent reconhecem o grupo opcional `luminor_sbc_sip_script_routing_setup_*_total`. A ativação depende do módulo e do perfil de laboratório. Em atualização futura, instale os dois binários compatíveis antes de habilitar o grupo. Para voltar a um binário anterior, desabilite o grupo e confira HTTP 200 no scrape SIP antes de substituir API ou Node Agent. [Evidência da prova de latência](../../DEVELOPMENT_PLAN.md#coleta-autenticada-pela-management-api)

Habilite essa origem apenas em um namespace com processos confiáveis. O HTTP do exportador no loopback permite leitura local e depende desse isolamento para a identidade da origem. Os contadores descrevem transações SIP nas pernas do B2BUA. Decisões de roteamento, admissão e failover continuam nas engines. [Configuração nativa do exportador](https://docs.opensips.org/manual/3-6/modules/prometheus/)

Para reproduzir o teste, compile o Node Agent e a Management API para Linux amd64. Prepare um diretório de módulos OpenSIPS 3.6.10 que reúna o conjunto lab26 e os módulos oficiais `httpd.so` e `prometheus.so`. Use os pacotes `opensips-http-modules` e `opensips-prometheus-module` `3.6.10-1` e a biblioteca `libmicrohttpd12t64` `1.0.1-4` extraídos em uma área temporária. Aponte `LD_LIBRARY_PATH` para a pasta amd64 dessa área e execute na fila exclusiva, com um diretório novo para as evidências.

```bash
flock -n "$HOME/luminor-lab/aws-suite.lock" sudo -n unshare --net \
  env LD_LIBRARY_PATH=/caminho/staging/usr/lib/x86_64-linux-gnu \
  bash lab/verify-sip-metrics-api.sh \
  /caminho/luminor-node-agent /caminho/luminor-management-api \
  /caminho/modulos-combinados /caminho/evidencias-sip
```

O executor cria e remove a credencial de ensaio. Ele verifica HTTP 503 antes de iniciar o exportador, compara a resposta autenticada da API com a origem nativa após a chamada e encerra os processos temporários.

### Tentativas e falhas de coleta

O endpoint `GET /api/v1/system/collection/metrics` aceita sessão com `system:read` ou credencial de serviço exclusiva. Para o Prometheus, use um job com esse `metrics_path`, o mesmo alvo de loopback e outro `credentials_file`. Gere a credencial com o prefixo `luminor-collection-metrics-`, salve-a em `/etc/luminor/sbc/alpha/collection-metrics-token` e use `LoadCredential=collection_metrics_token:/etc/luminor/sbc/alpha/collection-metrics-token` no drop-in da API. As credenciais SIP, Linux e de mídia conservam seus próprios endpoints.

Na suíte isolada `lab/verify-routing-v2-systemd.sh`, use `LUMINOR_LAB_SYSTEMD_COLLECTION_METRICS=1` junto de `LUMINOR_LAB_SYSTEMD_METRICS_CREDENTIAL=1` e `LUMINOR_LAB_SYSTEMD_PROMETHEUS_BIN_DIR` com os binários de laboratório. O executor gera a credencial descartável e confere o acesso por serviço, as recusas cruzadas e a recuperação das amostras após reiniciar o Prometheus sem scrapes. Na Lightsail, execute pela fila exclusiva.

`luminor_sbc_collection_attempts_total` conta amostras concluídas e `luminor_sbc_collection_failures_total` conta amostras que retornaram erro. A dimensão `source` tem os valores fixos `media`, `linux` e `sip`. A série SIP aparece com o opt-in ativo. Leituras da rota de diagnóstico e resultados reutilizados do cache nunca iniciam coletas. Os contadores reiniciam com o Node Agent e permanecem disponíveis durante falhas das fontes enquanto o agente responder. Para monitorar indisponibilidade da API ou do agente, configure o Prometheus para observar também `up` nos jobs.

### Métricas do spool de CDR em laboratório

A Management API oferece `GET /api/v1/cdr/metrics` para sessão com `system:read` ou credencial exclusiva de scrape. O exportador lê seis contadores de admissão e quatro gauges de fila por um socket Unix privado. As credenciais de mídia, Linux, SIP e diagnóstico conservam seus escopos. A rota retorna HTTP 503 quando a origem está desabilitada, indisponível ou apresenta uma amostra incompatível. As séries descrevem conexões admitidas pelo spool e a ocupação local da fila.

O pacote opcional `luminor-sbc-cdr-spool` instala o binário, a unidade, a definição do grupo `luminor-cdr-metrics` e a migração 00008. O pacote prepara o grupo no pós-instalação. A unidade só deve ser habilitada depois de aplicar a migração ao banco escolhido, configurar uma role de escrita restrita conforme a migração e preparar as credenciais. O produtor usa exclusivamente um socket Unix do PostgreSQL, inclusive em fallbacks.

Defina `LUMINOR_CDR_NODE` em `/etc/luminor/sbc/cdr-spool.env`. Guarde o DSN em `/etc/luminor/sbc/cdr-postgres-dsn` com modo 0600 e proprietário root. O systemd entrega o DSN ao produtor via `LoadCredential=`. Use `systemctl daemon-reload` e `systemctl enable --now luminor-sbc-cdr-spool.service` após configurar o nó. Os dados ficam no `StateDirectory`, com modo 0700.

Para coletar pela API, instale `/usr/share/luminor/sbc/luminor-sbc-cdr-metrics.conf` como drop-in da unidade da API. Prepare `/etc/luminor/sbc/cdr-metrics-token` com modo 0600, proprietário root e uma credencial exclusiva. Configure o Prometheus para o alvo de loopback e o caminho `/api/v1/cdr/metrics`, com `authorization.credentials_file` e redirecionamentos desativados. Recarregue o systemd e reinicie a API na janela de manutenção escolhida. O grupo do drop-in alcança somente o diretório 0750 e o socket 0660 de métricas. Os dados e a admissão ficam em diretórios privados do produtor. Use ancestrais administrados e protegidos contra escrita por terceiros.

A regressão EVI executa o OpenSIPS com o UID estável da conta `opensips`, em namespace de laboratório. O spool recebe `--evi-socket`, `--evi-uid` e `--evi-gid`. Configure um grupo escritor dedicado distinto do grupo de métricas, com acesso apenas ao diretório e socket de EVI. O compilador usa `--cdr-socket`, `--cdr-node` e `--cdr-generation` em conjunto com `--out`. O nó deve coincidir com o do spool. A geração real muda a cada inicialização da engine.

A unidade de sinalização padrão usa UID dinâmico. A implantação persistente de EVI precisa definir um UID de origem estável e validar os drop-ins e o grupo escritor no ambiente de destino. O ensaio na Lightsail usou unidades descartáveis e manteve o Alpha em operação. O canal EVI é unidirecional. [Evidências](../../DEVELOPMENT_PLAN.md#eventos-opensips-no-produtor-persistente)

Use `LoadCredential=cdr_metrics_token:/caminho/privado/cdr-metrics-token` na unidade de teste. A credencial tem o prefixo `luminor-cdr-metrics-` seguido de 64 dígitos hexadecimais minúsculos. Para o Prometheus, configure um job com `metrics_path: /api/v1/cdr/metrics`, alvo de loopback, redirecionamentos desligados e `credentials_file` exclusivo. A orientação vale para o namespace descartável do ensaio.

### Armazenamento e retenção

Para um coletor Prometheus 2.53.3 no laboratório, use uma área de dados própria e mantenha a interface web no loopback. A configuração abaixo aplica retenção de sete dias ou 256 MB de blocos. O Prometheus usa o primeiro limite atingido. Reserve espaço adicional para WAL, cabeça da TSDB e compactação. Se precisar de um teto rígido para a área inteira, use um filesystem com limite separado. [Armazenamento local do Prometheus](https://prometheus.io/docs/prometheus/latest/storage/)

```bash
prometheus --config.file=/etc/prometheus/prometheus.yml \
  --web.listen-address=127.0.0.1:9091 \
  --storage.tsdb.path=/var/lib/prometheus \
  --storage.tsdb.retention.time=7d --storage.tsdb.retention.size=256MB
```

O ensaio de ingestão usa `lab/verify-routing-v2-systemd.sh` sob a fila exclusiva, com `LUMINOR_LAB_SYSTEMD_METRICS_CREDENTIAL=1` e `LUMINOR_LAB_SYSTEMD_PROMETHEUS_BIN_DIR` apontando para um diretório com `prometheus` e `promtool`. Os pacotes Debian `prometheus` e `promtool` podem ser baixados e extraídos sem iniciar unidades persistentes. O ensaio lê amostras pela API do Prometheus e reinicia o coletor com os scrapes desabilitados para verificar o WAL.

Execute `lab/verify-prometheus-retention.py` depois do ensaio de ingestão, sob a mesma fila. O executor exige um namespace com somente loopback. Use um diretório novo para artefatos.

```bash
sudo unshare --net bash -ec 'ip link set lo up; exec python3 "$@"' \
  bash lab/verify-prometheus-retention.py \
  /caminho/prometheus /caminho/promtool /caminho/evidencias-retencao
```

## Ensaio de restauração do banco Alpha

Com o script `lab/verify-alpha-restore.sh` já transferido e um arquivo de backup escolhido, execute no terminal da Lightsail.

```bash
flock -n "$HOME/luminor-lab/aws-suite.lock" sudo -n bash \
  caminho/verify-alpha-restore.sh /var/lib/luminor-sbc-alpha/backups/ARQUIVO
```

O script restaura o arquivo por inteiro em um PostgreSQL 17 descartável. Ele usa um socket Unix próprio, desabilita listeners TCP e encerra o cluster após a verificação. O resultado inclui versão do schema, quantidade de revisões verificadas e hash do arquivo de backup. A validação confirma uma conta administrativa ativa, acesso de leitura da API e os hashes do perfil e do artefato OpenSIPS em cada revisão. A recuperação dos arquivos locais de credenciais pertence a um ensaio de instalação completa.

Em 07/12/2026, a Lightsail restaurou o backup `20261201T224648Z-67fd4469d1eeab60b77c2175687cb3b35f0d5007.z3j6BNCR`, SHA-256 `0526433ac515c70df7bd138b15fb1add629ef209fd9160bbe90eb48fd80208bb`. O schema 7 e as oito revisões conferiram. O PostgreSQL ativo manteve o PID, o Alpha respondeu HTTP 200 e a verificação descartou o namespace e os arquivos temporários.

## Fila exclusiva de homologação

Execute as suítes na fila que já usa `~/luminor-lab/aws-suite.lock`. Para liberar a memória da administração, use o script `run-with-alpha-paused.sh` transferido na atualização. Ele espera a parada das unidades e retoma o console ao final quando ele estava ativo antes da suíte, inclusive se a suíte falhar. Passe como argumento o comando que a fila executaria dentro do `flock`.

```bash
flock -n "$HOME/luminor-lab/aws-suite.lock" bash ./run-with-alpha-paused.sh \
    bash "$HOME/luminor-lab/packages/<script-da-suite>"
```

## Evidências

Em 1º de dezembro de 2026, a Lightsail Debian 13.8, amd64, com kernel `6.12.116+deb13-cloud-amd64`, recebeu a revisão `0b2340263ba7371f78f430a860cf16fbc9c6a739`. O SHA-256 do bundle publicado foi `e7aa0eea55148d74cc508fc485051312a3bedc5f45805cdeef5dcb0fc85ad408`.

PostgreSQL 17.12 aplicou as migrações 1 a 7. O target foi habilitado e os três serviços ficaram ativos após a retomada. A VM tinha 939 MiB de memória total e 636 MiB disponíveis em repouso, sem swap. Os cgroups da API, do agente e do PostgreSQL somaram cerca de 18,5 MiB no momento da medição. O único listener TCP novo foi `127.0.0.1:8080`. As engines estavam inativas antes da publicação e a consulta de saúde refletiu esse estado. Os hashes da configuração das engines, as interfaces e a rota padrão conferiram antes e depois. As regras de nftables e iptables conferiram com o baseline do laboratório, e a listagem de namespaces de teste estava vazia.

| Verificação | Resultado observado |
| --- | --- |
| HTTP na VM e túnel SSH | HTML e JavaScript responderam 200 na VM. O Chrome headless 158 abriu `http://127.0.0.1:9090/` pelo túnel. |
| Login e logout | Login do administrador retornou 200 e abriu a visão geral. Logout retornou 204 e a sessão revogada recebeu 401. |
| Inventário de rede | Consulta sem sessão recebeu 401. Após login a API retornou 200, e o Chrome exibiu `127.0.0.1/8` e `::1/128`. |
| Revisão e simulador | O rascunho de demonstração `#1` passou pelo parser do OpenSIPS. Apareceu no histórico e o simulador selecionou `operator_a` para `pbx / 7000`. O rascunho permaneceu sem publicação nas engines. |
| Suspensão e retomada | Os quatro componentes ficaram inativos após a parada síncrona. A retomada pela unidade `luminor-sbc-alpha.target` restaurou HTTP 200. |
| Reinstalação da mesma revisão | A primeira tentativa encontrou uma parada em cascata do PostgreSQL. O instalador corrigido parou o grupo, reativou o banco antes de migrar e concluiu a reinstalação. O schema ficou na versão 7 e o banco preservou uma conta e uma revisão. A senha inicial e a chave TOTP conferiram antes e depois, e a regressão da API passou novamente. |

Os registros iniciais estão na VM em `~/luminor-lab/alpha-releases/`, nos arquivos `deploy-0b234026.log`, `smoke-0b234026.log`, `services-0b234026.log` e `redeploy-0b234026.log`.

### Atualização para `544b2a4`

A atualização de `0b234026` para `544b2a4` usou o bundle de SHA-256 `df9f8c7c7a4270d00b8f7f72d58f483f21cb331467274bdd14e4f30ab2892360`. O Goose manteve a versão 7, pois a release não exigia migração de schema. O banco preservou a conta, os arquivos de autenticação e a revisão `#1`. `pg_restore --list` leu o catálogo do backup e listou os dados de usuários e revisões. A restauração ainda precisa ser exercitada.

A revisão de demonstração `#2` passou pelo parser. A API encaminhou `56234` para `operator_b` e usou `operator_a` nos controles `5623` e `5623456789`, fora do intervalo. O Chrome pelo túnel confirmou login, inventário IPv4 e IPv6, revisão `#2`, simulação e revogação após logout. O registro remoto está em `~/luminor-lab/alpha-releases/update-544b2a4/update.log`.

### Atualização para `20b98b6`

A revisão `20b98b6` adicionou a substituição de prefixo ao simulador. O bundle tem SHA-256 `957a55e8f7d01179f5ca50a9bc28128f70493c9ce06da5887c44244a7bd35358`. O schema ficou na versão 7, conta e credenciais conferiram, e a API continuou a simular as revisões `#1` e `#2`. O catálogo do backup foi validado com `pg_restore --list`.

Na revisão de demonstração `#3`, com ingresso `pbx`, a API confirmou `771234 → 55234`, `771 → 55` e a preservação de `77234`. Pelo túnel SSH, o Chrome exibiu a regra `771 → 55` no primeiro caso e indicou a ausência do prefixo em `77234`. Login, inventário IPv4 e IPv6 e revogação após logout também passaram. O rascunho passou pelo parser e ficou sem publicação nas engines. O registro remoto está em `~/luminor-lab/alpha-releases/update-20b98b6/update.log`.

### Atualização para `c14591a`

O bundle publicado tem SHA-256 `2ea691f36e175549fa97dfec11f7dae717ab24232cfe733765c747312e33b6a4`. A API voltou com HTTP 200, e o schema 7, a conta e as credenciais foram preservados. As revisões `#1`, `#2` e `#3` continuaram a simular pelo mesmo contrato. O catálogo do backup foi lido com `pg_restore --list`.

No rascunho `#4`, a API confirmou `7812345 → 345012`, `78123456 → 3456012` e a preservação de `781234`. O Chrome via túnel mostrou a expressão aplicada e indicou o caso sem correspondência. Login, inventário IPv4 e IPv6 e revogação após logout passaram. O rascunho foi validado pelo parser, e as configurações das engines permaneceram iguais. O registro remoto está em `~/luminor-lab/alpha-releases/update-c14591a/update.log`.

### Atualização para `3cf1696`

O bundle tem SHA-256 `168aae2b750e1ad077c6fc0cb1ba383c9623e2c102993a48a5733d8666471ebf`. A API voltou com HTTP 200, preservou conta e credenciais e simulou as revisões `#1` a `#4`. O schema ficou na versão 7 e o catálogo do backup foi lido com `pg_restore --list`.

Pelo túnel SSH, o Chrome exibiu os dígitos intermediários `7812345` para a entrada `(78)12.345` na revisão `#5` e a substituição por regex que resultou em `345012`. Login, inventário IPv4 e IPv6 e revogação da sessão passaram. A API confirmou HTTP 422 para entrada formatada sem política de normalização, entrada composta só por separadores e entrada com mais de 20 dígitos. O rascunho passou pelo parser e foi mantido sem publicação nas engines. O log remoto está em `~/luminor-lab/alpha-releases/update-3cf1696/update.log`.

### Atualização para `e20a96f`

O bundle tem SHA-256 `dadd192c985961798fb23dc997f9966677dc61737a778acb08d0a17bb41aca78`. A API voltou com HTTP 200 e preservou conta, credenciais e simulação das revisões `#1` a `#5`. O schema ficou na versão 7 e a leitura do catálogo do backup foi confirmada.

A revisão de demonstração `#6` confirmou no Chrome pelo túnel `(11)3245-1234 → +551132451234`. A API também confirmou chamadas móveis e internacionais, preservou 190, 0800 e 0300 e recusou quatro entradas fora da política com HTTP 422. O parser aprovou o rascunho e as configurações das engines permaneceram iguais. Login, inventário IPv4 e IPv6 e revogação após logout passaram. O log remoto está em `~/luminor-lab/alpha-releases/update-e20a96f/update.log`.

### Atualização de segurança para 67fd446

O bundle de `67fd4469d1eeab60b77c2175687cb3b35f0d5007` tem SHA-256 `e28dec0554832e174b2e53537ba8d2335613255e3a74347f72d045849bca67cb`. A instalação usou o bloqueio da fila, registrou schema 7 e confirmou o target habilitado e os três serviços ativos. A API respondeu HTTP 200 em `127.0.0.1:8080`. O PostgreSQL continuou acessível pelo socket Unix. A VM tinha 622 MiB disponíveis após a atualização.

A comparação agregada de estado foi inconclusiva e incluía dados voláteis de duração dos endereços. O instalador confirmou a preservação de interfaces, rota padrão, estado e hashes das engines. Em verificação independente, a rota e as regras de nftables e iptables conferiram com o baseline E.164. A credencial existente autenticou no Chrome pelo túnel. O catálogo do backup anterior listou usuários e revisões. A restauração completa permanece na matriz.

HTTP, login, inventário IPv4 e IPv6, histórico, validação e simulação passaram. O Chrome confirmou `pbx / 7000 → operator_a` na revisão de demonstração `#7` e HTTP 401 para o token revogado após logout. A consulta administrativa refletiu a indisponibilidade das engines durante o ensaio. O catálogo está em `~/luminor-lab/packages/alpha-67fd4469d1eeab60b77c2175687cb3b35f0d5007/backup-catalog.txt`.

### Atualização HMR para 6be1872

O bundle de `6be187202fad6e4805dbb2adc75f459c61176577` tem SHA-256 `24860404fb7f87ef02aa57ebec00037ba887983fe4001f145ce72d2d9451587d`. A atualização sob o bloqueio da fila preservou o schema 7. O instalador verificou o estado e os hashes das engines, confirmou os serviços ativos e obteve HTTP 200 em `127.0.0.1:8080`. O PostgreSQL continuou disponível por socket Unix. A leitura do catálogo do backup anterior foi aprovada.

No Chrome pelo túnel, a revisão existente `#8` mostrou a prévia de INVITE e de resposta, a troca 503 → 502 e a mensagem de erro 422 no formulário. O logout revogou o token. A API também confirmou a correspondência dos hashes de perfil e artefato com o rascunho persistido. O catálogo está em `~/luminor-lab/packages/alpha-6be187202fad6e4805dbb2adc75f459c61176577/backup-catalog.txt`.

### Editor de rotas V2 em 9a22e44

O Alpha recebeu a revisão integrada `9a22e4446581c6c62fd426bd087dbbe13d1513db` em 07/12/2026. O bundle Linux amd64 tem SHA-256 `e5c765d57e58e2ce7d5a2af3dc65b01784ff7e2f878b88c2421dea668e465b62`. A build habilita o editor V2, a criação e validação de rascunhos e o simulador. As ações de publicação e restauração pela interface seguem reservadas para a etapa de ativação das engines. A instalação conservou o parser OpenSIPS lab18.1 e a operação administrativa pelo túnel SSH. [CI 47908816594](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/47908816594) · [CI 47908817713](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/47908817713)

Para reproduzir o mesmo perfil em uma revisão integrada futura, configure as variáveis antes de chamar o empacotador da seção de atualização. Conserve o bundle original e o SHA-256 junto do registro da revisão. O instalador confere o manifesto de uma release já extraída, portanto use a mesma combinação de flags ao repetir sua instalação.

```powershell
$env:VITE_ROUTING_V2 = '1'
Remove-Item Env:VITE_ROUTING_V2_DEPLOY -ErrorAction SilentlyContinue
```

No Chromium pelo túnel, o administrador acessou a tela de interfaces, criou a rota do rascunho `#10` a partir da base de ensaio `#9`, validou com o parser instalado e confirmou `pbx / 7000 → operator_a / 117000`. A simulação conferiu o SHA-256 do perfil `684d6bbe329d0ab70f57e771cf948af229454bbeae4f24e40eff6e802f22d584` e do artefato `b0c843361c08196dd23b2d172fe1343f05f918e1f23d14fceac72c1411bc8e1b`. O logout retornou 204 e o token revogado recebeu 401. As oito revisões anteriores conservaram seus hashes, o banco permaneceu no schema 7 e a conta, o TOTP e os arquivos de credenciais conferiram. O banco terminou com zero registros de implantação.

O target Alpha permaneceu habilitado. Management API, Node Agent e PostgreSQL ficaram ativos, a API respondeu HTTP 200 em `127.0.0.1:8080` e o PostgreSQL manteve o socket Unix. Interfaces, rota padrão, listeners, firewall e configuração das engines conferiram. A VM registrou 563 MiB de RAM disponíveis de 939 MiB e opera sem swap. O backup anterior `20261207T202349Z-6be187202fad6e4805dbb2adc75f459c61176577.8RrdptnP` tem SHA-256 `4383f454df51bd542c72186f5bb3c9dfe8b0d9db91e7c9362ba8cd7cfbb5c301`. O catálogo foi lido pelo pg_restore. As evidências remotas estão em `~/luminor-lab/packages/alpha-editor-9a22e44`.

O ensaio de dependências identificou `auth.so` ausente. Os perfis Digest exigem `opensips-auth-modules` `3.6.10-1`. As oito revisões anteriores usam perfis sem Digest e os rascunhos de ensaio usam as NAPs existentes.

### Dependência Digest e rascunho V2

O pacote oficial `opensips-auth-modules` `3.6.10-1` amd64 foi instalado sob a fila exclusiva. O SHA-256 `9b44abd7c594534b522401787b409547dd8d8dac832040082bbb943d0e7b9f2a` conferiu com o índice Trixie verificado pela chave `6173E83AE3161724CC8A73F781CE21E7049AD65B`. A simulação APT listou uma única instalação. O parser recusou a configuração Digest sem `auth.so`, aceitou com o módulo extraído e repetiu a aceitação com o pacote instalado. As versões da engine, os PIDs e o estado dos serviços, os arquivos de configuração, os listeners, as interfaces, a rota padrão e o firewall conferiram. [Repositório APT oficial do OpenSIPS](https://apt.opensips.org/)

O rascunho `#11`, derivado de `#10`, usa somente uma referência de ambiente para o segredo SIP. A Management API e o Node Agent compilaram e validaram a revisão. O simulador confirmou `pbx → operator_a`, A `6000` e B `117000`. A execução no namespace recompilou o mesmo artefato e confirmou o desafio 407 sobre a URI original, o INVITE com a numeração esperada, a remoção de `Proxy-Authorization` no egresso e a limpeza NG após a resposta 486 do destino. O segredo do ensaio foi aleatório e restrito ao processo de teste. O Alpha voltou a responder HTTP 200, o logout revogou o token e o estado de implantação permaneceu vazio.

| Evidência | SHA-256 |
| --- | --- |
| Perfil da revisão `#11` | `7f9cb879cc1e8f8bdcdd4f5adca323a6278b0a6fd1450e2e5795d15a25157bf3` |
| Artefato OpenSIPS da revisão `#11` | `0796b26ea820530d04df7fb7d88da2c2511767fb694a3d4b7c83c0e841bb0b48` |
| Resultado da chamada `wire/digest-sip.json` | `a4789e6862c8a166b8efab6cd29399a9e12675afcbfe82835e75f97faa034b40` |

O backup `luminor-alpha-v2-checkpoint.uJHForjE` foi restaurado em PostgreSQL 17 descartável, por socket Unix. O schema 7, a conta administrativa, a permissão de leitura da API e os hashes de perfil e artefato das onze revisões passaram. O PostgreSQL persistente manteve o PID e o Alpha respondeu HTTP 200. O backup tem SHA-256 `c59006ea633fc22859621a84fa4057c5f400f9c4d8b736a0a98a4a4704846953` e fica em `/var/lib/luminor-sbc-alpha/backups`. As evidências da instalação, chamada e restauração estão em `~/luminor-lab/packages/alpha-digest-77cc4d9`.

### Recuperação funcional do Alpha

O ensaio com a opção `--runtime` restaurou o backup das onze revisões, recuperou a chave TOTP e a senha administrativa inicial de cópias protegidas e iniciou a Management API e o Node Agent `9a22e44` em namespaces novos de rede e montagem. A API usou o PostgreSQL restaurado por socket Unix com credencial SCRAM temporária e a mesma função restrita de banco. As credenciais ficaram em montagem privada. API e Agent usaram identidades Unix distintas, e o teste confirmou que o Agent não tinha acesso à chave TOTP, ao DSN ou ao socket PostgreSQL. O Agent usou o compilador da release com montagem somente leitura.

Login, consulta da revisão `#11`, validação pelo parser, simulação com A `6000` e B `117000`, logout 204 e recusa do token revogado com 401 passaram. O controle com B esperado `117001` foi recusado mesmo com os hashes corretos. Um link simbólico no arquivo da chave também foi recusado. Uma interrupção por SIGTERM após a inicialização do PostgreSQL descartável confirmou a remoção do ambiente temporário.

O Alpha persistente respondeu HTTP 200. PIDs, listeners, interfaces, rota, firewall e configuração das engines conferiram. O log `recovery-isolated-runtime.txt` em `~/luminor-lab/packages/alpha-digest-77cc4d9` tem SHA-256 `0c8b4bef5ff0f643a0384ec1de8b1017e9789fb00964be3f8b2468628130a210`.

Para repetir, transfira `verify-alpha-restore.sh`, `verify-alpha-restore-runtime.py` e `verify-alpha-console.py` para o mesmo diretório. Use a release correspondente ao backup, um diretório de credenciais recuperadas pertencente a root em modo 0700, com `totp-key` e `initial-admin-password` de root em modo 0600, e um JSON de referência. O JSON recebe `revision_id`, `inbound`, `number_a`, `number_b`, `profile_sha256`, `opensips_sha256` e a lista ordenada `attempts` com `outbound`, `a` e `b` de cada tentativa registrada antes do backup.

```bash
flock -n "$HOME/luminor-lab/aws-suite.lock" sudo -n bash lab/verify-alpha-restore.sh \
  "$backup" --runtime "$release" "$credentials" "$proof_json"
```

### Recuperação de uma conta com TOTP ativo

Com `--runtime-totp`, a primeira API restaurada cadastrou uma conta de ensaio e confirmou o segundo fator. O ensaio gerou um backup do banco descartável, parou a primeira API e o PostgreSQL e iniciou uma nova instância PostgreSQL com diretório de dados próprio. Após o restore, conferiram o hash do registro cifrado e o último passo TOTP consumido. A segunda API recusou login sem OTP, recusou o código já usado ainda na janela válida e autenticou com um código novo. Repetir o código novo recebeu 401. O logout revogou a sessão, e a validação e simulação da revisão `#11` passaram novamente.

Duas repetições passaram com o mesmo SHA-256 `e186b3775fa93d7940bad2c3b480102a7780f8fbbc5ca7164fdd523cb3ac9a1d` nos logs `mfa-final-1.txt` e `mfa-final-2.txt`, em `~/luminor-lab/packages/alpha-digest-77cc4d9`. Os controles de restauração apenas do banco e de login por senha passaram. A seed em claro permaneceu no tmpfs privado. Os processos e arquivos temporários foram removidos, as contagens de usuários, cadastros TOTP e revisões do banco persistente conferiram, e o Alpha retornou HTTP 200.

Para repetir, transfira também `check-p4-identity.py` junto dos três helpers da seção anterior. No mesmo comando, substitua `--runtime` por `--runtime-totp`. O cadastro da conta de ensaio e os códigos TOTP são gerados dentro do ambiente restaurado.


### Reinstalação em Debian limpo com systemd

Na Lightsail, a release `b6c4828` foi instalada em um Debian 13 amd64 descartável com systemd como PID 1, rede privada com apenas loopback e limite de 448 MiB. A instalação usou PostgreSQL 17.12, OpenSIPS 3.6.10-1, `opensips-auth-modules` e o conjunto lab18.1. Os pacotes foram verificados pelo manifesto e instalados com `dpkg` dentro do guest offline. O processo consumiu um pico de 448 MiB sem swap.

A instalação nova aplicou as sete migrações, criou o administrador de ensaio e aprovou o frontend estático, login, inventário, rascunho, parser, simulação e logout. Em seguida o backup `luminor-alpha-v2-checkpoint.uJHForjE` foi restaurado no PostgreSQL do guest por socket Unix. A verificação comparou os SHA-256 do perfil e do artefato de todas as 11 revisões e conferiu a chave TOTP restaurada. O restart do target mudou os IDs de invocação da API, do Node Agent e do PostgreSQL. Depois disso, o administrador recuperado autenticou-se, validou e simulou a revisão `#11` com A/B `6000/117000` e recebeu 401 com o token revogado após logout.

Execute `bash lab/verify-alpha-clean-recovery.sh /run/luminor-recovery b6c4828f8ad7482d9890ef66c34d87261e834728` apenas no guest preparado. Monte a entrada em modo somente leitura com o bundle extraído, `packages/SHA256SUMS` e o conjunto exato de `.deb`, `install-alpha-console.sh`, `verify-alpha-console.py` e `verify-alpha-restore-runtime.py` junto ao executor. O subdiretório `restore` recebe `backup.dump`, `recovery-proof.json`, `initial-admin-password` e `totp-key`. O ensaio manteve o backup e os arquivos locais de credenciais em tmpfs privado. Use tmpfs também para `/etc/luminor/sbc` e `/var/lib/postgresql` no guest. O launcher deve desligar e remover o guest e desmontar o tmpfs ao final.

A raiz filtrada precisou da entrada local de `localhost`. Uma rodada sem o pacote de configuração do parser obteve 503 na validação do rascunho. A repetição com o conjunto lab18.1 passou. O log final em `~/luminor-lab/packages/alpha-clean-b6c4828/guest.txt` tem SHA-256 `774c8b53de6eee6371070fbec60f6c5140a76b0e5f7b43c7b37e0f6da59e8974`. O manifesto dos pacotes tem SHA-256 `1d717482199b1f1ef8729eca939137ef2ca8a4e7f510ad86610beadb4911284e`. Os snapshots do host conferiram, o guest foi removido, a fila foi liberada e o Alpha ativo respondeu HTTP 200.


### Continuidade da telefonia durante a suspensão administrativa

Com o Alpha `b6c4828` ativo, o executor estabeleceu uma chamada SIP/UDP com áudio PCMA nas engines em namespace isolado e confirmou uma sessão NG. O script de pausa suspendeu API, Node Agent e PostgreSQL. Durante os 14,349 s comprovados de suspensão, o tronco concluiu o re-INVITE, os dois endpoints receberam 200 pacotes PCMA após o ACK e as duas pernas concluíram BYE com 200. O RTPengine terminou com zero sessões. O testador confirmou que a porta 8080 estava sem listener durante a pausa. As três unidades retomaram com novos IDs de invocação e o Alpha respondeu HTTP 200 com a mesma release.

```bash
flock -n "$HOME/luminor-lab/aws-suite.lock" sudo -n env \
  LUMINOR_LAB_MODULE_DIR="$HOME/luminor-lab/modules" \
  bash lab/verify-alpha-engine-independence.sh /var/tmp/luminor-alpha-engine-independence
```

A comparação bruta do host registrou apenas a variação do contador de expiração do anúncio IPv6. Ao retirar esse contador da comparação, rotas, interfaces, regras de firewall, listeners e PIDs das engines conferiram. Os dados do ensaio estão em `~/luminor-lab/packages/p5-sdes-reject-0409309/continuity.NFWR3DxQ`. O PCAP `proof/call/call.pcap` tem SHA-256 `e44b32a9a9aecdb7e3cc58bbc33ebc655c9b4875eed73230ea6ea823677a7055`. A fila foi liberada e o namespace de tráfego foi removido.
