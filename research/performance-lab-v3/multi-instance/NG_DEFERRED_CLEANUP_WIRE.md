# P2 · Reconciliação com NG real em daemon descartável

Esta prova usa o mesmo protocolo de `verify_ng_deferred_cleanup.py`. O executor inicia um RTPengine userspace com `--table=-1` e cria dois diálogos sintéticos via NG em `127.0.0.1:22230`. O registro terminal de A simula a confirmação dos dois BYEs. A prova omite o primeiro delete de A e confirma que ele consta no inventário e no query. O RTP de B usa quadros PCMA de fixture com as duas direções em sockets reais.

A primeira reconciliação envia um único delete NG para A. `list` precisa mostrar somente B e `query` de A precisa retornar `Unknown call-id`. A segunda reconciliação exige o mesmo estado e retorna `already_absent` sem emitir outro delete. Cada reconciliação mede 20 quadros antes e 20 depois, em cada direção. O relatório registra os 160 pacotes, a identidade do processo, a geração e os endpoints observados, os SDPs e respostas NG e o encerramento sem processos nem socket NG residuais. O encerramento do daemon descarta B depois das verificações. Nenhuma chamada SIP real é originada.

## Pré-condições e execução

Use um contêiner Docker Linux descartável sem interface além de `lo`, iniciado com rede desativada. Ele precisa de Python 3 com pidfd, util-linux e iproute2 e de autorização para criar namespaces de rede e PID e habilitar o loopback no namespace novo. O perfil de capacidades e o seccomp da bancada precisam permitir `unshare --net --pid --mount-proc`. O único comando que altera a rede é habilitar `lo` no namespace privado recém-criado. Não há aliases, rotas, sysctls, regras de firewall nem módulo de kernel a provisionar.

Em um checkout com este script ao lado da fixture offline, execute no contêiner autorizado:

```bash
timeout 45s python3 -B research/performance-lab-v3/multi-instance/verify_ng_deferred_cleanup_wire.py \
  --runtime /lab/runtime --out /lab/evidence/ng-deferred-wire
```

No Linux local com namespaces de usuário habilitados, use `--local-userns` para criar namespaces privados de usuário, rede, PID e montagem. O executor exige PID 1 sozinho no novo namespace antes de ativar `lo`. O caminho padrão continua exigindo um contêiner Docker isolado. Use um bundle verificado e um diretório de evidências novo em ambos os caminhos.

```bash
timeout 60s python3 -B research/performance-lab-v3/multi-instance/verify_ng_deferred_cleanup_wire.py \
  --local-userns --runtime /lab/runtime --out /lab/evidence/ng-deferred-wire
```

O bundle precisa conter `bin/rtpengine` e `lib/`. O diretório de evidências deve ser novo. O contêiner e o daemon precisam ser exclusivos. O executor escolhe os dois Call-IDs e suas tags, reserva as portas de mídia 30000–30099 e recebe somente o caminho do bundle e a saída. Ele confere a geração do PID, o executável, os namespaces, o inode do socket NG no descritor do filho e o inventário antes de autorizar o delete. O registro de deleção inclui a tentativa e o executor nunca retenta um delete de resultado incerto. O teardown sinaliza somente o filho pelo pidfd que abriu na partida.

A identidade negociada inclui as tags, as portas e o horário de criação observado por NG. O compare-and-delete é uma propriedade da fixture isolada, pois o protocolo NG não oferece comparação atômica. O resultado cobre persistência controlada, deleção dirigida e mídia de B no fio. A investigação do stall OpenSIPS, a perda real de DELETE, o join com BYEs capturados e qualquer aplicação em produção continuam fora do escopo.

## Verificação offline

O adaptador aceitou seis respostas NG retidas de P3.2 e uma do canário P8. A revisão confirmou a geração preservada e as duas pernas, incluindo o endpoint recém-negociado do P3.2 antes de mídia. Os testes locais rejeitam alteração de porta nas duas pernas, troca de geração, inventário incompleto, tentativa de remover B e repetição de delete para A.

## Resultado no Debian local

As duas rodadas em Debian 13 WSL2 com namespaces privados retornaram `deleted` e depois `already_absent`. O replay conferiu um único DELETE para A com resposta `ok` e seis consultas subsequentes de A com `Unknown call-id` por rodada. B permaneceu no inventário até o encerramento e recebeu 160 datagramas PCMA íntegros por rodada, 80 por direção, através das duas reconciliações. O encerramento deixou zero filhos e zero listeners NG. O bundle usado tem SHA-256 do RTPengine `702e6f7fd98f1827bcea8fa7256316cd95bd05b7c9be1dbebc9282506a0356f8`.

Os relatórios brutos estão em `.work/p2-ng-wire-20261226-014623/result.json` e `.work/p2-ng-wire-20261226-014851/result.json`. Os SHA-256 são `0b182b9d2815350e9368596c81c12bd9d063ce95ecc11cd08804b642f4f9fb02` e `8c01888178beec41e1efe8c3ceeb82c602cd06120d5184352d20502db406fc9f`, respectivamente. A segunda rodada inclui a verificação do namespace de PID vazio antes da partida. A suíte multi-instance passou 32 testes. O caminho Docker está pendente de nova execução.

Os controles negativos retornaram código 2 antes de gerar um diretório de evidências. O primeiro exercitou o caminho padrão com uma interface além de `lo`. O segundo manteve outro processo no namespace PID privado. Os diagnósticos estão nos arquivos `.work/p2-ng-wire-negative-20261226-014948-default.log` e `.work/p2-ng-wire-negative-20261226-014948-foreign.log`.
