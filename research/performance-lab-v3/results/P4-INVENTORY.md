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

A prova HTTP consultou o socket do Node Agent. O teste autenticado pelo proxy da Management API, a saúde e as estatísticas por daemon, o CDR e a campanha com todos os serviços do SBC na mesma execução continuam pendentes. Esta série é funcional e não altera os patamares de capacidade.
