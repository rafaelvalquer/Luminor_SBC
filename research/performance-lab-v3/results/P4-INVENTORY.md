# Inventário administrativo P4 por set

Incremento experimental de engenharia convencional para comparar múltiplos RTPengines no SBC completo. O mapa tem origem no layout do ensaio, que já define o set, a porta do daemon e a faixa RTP. A mesma ordem alimenta o roteador e o inventário administrativo.

## Contrato

`LUMINOR_LAB_MEDIA_NG_SETS` recebe uma lista como `43:22230,44:22231`. CLI e Node Agent vinculam o mapa ao inicializar o leitor. O cliente HTTP tem acesso apenas ao inventário do mapa configurado pelo operador. O leitor admite até oito sets com identificadores e portas únicos. Todas as sondas NG usam IPv4 loopback. Configuração explicitamente vazia, erro de protocolo ou endpoint indisponível tornam a consulta indisponível. O Node Agent responde HTTP 503 e a Management API usa seu tratamento de erro existente.

O JSON conserva a lista plana `calls`. No perfil experimental, `instances` acrescenta set, posição inicial, quantidade, limite e indicação de truncamento. A identidade é o par set e Call-ID. Se um set atingir seu limite, o resultado agregado indica que o inventário pode estar parcial. O limite de serialização de 128 KiB evita que o proxy aceite uma resposta maior do que suporta. O valor padrão da configuração continua usando a consulta única em 2223.

## Prova funcional no Docker do Ryzen

O canário usa a imagem `sha256:d5aa1e34af0b3a8482423b6966c4cda8a2533f18e0961cff359607e8b1e94a71`, o runtime de referência selado e CPUs 16,18,20,22 para o SBC e 24,26 para a geração. O contêiner roda sem rede externa, sob a trava compartilhada de laboratório, com quatro chamadas PCMA e verificações existentes de CANCEL, re-INVITE, RTP e BYE. O CLI confronta a distribuição de Call-IDs em cada fase com observação direta dos sockets NG. Nos braços múltiplos, o negativo reserva a segunda porta sem enviar resposta e exige falha do CLI com stdout vazio.

| Topologia | Sessões por set no ciclo 0→4→3→2→1→0 | Endpoint indisponível | SHA-256 de `result.json` |
| --- | --- | --- | --- |
| 1×4 | 0 → 4 → 3 → 2 → 1 → 0 | n/a | `c0ef311896a7b4bd7b6f38f209da94bb1b643901cbb4cf83df5b1b3a45a3d2f1` |
| 2×2 | 0+0 → 2+2 → 1+2 → 1+1 → 0+1 → 0+0 | saída 1, sem inventário parcial | `e4a366eae0901d60d74b39e912fa64cd6978ab29e447a0c73c4fa54f607b5d62` |
| 4×1 | 0+0+0+0 → 1+1+1+1 → 0+1+1+1 → 0+0+1+1 → 0+0+0+1 → 0+0+0+0 | saída 1, sem inventário parcial | `32044458baa27ea8b8615c674cb9f1142341019d62f21122a0268ba1a3de6002` |

A primeira prova está em `.work/p4-inventory-proof-20261227-211253`. O `ng.json` de cada braço registra os seis inventários administrativos e o controle negativo. O `result.json` registra os hashes do binário CLI, do perfil e das capturas. A medição de capacidade, o inventário por set na saúde e as estatísticas por daemon ainda têm gates próprios.

## Segunda série com o Node Agent real

Execute `multi-instance/run_bridge.py` no mesmo perfil Docker, com `--lifecycle --inventory-cli /luminorctl --inventory-agent /node-agent`, para cada topologia da tabela. Os dois binários Linux podem ser gerados a partir deste checkout com `CGO_ENABLED=0 go build -trimpath -o luminorctl ./apps/luminorctl` e `CGO_ENABLED=0 go build -trimpath -o node-agent ./apps/node-agent`. Monte-os nos caminhos acima. A série preservada em `.work/p4-agent-inventory-proof-20261227-211601` usou CLI SHA-256 `01ba1e50c6c8eafe1ca19ddee05904cac4fb4f2f89c1fcb9926d4d8a10e729fd` e Node Agent SHA-256 `168be2acfade8bac1214472bb534e66cbca856dde6139390787c88161b3fd322`.

| Topologia | Estado | HTTP 200 e inventários conciliados | Registros capturados / descartes | SHA-256 de `result.json` |
| --- | --- | ---: | ---: | --- |
| 1×4 | PASS funcional | 6 | 1.424 / 0 | `7fb48202833873307c380797c15db5cd67629fbc174ef66c5368fca19d053d8f` |
| 2×2 | PASS funcional | 6 | 1.523 / 0 | `30bf07b28817bcad7f0baba331d8c42f6fa05e81777749aa4cbc1a8a4cbecac7` |
| 4×1 | PASS funcional | 6 | 1.711 / 0 | `b6e918a3aee1e75c6d6db901b32428862a2731f7de85baf275bf3a9d580d0c92` |

O CLI e o Agent retornaram os mesmos Call-IDs por set que o NG nas seis fases de cada braço. Os negativos do CLI passaram nos dois braços multi-instância. Os três `teardown.json` registram zero processos residuais. Os testes Go cobriram o retorno HTTP 503 do Agent para falha em um set e o limite de resposta consumido pela Management API. A revisão independente do contrato e do código não encontrou bloqueios. Os pacotes alterados passaram em `go vet` e `go test -race`. A suíte Python da bancada passou em 103 testes. O comando geral `go test ./...` aprovou os pacotes de aplicação e internos e falhou ao incluir o utilitário C preexistente `research/performance-lab-v3/network/virtio_sched_tid.c` como fonte Go.

A segunda série consultou diretamente o socket do Node Agent. A série seguinte acrescentou a Management API autenticada. Os canários são funcionais e não alteram os patamares de capacidade.

## Reprodução com Management API e PostgreSQL

Compile também `./apps/admin-bootstrap` e `./apps/management-api` como binários Linux, no mesmo diretório dos outros dois. O PostgreSQL 17.12 roda separado na CPU 28, na imagem local `sha256:e37339d08cb3f4b44d8084748a4f980d4878bef6e60ebfa66195c8215908b88f`. Execute `p4_inventory_postgres.sh /repo/database/migrations /bin-lab/admin-bootstrap` nessa imagem com `--network none --read-only --tmpfs /tmp:rw,size=256m --cpuset-cpus 28`, montando checkout e binários somente para leitura. O script usa um volume novo e exclusivo em `/shared`. Aguarde `/shared/ready` antes de iniciar o primeiro braço.

Monte o volume em `/shared` somente para leitura no contêiner P4 e execute, sob a trava da bancada, os mesmos braços 1x4, 2x2 e 4x1 com os argumentos adicionais `--inventory-api /bin-lab/management-api --inventory-api-credentials "/shared/$arm"`. Mantenha `--inventory-cli`, `--inventory-agent`, `--lifecycle` e o runtime selado. A API escuta apenas em loopback no namespace do ensaio. O socket Unix conecta a API ao banco do braço usando a conta SQL da fixture. Cada rodada requer um volume novo. Ao final, pare o PostgreSQL e remova apenas o contêiner e o volume descartáveis criados para a rodada.

O bootstrap cria o administrador, que provisiona contas descartáveis de viewer e operator. O canário exige HTTP 401 sem login, 403 para viewer e 200 para operator. O operator consulta o inventário ao abrir e ao drenar as chamadas. Nos braços múltiplos, o teste confirma que o segundo daemon parou e que o primeiro ainda responde ao NG, exige HTTP 503 sem inventário parcial e valida novamente a cobertura após retomar o segundo daemon. Ao final, revoga a sessão do operator e verifica HTTP 401 com o token revogado. As evidências incluem códigos e inventários, sem tokens ou arquivos de credenciais.

A série final está em `.work/p4-api-inventory-proof-20261227-212818`. A Management API tinha SHA-256 `f8e7995aba5aba1d78915f14d8eb95a7f951907291edd1ff26812b69fb5054e9` e o bootstrap `e8974eef90c9e5dbc74b5a698b839948ec0397e264e111d990b9944c749d90b9`. Os três braços desmontaram sem processos residuais. A suíte offline passou em 105 testes, incluindo rejeição de inventário parcial em resposta 503 e limite de corpo HTTP. A revisão independente verificou RBAC, fronteira da fixture e recuperação do daemon.

| Topologia | Resultado | HTTP operator nas fases | Falha e recuperação | Capturados / descartes | SHA-256 de `result.json` |
| --- | --- | ---: | --- | ---: | --- |
| 1×4 | PASS funcional | 6 × 200 | n/a | 1.439 / 0 | `249891c87547a179dd2c19b064d2675459eb00a8d19467550bb8caacd858dbf1` |
| 2×2 | PASS funcional | 6 × 200 | 200 → 503 → 200 | 1.577 / 0 | `59cd43fae730468906acee1a15b1daced7e71638f819eaa8f6cc545ed7e5f390` |
| 4×1 | PASS funcional | 6 × 200 | 200 → 503 → 200 | 1.811 / 0 | `2672e60ccf8c034c43b24cf8d8e3e99b194c4c83cee88fe6c6f3c0a7b5be3456` |

O `ng.json` inclui os inventários 200 antes e depois do 503 e identifica o set suspenso 44 e o set de controle 43. Uma tentativa preliminar ficou interrompida por HTTP 429 na sequência de logins. O cliente agora repete uma vez após o intervalo anunciado. Outra tentativa parou num timeout de socket durante o ciclo SIP/RTP de 1×4, sem conclusão sobre a causa. Os diretórios das tentativas foram preservados. Saúde e estatísticas por daemon, CDR, Console e medições de capacidade continuam pendentes.

## Métricas e disponibilidade NG por set

O mapa `LUMINOR_LAB_MEDIA_NG_SETS` habilita o fan-out NG de estatísticas e disponibilidade. As consultas usam IPv4 loopback, em paralelo, com até oito endpoints e prazo de um segundo por coleta. `GET /api/v1/media/health`, protegido por `media:read`, retorna um `reachable` por set mesmo quando outro falha. Esse sinal representa resposta ao ping NG. Saúde de serviço, capacidade e qualidade RTP têm verificações próprias.

O Node Agent conserva o cache de cinco segundos das estatísticas. Se uma coleta renovada falhar em qualquer set, a API de métricas retorna HTTP 503 e o stream emite `unavailable`. O relatório de estatísticas soma gauges e valores absolutos e mantém as amostras individuais. No Prometheus experimental, um contador tem série própria por `set_id` para preservar o reset de cada daemon. Calcule o total de taxas com `sum(rate(luminor_sbc_rtpengine_relayed_packets_by_set_total[5m]))`. O perfil padrão continua expondo as mesmas séries de um daemon. A revisão independente conferiu a janela do cache, o isolamento dos contadores por daemon no Prometheus experimental e o limite de coleta.

Use o procedimento da série autenticada no mesmo Docker e o mesmo mapa de CPUs. Nas seis fases SIP do canário, a sessão por set em Prometheus deve coincidir com o inventário NG. No repouso inicial e após a drenagem, compare os contadores de encaminhamento de cada set diretamente com o NG. Durante a pausa, confirme que apenas o daemon suspenso aparece indisponível e que as métricas voltam após o cache expirar e o daemon responder.

A série `.work/p4-observability-proof-20261227-213459` passou nas 18 fases do ciclo. O Node Agent tinha SHA-256 `107ffba215cfb594d6f597c4875b8f40e0ba863e406637622c03a16b7cb7cafb` e a API `871af0821a0fcb6b6b2da40ef5c5e60225b2e8dffb382a90a136b0e5cb09010f`. Os seis inventários de cada braço e as respostas de saúde e métricas são verificáveis pelo `ng.json`. Os deltas medidos foram os mesmos pelos contadores NG e pelo Prometheus.

| Braço | Pacotes encaminhados por set | Capturados / descartes | Resultado | SHA-256 de `result.json` |
| --- | --- | ---: | --- | --- |
| 1×4 | 504 | 1.470 / 0 | PASS funcional | `eaffa684e36387bba0820f42cd4231c5f3f169b7d4b64cacb6cd556b80e4dc13` |
| 2×2 | 252 + 252 | 1.663 / 0 | PASS funcional | `d41409ced35ad330c013c4e0d3fd4ba0836ead0587be520ab1b5fbbe536c81b1` |
| 4×1 | 126 + 126 + 126 + 126 | 1.987 / 0 | PASS funcional | `439181a319ad6bab061ea38e7777f4140aabb942b2c9323e330c9df9a7db4bba` |

Nos dois braços múltiplos, o set 44 ficou indisponível enquanto os demais continuaram acessíveis. A rota de saúde manteve HTTP 200 com a indicação por set e as métricas retornaram HTTP 503 até a recuperação. Os três braços terminaram drenados e sem processos residuais. Passaram 109 regressões Python, a suíte Go de aplicações e pacotes internos, e vet e detector de corridas dos pacotes afetados. A prova não mede capacidade. Console compilado, serviço CDR e observabilidade de unidade e processo precisam integrar a próxima rodada.

O pré-flight do CDR no 2×2 aprovou `opensips -C` com o runtime selado e os módulos `cfgutils`, `cachedb_local`, `event_datagram` e `event_flatstore` da imagem do canário. A primeira tentativa foi preservada com a falha de resolução de `event_flatstore`. A segunda confirmou o parser, a configuração SHA-256 `4e0e8df4a263b5b86cf76e48c1d0993cf4ea9362e88b59fa7c777cfcf527105e` e os hashes dos quatro módulos em `.work/p4-cdr-parser-20261227-213459/parser-with-flatstore.log`. O teste de início do processo e da escrita de CDR no PostgreSQL permanece pendente.
