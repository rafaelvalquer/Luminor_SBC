# P4 · Orçamento multi-instância

O planejador emite 1×4, 2×2 e 4×1 sob as mesmas quatro CPUs do SBC. Em oito CPUs também permite 8×1. O OpenSIPS compartilha esse orçamento. Cada daemon recebe CPU, socket NG em loopback e faixa de pares RTP/RTCP independente, com reserva configurável. A faixa padrão de 32000 a 63999 não cruza as duas faixas de 100 portas do launcher RC.2, que são usadas na prova histórica.

Exemplo de triagem a 1.000 chamadas. Execute python plan.py --cpus 16,18,20,22 --instances 2 --calls 1000. O orçamento inicial de quatro portas por chamada e a reserva de 25% são entradas do ensaio. Ainda precisamos observar quantas portas são realmente usadas nos modos aprovados e validar distribuição e admissão por instância.

O OpenSIPS 3.6 aceita sets em rtpengine_sock. O ensaio deve fixar o set escolhido na identidade do B2BUA e verificar oferta, resposta, re-INVITE, CANCEL, BYE, DTMF, RTCP, NAT, CDR e drenagem na mesma instância. [OpenSIPS RTPengine](https://docs.opensips.org/manual/3-6/modules/rtpengine/)

Os testes offline verificaram orçamento, faixas disjuntas, portas NG e rejeição do pool insuficiente. A prova Bridge de quatro diálogos confirmou afinidade NG, mídia simultânea e drenagem em 1×4, 2×2 e 4×1. O launcher de produção permanece na configuração vigente. [Evidência funcional](../results/P4-BRIDGE-DUAL.md#quatro-diálogos-em-cada-topologia)

## Contrato para a prova integrada

Em 1.000 chamadas e com reserva de 25%, o planejador reserva 5.000 portas em 1×4 ou 2×2 e 5.008 em 4×1. O cálculo assume dois pares RTP/RTCP por diálogo. O teto deve considerar o uso real em renegociação, áudio e vídeo simultâneos, RTCP mux e tempo de retenção após BYE. A faixa histórica de 100 portas comporta até 25 chamadas de áudio nesse modelo, ou 20 com a reserva.

O layout experimental de 32000–63999 é adequado somente em bancada isolada até verificar a política de mídia e as portas efêmeras do namespace. O renderizador nftables aceita um intervalo, por padrão até 39999. Antes de aceitar faixas alternativas no launcher RC.2, validar ambos os intervalos em conjunto, verificar paridade, colisão e cobertura da política de peers, preservar os defaults e registrar a faixa e o argv vinculados ao MainPID. Em modo kernel, conferir o salto por porta para a chain e tabela de cada daemon. [Launcher RC.2](../../../installer/rtpengine_rc2.py) · [Argv do daemon](../../../installer/rtpengine-runtime.py) · [Renderizador nftables](../../../infrastructure/nftables/render-firewall.py)

A seleção do set deve ocorrer uma vez antes do engage e permanecer no contexto B2B até o último delete. O template atual chama o engage antes de criar a chave B2B. A primeira prova com um daemon por set deve instrumentar a decisão de admissão e conservar o set nos dois sentidos e no retry. A passagem para uso comercial exige uma identidade interna apropriada e separação explícita entre classe de engine e set. [Template P0](../../../engines/opensips/templates/p0.cfg) · [Afinidade RC.2](../../../engines/opensips/compile-trunks.py)

Os gates incluem rejeição de layout incompatível antes da partida, validação do OpenSIPS, tráfego NG no set esperado, alocação e drenagem sem sessões residuais por daemon e regressões de 503→200, CANCEL/487, re-INVITE, UPDATE, ACK com SDP, BYE, NAT, DTMF, RTCP e CDR. A reversão com admissão suspensa exige listas NG vazias. O artefato draft atual permanece sujeito ao gate de publicação comercial.

## Primeiro degrau de carga multi-instância

Use c128 a 10 CAPS com quatro shards SIPp iguais em todos os braços. Mantenha quatro workers de mídia e as mesmas CPUs de SBC, gerador e captura. O 1×4 recebe os quatro shards no mesmo set. O 2×2 recebe dois shards por set, intercalados na ordem de lançamento. O 4×1 recebe um shard por set. O Bridge mantém o set fixo para cada diálogo.

O planejador `plan.py` confirmou o mesmo orçamento de 640 portas, entre 32000 e 32639, para as três topologias no cenário de 128 chamadas com reserva de 25%.

| Topologia | Chamadas sustentadas por daemon | Reserva prevista por daemon | Portas por daemon |
| --- | ---: | ---: | ---: |
| 1×4 | 128 | 32 | 640 |
| 2×2 | 64 | 16 | 320 |
| 4×1 | 32 | 8 | 160 |

O executor de carga usa o plano de portas e o mapa de shards nos três braços. A auditoria correlaciona cada offer, answer e delete por socket e Call-ID, comprova sobreposição e drenagem por daemon e confere RTP pelo diálogo. CPU e RSS são atribuídos pela identidade de cada processo. [Triagem c128 no WSL2](../results/P4-BRIDGE-C128.md#repetição-com-topologia-sustentada)

O controle 2×2 nativo usou os mesmos sockets e pools em um único set, e distribuiu as chamadas de cada shard entre os dois daemons. A extensão de oito CPUs usa oito shards fixos em todos os braços. Os quatro braços 1×8, 2×4, 4×2 e 8×1 passaram no c128 restaurado. [Seleção nativa e oito CPUs](../results/P4-BRIDGE-NATIVE-AND-EIGHT.md)

Os ensaios de carga qualificam o degrau c128. A escolha de topologia para capacidade exige repetir com cargas crescentes e preservar a margem de admissão. Falha de um daemon e o comportamento de seus diálogos continuam em um ensaio funcional separado com o mesmo contrato de afinidade.

## Telemetria por daemon

O resumo de CPU aceita a associação `rtpengine_instances={porta_ng: (pid, start_ticks)}`,
fornecida pelo executor após iniciar os processos. Cada porta informa número de
amostras, intervalos com deltas válidos, segundos de CPU observados, CPU média
em porcentagem de um núcleo e pico de RSS. O resumo só calcula a média da
instância com cobertura integral e invalida a janela quando falta um daemon,
há regressão no contador ou aparece outra identidade RTPengine no escopo.

No Debian WSL2 foram cinco amostras e quatro deltas válidos por daemon.
Uma sequência local de pings NG produziu 0,08 / 0,08 / 0,09 / 0,07 s de CPU
nas portas 22250–22253. A soma de 0,32 s coincidiu com o agregado.
O pico de RSS por daemon ficou entre 30,75 e 31,75 MiB. Relatório
`.work/wsl-p4-process-scope-ng-20261226/probe.json`, SHA-256
`16228fe7f32573e2463b35feb0e42e04a4ecb30115143811f099b50dc6b22852`.
A regressão confirmou rejeição de PID reutilizado. O teste exercitou o
sampler com sinalização sintética. O relatório c128 registra os valores observados durante mídia e carga sustentada.
