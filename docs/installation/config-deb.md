# Pacote Debian de configuração das engines

Em um host Linux de build com `dpkg-deb`, execute a partir da raiz do repositório:

```bash
bash installer/packages/build-config-deb.sh 0.1.0~dev1 /tmp/luminor-config-deb
```

O diretório deve ser novo. O build gera `luminor-sbc-config_0.1.0~dev1_all.deb` e `SHA256SUMS`. O pacote contém o preflight, a sonda NG, exemplos de configuração e unidades systemd. A versão de desenvolvimento abrange as engines SIP e RTP. API, agente e interface administrativa ainda dependem dos seus pacotes.

## Par W2 diferido com perfil de conversão fixa

O cabeçalho `X-Luminor-W2-Fixed-Codecs` identifica a capacidade do trio OpenSIPS, RTPengine e configuração. `negotiated-v1` habilita a projeção do payload negociado. `negotiated-v2` acrescenta a passagem de PRACK no B2BUA e o re-INVITE confiável no relay. O build de configuração confere a versão e os SHA-256 aprovados das duas engines. O instalador exige a mesma declaração nos três pacotes e confere o manifesto e o seletor antes do APT. O launcher confere os artefatos instalados e valida a configuração com `opensips -C`.

O launcher injeta `passthru_prack=1` e `codec_reliable_reoffers=1` somente com o trio `negotiated-v2` e W2 combinado ativo. Nessa modalidade, o perfil compilado precisa carregar `b2b_entities.so` uma vez e deixar a seleção de PRACK e de re-INVITE a cargo do launcher.

Para retornar a `negotiated-v1`, reinstale em conjunto os três pacotes versionados e confira os hashes. A conversão fixa continua disponível com a projeção negociada. Para voltar a um trio W2 sem o cabeçalho, publique ou restaure antes uma revisão compatível e confirme a ativação. O launcher desse trio recusa a partida com código 78 se a revisão ativa exigir conversão fixa em W2 diferido.

O ensaio de PCMA restrito no modo Standard/W2 usa `--rtcp-w2-standard-pcma` nas duas receitas Debian de engine, com `LUMINOR_OPENSIPS_NEGOTIATED_V5=1` e `LUMINOR_RTPENGINE_NEGOTIATED_V5=1` nas respectivas builds. As duas receitas acrescentam `+w2pcma1+w2deferred5` à mesma versão-base. Passe a versão resultante, os dois pacotes e os SHA-256 ao gerador de configuração com `--w2-deferred-pair`. Esse trio tem rastreabilidade própria na matriz. [Escopo e controle](v0.1.0-qualification-report.md#controle-de-política-pcma-no-w2)

O opt-in de bancada `--rtcp-w2-standard-pcma-ports` acrescenta `+w2pcma2+w2deferred5` aos dois pacotes. Use a mesma opção nas duas engines, seguida do gerador de configuração com a versão e os hashes resultantes. O build inclui os patches da projeção 5 nos respectivos `.deb`. A prova cobre PCMA com mudança de portas remotas no W2, com endereços e sockets locais preservados. [Contrato de mídia](../architecture/standard-w2-media-composition.md#projeção-pcma-no-w2) · [Capturas](v0.1.0-qualification-report.md#porta-remota-pcma-no-w2)

### Interfaces RTP nomeadas no par Standard/W2

Os dois arquivos `rtpengine.conf` e `rtpengine-standard.conf` aceitam a mesma lista ordenada de interfaces lógicas. Cada item usa `nome/IPv4-local`, com `!IPv4-anunciado` opcional. Use ponto e vírgula entre itens na linha `interface`. O primeiro item é o padrão do RTPengine e corresponde a `--media-ip` do instalador. O formato legado de um único IPv4 continua disponível com a mesma saída de preflight. [Sintaxe das interfaces no RTPengine](https://rtpengine.readthedocs.io/en/mr12.5/rtpengine.html#interfaces)

Exemplo para um SBC com segundo endereço de mídia local e NAT 1:1.

```ini
interface = inside/192.168.56.20;outside/192.168.57.20!198.51.100.20
```

O preflight valida nomes, endereços, igualdade e ordem da lista e conflito de sockets UDP em todos os binds. A instalação verifica no Linux apenas os endereços locais. A proteção de mídia deve cobrir todos os binds da lista e os peers autorizados. O gerador de firewall aceita `--additional-media-bind` uma vez por endereço adicional. A camada de backup e restauração compara os nomes, a ordem, os binds e os anúncios antes de restaurar.

O preflight foi executado em Debian 13 sem rede com o pacote de configuração reconstruído para o ensaio e engines nap9. Os dois formatos passaram, com o inventário de pacotes do ambiente idêntico antes e depois. No namespace `LuminorP7Recovery:/var/tmp/luminor-named-bind-runtime.SegXV8Sn`, o W2 leu a lista do arquivo e o Standard recebeu um argumento por interface. O NG confirmou os dois binds e suas faixas nos dois processos. A ACL gerada permitiu a origem autorizada e descartou quatro datagramas de uma origem fora da lista, um por bind e faixa. SHA-256 de `relays.json` é `becd4f3a8aa1eaa3efcd59c25628924c8f9fec7c8e86809aa1491d4b8256cd85`. SHA-256 de `policy-applied.txt` é `63005d05cc73409a7e4e821a0055aad7976821c5f95d37d8177ff3e25c651748`.

A seleção individual no Console depende da ligação entre o perfil SIP e as interfaces instaladas. Esta etapa valida o provisionamento dos relays e seus recursos.

### Preflight da capacidade confiável W2

Com `install-v0.1.sh --offline --rtcp-w2-deferred --validate-input`, o preflight aceitou os trios `negotiated-v2` e `negotiated-v1` com o perfil fixo. O trio sem cabeçalho devolveu 78 para esse perfil. Capacidade desconhecida, seletor divergente, cabeçalho ausente em uma só engine, mistura de `negotiated-v1` e `negotiated-v2` com a mesma versão Debian e engine substituída devolveram 1. O build de configuração também recusou o par com capacidade divergente depois de conferir os SHA-256 dos arquivos de teste.

O manifesto `fffaabeb` usa o trio `0.1.0~ngid8defer15+w2deferred1`. O ensaio usou Debian 13, namespace sem saída de rede e armazenamento temporário privado. Os logs com checksums estão em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v1/{preflight,preflight-mixed}`.

### Failover confiável com limite de uma sessão de transcodificação

Em QEMU Debian 13, o manifesto `fffaabeb` instalou, confirmou PRACK no INVITE inicial e nos dois sentidos de re-INVITE, e publicou o perfil com a API autenticada. Passaram as chamadas diretas PCMA/G.729 e PCMU/G.729. O failover do perfil publicado devolveu SIP 503. O RTPengine respondeu ao DELETE do primeiro ramo e recusou a nova oferta para o mesmo Call-ID 8,439 ms depois, com `Codec transcoding session limit reached`.

O teste de bancada com os mesmos motores reproduziu a recusa na primeira iteração. O log confirmou a remoção de toda a sessão anterior, seguida de uma tentativa de criar outra para o mesmo Call-ID. A vaga do pool de sessões era devolvida no destrutor do objeto. O patch `12.5.1.31-release-session-quota-on-call-destroy.patch` devolve a vaga em `call_destroy()` depois de encerrar a mídia, sob o lock de escrita da sessão. O destrutor ainda libera a vaga dos objetos que não chegaram a esse caminho. A revisão independente conferiu esse ponto do ciclo de vida e a proteção dos limites por direção.

Com o binário corrigido, `python3 -B lab/check-p2-transcode-quota-retry.py` exercita 24 failovers com quota de uma sessão. Cada iteração confirma o 503 para um concorrente enquanto a alternativa está ativa e zero sessões NG após o BYE. A fixture usa loopback em namespace privado. Os seriais, logs NG e PCAPs estão em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v1`.

Uma segunda prova reteve deliberadamente uma referência à sessão original em dois binários exclusivos de bancada. O controle anterior devolveu 503 à alternativa. No corrigido, a alternativa completou com 200 antes de soltar a referência. Depois de soltá-la, o concorrente continuou recebendo 503. O BYE liberou a vaga e a chamada seguinte completou com 200. O índice `quota-evidence.sha256` cobre os roteiros, logs e PCAPs desse controle e da série de 24 chamadas.

### Trio confiável corrigido instalado em Debian 13

O manifesto `213a9e3e3714de674b0c56dc1637092c1cf241ae48fecc767627c9090efa4a2a` foi montado sobre o bundle verificado. A revisão de base é `a028dac2`. O manifesto de fontes identifica o launcher, os builders e o patch de quota atualizados. O trio instalado foi `0.1.0~ngid8defer16+w2deferred1`. O SHA-256 do arquivo `bundle-a028dac2-activated.tar.gz` é `202127a5877e9430de8b817a4ac0497deef2b27215212ff4e9a27a5b87845d4f`.

O QEMU Debian 13 sem NIC repetiu a publicação autenticada, o failover e a quota. O verificador decodificou 18 direções de áudio. O perfil sem conversão confirmou PRACK no INVITE inicial e nos dois re-INVITEs, com quatro janelas de RTP e RTCP bilaterais. O perfil com conversão confirmou quatro casos de final sem SDP antes do PRACK, 16 recibos W2 conciliados com SIP, NG e CDR e 12 janelas de RTP/RTCP. Quatro chamadas adicionais confirmaram ambos os 200 para CANCEL e INVITE nas duas leis e nos dois sentidos, com 20 janelas bilaterais.

A troca de pacotes `negotiated-v2 → negotiated-v1 → negotiated-v2` preservou o deployment 1 e o SHA-256 do perfil ativo `fd01f33f19bdd723f2afa1d2e3cbe336f326712151d21997f008642d09f6cd81`. O runtime apresentou os dois parâmetros de sinalização em v2 e os omitiu em v1. A conversão PCMA/G.729 recebeu 40 pacotes por ponta antes e depois do re-INVITE em ambas as versões, com zero sessões NG ao final.

Os roteiros e as provas estão em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v4`. Execute `run-installed.sh` no namespace privado de rede e montagem da bancada e `verify-installed.sh` no host Linux. Consulte `commands.sha256`, `vm-installed/evidence.sha256` e `vm-installed/host-verification.sha256`. O preflight do trio corrigido passou e a fila de patches aplicou em todos os três modos do builder.

### Rollback e retorno do par W2 em VM

Em Debian 13 QEMU sem NIC, o manifesto `289a6fc3` publicou a revisão compatível, publicou a conversão fixa e executou rollback pela API. O executor restaurou o SHA-256 `50043ea6f5f93cecbdc5c7a5376828e1dd035b3d68a674adabc2f6792a60512d`. Com a lista NG vazia, o ensaio trocou OpenSIPS, RTPengine e configuração juntos para o trio `0.1.0~ngid8defer10+w2deferred1`, do manifesto `21ecd5d2`.

A validação da revisão fixa devolveu HTTP 422 e a publicação devolveu 409. A chamada em curso manteve RTP e RTCP bilaterais em 17 janelas durante a recusa. O artefato, a revisão ativa e os PIDs das duas engines conferiram após a solicitação. A reinstalação do trio `0.1.0~ngid8defer13+w2deferred1` e a republicação recuperaram a conversão PCMA/G.729, inclusive após re-INVITE. Houve 40 pacotes por ponta em cada amostra de conversão e zero sessões NG no encerramento.

O primeiro ensaio fez a sonda antes de o OpenSIPS abrir a porta. O roteiro usa agora uma espera limitada pelo listener, além do estado informado pelo systemd. Rode a prova apenas dentro de uma VM descartável sem NIC com os dois conjuntos de pacotes verificados e montados em leitura. A execução usa o perfil Standard/r2 e os tons de laboratório.

```bash
python3 -B lab/check-w2-fixed-package-rollback.py "$profile" "$legacy_packages" \
  "$candidate_packages" "$tone_input" "$evidence/rollback.json"
```

O roteiro da VM e as evidências ficam em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-projection-e444050e-v3/rollback-v2`. O SHA-256 de `qualification.sha256` é `5495ef41c75d34cfcc8421880b96719bed321dc629f291c18d5a64e268ea199d`. O de `evidence/rollback.json` é `c3115d5c30f8ce85d69d2da91a237051baaa3be21ac3028d5434440a4503d2f9`. O ensaio inicial está no diretório irmão `rollback-v1`.

## Preflight W2 em VM com pouca memória

O instalador unificado usa `mktemp -d /var/tmp/luminor-unified.XXXXXXXX` para preparar os artefatos no filesystem em disco. O lock continua em `/run/lock/luminor-sbc-unified.lock`. Reserve espaço suficiente em `/var/tmp` para os pacotes comprimidos, as extrações das engines e o Alpha. O diretório é privado, criado com `umask 077`, e removido pelo trap existente ao concluir ou recusar uma entrada. Após queda abrupta ou SIGKILL, pode restar um diretório privado em disco com material da instalação. A manutenção deve identificar o diretório específico, verificar que nenhuma instalação está ativa e remover os resíduos conforme a política de temporários do host e a proteção dos dados.

O ensaio de 20/12/2026 usou o bundle W2 final de `1ac52da` com o spool corrigido de `a36b8f6`. A comparação foi realizada no mesmo Debian 13 descartável com systemd, 1 GiB, 2 CPUs, namespace de rede só com loopback e `/run` de 100.663.296 bytes. Com a montagem de journal privada e o perfil validado, execute ambos os wrappers com os mesmos argumentos `--release-dir`, `--manifest-sha256`, `--profile`, `--media`, `--private-ip`, `--node`, `--offline`, `--observability-storage`, `--rtcp-w2-capture-id`, `--rtcp-w2-deferred` e `--validate-input`. A versão do bundle anterior retornou código 2 e `No space left on device`. A versão do repositório retornou código 0, inclusive após a tentativa de instalação. O hash incorreto foi recusado e os diretórios temporários de ambas as versões foram removidos. A instalação candidata chegou à migração 20 e falhou posteriormente na inicialização da API por entrega de credencial. A matriz instalada e a homologação integral continuam pendentes nesse ambiente.

Evidências locais em `.worktrees/p7-w2-deferred/w2-scratch-preflight-c8ada06`. Os hashes SHA-256 de `preflight-old.log`, `preflight-current-after.log` e `preflight-negative.log` são, respectivamente, `6595760c91818fb94f24b5235f051197f3673de5c3a53c73b42b5c3e3828654b`, `e62b8a9420f41361fc23235fa3f4df9ffcdf04b517766ab0193fa366eec06bb2` e `e7a1b5f481b073a7418577fc00db1cd23c7b98b9473f6d48b452ccb1d8aff945`. O wrapper anterior tem SHA-256 `56c2a9b7301d1039d0dcdf6056e6f6ce92edabcc2b40d5a4c5d0a5d504640949` e o candidato tem `a22b5bd4478fe45c77db61ed4d376a4e486cb42d662b0842d51591deb7ae023a`.

A revisão independente confirmou a ausência de contrato externo com a área temporária anterior e a preservação de `flock`, dos controles de integridade e da limpeza existente. QG1, QG2, QG8 e QG9 têm evidência para o recorte de preflight. QG5 e QG6 mantêm os controles de lock e permissões, com a limitação de resíduos após interrupção abrupta. QG10 do preflight tem revisão e artefato identificado. A integração completa e o QG6 da entrega nativa de credenciais continuam pendentes no guest. Não houve mudança de processamento SIP/RTP, memória de engines ou caminho crítico de chamadas.

## Reboot persistente W2 em QEMU

A fixture de laboratório usa quatro discos ext4 novos e UUIDs distintos para raiz, journal, entrada somente leitura e evidências. O kernel local é `6.12.122+deb13-amd64` e o QEMU TCG é 10.0.13. O guest tem 1 GiB, duas CPUs e nenhuma NIC. A raiz de origem precisa conter `udev`, D-Bus, os módulos do kernel correspondente e cache APT offline. O pacote completo do kernel usado no último ensaio foi `linux-image-6.12.122+deb13-amd64=6.12.122-1`, com `udev=257.13-1~deb13u1` e `dbus=1.16.6-0+deb13u1`. O bundle de entrada traz o manifesto de artefatos e recebe o wrapper do checkout, identificado no manifesto da fixture.

Execute no host Linux de bancada com as ferramentas QEMU e ext4 disponíveis, usando diretórios novos e o bundle W2 aprovado. Faça a fase `check` somente quando a fase `prepare` e a verificação offline da fila terminarem com status 0.

```bash
sudo bash lab/build-p7-w2-deferred-reboot-fixture.sh CLEAN_ROOT_TAR W2_RELEASE NEW_FIXTURE
sudo bash lab/run-p7-w2-deferred-reboot-qemu.sh NEW_FIXTURE prepare
sudo bash lab/run-p7-w2-deferred-reboot-qemu.sh NEW_FIXTURE check
```

O verificador espera 12 chamadas e 96 recibos W2 antes do reboot, mais três chamadas com admissão suspensa. O host deve verificar a fila em disco após desligamento limpo. Em outro boot ID, o verificador exige montagens e journals preservados, fila vazia, identidade comercial e chaves de cada observação associados aos recibos W2, ausência de expiração ou conflitos e repetição das 12 chamadas. Esses critérios ainda não foram executados até o fim. A fixture testa a entrega nativa de um valor fictício em uma unidade com UID distinto e as mesmas diretivas de isolamento da API antes da instalação.

| Tentativa | Resultado preservado |
| --- | --- |
| `fixture-v3` | Tempo limite dos três dispositivos por UUID na raiz sem `udev`. Serial SHA-256 `1dacc96aedbb0961cd9e2be097b2503e172efc8e257ed59ec3b2b1b3059ef2bb` |
| `fixture-v4` | Montagens passaram. Preflight status 2 por falta de espaço em `/run`. Serial `437c293d0c656bdc5bcd2494462db0a08911c28186e0ed04a6cc4ee48aa82211` |
| `fixture-v5` | Preflight positivo/negativo aprovados após mover scratch para disco. Migrações v20, HTTP 000, status 7. Serial `82fd1a828b6301ed6d8dcec41b02fdaf8bade68e680043fb264f28b046707401` |
| `fixture-v6` | Kernel completo, probe com UID 65534 e diretório `/run/credentials` da unit ausente. Status 1 antes de instalar. Probe SHA-256 `d31f4d2e6c249d684f9c8a1df7a45eb98c91e6a7c9c3f20aed30dc1df99f169c` e serial `1a56a4014d332e1522b37607b85b08d631764f7976f89d5fbe9c4bd1f2dae8fb` |

As evidências e os discos desligados estão no volume Docker `luminor-w2-deferred-reboot-c8ada06`, diretórios `/proof/fixture-v3` a `/proof/fixture-v6`. O SHA-256 do root tar com kernel completo é `5a59d4d591bdbdf571d49a64470a9aba4c5c8c66780d5ca208dfbe1045a3b285` e o da entrada imutável de `fixture-v6` é `10197f7b1aeb467ba110129d52c13a34b2624b9835211d8a859bbde93569a718`. As tentativas preservaram os discos anteriores e o host. A falha nativa também foi registrada na [prova Alpha pareada](lightsail-alpha.md). O próximo ambiente deve comprovar a entrega nativa antes da instalação. A prova funcional Lightsail anterior permanece válida em seu recorte e a instalação persistente e o reboot continuam `BLOCKED` até evidência suficiente.

### Preflight nativo de credenciais em QEMU

Na retomada de `55daf2c`, a leitura do serial preservado de `fixture-v6` confirmou `Detected virtualization docker`. O inode de `/.dockerenv` também foi verificado no disco anterior, em leitura. O filtro `systemd-detect-virt --vm` usado pela fixture aceitava QEMU mesmo quando o systemd classificava o ambiente como contêiner. O builder agora remove os marcadores de contêiner da raiz extraída, recusa ancestrais simbólicos e os executores W2 exigem a detecção completa `qemu`.

O ensaio independente usa a mesma origem Debian 13 fornecida pelo volume `luminor-w2-deferred-reboot-c8ada06`, com kernel `6.12.122+deb13-amd64`, systemd `257.13-1~deb13u1`, QEMU TCG 10.0.13, duas CPUs, 1 GiB e nenhuma NIC. A origem foi montada somente leitura. Em host Linux com QEMU, kernel e initrd fixados, execute:

```bash
bash lab/verify-systemd-native-credentials.sh
bash lab/run-systemd-native-credentials-qemu.sh CLEAN_ROOT_TAR NEW_EVIDENCE_DIR
```

O primeiro comando exige root e systemd PID 1 e cria somente uma credencial fictícia temporária. O segundo prepara uma raiz nova da origem Debian e executa a sonda dentro do guest. A unidade de teste espera o D-Bus. São verificados o UID root, UID 65534 e UID 65534 com `NoNewPrivileges`, `ProtectSystem`, `ProtectHome`, `PrivateTmp`, `PrivateDevices` e `RestrictAddressFamilies` equivalentes à API. O usuário distinto lê o valor entregue e não tem leitura do arquivo de origem. A sonda exige sucesso dos três casos, desligamento normal e SHA-256 da origem inalterado.

As evidências locais estão em `.worktrees/routing-r2-native-credentials*` do worktree `p7-call-export-page`. Os ensaios intermediários são preservados:

| Ensaio | Resultado e SHA-256 do serial |
| --- | --- |
| `routing-r2-native-credentials` | Cópia do disco anterior ainda classificada Docker e espera por discos da fixture. Interrompido. `a7a4e5b108f61c9fa95ec7c1736ad85e61c8ec5f6246055a072a11ef667d7776` |
| `-v2` | Raiz nova sem diretórios do initramfs, kernel panic. `fa7e445b1048ff990d94033c386907870ce84a34fb53a3a0075688c5a829a6a2` |
| `-v3` | Detecção QEMU confirmada. Sonda interrompida ao consultar versão com comando fora do PATH. `42b372659e3ea987280580ba918e83c03b0086b323c5792e03416372970c0110` |
| `-v4` | Detecção QEMU confirmada. Três chamadas systemd-run falharam na unidade de boot sem dependência explícita do barramento. `b8d41d28c45bc0ce45ecdbf834bf4430645f0baef91334b2fba387233e6fc0db` |
| `-v5` | **PASS**. Os três casos terminaram com status 0, incluindo credencial UID 65534 com isolamento. Desligamento confirmado e origem intacta. `a9ee9df30d0ea0e38bdc31629c6cec82a9c458ae9debc8166c0078c7439b13c5` |

O tar original manteve SHA-256 `5a59d4d591bdbdf571d49a64470a9aba4c5c8c66780d5ca208dfbe1045a3b285`. O manifesto `source.sha256` da prova final tem SHA-256 `b5cef9ef5567d099851b9ad20f19e249ad74c90bcbfc05ce648540582958f0db`. Passaram a verificação `bash -n` dos cinco scripts e o controle negativo da sonda no Docker sem systemd PID 1. A revisão independente verificou o oráculo, a detecção e a limpeza limitada à raiz descartável. QG2, QG6, QG8, QG9 e QG10 têm evidência neste recorte.

O próximo gate P7-Routing r2 utiliza o bundle `current` verificado em `.worktrees/routing-r2-bundle-preflight`, perfil Standard com `routing_journal_format: r2` e montagem ext4 exclusiva. A partir da raiz Debian corrigida, o ensaio deve passar pelo instalador integral, conferir UIDs e `LoadCredential` dos serviços efetivos, realizar chamada de failover com áudio e correlação r2, preservar fila e cursor durante a indisponibilidade do PostgreSQL, reiniciar em outro boot ID, reconciliar projeções únicas e executar o downgrade coordenado r1 seguido de retorno r2. O caso W2 histórico de reboot permanece bloqueado até nova execução integral. A capacidade de produção e a homologação funcional na Lightsail seguem pendentes.

### Primeira instalação r2 em QEMU

Em 20/12/2026, sobre `401148f`, o builder de quatro discos ext4 foi estendido para o perfil Standard com Routing Trace r2 e failover. O bundle `current` de `.worktrees/routing-r2-bundle-preflight` manteve o manifesto `5d60609f4aab82823cfb612142c4bdad44bd5cb8c2a88a3823c31b3ec12f9d86`. A origem Debian anterior permaneceu somente leitura e passou a conferência SHA-256. Em QEMU 10.0.13, kernel `6.12.122+deb13-amd64`, systemd 257.13, 1 GiB, duas CPUs e nenhuma NIC, a instalação e o preflight terminaram com sucesso. A API retornou HTTP 200, `goose` migrou a base até a versão 20 e a release `bf9f2552798ed2ebfb90a10eb1dbefdcb9c2e417` foi instalada. Os três casos de credenciais nativas passaram. O digest inválido foi recusado antes do APT e o inventário anterior e posterior aos preflights foi idêntico.

A primeira fase do verificador `prepare` terminou com status 1 após o prazo da sonda de capacidade r2 pós-instalação. A leitura do disco QEMU desligado mostrou `opensips` no GID 102, sem associação no cadastro aos grupos `luminor-cdr-metrics` (991) e `luminor-sbc-evi` (985). As duas associações estão explícitas em `SupplementaryGroups` da unidade de sinalização instalada. A fixture congelada usava `runuser -u opensips`, que não reproduz essa identidade de serviço. O candidato posterior verifica os grupos do MainPID e usa `setpriv` com os grupos efetivos. A validação funcionou com dados sintéticos do oráculo de fila routing, inclusive a negativa de alteração de tronco com envelope recalculado. Os demais ajustes de roteiro exigem correlacionar as tentativas 503/200 no Ladder, os nove eventos pendentes e os dois fatos r2, além de restaurar os cursores anteriores à chamada offline sob parada do writer e spool para forçar a reentrega dos próprios fatos já persistidos. A revisão estática aprovou esses ajustes e a proteção contra iniciar uma fixture pelo modo incorreto. A nova execução integral ainda é necessária.

Artefatos no volume Docker `luminor-p7-r2-reboot-401148f`, diretório `/proof/fixture-v1`, com discos preservados. SHA-256 do serial `0db8668557201b7e4f958dc1dbd2f3b009ae197bc67ae5832dae036dc76a3792`, `input.raw` `ad864561a0793c8ebb36ff5a96d8eae9dd0fcddc3f4de76f1a818cb46f5a9818`, `install.log` (extraído por `debugfs`) `94b5f7b9eed063ede3775f77af0b78bdfedbc36739fb08ae199dc0c35e342846` e `prepare.log` `bf08cf3afb29f053804e09817d566947f6fafb95bacdbb0bdb28b309c0338637`. O host e o guest registraram status 1 e o QEMU desligou normalmente. QG2/QG6/QG8/QG10 têm evidências no recorte de instalação e revisão da correção; QG3/QG5 de chamadas, fila e continuidade permanecem pendentes, assim como o downgrade persistente e QG7.

A segunda fixture usa explicitamente os dois bundles verificados e guarda o disco de entrada imutável. Os comandos no host de bancada, com os diretórios de origem montados somente leitura, são:

```bash
bash lab/build-p7-w2-deferred-reboot-fixture.sh CLEAN_ROOT_TAR R2_BUNDLE NEW_FIXTURE --routing-r2 LEGACY_SPOOL_BUNDLE
bash lab/run-p7-w2-deferred-reboot-qemu.sh NEW_FIXTURE prepare --routing-r2
bash lab/run-p7-w2-deferred-reboot-qemu.sh NEW_FIXTURE check --routing-r2
```

O host só permite `check` após `prepare` terminar com status 0 e verificar offline os hashes de nove arquivos pendentes e dos dois journals. No segundo boot serão exigidos outro boot ID, reconciliação completa, reentrega da chamada offline depois de restaurar os cursores sob manutenção e nova chamada. O mesmo guest testa a transição de pacote r2 para r1 e retorno, interrompendo PostgreSQL e limitando temporariamente a fila routing a um evento para conservar um evento já enfileirado e outro ainda no journal. O par r2 de journal e estado é preservado no mesmo filesystem enquanto o pacote anterior e um par r1 independente operam. Ao retornar, os hashes, o inode, os fatos originais e os registros r1 devem permanecer íntegros. A previsão de 6 sessões, 42 CDRs e 12 tentativas (10 r2 e 2 r1) é um critério de teste. A aprovação depende do resultado real.

A revisão independente do roteiro de downgrade confirmou estaticamente os locks, a preservação de bytes e a reconciliação proposta. A troca de diretórios ocorre com serviços parados, lock de deploy e sem executores concorrentes no guest descartável. O roteiro não constitui uma rotina de manutenção para uso concorrente em produção. A validação dos blocos Python e dos oráculos sintéticos, inclusive a negativa por alteração de destino r1, passou. A execução `fixture-v2` foi iniciada no container `luminor-p7-r2-reboot-401148f-v2`, mesmo volume de evidências, com os discos novos em `/proof/fixture-v2`. A entrada tem SHA-256 `a28a4aef0bf75723258ce0397f27695ed37daf122365e5aa9621f7c0dd697e65`; a origem Debian manteve `5a59d4d591bdbdf571d49a64470a9aba4c5c8c66780d5ca208dfbe1045a3b285`. Para retomar, consulte `docker ps` e o serial da fase em andamento; leia os logs internos da imagem `evidence.raw` somente após o guest desligar. Os códigos `prepare.host-status` e `check.host-status` delimitam a conclusão de cada fase. Não reinicie um guest ativo nem reutilize discos de tentativas interrompidas.

A v2 terminou com status 1 após repetir com sucesso a instalação e a sonda de capacidade com os grupos suplementares. O arquivo `proof/identities-before.txt` contém `luminor-sbc-signaling.service uid=101` e `luminor-sbc-cdr-spool.service uid=995`. A sequência do verificador parou na conferência de `LoadCredential` do spool por `systemctl show` e `grep`; não iniciou chamadas. A unidade instalada contém a declaração esperada, confirmada no disco desligado. A apresentação textual da propriedade é uma hipótese para a falha, pois a v2 não capturou sua saída. A v3 confere cada declaração instalada por `systemctl cat` e mantém a comparação efetiva do arquivo entregue ao processo por `/proc/PID/root`, sem registrar conteúdo ou digest de credenciais. Os roteiros agora registram linha e status em falhas.

O serial da v2 tem SHA-256 `f4b2ff25beb8c838c6e270dc381732f2137dca6560e3ab2b27c873b5e4e53f45`, `prepare.log` `e27f4008fa97e470a94bb8d4208edf855d68764aa7dd9b154191b25e26070089`, `install.log` `17c19a1ed4506ea8226e5cef43b38244249d2f66722df21c50216af63931fbbf` e `proof/identities-before.txt` `0580e143e8b36e31172091fc224e2a064ba0ab378d6c37127063b25cc3115e50`. A entrada permaneceu com o SHA-256 anterior. Os discos ficaram preservados em `/proof/fixture-v2`. A v3 foi iniciada no container `luminor-p7-r2-reboot-401148f-v3`, com novos discos em `/proof/fixture-v3` e os mesmos bundles; seu resultado ainda está pendente.

### Divergência RTP no failover da fixture v3

A terceira fixture, sobre `21a5f89`, passou a instalação, a sonda de capacidade r2 e a conferência das identidades reais. Em `proof/identities-before.txt`, sinalização UID 101, spool UID 995, SIP Trace UID 994, API UID 996, agente UID 999 e mídia UID dinâmica 63114. A comparação dos arquivos presentes em `/proc/PID/root/run/credentials` confirmou `cdr-postgres-dsn`, `sip-trace-postgres-dsn`, `db_url` e `totp_key`, todos com modo 0440 e conteúdo igual à origem, sem guardar os valores ou digests das credenciais.

A chamada 7000, PCMA (PT 8), teve INVITE, 503 da primária, ACK, INVITE da alternativa, 200 e ACK em ambas as pernas. O primeiro envio RTP da ponta de ingresso chegou ao relay, mas a captura revelou origem no socket da tentativa anterior:

| Evidência por perna | Porta RTP de relay |
| --- | --- |
| SDP do INVITE à primária (503) | 20164 |
| SDP do INVITE à alternativa (200) | 20038 |
| SDP do 200 ao ingresso | 20112 |
| RTP de egresso efetivo para alternativa 22000 | 20164 |
| RTP de retorno recebido da alternativa em relay | 20038 |
| RTP de retorno transmitido ao ingresso 21000 | 20112 |

O oráculo `call.sample("failover-media")` recusou a origem `192.168.56.20:20164`, quando esperava `192.168.56.20:20038`. A captura em loopback registrou 14 pacotes, incluindo dez SIP e quatro RTP, sem descartes pelo kernel. A função falhou antes do BYE e do exame da fila ou reboot. A evidência comprova a divergência entre SDP e RTP, e a causa da seleção do socket exige investigação do par OpenSIPS W2 runtime e RTPengine W2. O oráculo de origem deve permanecer estrito. QG3 do failover no bundle e QG5 da continuidade persistente permanecem em aberto.

Os discos e o PCAP sintético permanecem no volume Docker `luminor-p7-r2-reboot-401148f`, `/proof/fixture-v3/evidence.raw`, caminho interno `/proof/online-call/call.pcap`. SHA-256 do PCAP `926cddd1757f430ca9c55db3bd4655bb52574d4419d1c8a0c8e41b8eb1d9e73c`, do serial `1f5c0f136a484a7b27b18ad12380e0cb59b30809be76c69edf9022a925a` e da entrada `d2c2d178f67547df34ad632a3a5b846e196d9b3d8e51e6a7ec9f48e48414d8e9`. O host e o guest registraram status 1. O próximo passo é reproduzir o par em ambiente descartável com captura conjunta SIP/NG/RTP, localizar a transição da perna de saída e comparar com o pacote anterior que passou o failover. Conservar os discos; uma repetição deve partir de hipótese ou correção concreta.

### Comparação do delete-delay no failover

Duas revisões independentes compararam a fixture v3 com o template P0 (`engines/rtpengine/templates/p0.conf`) e as regressões anteriores de mídia. O template define `delete-delay = 0`; o perfil de mídia r2 construído para a VM omite a propriedade e o daemon 12.5.1.31 adota 30 segundos por padrão. A captura SIP/RTP isolada da VM não continha tráfego NG. Para separar essa diferença da seleção de rotas, foi criado `lab/verify-p7-failover-rtp-delete-delay.sh` em Debian 13 descartável, com somente loopback e os pacotes do mesmo bundle. O runner extrai o core OpenSIPS, os módulos W2, as dependências de autenticação e o RTPengine empacotado, gera o mesmo perfil r2 nas duas condições, inicia os binários sem kernel e captura SIP, NG e RTP. O comando é executado uma vez para cada modo em contêiner novo:

```bash
bash lab/verify-p7-failover-rtp-delete-delay.sh R2_BUNDLE default NEW_EVIDENCE_DEFAULT
bash lab/verify-p7-failover-rtp-delete-delay.sh R2_BUNDLE zero NEW_EVIDENCE_ZERO
```

| Condição | Porta primária / alternativa (SDP) | RTP efetivo de egresso | Resultado |
| --- | --- | --- | --- |
| Padrão do daemon | 20132 / 20008 | 20132 | FAIL, status 1, reprodução da divergência da VM |
| `--delete-delay=0` | 20076 / 20116 | 20116 | PASS, 503→200, BYE 200 e zero sessões NG |

O perfil nos dois recortes tem SHA-256 `b842bc1f673265008d0d6883ec804df3ccadbafb0f5633f4dc8dd8a1a94c40b0` e os quatro pacotes verificados têm hashes idênticos nas duas condições. Na captura NG, o `delete` da tentativa com 503 não carrega `delete-delay` explícito, e o `offer`/`answer` subsequente usa `via-branch=br2` no mesmo identificador NG. Com atraso padrão, a chamada é interrompida pelo oráculo de origem e há uma sessão residual antes da finalização da fixture. Com zero, o oráculo confirma os oito pacotes por direção, fonte, payload e sequência PCMA; o BYE e o `list` NG final confirmam encerramento. As capturas registraram 26 e 70 pacotes, respectivamente, sem descarte pelo kernel.

As evidências estão no volume Docker `luminor-p7-r2-reboot-401148f`, diretórios `/proof/failover-delay-default` e `/proof/failover-delay-zero`. SHA-256 do PCAP padrão `f782e243232dc779d51a9161e0876373d302e5c43a9fa4e5e38b2482caeffa35` e zero `343aca41c7b5ac3b5fdf5c11bb0bb40c5031aad1675e37807c5cbbb5b1fd8e67`. Os resultados confirmam a dependência do desvio com a remoção adiada da tentativa substituída nesse par de versões. A configuração explícita do template P0 habilita a regressão já conhecida, enquanto o comportamento com atraso padrão permanece FAIL. A correção durável deve avaliar a liberação imediata apenas no caminho de retry, preservando as regras de outras transições e o oráculo de origem RTP. A homologação persistente r2 permanece pendente.

A fixture v4 adota `delete-delay=0` do template P0 e captura também UDP 2223 para diagnóstico de NG. A execução no container `luminor-p7-r2-reboot-401148f-v4`, diretório `/proof/fixture-v4`, testa os demais gates persistentes com o par atual enquanto a falha de mídia sob atraso padrão é tratada. SHA-256 do disco de entrada `f1e9455d73a7fa8e81194eff13efe55f3b5bb870aa4ba867323b96f4332944a9`. Os resultados desse recorte permanecem pendentes e o critério de mídia do bundle final continua aberto. A revisão de arquitetura identificou que a chave B2B usada como Call-ID NG pode ser reciclada, enquanto o RTPengine mantém o grafo pelo prazo configurado. Essa lacuna de ownership precisa ser verificada antes de aplicar remoção imediata com seleção de todas as branches. A alteração nativa permanece em análise.

### Identidade NG entre chamadas distintas

A revisão do failover encontrou que a chave B2B `hash_index.local_index` pode ser reciclada quando o bucket fica vazio e é usada como Call-ID NG do contexto. O RTPengine pode conservar o grafo anterior durante seu prazo de retenção. A regressão `lab/check-p7-ng-call-identity.py` foi incluída no runner comparativo para verificar essa invariante em contêiner descartável e sem rede externa, com o mesmo par W2 e o prazo padrão:

```bash
bash lab/verify-p7-failover-rtp-delete-delay.sh R2_BUNDLE default NEW_EVIDENCE_DIR identity
```

A chamada A completou mídia PCMA bidirecional e encerrou com BYE. Antes da expiração do grafo no NG, B estabeleceu um novo diálogo com as mesmas URIs e Call-ID SIP distinto. Os dois requests `offer` e os respectivos `answer` carregaram o mesmo Call-ID NG `791.0`. O primeiro ainda estava retido, mas a lista após a segunda oferta exibiu somente uma sessão. A asserção de duas identidades falhou e o runner terminou com status 1 antes de exercitar mídia de B. A captura não demonstra mistura efetiva de áudio entre chamadas; demonstra que não existe separação do identificador NG nesse cenário. Foram registrados 76 pacotes SIP/NG/RTP, sem descartes de captura.

Evidências no volume Docker `luminor-p7-r2-reboot-401148f`, diretório `/proof/ng-identity-default`, PCAP SHA-256 `d6a5e89beb02107e97dcd53de5920080a28d81b7bbcc65f547b332ff3cd9481c`. O candidato deverá preservar duas identidades exclusivas durante a sobreposição, manter o identificador de B durante seu próprio retry, conferir mídia de B antes e depois da expiração de A, além de respeitar o prazo de remoção do BYE de B. O contrato envolve o contexto B2B, o identificador NG, o callback DTMF e os consumidores que hoje usam a chave B2B. A revisão de arquitetura deve verificar ownership e ciclo de vida antes da mudança da engine; o `FAIL` de identidade e o `FAIL` do failover sob atraso padrão continuam abertos.

### Persistência e downgrade r2 na fixture v4

A v4 concluiu a prova local com o bundle instalado e `delete-delay=0` do template P0. O `prepare` reconciliou uma chamada online (sete eventos e duas tentativas), interrompeu o PostgreSQL, executou outra chamada PCMA e parou o writer e o spool. O host verificou os nove arquivos de fila e os hashes dos dois journals no disco desligado, sem dar oportunidade para o coletor drená-los. A entrada imutável permaneceu com SHA-256 `f1e9455d73a7fa8e81194eff13efe55f3b5bb870aa4ba867323b96f4332944a9`.

Boot IDs `deab0fa5-cc81-4d26-ba06-cbb7bf5930ae` e `34ee2211-5d94-4f64-aabf-32833740c25c` comprovaram a mudança de execução. No novo boot, os nove eventos foram recuperados: 2 sessões, 14 eventos e marcos CDR, 4 tentativas. Os cursores de antes da segunda chamada foram restaurados enquanto sinalização e spool estavam parados. A reentrega determinística manteve as mesmas chaves e payloads, filas vazias, EOF dos inodes e bytes dos journals. A terceira chamada funcionou e elevou os totais a 3 sessões, 21 CDR e 6 tentativas.

Para downgrade, o spool foi limitado a um evento, o PostgreSQL foi interrompido e uma nova chamada gerou uma entrada r2 em fila e outra ainda no journal. O par original de journal/estado foi preservado no mesmo filesystem após parada e locks. O pacote `0.1.0~r1lab1` foi instalado, a base devolvida, e a versão anterior operou com seu par r1 independente. O retorno ao pacote `0.1.0~r2lab1` restabeleceu o binário original pelo SHA-256 e reativou o par r2 com os fatos pendentes. Houve uma recusa transitória de capacidade r2 na sondagem do coletor enquanto iniciava; as condições de prontidão passaram antes da chamada de retorno. A troca verificou o estado do dpkg, o hash dos arquivos, a integridade do par r1 arquivado e a reconciliação dos fatos.

As seis chamadas obtiveram `503` da primária, `200` da alternativa e `200` no BYE. Os oráculos de origem RTP, payload e sequência PCMA bidirecional e limpeza NG passaram. A reconciliação final confirmou seis sessões, 42 eventos CDR, 42 marcos e 12 tentativas (10 r2 e duas r1), sem perda, duplicação ou pendências. O console voltou a responder HTTP 200. Os dois boots e o downgrade registraram status 0 e o host confirmou desligamento limpo.

Evidências no volume Docker `luminor-p7-r2-reboot-401148f`, `/proof/fixture-v4`. Os hashes SHA-256, conferidos com a VM desativada sempre que o arquivo estava dentro de ext4, são:

| Artefato | SHA-256 |
| --- | --- |
| `prepare.serial.log` | `8a60b2dc98596895ad3ce9db2b39601cb86fa8fd4bb6b3d1e74784d351b4456f` |
| `check.serial.log` | `4ab17819420b095aa8e2befc657699fd474c961f79d4a91a4df4a6065000d091` |
| `queue-before.sha256` | `b71ffddacb398856d5e2873bb4c085a2f9fab3f52c9eafa4d1ff81cc0a96e0f8` |
| `journals-before.sha256` | `fc3c6d02f6866bc7c99bcef894f77a4aed87dbcd615939dea3703ae4cd9352f0` |
| `/prepare.log` | `842d1f09eefece28deb566d7f338d6fdd6522c59bf676bce2069c39dc5dac17b` |
| `/check.log` | `2a6d0a5306aefb8def1e1f18450a307aa75fa6633bdcd3c252624f60bc56ddc6` |
| `r2-held-before.txt` e `r2-held-after-legacy.txt` | `2a8b29506be51a66805a8918548928ef371e29027fac11a103f65ecbbb8f2395` |
| `final/cdr` | `a059c1054fa483321fa965678f50eec6bace0b31364bdbf5df3b2ab709127158` |
| `final/milestones` | `6d31e36e2204c36a72c8d2f3195f83b99a3de76bb90432d7fdc1adb250fc383f` |
| `final/attempts` | `e4575968790d95b00e693969f5ebf4a98c5d96ad4844949164b808686310df12` |
| `final/sessions` | `a1aaf433b720c848160629d8dd076bbc5e1f798080bff49086c5619e351ee74b` |

QG2, QG3, QG5, QG6, QG8 e QG10 têm evidências no recorte QEMU com `delete-delay=0`. Os FAILs de origem RTP e de identidade NG no atraso padrão continuam registrados. O [contrato de identidade NG](../architecture/rtp-ng-context-identity.md) está em revisão. A prova deve ser repetida com o bundle que incorporar a correção, seguida da homologação funcional autorizada e de capacidade QG7; o recorte v4 não representa a homologação final da P7.

### Pacotes candidatos W2 com re-INVITE adiado

Em Debian 13 amd64, use a mesma versão Debian base para os dois empacotadores. Para compilar offline, forneça o tarball OpenSIPS 3.6.10 verificado em `LUMINOR_OPENSIPS_SOURCE_TARBALL` e o descritor Debian de segurança do RTPengine como segundo argumento. [Fonte Debian](#pacote-do-rtpengine-luminor)

```bash
bash installer/packages/build-opensips-modules-deb.sh 0.1.0~test1 /tmp/luminor-opensips-w2 --rtcp-w2-deferred
bash installer/packages/build-rtpengine-deb.sh 0.1.0~test1 "$RTPENGINE_SECURITY_DSC" /tmp/luminor-rtpengine-w2 --rtcp-w2-deferred
(cd /tmp/luminor-opensips-w2 && sha256sum -c SHA256SUMS)
(cd /tmp/luminor-rtpengine-w2 && sha256sum -c SHA256SUMS)
```

Os dois pacotes acrescentam `+w2deferred1` à versão e declaram `X-Luminor-RTCP-W2-Deferred: sip-ng-receipts-v1`. O OpenSIPS também declara `X-Luminor-RTCP-Windows: w2` e `X-Luminor-OpenSIPS-Runtime: ordered-media-shutdown-v1`. O RTPengine preserva `X-Luminor-RTCP-W2: unix-monologues-v1`. Confira esses campos com `dpkg-deb -f`. O empacotador rejeita versões base no namespace reservado `+w2deferred` e, no OpenSIPS, builds instrumentadas ou sem o core pareado exigido pelo perfil.

Em contêiner Debian offline, a regressão extraiu os dois `.deb`, conferiu os manifestos internos, usou o core OpenSIPS do pacote e sobrepôs os cinco módulos corrigidos aos módulos da distribuição fixada. `lab/verify-p7-rtcp-w2-package.sh` verificou os modos legado e W2 do binário RTPengine. `lab/run-p2-deferred-reinvite.sh` exercitou PCMA e PCMU, com CANCEL originado em cada perna e recuperação ativa desligada. Os ensaios usaram namespaces de loopback com `unshare -mn --propagation private`.

| Pacote de bancada | SHA-256 |
| --- | --- |
| `luminor-sbc-opensips-modules_0.1.0~test1+w2deferred1_amd64.deb` | `b6410b813b1bfba5f1b91b738d96ebd2ec9b8b5e8335ca8761976ebdf0c1b461` |
| `luminor-sbc-rtpengine_0.1.0~test1+w2deferred1_amd64.deb` | `a1b98269e744112091a76d9ac01020e7f638d100ebe3a07676d2c5390c126b18` |

Os logs e manifestos da bancada ficam em `.worktrees/p7-w2-deferred/w2-debian-parity-v1`. Os quatro `w2-journal.json` têm contagens idênticas e SHA-256 `92bcb093a10f805e76503837ee316409be70f73f01269b569b76793f5e4b63fc`. O primeiro build RTPengine rejeitou dois hunks ao ler um arquivo Git com CRLF. A repetição aplicou todos os patches à mesma fonte fixada após normalizar o fim de linha no filtro.

Após aprovar os dois pacotes, gere o candidato de configuração com os hashes do release revisado:

```bash
version=0.1.0~test1+w2deferred1
bash installer/packages/build-config-deb.sh "$version" /tmp/luminor-config-w2 \
  --w2-deferred-pair \
  "/tmp/luminor-opensips-w2/luminor-sbc-opensips-modules_${version}_amd64.deb" "$APPROVED_OPENSIPS_SHA256" \
  "/tmp/luminor-rtpengine-w2/luminor-sbc-rtpengine_${version}_amd64.deb" "$APPROVED_RTPENGINE_SHA256"
```

O pacote de configuração fixa as duas dependências de engine e inclui `/usr/lib/luminor/sbc/rtcp-w2-deferred-pair-v1.manifest`. O manifesto identifica o contrato `sip-ng-receipts-v1`, as duas versões, os hashes dos dois pacotes e os hashes de sete binários extraídos, com caminhos relativos ao diretório das engines. O build de bancada gerou `luminor-sbc-config_0.1.0~test1+w2deferred1_all.deb` com SHA-256 `ece5567c19cdda259bcdb05cca20616bd0befb5ae4f14308f41d7067a8b166e4`. A extração confirmou os sete hashes. O ensaio também aprovou os três modos anteriores de build e recusou dez combinações de versão reservada, SHA-256 incorreto, engine anterior, alteração no binário e diretório de runtime vinculado fora da extração. Os resultados estão em `.worktrees/p7-w2-deferred/w2-debian-config-pair-v3`.

### Preflight do par de engines W2

Para construir o trio com renegociação G.722, defina `LUMINOR_OPENSIPS_NEGOTIATED_V4=1` e `LUMINOR_RTPENGINE_NEGOTIATED_V4=1` nos respectivos empacotadores, ainda com `--rtcp-w2-deferred`. Use o sufixo `+w2deferred3` e os hashes dos dois pacotes resultantes ao gerar a configuração. Os três pacotes têm a mesma versão Debian e declaram `X-Luminor-W2-Fixed-Codecs: negotiated-v4`. A capacidade mantém a seleção de Opus e de reoferta confiável do v3.

O OpenSIPS aplica a projeção nova à ponte RTP/RTP filtrada para G.722 único, sem eventos DTMF, quando o perfil é publicado com `allowed_codecs: ["G722"]`, `telephone_event: false` e sem preferências de codec. O RTPengine exige PT 9, G.722/8000 mono e endereços e portas estáveis nas reofertas. Use o mesmo mapeamento do payload ao longo da sessão. Os patches partem de OpenSIPS 3.6.10 (GPL) e RTPengine 12.5.1.31 (GPLv3). Revise a retirada dos patches quando uma versão upstream reproduzir a mesma renegociação com filtro, áudio bilateral, RTCP e encerramento no ensaio instalado. [Prova NG de referência](v0.1.0-qualification-report.md#renegociação-g722-no-controle-ng-em-bancada)

Use o [instalador unificado](unified-debian13.md#habilitar-rtcp-w2-em-uma-instalação-limpa) com `--validate-input`, uma montagem dedicada real e `--rtcp-w2-capture-id`. Forneça os três pacotes com a mesma versão e Python 3 disponível para verificar o perfil W2 de base. O instalador confere a versão dos pacotes Debian OpenSIPS e auth, as dependências exatas no pacote de configuração, o manifesto do par, os SHA-256 dos dois `.deb` e os sete binários extraídos.

Para a conversão fixa G.711 ↔ G.722, construa as engines com `LUMINOR_OPENSIPS_NEGOTIATED_V5=1` e `LUMINOR_RTPENGINE_NEGOTIATED_V5=1` e use `--rtcp-w2-deferred` nos dois empacotadores. Passe a versão completa com sufixo `+w2deferred4` e os hashes resultantes ao empacotador de configuração. Os três pacotes declaram `X-Luminor-W2-Fixed-Codecs: negotiated-v5`. O instalador verifica a presença do manifesto da conversão fixa e sua correspondência com o runtime OpenSIPS. [Prova de instalação e recuperação](v0.1.0-qualification-report.md#publicação-recuperação-e-rollback-da-conversão-fixa-instalada)

No ensaio Debian offline, passaram o par candidato e os dois controles anteriores com e sem captura W2. Os dez controles recusados incluem seleção W2 ausente, modo de instalação, pacote anterior misturado, marcador ausente, pacote refeito na mesma versão, manifesto duplicado, diretório ligado fora da extração, dependência sem pin exato, versão oficial de OpenSIPS incompatível e Python ausente. O inventário dpkg foi idêntico e o APT instrumentado registrou zero chamadas. Logs em `.worktrees/p7-w2-deferred/w2-debian-pair-preflight-v5`. A prova anterior do bloqueio de todos os candidatos está em `.worktrees/p7-w2-deferred/w2-debian-installer-preflight-v1`.

### Verificação do par W2 instalado

Os launchers do pacote de configuração candidato conferem o estado e a versão no dpkg, os caminhos canônicos e os sete hashes antes de executar qualquer engine. O OpenSIPS exige `loadmodule` com nomes relativos canônicos e controla a lista de diretórios de busca. Os launchers dos pacotes anteriores preservam a seleção normal.

No contêiner Debian descartável, os processos iniciados vieram dos pacotes Luminor. O OpenSIPS escutou em `192.168.56.20:5060` no loopback privado e o RTPengine respondeu `pong` ao ping NG. Ambos recusaram oito controles que cobrem manifesto ausente, em link ou com linha adicional, alteração de cada executável, link no diretório de módulos, versão divergente e estado `reinstreq` no dpkg. Também passaram os controles de hold, restauração do par e quatro testes unitários de encaminhamento. O OpenSIPS recusou `loadmodule` absoluto, `mpath` e `include_file`.

O pacote de configuração usado nesse ensaio tem SHA-256 `948740e96e476f8afda0922e3024d5f09ff2b192b41fe446d7f91d2cd9594564`. Os resultados ficam em `.worktrees/p7-w2-deferred/w2-debian-installed-pair-v5`. Este ensaio verificou os launchers com os binários instalados em contêiner, antes da integração da seleção explícita no instalador.

### Ativação explícita dos recibos W2 de re-INVITE

O pacote de configuração compatível declara `X-Luminor-RTCP-W2-Activation: paired-codec-defer-v1`. Para a instalação limpa, acrescente `--rtcp-w2-deferred` ao comando do instalador unificado com captura W2 e montagem provisionada. Valide os três pacotes e o perfil primeiro com `--validate-input`. O pré-requisito inclui Python 3, NG em `127.0.0.1:2223` e os quatro limites explícitos de direção de codec na seção `[rtpengine]`. Os valores de bancada `codec-direction-limits = 2,2,1,1` correspondem a PCMA/G.729, PCMU/G.729, G.729/PCMA e G.729/PCMU, nessa ordem. Os limites de uma implantação dependem da sua política e da homologação de capacidade.

O instalador mantém o SHA-256 do artefato SIP compilado. A seleção é propagada ao agente, à sinalização, à mídia e ao executor de revisão. Os launchers conferem o par instalado e o OpenSIPS acrescenta as duas diretivas de codec junto com W2. Se a montagem ou o journal estiver indisponível, a renderização omite os três parâmetros em conjunto. A publicação detecta a ausência das diretivas e o rollback pode restaurar a sinalização degradada. O valor da seleção e os hashes da configuração persistente foram preservados durante a perda e a retomada da montagem.

Em Debian descartável, a primeira instalação selecionada passou no parser e iniciou os serviços, mas a primeira chamada retornou 503 porque a admissão por direção estava desativada. Após tornar os quatro limites obrigatórios e validar a política de mídia no preflight e na partida, a matriz de chamadas passou. A validação também confirmou o bloqueio de opções incompatíveis de mídia antes do APT. O ensaio de coleta detectou e corrigiu a [reciclagem histórica do digest NG](../development/call-health-intelligence.md#admissão-w2-com-reciclagem-do-digest-ng). Use o spool atualizado no bundle combinado.

Na rodada final, o Debian 13 limpo iniciou systemd como PID 1, com 1 GiB, duas CPUs, sem rede externa e uma montagem privada para o journal. A verificação ocorreu com o spool corrigido de `a36b8f6`, o Alpha de bancada `4d09b71570165d6710b84caa2234456d39fb34f2` e o executor de publicação recompilado para o ensaio.

```bash
sudo bash lab/verify-installed-rtcp-w2-deferred.sh \
  /var/lib/luminor-observability /caminho/perfil.json 271 /var/tmp/luminor-w2-prova
```

O verificador exige um guest descartável sem interfaces externas e usa um diretório de saída novo. A rodada gerou 12 chamadas em PCMA e PCMU, 96 registros W2, 12 identidades comerciais com 192 observações RTCP no PostgreSQL, zero pendências e zero descartes dos capturadores. O Node Agent aprovou o hash do artefato, e o console retornou HTTP 200.

A provisão do executor administrativo passou em instalação limpa e reexecução. O Alpha anterior sem unidades de deploy pôde reutilizar as unidades do pacote de configuração. A conexão peer local e os controles de mapeamento adicional passaram em PostgreSQL 17. O rerun manteve os hashes de HBA, ident, DSN e da configuração ativa, e as 192 observações existentes. O DSN personalizado continua dependente de validação pelo administrador.

Na instalação final, as publicações de duas revisões registraram operações 1 e 2 como aplicadas. Com a montagem de journal removida do caminho ativo, a operação 3 de publicação falhou e o arquivo anterior permaneceu intacto. A operação 4 de rollback foi aplicada em modo degradado, com SHA-256 ativo `23db0cb1c14380ace9a425e821a907efb2c4507d4274f5640a25b492266aed50`. Após a remontagem, as três diretivas de W2 e codec retornaram e o console manteve HTTP 200. O teste anterior também preservou os hashes de arquivos sombra no filesystem raiz.

| Artefato final de bancada | SHA-256 |
| --- | --- |
| Manifesto do bundle de instalação | `9e85b12f10c808a7ace825ff547342623216e95bb5cb991efd2ee4a6ee969116` |
| Pacote de configuração | `ea8cb7f2d15c33eda1d753b929cd764df29089752b833c58ebe01d9fd39d5601` |
| Pacote CDR/captura | `e827ac3cb8830b6d466752496db17684ed9ef8601c23c3163c74136d4c293a1d` |
| Executor Go de deploy | `2bff4d623cd5f27e1c01dce8807613fff1a7e5244d2b903b2236fef92e447e87` |

Os registros finais ficam em `.worktrees/p7-w2-deferred/w2-deferred-activation-bundle-v6`, incluindo `installed-matrix/postgres-correlation.txt`, `rollback-degraded.json`, `rollback-degraded.log`, `install.log` e os controles de preflight. O Go vet e o Race Detector dos componentes de revisão e Node Agent, a regressão do launcher W2 anterior e os seis testes Python de encaminhamento também passaram. O perfil está validado funcionalmente no Debian descartável. A homologação do bundle em Lightsail, o reboot de VM e a capacidade de produção continuam abertos.

#### Preflight do bundle final na Lightsail

O arquivo de 67.869.158 bytes foi preparado a partir do bundle de bancada da revisão `1ac52da`, com perfil e configuração de mídia usados no ensaio local. A transferência via SSH preservou seu SHA-256. A revisão da rotina corrigiu o registro do status em falhas de propriedade das evidências e de criação do diretório temporário. A repetição usou um staging novo, mantendo o arquivo original por hardlink para evitar duplicar espaço no SSD.

Em um diretório novo sob `~/luminor-lab/packages`, copie o bundle como `bundle.tgz` e o executor `lab/verify-p7-w2-deferred-preflight-lightsail.sh` como `run.sh`. Confira os SHA-256 e execute sob a fila exclusiva:

```bash
flock -w 55 -E 73 "$HOME/luminor-lab/aws-suite.lock" \
  sudo -n bash ./run.sh "$PWD" "$BUNDLE_SHA256"
```

As duas execuções retornaram código zero com a confirmação `RTCP W2 deferred package pair and selected input verified`. O isolamento usou namespace de rede sem rota padrão e montagem privada, com MemoryHigh de 96 MiB, MemoryMax de 128 MiB, 48 tarefas, CPUQuota de 50% e prazo de 120 segundos. O snapshot do host permaneceu igual, incluindo rede, rotas, listeners, hashes da configuração e inventário dpkg, estados das unidades e firewall. O Alpha respondeu HTTP 200. O SSD tinha cerca de 1,3 GiB livres e a memória disponível variou entre 174 e 196 MiB nas medições. O preflight foi concluído sem instalar pacotes ou reiniciar serviços.

| Artefato | SHA-256 |
| --- | --- |
| `bundle.tgz` | `64c02f562a27de56ae2d339cc86999c5045ed3cd05ed502f5d57fdc34109cb5d` |
| Executor revisado | `2d2c97fe590c6635a3c7038d4bdf169440fbad0100499b37b46d8ee7197a5bc8` |
| `before.txt` e `after.txt` | `e2b9b35080bc03abd8a0500e866106089e766abac8d19b96968e9c0c54541e19` |

Os diretórios de prova na VM são `~/luminor-lab/packages/p7-w2-deferred-preflight-1ac52da-20261220` e sua repetição `-r2`. As evidências da rodada revisada estão em `.worktrees/p7-w2-deferred/w2-lightsail-preflight-1ac52da/r2/evidence`. A validação funcional instalada e a campanha de capacidade continuam em aberto na VM.

#### Regressão funcional do par W2 na Lightsail

O executor `lab/verify-p7-w2-deferred-package-lightsail.sh` recebe o mesmo bundle e uma fixture com os arquivos necessários para as chamadas convencionais. A preparação extrai os dois `.deb`, confere seus manifestos internos e sobrepõe os módulos do candidato aos módulos da versão OpenSIPS instalada em um diretório temporário. As engines são executadas em namespace privado apenas com loopback. A preparação e cada cenário têm MemoryMax de 128 MiB e aguarda-se, por até 30 segundos, a reserva de 180 MiB de memória disponível. Os processos e diretórios temporários são encerrados ao final.

Em novo staging, copie o executor como `run.sh`, o bundle como `bundle.tgz` e os arquivos da fixture em `fixture.tgz`. A suíte usa quatro cenários fixos:

```bash
flock -w 55 -E 73 "$HOME/luminor-lab/aws-suite.lock" \
  sudo -n bash ./run.sh "$PWD" "$BUNDLE_SHA256" "$FIXTURE_SHA256"
```

A primeira rodada completou três chamadas em PCMA sem descartes, mas o `tshark` do auditor excedeu 20 segundos na VM. A mesma captura passou nos dois auditores locais. A segunda rodada, com a seleção de captura isolada, completou três chamadas e foi encerrada com código 75 pela reserva de RAM antes do segundo cenário. O snapshot final permaneceu íntegro. A memória voltou a 191 MiB após a limpeza. A terceira rodada manteve a reserva e o limite de memória e aguardou 5, 5 e 10 segundos nos três cenários seguintes. Concluiu as quatro capturas e gravou o inventário SHA-256 dos arquivos de evidência.

Após transferir o diretório `evidence`, execute os auditores convencionais em Debian local, com `tshark` e Python:

```bash
bash lab/verify-p7-w2-deferred-package-evidence.sh /caminho/evidence /caminho/novo-relatorio
```

A rotina exige status remoto zero, snapshots idênticos, quatro marcadores de captura pronta e correspondência integral dos hashes antes de rodar os dois auditores originais. A execução local passou com `PYTHONOPTIMIZE=1` ignorado pelos auditores. As quatro rodadas produziram três chamadas, 24 recibos W2 e três identidades comerciais cada, totalizando 12 chamadas, 96 recibos, 36 CUT, 48 OPEN, 12 CLOSE e 12 identidades. Houve zero descartes e zero sessões restantes. O Alpha respondeu HTTP 200, e o diff dos snapshots permaneceu vazio. O controle de um cenário PCMU em Debian local com auditoria padrão e a recusa de captura sem W2 também passaram.

| Artefato da terceira rodada | SHA-256 |
| --- | --- |
| `bundle.tgz` | `64c02f562a27de56ae2d339cc86999c5045ed3cd05ed502f5d57fdc34109cb5d` |
| `fixture.tgz` | `f17ebe5e6dcfbe8b6af7b26195d8da3b1ab2c88a35a9997635d934d2c192d9ac` |
| Executor | `681fc2e73daf999d34e82d61218535cc6995d6d1ad5716713237b361633748ec` |
| Manifesto da captura | `442db4e8f4e9f5bd4be8fe6217aba5d11d4d6e0d021e648783e54d8b678b9ac3` |
| `before.txt` e `after.txt` | `e2b9b35080bc03abd8a0500e866106089e766abac8d19b96968e9c0c54541e19` |

A execução final está em `~/luminor-lab/packages/p7-w2-deferred-package-1ac52da-20261220-r3`. As evidências ficam em `.worktrees/p7-w2-deferred/w2-lightsail-package-1ac52da/r3/evidence` e os resultados dos auditores em `r3/offline-audit`. A prova funcional na VM usa os binários extraídos dos pacotes, com CDR e journal da fixture. A integração com PostgreSQL e o executor administrativo foi comprovada no Debian descartável da rodada anterior. A instalação persistente em VM e o reboot com journal em disco ainda exigem homologação própria.

### Atualização apenas da configuração

O empacotador aceita versões independentes das engines e grava ambas como dependências exatas. Para produzir a atualização da Lightsail com as engines lab18.1 já qualificadas, use:

```bash
bash installer/packages/build-config-deb.sh 0.1.0-lab18.1+sip1 /tmp/luminor-config-sip1 \
  --engine-versions 0.1.0-lab18.1 0.1.0-lab18.1
```

Antes de aplicar, confira o SHA-256 do `.deb`, faça `apt-get -s --no-install-recommends --no-remove install ./luminor-sbc-config_0.1.0-lab18.1+sip1_all.deb` e confirme que o APT seleciona apenas `luminor-sbc-config`. Use as opções equivalentes na transação real, execute `systemctl daemon-reload` e confira as versões das engines e os hashes das configurações ativas. Guarde o pacote anterior para rollback. O downgrade usa `apt-get --allow-downgrades --no-remove install` com o `.deb` anterior e os mesmos controles. Faça a atualização do laboratório sob `aws-suite.lock`.

Na Lightsail, `0.1.0-lab18.1+sip1` foi instalado em uma transação apenas de configuração. Os binários OpenSIPS e RTPengine Luminor continuaram em `0.1.0-lab18.1`. O pacote aplicado tem SHA-256 `907191c4824d33b4a16f62311ea7a8229addc1069d87f97ef45164e80c361c30`. Ele está em `~/luminor-lab/packages/p7-config-release-16a7822`. A opção SIP permaneceu desabilitada e o Alpha em execução continuou respondendo HTTP 200. [Evidências](../../DEVELOPMENT_PLAN.md#contadores-sip-do-opensips)

Em 14/12/2026, o checkout `6590076` repetiu `lab/verify-config-deb-upgrade.sh` em Debian 13 amd64 offline. A atualização apenas de configuração preservou os arquivos ativos e as engines. O controle misto exigiu a versão exata do módulo OpenSIPS. O downgrade restaurou os hashes iniciais, e o instalador recusou a dependência divergente antes de aceitar o pacote compatível. O ensaio rodou em contêiner com o início de serviços desabilitado.

| Pacote de bancada em `.worktrees/rtpengine-planner-source/goal-6590076-config-deb` | SHA-256 |
| --- | --- |
| `luminor-sbc-config_0.1.0-lab18.1+sr1_all.deb` | `ceaf012aacb93897968e14cf77fcee8fff6ee6bf0e79db1700a44d788435c779` |
| `luminor-sbc-config_0.1.0-lab18.1+sr2_all.deb` | `429a05b27baa63fc49c89994cdf661aac71c16d4b5c0df08048a231e24612dd4` |

### Instalação inicial

Na VM Debian 13 amd64 dedicada, configure o APT oficial da série OpenSIPS 3.6. Confirme que a instalação fornece `b2b_logic.so`, `rtp_relay.so` e `rtpengine.so`. Antes de ativar as unidades Luminor, libere as portas da bancada de serviços padrão que possam ter sido iniciados pelos pacotes de dependência.

```bash
cd /tmp/luminor-config-deb
sha256sum -c SHA256SUMS
(cd /tmp/luminor-modules-deb && sha256sum -c SHA256SUMS)
(cd /tmp/luminor-rtpengine-deb && sha256sum -c SHA256SUMS)
sudo apt install ./luminor-sbc-config_0.1.0~dev1_all.deb \
  /tmp/luminor-modules-deb/luminor-sbc-opensips-modules_0.1.0~dev1_amd64.deb \
  /tmp/luminor-rtpengine-deb/luminor-sbc-rtpengine_0.1.0~dev1_amd64.deb
```

O pacote deixa os exemplos em `/usr/share/luminor/sbc/examples/`. Prepare a configuração com os endereços da bancada e coloque os arquivos em `/etc/luminor/sbc/opensips.cfg` e `/etc/luminor/sbc/rtpengine.conf`. Use os nomes relativos `tm.so` e `rtp_relay.so` nas diretivas `loadmodule`, como nos exemplos. O serviço prepara o arquivo de execução em `/run/luminor-sbc-signaling`, após verificar os hashes e priorizar os módulos corrigidos. Use configurações legíveis pelos serviços e mantenha segredos fora dos exemplos. Para o primeiro ciclo, use o perfil PCMA sem Digest ou TLS. Os perfis com credenciais e certificados ainda precisam de validação sob as unidades systemd.

Para um perfil com Digest, instale `opensips-auth-modules` na mesma versão do OpenSIPS. A combinação qualificada no Alpha usa `opensips-auth-modules=3.6.10-1` e `opensips=3.6.10-1`. Use o índice assinado Trixie 3.6 releases para obter o pacote e seu SHA-256. Confira a simulação da transação antes da instalação e valide o artefato pelo parser. [Dependência Digest e ensaio do Alpha](lightsail-alpha.md#dependência-digest-e-rascunho-v2)

### Exportador SIP opcional

Por padrão o exportador SIP fica desabilitado. Para habilitá-lo em um namespace com processos confiáveis, instale `opensips-http-modules=3.6.10-1` e `opensips-prometheus-module=3.6.10-1` da mesma origem do OpenSIPS fixado. Defina `LUMINOR_SBC_SIP_METRICS=1` em `/etc/luminor/sbc/signaling.env` e `/etc/luminor/sbc/agent.env`. Crie os arquivos que estiverem ausentes, com escrita restrita a `root`, e preserve as demais variáveis dos arquivos existentes. O serviço de sinalização monta o exportador em `127.0.0.1:18888`. O Node Agent usa essa opção tanto na validação da configuração quanto para ler o exportador.

Valide pelo console o perfil gerado pelo compilador antes de reiniciar os serviços. O preparador adiciona somente as dez séries TM na configuração de execução, bloqueia diretivas de módulos conflitantes e preserva o artefato compilado. Use o opt-in com artefatos do compilador. A habilitação exige reiniciar o Node Agent e a sinalização. Para reverter, defina `LUMINOR_SBC_SIP_METRICS=0` nos dois arquivos e reinicie os mesmos serviços. O procedimento recompõe a configuração e mantém as revisões e o banco. [Credencial de coleta e ensaio](lightsail-alpha.md#métricas-sip)

### Estatísticas SIP de recepção

Atualize primeiro a Management API e o Node Agent que reconhecem as séries de recepção. Para habilitá-las, mantenha `LUMINOR_SBC_SIP_METRICS=1` e defina `LUMINOR_SBC_SIP_METRICS_INTAKE=1` nos arquivos `signaling.env` e `agent.env`. Use a mesma opção no serviço que executa a validação e no que prepara o runtime. Antes de voltar a binários anteriores, defina `LUMINOR_SBC_SIP_METRICS_INTAKE=0` nos dois arquivos, reinicie os serviços e confirme HTTP 200 com as dez séries TM.

O grupo acrescenta contadores `core` de requisições e respostas recebidas, descartadas ou inválidas e um gauge `net` de ocupação em bytes da fila de recepção do kernel para os sockets UDP IPv4 do OpenSIPS. A fila TCP e TLS fica fora do conjunto porque o OpenSIPS 3.6 retorna zero para esses transportes. O coletor aceita as dez séries TM legadas ou as 17 séries completas. Perda RTP e descarte na rede exigem medições próprias. [Estatísticas nativas do OpenSIPS](https://docs.opensips.org/manual/3-6/interface-corestatistics/)

O contador `requests_dropped_total` também aumenta quando o B2BUA processa uma requisição em um callback e encerra o processamento antes da rota principal. Interprete-o junto aos contadores de erro e às evidências da chamada. [Recepção no OpenSIPS 3.6.10](https://github.com/OpenSIPS/opensips/blob/3.6.10/receive.c#L220-L236) · [Callback B2B](https://github.com/OpenSIPS/opensips/blob/3.6.10/modules/b2b_entities/dlg.c#L1508-L1517)

### Pacote de laboratório da latência SIP

Em Debian 13 amd64 com `opensips=3.6.10-1`, compile o pacote opcional com `bash installer/packages/build-sip-routing-latency-deb.sh 0.1.0-lab1 /caminho/novo`. Para um build sem acesso à rede, informe o tarball verificado em `LUMINOR_OPENSIPS_SOURCE_TARBALL`. O empacotador fixa o hash da fonte e compila o módulo de forma serial.

O pacote `luminor-sbc-lab-sip-routing-latency` instala o módulo e o fragmento em `/usr/lib/luminor/sbc/lab/sip-routing-latency`. As regras ficam em `/usr/share/luminor/sbc/lab/sip-routing-latency/prometheus.rules.yml`. Confira o manifesto com `cd /` e `sha256sum -c /usr/lib/luminor/sbc/lab/sip-routing-latency/SHA256SUMS`. A instalação não altera configurações nem inicia serviços. O ensaio usa a cópia de execução de um perfil compilado e a API já compatível com o grupo opcional. [Evidência do pacote](../../DEVELOPMENT_PLAN.md#pacote-de-laboratório-da-latência-sip)

### Modo de mídia

Por padrão, a unidade permanece em `USERSPACE`, com usuário dinâmico e sem capabilities. Para ativar KERNEL ou AUTO no Debian 13 com módulo compatível, copie o exemplo para `/etc/systemd/system/luminor-sbc-media.service.d/kernel-media.conf` e ajuste os valores antes de reiniciar as unidades.

- Reserve um ID de 0 a 63 por host, inclusive entre namespaces. O exemplo usa 42. Confirme que nenhum outro processo pode reivindicar esse ID.
- Confira o grupo e a permissão de escrita em `/proc/rtpengine/control`. O exemplo usa o grupo `rtpengine` fornecido pelo pacote Debian. Esse acesso permite controlar tabelas do módulo, por isso deve ficar restrito ao serviço.
- Provisione a regra IPv4 na política de firewall existente após os controles de origem e porta. Use o mesmo ID no alvo da regra e em `LUMINOR_MEDIA_KERNEL_TABLE`. A cadeia padrão é `luminor_rtpengine` e pode ser indicada por `LUMINOR_MEDIA_NFT_CHAIN`. A consulta nativa verifica a presença do alvo e do salto. O operador precisa verificar o ID configurado na regra.

O exemplo dá `CAP_NET_ADMIN` à inicialização para consultar nftables. A sonda de prontidão e a execução do daemon descartam capabilities ambientais e herdáveis, com `NoNewPrivileges` ativo. O grupo suplementar permanece para operar o módulo. Confirme a aceleração com contadores de pacotes por fluxo e marcadores NG. [Ensaio systemd na Lightsail](../development/lightsail-lab18.md#encaminhamento-em-kernel-sob-systemd)

```bash
sudo systemctl daemon-reload
sudo systemctl start luminor-sbc-signaling.service
sudo journalctl -u luminor-sbc-media.service -u luminor-sbc-signaling.service --no-pager
```

O serviço SIP aguarda a sonda NG do RTPengine e valida seu arquivo com `opensips -C`. Na validação, confirme os dois serviços ativos, execute uma chamada PCMA, verifique áudio e consulte os logs. Ao remover o pacote, pare as duas unidades antes de desinstalar. Os arquivos colocados manualmente em `/etc/luminor/sbc/` ficam fora do conteúdo do pacote.

## Instalar pelo script da P3

Na VM, instale previamente as dependências Debian indicadas acima, incluindo os pacotes de módulos e de RTPengine Luminor da mesma versão, e deixe livres as portas das engines. Prepare um diretório com `opensips.cfg` e `rtpengine.conf` de laboratório. O caminho para os módulos é preparado pelo serviço. Use um SHA-256 obtido de uma fonte confiável e separada do arquivo que será instalado.

```bash
sudo bash installer/install.sh --profile standalone --non-interactive \
  --package /tmp/luminor-config-deb/luminor-sbc-config_0.1.0~dev1_all.deb \
  --sha256 "$EXPECTED_SHA256" --config-dir /tmp/luminor-p0-config \
  --private-ip 192.168.56.20 --start
```

O script verifica o pacote, executa o preflight na primeira configuração e instala as duas configurações juntas. Uma segunda execução com a mesma versão e o mesmo conteúdo preserva os arquivos. Se a configuração local divergir ou a versão instalada for outra, o script encerra sem substituí-las. `--start` pede inicialização imediata, sem habilitar os serviços no boot. O script instala somente o pacote de configuração das engines. A instalação de dependências, a atualização de versões e os demais componentes do produto ainda exigem seus próprios fluxos.

[APT do OpenSIPS](https://apt.opensips.org/) · [Arquivos do pacote RTPengine no Debian 13](https://packages.debian.org/trixie/amd64/rtpengine-daemon/filelist)

## Pacote de módulos OpenSIPS corrigidos

Em um host de build Debian 13 amd64 com OpenSIPS 3.6.10-1, instale gcc, libc6-dev, make, flex, bison, patch, pkgconf, libssl-dev e curl. A partir de um checkout confiável:

```bash
bash installer/packages/build-opensips-modules-deb.sh '0.1.0~dev1' /tmp/luminor-modules-deb
(cd /tmp/luminor-modules-deb && sha256sum -c SHA256SUMS)
```

O empacotador de módulos recusa as três opções de instrumentação usadas pelo laboratório.

O pacote exige OpenSIPS 3.6.10-1 e fornece `tm.so`, `rtp_relay.so`, `b2b_logic.so`, `b2b_entities.so` e `rtpengine.so` em `/usr/lib/luminor/sbc/opensips/modules`. Atualize os três pacotes Luminor para a mesma versão. Para verificar o pacote de módulos, extraia o `.deb` com `dpkg-deb -x`, copie o diretório de módulos do fornecedor para um diretório novo e sobreponha as cinco bibliotecas extraídas. Informe esse diretório em `LUMINOR_LAB_MODULE_DIR` no cenário de saturação SIP da P2. O pacote preserva os arquivos do fornecedor. [Ensaios de mídia da P2](../development/media-p2.md)

Em 29/11/2026, o pacote 0.1.0~dev1 foi construído e extraído na VM Debian 13. O SHA-256 do pacote foi 4fbdb4c948563431f88368cf91229933ec7d64a6f4f9ffa42924a2ddf0750236. Os hashes internos conferiram. Com as duas bibliotecas extraídas, o laboratório confirmou 503/ACK para a segunda origem, um único diálogo de saída, 200 pacotes PCMA por ponta e áudio bidirecional na primeira chamada. As unidades padrão das engines permaneceram inativas. Artefatos em /var/tmp/luminor-p3-modules.kFYiiK. SHA-256 de run/call.pcap igual a f8f625d730da0f0da4d09851b4d281093b3b64469e1b8a2f3ee14f1bc285208d.

A verificação seguinte, em /var/tmp/luminor-p3-runtime.4cCUtD, extraiu os pacotes e executou o mesmo preparador usado pela unidade systemd. Simulações de biblioteca ausente e checksum divergente retornaram 69. Com os arquivos íntegros, opensips -C passou, o OpenSIPS abriu 192.168.56.20:5060 apenas no namespace de teste e /proc confirmou os caminhos dos dois módulos Luminor. Uma comparação confirmou que o original foi preservado atrás das duas diretivas mpath do arquivo de execução. O teste não executou dpkg -i nem ativou unidades no namespace principal.

### Variante com drenagem ordenada do journal de mídia

A variante pareada instala o core privado em /usr/lib/luminor/sbc/opensips/opensips junto aos cinco módulos. O launcher usa esse mesmo executável para validar e iniciar a sinalização. Antes de escrever a configuração de execução, compara os seis hashes com os manifestos dos dois pacotes. A variante mantém o OpenSIPS oficial 3.6.10-1 como dependência para os demais módulos e as bibliotecas Debian. Use o perfil gerado pelo compilador ou os exemplos fornecidos, com os cinco módulos carregados por nome relativo. Perfis manuais que apontam diretamente para outras bibliotecas ficam fora dessa verificação de pareamento.

No host de build, use a mesma versão para o pacote de módulos e o de configuração. Passe ao builder de configuração o .deb aprovado, o respectivo SHA-256 publicado com ele e, opcionalmente, a versão do pacote RTPengine que será instalado.

~~~bash
version='0.1.1~p7ordered1'
rtpengine_version='0.1.0-lab18.1'
LUMINOR_OPENSIPS_ORDERED_MEDIA_SHUTDOWN_CANDIDATE=1 \
    bash installer/packages/build-opensips-modules-deb.sh "$version" /tmp/luminor-paired-modules
(cd /tmp/luminor-paired-modules && sha256sum -c SHA256SUMS)
modules="/tmp/luminor-paired-modules/luminor-sbc-opensips-modules_${version}_amd64.deb"
read -r modules_sha _ < /tmp/luminor-paired-modules/SHA256SUMS
bash installer/packages/build-config-deb.sh "$version" /tmp/luminor-paired-config \
    "$modules" "$modules_sha" "$rtpengine_version"
(cd /tmp/luminor-paired-config && sha256sum -c SHA256SUMS)
~~~

Defina rtpengine_version com a versão do .deb aprovado. Para upgrade, guarde os pacotes anteriores, drene as chamadas, pare a unidade de sinalização e instale a configuração e os módulos juntos com APT. Valide o perfil existente com opensips-runtime.sh --check, recarregue as unidades com systemctl daemon-reload e inicie a sinalização. Confirme o caminho do binário em /proc e realize uma chamada de teste. Se o Alpha estiver instalado, execute seu instalador atualizado na mesma janela de manutenção. Ele valida o launcher Debian com uma identidade sem privilégios antes de tocar o Alpha. O Node Agent usa o launcher do pacote e continua recebendo o compilador do bundle ativo. A troca isolada da release Alpha mantém o launcher Debian.

Para reverter, drene as chamadas, pare a sinalização e reinstale os dois .deb anteriores na mesma operação APT com --allow-downgrades. Valide o perfil, recarregue as unidades e inicie o serviço. Se também houver Alpha, repita a instalação do bundle selecionado com o instalador atualizado após restaurar os pacotes legados. Ele recria a projeção do launcher do bundle para o Node Agent. Guarde os arquivos de /etc/luminor/sbc, o banco e os journals durante a atualização e a reversão. A capacidade e a instalação persistente do journal exigem os controles e o armazenamento da P7.

#### Evidência de upgrade e rollback do par

Em 15/12/2026, o ensaio instalou o conjunto legado, atualizou para 0.1.1~p7ordered1 e reverteu para o legado em Debian 13 amd64 sem placa de rede em QEMU. O systemd era PID 1 e as engines rodaram num namespace próprio. O executável registrado em /proc passou do OpenSIPS oficial para o privado e voltou ao oficial. Os mapas confirmaram os cinco módulos do pacote em cada fase. Cada chamada B2BUA entregou 200 pacotes PCMA por ponta e quatro segundos de áudio nos tons esperados. As três paradas concluíram sem sessões RTPengine residuais. O rollback preservou os perfis e o executável oficial. A prova comparou interfaces, endereços, rotas e listeners e removeu o namespace. Em contêiner sem rede, o APT recusou instalar apenas a configuração pareada. A instalação e o downgrade conjuntos passaram com as fontes de pacotes externas desativadas. A primeira execução do APT foi obtida com --no-download, que impediu a importação dos arquivos locais. A repetição mantém a rede isolada e usa fontes vazias. Evidência em .worktrees/p7-ordered-media-shutdown-20261215-124710/paired-apt-control.L1vVV1SB/.

Os controles com core ausente, manifesto de configuração ausente, módulo alterado com manifesto local regenerado e ausência simultânea do core e dos dois manifestos retornaram 69 e conservaram a configuração anterior. No systemd, o último controle produziu systemctl start=1 e ExecStartPre=69, com zero sockets SIP no namespace. A primeira tentativa de boot não iniciou o executor da prova. A repetição vinculou a unidade ao target do guest e completou a suíte.

Os módulos oficiais Flatstore, HTTP e Prometheus carregaram com o core privado no contêiner Debian offline. A primeira execução de preflight identificou a ausência dos módulos HTTP no contêiner. Com os pacotes locais conferidos por SHA-256, a segunda expôs media_observations_enqueued e waiting_udp pela interface local. Também passaram 92 regressões Python e a revisão independente do empacotamento.

A prova em QEMU está em .worktrees/p7-paired-package-proof-upgrade-sync/evidence/result/. SHA-256 do status 795769b2a0fd3f092f5877a0e9c529d43ac0962ee8b12254326d8d9556cd3a12 e do PCAP pareado f9a830711b016d604848be008b7402a7f5d92e6506e632358597fb7386f922d6. SHA-256 dos .deb testados: módulos 0a467cc0d188db9dba83af366c959ab6311818209f38f5bb390cef5c5cbd51f3 e configuração 250778772be969dd84e43fde360b13bddc1c6d59706b4ac701690e4baa0fce05. O pacote de módulos foi reversionado após a compilação, com conteúdo, permissões e proprietários conferidos na extração. O controle do contêiner fica em .worktrees/p7-ordered-media-shutdown-20261215-124710/paired-stock-module-control.YWIB0lwQ/.

A revisão QG1/QG9/QG10 inspecionou o vínculo entre os .deb, o launcher e o rollback. As chamadas e os negativos cobrem QG2/QG3/QG5/QG6/QG8 no recorte do empacotamento e da ativação base. Esta etapa preserva o código C já verificado no QG4. O ensaio de capacidade QG7, o upgrade coordenado do Alpha com o pacote pareado e a instalação persistente do journal na Lightsail seguem pendentes.

#### Par OpenSIPS na Lightsail

Em 15/12/2026, os cinco .deb de teste foram conferidos e extraídos na Lightsail sob a fila exclusiva. As unidades transitórias projetaram a árvore de cada pacote em montagem privada e executaram as engines em namespace só com loopback, sem rota padrão. A primeira tentativa mostrou que /run é montado com noexec e parou antes das chamadas. A repetição usou scratch temporário executável sob /var/lib e limpou esse diretório e o namespace.

O executável observado passou de /usr/sbin/opensips ao core privado e voltou ao oficial. Foram conferidos os cinco módulos em /proc a cada fase. Cada chamada B2BUA completou 200 pacotes PCMA por ponta, sem duplicatas ou amostras ausentes. A análise confirmou quatro segundos de áudio, com tons de 880 e 440 Hz, e a lista do RTPengine terminou vazia nas três fases. O controle com core ausente falhou antes de escutar SIP, com systemctl start=1 e ExecStartPre=69.

O inventário dpkg, os perfis, os PIDs de SSH e dos serviços administrativos, o estado das engines, o firewall, as interfaces, as rotas e os listeners conferiram. As engines do host estavam inativas antes e depois e o Alpha respondeu HTTP 200. O rollback desta prova consistiu em reprojetar os pacotes legados em outra unidade transitória. O ensaio de instalação e downgrade com dpkg e APT foi realizado no recorte offline descrito acima.

As evidências remotas estão em /home/admin/luminor-lab/p7-paired-package.nnssbjmO/evidence e a cópia local em .worktrees/p7-paired-opensips-lightsail-exec-proof/evidence/. O SHA-256 do status é cd71b4e49772d598aab0c110d0b367b7d586922606cbaeaa67daeb6c665ed2b3 e o do PCAP pareado é ed20aabd8405651d6db6b9d06478c936261acc6fecca628df8a4a4c680902397. O snapshot comparativo invariants.diff ficou vazio. A promoção persistente do par, o volume dedicado para ativar os journals e o QG7 permanecem pendentes.

## Pacote do RTPengine Luminor

No Debian 13 amd64, prepare as dependências de compilação, `dpkg-dev` e o daemon Debian `12.5.1.31-1+deb13u1`. Com `deb-src` de `trixie-security` habilitado, atualize os índices assinados do APT e obtenha o conjunto de fontes no mesmo diretório. O empacotador verifica o SHA-256 do `.dsc`. O `dpkg-source` verifica os arquivos associados e aplica a série Debian antes dos patches Luminor. O `dpkg-shlibdeps` registra as dependências do binário. [Aviso DSA-6683-1](https://security-tracker.debian.org/tracker/DSA-6683-1) · [Fonte oficial](https://packages.debian.org/trixie/rtpengine-daemon)

```bash
fonte=$(mktemp -d)
(cd "$fonte" && apt-get source --download-only rtpengine=12.5.1.31-1+deb13u1)
dsc=$fonte/rtpengine_12.5.1.31-1+deb13u1.dsc
bash installer/packages/build-rtpengine-deb.sh 0.1.0~dev1 "$dsc" /tmp/luminor-rtpengine-deb
(cd /tmp/luminor-rtpengine-deb && sha256sum -c SHA256SUMS)
```

O pacote depende do daemon Debian `12.5.1.31-1+deb13u1` e instala o executável Luminor em `/usr/lib/luminor/sbc/rtpengine/rtpengine`. O inicializador confere o manifesto instalado junto ao binário antes de usá-lo, inclusive na verificação de encaminhamento em kernel. As configurações e os arquivos do fornecedor são preservados.

Em um perfil de mídia, `telephone_event: false` ativa a filtragem de payload RTP por padrão. Para perfis com `telephone_event: true`, habilite `strict_rtp_payloads: true` quando precisar da mesma política. O compilador aceita `strict_rtp_payloads: false` para manter apenas a política SDP em configurações legadas. Quando a filtragem é exigida, o OpenSIPS só usa o SDP devolvido por um RTPengine que confirme `strict-payloads` na resposta NG.

## Evidência de instalação completa em 29/11/2026

O runner `lab/verify-p3-systemd.sh` recebe os pacotes de módulos OpenSIPS, RTPengine e configuração, cada um seguido do respectivo SHA-256. Os últimos argumentos são o IPv4 privado do host e um diretório novo de evidências. Execute como root em uma VM Debian 13 dedicada sem instalação Luminor. Ele instala os pacotes, cria um namespace só com loopback e configura o systemd para ativar as engines exclusivamente nesse namespace. Ao sair, para os serviços e remove o namespace. Os pacotes, a configuração de laboratório e os drop-ins permanecem. Com o namespace ausente, as unidades ficam inativas.

No Debian 13.7, a primeira execução do instalador passou no preflight e a reexecução iniciou as duas unidades. O identificador de namespace em /proc confirmou o isolamento de ambos os processos. A chamada SIPp completou com dois Call-IDs, 200 pacotes sem lacunas por ponta e os dois tons aprovados em 20/20 janelas. O host principal ficou sem listeners SIP, NG ou RTP nas portas do laboratório.

O instalador recusou hash incorreto, configuração divergente e pacote de outra versão. A remoção e a reinstalação de luminor-sbc-config preservaram os hashes dos dois arquivos em /etc/luminor/sbc. Em verificações separadas, o preflight recusou IP não atribuído, porta ocupada em loopback, afinidade de um vCPU e instalação existente.

| Evidência na VM | Diretório |
| --- | --- |
| Instalação, journal, listeners e chamada | /var/tmp/luminor-p3-systemd.RlLkim/run |
| Rejeições de hash e configuração | /var/tmp/luminor-p3-negative.z0gvdM |
| Recusa de versão, remoção e reinstalação | /var/tmp/luminor-p3-removal.MRvMK7 |
| Casos negativos do preflight | /var/tmp/luminor-p3-preflight.0sMsYW |

SHA-256 do PCAP da chamada igual a ee2432e808af6eabc1ea7b3c17b60efdd34e9472c47260d83a5eb14a0cd7c9e5.
