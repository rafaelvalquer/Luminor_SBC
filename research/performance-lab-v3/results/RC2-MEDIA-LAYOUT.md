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
