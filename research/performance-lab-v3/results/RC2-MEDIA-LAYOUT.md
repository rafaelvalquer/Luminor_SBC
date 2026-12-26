# P4 · Plano conjunto de faixas RTP do RC.2

O pré-flight offline valida em conjunto os dois perfis RC.2, o endereço e
a faixa declarada de cobertura de mídia, as portas efêmeras declaradas e
o pool explícito da instância legada, quando presente. Exige pares
RTP/RTCP completos, faixas disjuntas, NG de cada instância e exclusão de
portas SIP/NG. O JSON guarda os hashes das INIs e os argumentos que o
ensaio entrega ao daemon com `--config-file=none` e `--table=-1`.

~~~bash
python3 -B lab/verify-rc2-media-layout.py \
  --reference "$reference" --optimized "$optimized" --legacy "$legacy" \
  --policy-bind 192.168.56.20 --policy-ports 10000-39999 --ephemeral 32768-60999
~~~

Use os valores efetivos da implantação planejada. `--legacy-absent`
declara ausência do serviço legado no plano. A checagem de firewall é
declaratória e o comando produz somente o relatório. Os testes recusam
colisão RTP com o legado, um NG legado conflitante, sobreposição entre
Reference e Optimized, exclusão insuficiente de portas reservadas,
paridade errada, desvio de interface e cobertura parcial.

## Ensaio de esgotamento e reutilização

O Debian 13 WSL2 executou o artefato interno autenticado RC.2 em um
namespace privado, com um PID 1, somente loopback e ausência de rota
padrão. Os dois daemons usaram a mesma build do RTPengine e mapearam
somente a biblioteca prevista para sua variante. A sonda comprovou o
socket NG por PID e inventários inicialmente vazios.

| Instância | Porta NG | Intervalo de mídia | Pares RTP/RTCP |
| --- | ---: | --- | ---: |
| Reference | 22230 | 31000–31015 | 8 |
| Optimized | 22231 | 31016–31031 | 8 |

Quatro ofertas G.729 simultâneas de Reference ocuparam os 16 sockets do
pool, conforme os inodes possuídos pelo processo. A oferta seguinte recebeu
`Ran out of ports` e ficou fora do inventário. Enquanto Reference estava
esgotada, Optimized preservou sua sessão e conseguiu outra oferta dentro
do próprio pool. Após DELETE, Reference aceitou uma nova oferta na faixa
prevista. As consultas cruzadas por Call-ID falharam e ambos os inventários
terminaram vazios. A medição comprova a alocação NG desse perfil de SDP em
userspace. Capacidade sustentada e transporte de áudio exigem ensaios próprios.

O primeiro preparo foi recusado antes dos daemons. A sonda de interfaces
lia o sysfs do ambiente pai. A repetição consultou as interfaces do
namespace com `ip -o link`. Evidências em
`.work/wsl-rc2-layout-proof-retry-20261226`.

| Artefato | SHA-256 |
| --- | --- |
| `plan.json` | `2e4bfa366ba4b6f6c05f779f96d74955e7369d40517bfd23c6544bf5f8d9bba1` |
| `proof.json` | `c9cc977e210cf93e82c5058be40dd192791b3ddfdfaab12d82d9ecd65847e209` |

## Ativação operacional

As unidades instaladas ainda exigem 30000–30099 e 30100–30199. A revisão
de arquitetura definiu o gate que antecede a ativação opt-in. Um verificador
privilegiado deve aprovar passivamente o ruleset efetivo, a faixa legada,
o namespace e a revisão comum em cada partida. O launcher e o ExecStartPost
devem consumir a mesma aprovação, verificar argv, PID, start_ticks, socket
NG e biblioteca e publicar evidência dentro do limite de 512 bytes do agente.

AUTO e KERNEL têm dependências adicionais. Na versão usada, a sonda
nativa de nftables confirma a existência do alvo e do salto. A ativação
de faixas alternativas também requer provar o seletor UDP completo e a
tabela 43 ou 44. Ensaio de systemd e ruleset de um ambiente descartável
precede qualquer ativação.

## Comparação de snapshot nftables

O pré-flight aceita um snapshot completo no schema JSON 1 e os peers
esperados de uma fonte independente. A extensão é opcional.

~~~bash
python3 -B lab/verify-rc2-media-layout.py \
  --reference "$reference" --optimized "$optimized" --legacy "$legacy" \
  --policy-bind 192.168.56.20 --policy-ports 10000-39999 --ephemeral 32768-60999 \
  --ruleset-json "$snapshot" --sip-peer 192.0.2.10/32 --media-peer 198.51.100.0/26
~~~

O renderizador e o verificador usam as mesmas condições das quatro
regras gerenciadas. O comparador exige a tabela `inet luminor_sbc`,
a cadeia `input` com prioridade e política esperadas e os dois sets
estáticos. Tabelas e ganchos adicionais, NAT, redirecionamentos,
expiração de elementos, alterações de cobertura e mudanças de peers
reprovam o perfil. A revisão do layout incorpora as duas INIs, o
pool legado declarado, os limites efêmeros e o hash da política
renderizada. Handles e contadores variáveis alteram somente o
hash bruto da captura. [Referência nftables](https://netfilter.org/projects/nftables/manpage.html)

Fixtures positivas mantiveram a revisão
`5a83191cfe993a3ca1504a445d4d0997046d11607240862e087ab72f732fb461`
com contadores diferentes. Um intervalo com uma porta a menos foi
recusado. A comparação com `010d6fcd` preservou os bytes de três
políticas renderizadas, incluindo faixa única, intervalo e agregação
de redes adjacentes. O relatório usa
`scope=offline_ruleset_snapshot` e `startup_attested=false`.
Artefatos em `.work/rc2-nft-snapshot-fixtures-20261226`.

| Artefato sintético | SHA-256 |
| --- | --- |
| `baseline.report.json` | `75e29f62afbefab3742dd25e481c4262aa9ac06fed55bf990de6967171e5ca40` |
| `counter-drift.report.json` | `87d515a734baeae08d6b4e0a0ecb3a20667ffffa6913cd75e61706debfba51bf` |

No Debian 13 WSL2, o nftables 1.1.3 extraído dos pacotes Debian
aplicou a política no namespace descartável. Um datagrama de
198.51.100.10 chegou à porta 31000. O datagrama de 203.0.113.99
foi recusado e o contador da regra de mídia aumentou em um.
A coleta completa por `nft -j -n list ruleset` manteve a mesma
revisão do layout antes e depois. Os artefatos em
`.work/wsl-rc2-nft-live-20261226` foram gerados no namespace
`net:[4026532241]`.

| Artefato do ensaio real | SHA-256 |
| --- | --- |
| `before.json` | `3aa17b1e92b580056c28305e3d8aaea12ec6dfc55261a341ffd616a08e64bb5b` |
| `after.json` | `53dd8d7a55c370c71d42e0cd387a3c44076361f5ea5a715a6e86baef92393826` |
| `live-proof.json` | `828aebadff801850107d7bb1466f38b5ed2faf508d604c3fa602d1a01e87ff09` |

A partida real da unidade ainda precisa vincular a coleta à
revisão e à invocação. O gate também verifica fontes externas ao
ruleset, como roteamento, iptables legado, tc/XDP e identidade do daemon.

## Identidade e recursos na partida histórica

A sonda `ExecStartPost` agora confere as faixas históricas no
`/proc/MainPID/cmdline`. Também verifica as opções do launcher, o
modo da unidade, a identidade ELF, o namespace e o inode do socket NG.
A geração do PID e a configuração observada precisam conferir antes
e depois do ping. O wrapper inicial pode executar o daemon dentro
do prazo na mesma geração. Processos substituídos, opções duplicadas
ou portas fora da atribuição falham na sonda.

| Modo | Tabela permitida no argv | `--no-fallback` |
| --- | --- | --- |
| USERSPACE | −1 | Ausente |
| AUTO | −1 ou tabela da variante | Ausente |
| KERNEL | 43 em Reference, 44 em Optimized | Presente |

O status conserva os campos do Node Agent e inclui `start_ticks`,
`port_min`, `port_max` e `table` no limite de 512 bytes. O campo
`table` registra o argv. O encaminhamento em kernel é comprovado
pela prova de fluxos e contadores. A sonda usa as faixas atribuídas
de 30000–30099 e 30100–30199. A ativação de faixas alternativas
continua condicionada à aprovação do ruleset ativo e à revisão
comum por invocação da unidade.

Os testes offline conferiram o argv produzido pelo launcher nos três
modos e o fallback AUTO, a rejeição de duplicatas e desvio de faixa,
a substituição de PID ou inode, o namespace divergente e o tamanho
do status. A suíte systemd passou na validação de sintaxe e agora cruza
o status publicado com `/proc` antes e depois do restart. O ensaio
systemd real permanece pendente.

Duas execuções no Debian WSL2 iniciaram os processos reais em
namespaces de rede e montagem distintos. Em cada uma, `/opt` foi
um tmpfs privado e as duas bibliotecas vieram do pacote RC.2
verificado. A sonda confirmou as faixas históricas, o modo
userspace e a geração de cada daemon antes da primeira oferta.
Depois, cada instância alocou dentro da própria faixa, recusou a
consulta cruzada e drenou o inventário após DELETE.

| Ensaio | Namespace | `start_ticks` Reference / Optimized | SHA-256 do relatório |
| --- | --- | --- | --- |
| Inicial | `net:[4026532241]` | 31510 / 31561 | `13f1b595650051882c691b43c54dd939051c04433adfabdd3b0db5fb911223bf` |
| Repetição | `net:[4026532302]` | 31641 / 31685 | `0bca157dc06360995ee77420bda3d3074356834871a33ed897dfd0be4fef94c5` |

Os PIDs locais foram 23 e 160 nos dois ensaios. Os ticks e o
namespace distinguiram as gerações. Artefatos em
`.work/wsl-rc2-native-startup-proof-retry-20261226`. Esta prova
executa o parser e o ping contra processos reais. A coleta de
`StatusText` pelo Node Agent exige uma bancada com systemd PID 1.
