# Engine experimental do laboratório

## Escalonamento e filas UDP no G.729 c2000

O [patch de diagnóstico](g729-c2000-api6-trace-diagnostic.patch) aplica-se
sobre `2fd4106b8638f370344e3490eefd6ba49806580e`. Seu SHA-256 é
`9857928eff9727c257bdf51c945ec3454bb3c9c9981a229220206866a13ff663`.
A revisão validada offline é `7ca8fee9880178e9884f1bc7c74f20b6938eb651`.

O launcher aceita `LUMINOR_NATIVE_SCHED_DIAGNOSTIC=api6` no perfil
G.729 RC.1 c2000/300 s, 10 CAPS, 4×1, quatro shards, API na CPU 6 e
recepção SIPp exata. Os recorders, Console, CDR, SIPp e isolamento da
bancada seguem o perfil de carga. O trace é privado, dura 6 s e usa
relógio monotônico, 8.192 KiB por CPU e a ocupação das quatro CPUs
de mídia. O laudo de escalonamento exige o primeiro recorte,
observação local e externa e zero perda na janela de diagnóstico.

O wrapper Ryzen `run-rc1-g729-sipp-rx.ps1` aceita
`-SchedulerDiagnostic -Arm cpu6 -Calls 2000 -Window 300` com
`-Revision 7ca8fee9880178e9884f1bc7c74f20b6938eb651`. Acrescente
`-CheckInputsOnly` para verificar a revisão, os binários e o espaço
reservado sem iniciar tráfego. A execução usa a trava da bancada e
acrescenta `-tracefs` ao nome da evidência. Aguarde o término da
qualificação direta do gerador antes de remover `-CheckInputsOnly`.

Para investigar o shard 3, use o auditor do checkout experimental
`7ca8fee9880178e9884f1bc7c74f20b6938eb651`. Execute
`capacity/audit_bridge_engine_sched.py DIR/bridge --rtp-sample 1
--ready-ng-port 22253` sob `research/performance-lab-v3`. Confirme que
`rtp_capture_attempts`, `payload_window_epoch` e o relógio da coleta
cobrem a ocorrência observada. A espera pronta do poller pode ser
correlacionada com os ingressos e egressos RTP pareados. O trace
desse perfil não registra a sequência de softirqs e uma espera
ausente do trace não exclui preempção do host ou atraso UDP. Como a
configuração diagnóstica usa 2.000 chamadas por 300 s, sua evidência
avalia o mecanismo e não reproduz a confirmação c1720/600 s.

O coletor `sample-native-rtp-udp-queues.py` aceita um manifesto
`relays` com PID de host, `start_ticks`, porta NG e limites RTP dos
quatro daemons. Permite alinhar a janela via `--start-monotonic-ns`
e produz agregados de filas por relay, custo de amostragem e perdas
de cobertura. Ele é executado separadamente do launcher, em CPU
observadora qualificada. O custo durante a carga do SBC ainda
precisa ser medido. O trace fica identificado como diagnóstico
inelegível para capacidade.

O [patch SOCK_DIAG](g729-c2000-sock-diag-queues.patch) aplica-se
sobre `7ca8fee9880178e9884f1bc7c74f20b6938eb651`. SHA-256
`7743569df61e014172790a4b798220e35b9a66eb5935b1257edd583a056bff78`.
A revisão experimental é `9f200b255e13947df76369c2c1b2d6b367c60718`.
A opção `--socket-diag --focus-ng-port 22253` exige o netns dos
relays, confere identidades no início e no fim e pede ao kernel
somente o pool RTP escolhido durante as amostras. O método padrão
continua lendo `/proc`.

Para reproduzir a calibração, capture o identificador do netns pai
com `readlink /proc/self/ns/net`. Execute
`profiling/calibrate_native_udp_queue_sampler.py CAMINHO_SAMPLER NETNS_PAI
--socket-diag --focus-ng-port 22253` através de
`unshare --net -- taskset -c 0 nice -n 19 python3 -B`, com a trava
da bancada. A fixture configura apenas loopback e abre 8.000 sockets
locais. Use `--seed-drops` para reproduzir o teste de paridade de descartes.
O filtro de portas pertence à [ABI de diagnóstico de sockets Linux](https://github.com/torvalds/linux/blob/master/net/ipv4/inet_diag.c).

O [patch do observador](g729-c2000-sock-diag-observer.patch) aplica-se
sobre `9f200b255e13947df76369c2c1b2d6b367c60718` e tem SHA-256
`498adbecc3ff2dd039eac8e1f4fb40c990b10b13bbe1b1ed0dfa41a9286bd677`.
A revisão `2ccf0f09a928745b0088f45a4821af54907739b0` habilitou o
processo irmão com `LUMINOR_NATIVE_SOCKDIAG=1` junto ao trace API6.
O [patch de antecedência](g729-c2000-sock-diag-inventory-headroom.patch)
aplica-se sobre ela, com SHA-256
`b492b9be4f279a90d11c5df5a5af03267494211e02cad61cc8fbb471aacda3f4`.
O [patch do recorte central](g729-c2000-sock-diag-central-recut.patch)
aplica-se sobre `00316007a3c02c5dfb301b8a741516ebd27886c8`, com SHA-256
`86afd2face75382adeeca3ac7a84aff27096e560d4ec52fde2bd546f1c2922d2`.
No wrapper Ryzen, combine `-SchedulerDiagnostic -UdpQueueDiagnostic`
com `-Revision a0a66a7026ab9da28c815fcbb8273143225f9772`.
Acrescente `-UdpQueueRecut 2` para posicionar a coleta na janela central.
O laudo de escalonamento desse braço usa `--rtp-sample 2 --ready-ng-port 22253`.
Use `-CheckInputsOnly` para verificar os insumos, afinidade efetiva
e prioridade sem tráfego.

No ensaio, a CPU 0 é reservada para o observador, com `nice 19` e
fora do cgroup do SBC. O prazo de amostragem usa a mesma origem
monotônica do trace. O resultado `native-sockdiag-status.json`
atesta o vínculo do manifesto e a cobertura da janela, separadamente
dos gates de mídia do SBC. Qualquer observação de fila publicada
deve manter esse vínculo e indicar a incerteza temporal do recorte.

### Histograma dos retornos epoll

O [patch do histograma](g729-c2000-epoll-return-histogram.patch)
aplica-se sobre `a0a66a7026ab9da28c815fcbb8273143225f9772`, SHA-256
`e8b8e2de17e17a9cad13fed822dc3a63a71e676edb813b4636e01bcba2810bac`.
No wrapper Ryzen, use `-SchedulerDiagnostic -EpollHistogram
-Revision 10ca6769ec532fa479c294d32bc58cd48bb13ab1
-Arm cpu6 -Calls 2000 -Window 300`. A opção nativa equivalente é
`LUMINOR_NATIVE_EPOLL_HISTOGRAM=1` no perfil API6. Adicione
`-CheckInputsOnly` para validar os insumos offline.

O histograma nos tracepoints de saída observa os quatro pollers
identificados pelo TID ftrace na primeira janela de seis segundos.
O sistema remove os triggers ao concluir a coleta. O sidecar
`bridge-epoll-histogram.json` registra retornos positivos, vazios,
erros e a contagem de retornos acima de 16 FDs prontos por poller.
A janela só tem valor diagnóstico com contadores completos e zero
descartes. O histograma e o observador SOCK_DIAG são opções separadas
para preservar a interpretação do custo da instrumentação.

### Candidata G.729 com poller de 16 eventos

O [patch da candidata](g729-c2000-poller16-profile.patch) aplica-se
sobre `10ca6769ec532fa479c294d32bc58cd48bb13ab1`, SHA-256
`8d08be0c0b48e93684bf348bc1d84f665b0863cbd1cff52014fffbc95b2e0c04`.
Use `-Poller16 -Revision 41f38e8d0ae5bf9e56c8b0ea94489c630357f6eb
-Arm cpu6 -Calls 2000 -Window 300` no wrapper Ryzen. A opção nativa é
`LUMINOR_NATIVE_G729_POLLER_SIZE=16`, desativada por padrão.

O preflight isolado do mesmo ELF confirmou `maxevents=128` ao omitir
a opção e `maxevents=16` ao ativá-la, com cinco leituras por braço do
syscall ativo na thread `poller`. A execução selada confirma o
`argv` dos quatro RTPengines na partida e durante a sustentação.
O perfil mantém as CPUs, API, SIPp e os gates de mídia da referência,
e desabilita as sondas diagnósticas do escalonador e de filas. Consulte
o perfil de referência com a opção de poller omitida.

### Retomada Bridge c1000 no Docker

Reproduza a revisão `0b9acc60569177a1876ccb5e27100c6293b3ed57`
em uma worktree completa. Confira os 17 SHA-256 do manifesto da
rodada de referência `bridge-c1000-w120-i1-20261228-150931-9867f9c779`.
No checkout Windows, preserve os bytes originais de
`sip_process_order.c`. O preflight reproduziu os 17 hashes e os
insumos de RTPengine, OpenSIPS, SIPp 3.7.9, API, agente, CDR, Console
e imagens Docker.

Com a bancada exclusiva, use `run-full-sbc-docker.ps1 -Mode bridge
-Calls 1000 -Window 120 -Caps 10 -Instances 2 -ScratchMiB 1536
-PostgresTmpMiB 256 -RtpSamplePackets 1200000 -WireBufferKiB 65536`
com o runtime, serviços, Console e SIPp do manifesto. A prova
histórica 1×4 sustenta a escolha do patamar. O braço 2×2 passa
pelos critérios de SIP/NG, RTP, CDR, captura, drenagem e cobertura
do host como qualificação individual.

O [observador externo](observe-bridge-external-contention.ps1) mantém
os 17 arquivos históricos intactos. Ele consulta as outras distros WSL
em execução e acompanha o Khomp vSBC por amostras do Docker e eventos
de início, reinício, retomada e renomeação. No Ryzen, o wrapper local
`run-bridge-c1000-2x2-historical.ps1` usa a opção `-Execute` após o
preflight e vincula os registros aos hashes do resultado e do perfil.
Concorrência ou lacuna de cobertura gera `invalidated-host-observation.txt`.

## Qualificação direta do gerador G.729

No Ryzen, a retomada usa `run-direct-g729-worker-pacing-c2000.ps1
-ReferenceTag 20270101-101000 -Execute -QuietWindowSeconds 180`.
O preflight verifica a regressão `host-cdr.sh` mesmo durante o intervalo
entre VMs. O observador e a trava exclusiva continuam ativos durante
cada braço. Consulte o plano sem `-Execute`.

O [patch de pacing do SIPp](sipp-worker-pacing-qualification.patch)
aplica-se sobre `0732bf9b0b5d956a361fcfdd22428099e6c737de`. Seu
SHA-256 é `46b54dbcb237f749cf3b5d8cce6825b45d771ee7985659db86c7123cceec04d3`
e a revisão do executor validado é `1e18fe4382737d8090f297a9f75e99d33998794d`.

Compare os planos com `--rtp-threadtasks 50 --dry-run` e
`--rtp-threadtasks 25 --dry-run` em
`benchmarks/capacity-cps10/generator/qualify_sipp_worker_pacing.py`.
Cada braço usa quatro shards, as CPUs 24/26/28/30, G.729 a 20 ms,
2.000 chamadas a 10 CAPS e janela de 300 s, em loopback de namespace
exclusivo, com 10.000 quadros por direção e guarda de 160 ms. O modo
`--run` exige o SIPp selado, a fixture, o diretório de evidência novo
e o TSV externo do observador Windows/WSL. `--canary` seleciona o
perfil funcional c24/10 s com fixture de 120 quadros por ponta.

No canário aprovado, 176 chamadas completaram o ciclo SIP e todos
os receptores registraram a contagem exata. A primeira tentativa
ficou inválida pelo fechamento prematuro da captura SIP e do TSV.
Registre os mesmos insumos e cobertura nos braços longos de 50 e
25. A qualificação direta serve para decidir a configuração do
gerador. A capacidade continua sendo medida no SBC completo.

## Refinamento G.729 c1860

Aplique [o patch de c1860](g729-rc1-c1860-exact-refinement.patch) sobre
`e6cf674d244a294c314d3a4ecb7265b27aaac851`. O SHA-256 do patch é
`27272f066ee1e3ad1254051c410c354e437eac13be728fa1c6dd7bef10d7c012`.
A revisão validada é `2fd4106b8638f370344e3490eefd6ba49806580e`.

Preserve os insumos do perfil RC.1 com API na CPU 6 e passe
`passthrough_g729 1860 300 4 10` ao launcher. A janela de confirmação
de 600 s também passou no preflight. O perfil usa quatro shards, CDR em
`nice 5`, admissão fechada na partida e 9.300 quadros G.729 esperados
por ponta e chamada. As 9.312 portas do pool RTP/RTCP ocupam
22400–31711. O laudo usa `assess_g729_prospective_c2000.py --calls 1860
--window 300` ou `--window 600`, conforme a janela. A fila de 300 s
exige a reprovação de mídia vinculada ao replay c2000 e a trava
exclusiva livre. Nenhuma carga c1860 foi executada no preflight.

## Adjudicação do controle Bridge c1000

O [patch da adjudicação](bridge-c1000-historical-adjudication.patch)
adiciona o verificador e seus testes ao checkout da revisão
`daaa71333d08a1213b43edf86da5034e1adfc8d2`. Seu SHA-256 é
`2573525e5a58ed2b62a7459c5274a8be501858d66df6bb1eb4a5884bc1b3a67d`.
A revisão testada é `0732bf9b0b5d956a361fcfdd22428099e6c737de`.

```bash
python3 -B research/performance-lab-v3/capacity/adjudicate_bridge_c1000_control.py \
    "$archive_bridge_1x4_c1000"
```

Informe o diretório dos laudos preservados da rodada
`bridge-c1000-w120-i1-20261228-150931-9867f9c779`. O verificador
confere os hashes registrados, refaz os critérios com os dados
arquivados e preserva o veredito bruto. O arquivo agregado não inclui
sinalização nem mídia. [Laudo](../results/ryzen-bridge-c1000-historical-control.json)

## G.729 c2400 com recepção exata

O [patch c2400](g729-rc1-c2400-exact-receive.patch) aplica-se sobre
`e630484ae4544aafd78cb52aad484c864fdc4ef4`, com SHA-256
`e937e0818aa39e000bf7e76ceb1a3a16d3832b2acc143ce7ab5c661e53418a6d`.
A revisão validada offline foi `e6cf674d244a294c314d3a4ecb7265b27aaac851`.
O perfil usa G.729 PT 18, 20 ms, quatro instâncias, quatro shards,
API na CPU 6, CDR em `nice 5`, MI selado e o SIPp 3.8.1 que registra
recepção. Cada diálogo de 240 s deve registrar 12.000 quadros em
cada ponta. Os quatro pools reservam 12.000 portas RTP, preservando as
portas NG 22250–22253. A última porta RTP é 31253 e a faixa efêmera
observada começa em 32768. Reserve 45.158.400.000 bytes para a captura
de 300 s ou 61.286.400.000 para 600 s, conforme a guarda do recorder.

Antes da subida, execute `check_g729_c2000_readiness.py --for-c2400`
com o diretório da rodada c2000 e a revisão efetivamente utilizada.
O gate vincula os hashes do resultado, da revisão e do replay, exige
recepção exata nas duas direções e mínimo observado de 2.000 chamadas
nas duas pernas SIP durante a janela. Use a mesma bancada exclusiva.

Para c2400, mantenha os [insumos do perfil CPU 6](#controle-g729-1×4-com-recepção-sipp)
e passe `passthrough_g729 2400 300 4 10` ao launcher nativo, com
`LUMINOR_NATIVE_G729_TOPOLOGY_CONTROL` ausente. Após um resultado
exploratório aprovado, o mesmo perfil aceita 600 s para confirmação.
Execute o replay integral e use `assess_g729_prospective_c2000.py
--calls 2400 --window 300`, ou `--window 600` para a rodada de
confirmação. O laudo de braço preserva a classificação exploratória.
O preflight e as regressões passaram. Nenhuma rodada c2400 foi lançada
com essa revisão.

## Captura nativa Bridge c2000

O [patch de scratch](bridge-c2000-native-scratch.patch) aplica-se sobre
`e630484ae4544aafd78cb52aad484c864fdc4ef4`. Seu SHA-256 é
`b22b8c720fe77da03319be9b9698111ff316a28e0f5668669c32321dc127d245`.
A revisão validada offline foi `daaa71333d08a1213b43edf86da5034e1adfc8d2`.

O perfil usa PCMA a 20 ms, quatro shards, 2.000 chamadas, 10 CAPS e
300 s de janela sustentada. Registre os insumos e mantenha as mesmas
CPUs, o SIPp 3.7.9 recuperado com SHA-256
`d903da291250c18eaad8ae3f06bc2783797c00af65c5a7f8024aa70264ff58a8`,
o observador externo e os limites de captura nos braços. Use uma pasta
de evidência nova por execução. O exemplo seleciona 4×1. Passe `2`
para 2×2 ou `1` para 1×4, após encerrar a execução e liberar a bancada.

```bash
cand=research/performance-lab-v3/candidate
export LUMINOR_NATIVE_REVISION="$(git rev-parse HEAD)"
export LUMINOR_NATIVE_EXTERNAL_OBSERVATIONS="$observations"
export LUMINOR_DOCKER_SIPP_SHA256=d903da291250c18eaad8ae3f06bc2783797c00af65c5a7f8024aa70264ff58a8
export LUMINOR_NATIVE_SHARD_COUNT=4 LUMINOR_DOCKER_RTP_SAMPLE_PACKETS=2000000
LUMINOR_NATIVE_BRIDGE_C2000_SCRATCH=1 bash "$cand/run-full-sbc-native.sh" \
    "$rootfs" "$runtime" "$services" "$console" "$sipp" "$out" bridge 2000 300 4 10
```

O launcher registra 1.749 MiB de scratch e recusa a execução quando
`MemAvailable` estiver abaixo de 2.716.672 KiB. A captura contínua
usa arquivos gzip e os três recortes preservam o teto documentado.
Classifique a rodada pelos critérios já aplicados de SIP, RTP, CDR,
latência, captura e concorrência. A prova no fio e os recortes de
payload sustentam alegações de encaminhamento. Contagem por aplicação
requer a qualificação do receptor PCMA. A validação em carga está
pendente. Para retornar à configuração de scratch anterior, retire o
opt-in.

## Controle G.729 1×4 com recepção SIPp

Aplique [o patch](g729-single-relay-control.patch) sobre a revisão
`e630484ae4544aafd78cb52aad484c864fdc4ef4` em checkout experimental.
O SHA-256 do patch é `9f571d2f2e49144fc47a3c1bf7213646734032b836d69f75da98ae9d706195cf`.
A revisão resultante usada nos testes offline é `a6c224b401026cde6c8b16bdaf722d620490310a`.

Use o mesmo rootfs, runtime, serviços, Console, SIPp selado e observador
externo para os dois braços. O exemplo pressupõe as variáveis de caminho
da bancada já qualificadas. As pastas de evidência devem ser novas.

```bash
cand=research/performance-lab-v3/candidate
export LUMINOR_NATIVE_REVISION="$(git rev-parse HEAD)"
export LUMINOR_NATIVE_EXTERNAL_OBSERVATIONS="$observations"
export LUMINOR_NATIVE_SHARD_COUNT=4 LUMINOR_NATIVE_CDR_NICE=5
export LUMINOR_NATIVE_RC1_PORTS=1 LUMINOR_NATIVE_RC1_MI_MODULE="$mi_module"
export LUMINOR_DOCKER_RTP_SAMPLE_PACKETS=2000000
export LUMINOR_DOCKER_SIPP_SHA256=ef2e158727f8b197a24c2bde93a9bfd333bddab8876a9d11538ef28f0a8ef4a5
export LUMINOR_NATIVE_G729_API_PAIR=cpu6 LUMINOR_NATIVE_SIPP_RECEIVE_STATS=1
LUMINOR_NATIVE_G729_TOPOLOGY_CONTROL=1 bash "$cand/run-full-sbc-native.sh" \
    "$rootfs" "$runtime" "$services" "$console" "$sipp" "$control" passthrough_g729 1720 300 1 10
LUMINOR_NATIVE_G729_TOPOLOGY_CONTROL=0 bash "$cand/run-full-sbc-native.sh" \
    "$rootfs" "$runtime" "$services" "$console" "$sipp" "$candidate" passthrough_g729 1720 300 4 10
```

Execute o [replay integral](#prova-de-ordem-de-probes-ng-no-arranque)
para cada braço, preservando os resultados e hashes originais. Compare
com `compare_g729_capacity_pair.py --single-relay-control`, informando
o diretório e o laudo do 1×4, depois o diretório e o laudo do 4×1. O
laudo exige os mesmos insumos, quatro CPUs de mídia, quatro shards,
API na CPU 6 e o mesmo total de portas RTP. Diferença de carga acima
de 1% torna o par incomparável e preserva os vereditos individuais.
A configuração passou em testes offline e ainda precisa de validação
em carga. Retire a variável de opt-in para restaurar o perfil 4×1.

A candidata reúne os executores de laboratório do Luminor em uma configuração que conserva o OpenSIPS 3.6 B2BUA e o RTPengine. A unidade de comparação é uma execução com runtime selado, perfil, afinidade e binário efetivo registrados. O runtime de referência fica disponível para repetir o controle. Instalação, serviços e firewall do produto não participam desta bancada.

## Referência e cópia experimental P6

A referência local usa OpenSIPS `29f2d909bf0d4443dd74f71d53913f2881d7866cae97d4376575114327534087` e RTPengine `702e6f7fd98f1827bcea8fa7256316cd95bd05b7c9be1dbebc9282506a0356f8`. O runtime está em `D:/Projetos/Luminor_SBC/.worktrees/rtpengine-planner-source/goal-2f6d866-pilot-runtime`. A cópia P6 usa a build sem barreira, com recepção em lote e correção de reoferta. O binário é `0a02fa75827b4ee926fbe13917c7f76eb2c1aa66ce5be0c65e1e16d927a17c82`. A revisão dos patches e as provas de ciclo de vida estão no [relatório P6](../results/P6-PROTOTIPO.md).

```bash
cand=research/performance-lab-v3/candidate
ref=/mnt/d/Projetos/Luminor_SBC/.worktrees/rtpengine-planner-source/goal-2f6d866-pilot-runtime
build=/mnt/e/Luminor-SBC-evidence/P6-native-recv.aZo1oHxn
p6=/mnt/e/Luminor-SBC-evidence/runtime-p6-novo
bash "$cand/stage_p6.sh" "$ref" "$build" "$p6"
```

O estágio verifica os manifestos e grava um novo `SHA256SUMS`. O lote é opt-in e fica desligado em ambos os runtimes por padrão. Seu relançamento exige um perfil com cadência de rajadas comprovada e confirmação no fio. `--batch-evidence` recebe um JSON com `profile` contendo `mode`, `calls`, `caps`, `window` e `shards` iguais aos argumentos desta execução e `cadence` produzido por [audit_socket_cadence.py](../native-rtp/audit_socket_cadence.py). Para o candidato em produção de carga, preserve o caso de reoferta e DELETE com pacotes pendentes e execute a prova de cadência na campanha. O Bridge c128 de referência teve maior custo em ambos os pares com lote ligado.

## Uma rodada userspace

Execute no Linux de laboratório com Bash, Python 3, SIPp, tcpdump, iproute2 e util-linux. O runner adquire a trava local, exige uma pasta nova, verifica o manifesto do runtime e separa SBC, gerador e captura. Ele inicia somente em um namespace descartável com loopback e sem rota padrão. O processo do ensaio é PID 1 desse namespace. Capturas e temporários ficam em RAM quando há margem, e a aquisição temporal de ocupação identifica concorrência local observável. O namespace e a validação de entrada foram herdados dos diagnósticos do laboratório.

```bash
python3 -B "$cand/run.py" --runtime "$ref" --out /mnt/e/Luminor-SBC-evidence/bridge-c16-novo \
    --mode bridge --calls 16 --caps 4 --window 30 --settle 2 \
    --sbc-cpus 16,18,20,22 --gen-cpus 24,26,28,30 --capture-cpu 14
```

| Comparação | Opções |
| --- | --- |
| Bridge PCMA ou pass-through PCMU | `--mode bridge` ou `--mode passthrough_g711` |
| Pass-through G.729 | `--mode passthrough_g729 --g729-lib "$reference_codec"` |
| Standard PCMA ↔ G.729 | `--mode standard --rc2-lib "$reference_codec" --g729-lib "$reference_codec"` |
| Luminor PCMA ↔ G.729 | `--mode luminor --rc2-lib "$optimized_codec" --g729-lib "$reference_codec"` |
| Topologia simples | `--pollers N`, `--poller-size 16\|32\|64\|128\|256` e `--poller-per-thread` |
| Controle/alternativas multi-instância | Em Bridge e pass-through PCMU/G.729, `--instances 1\|2\|4\|8` com quatro ou oito CPUs SBC e o mesmo total de CPUs. O perfil P4 fixa shards e workers por instância. |

As bibliotecas privadas correspondem aos arquivos `reference/lib/libbcg729.so.0` e `optimized/lib/libbcg729.so.0` da release interna RC.2. A variante é vinculada ao hash conhecido e à biblioteca vista nos mapas do RTPengine de instância simples. A Reference gera exatamente a mesma entrada G.729 nos dois braços de transcoding. Nenhum binário privado é incluído no Git. [Instalação e política de distribuição RC.2](../../../docs/installation/transcoding-rc2.md)

`candidate.json` registra argv, configuração solicitada, afinidade, parentesco SMT, recursos e hashes de fontes e binários. `bridge/result.json` registra carga, mídia, CPU, memória, topologia e configuração observadas. Em P4, o resultado registra processos, sockets e afinidade por daemon. A partir do código usado em c752, `p4.loaded_runtime` registra também o hash do executável observado e os caminhos das bibliotecas mapeadas por porta NG. `occupancy.jsonl` e `execution.json` registram atividade de outros processos durante a execução. O código 3 com resultado funcional preservado indica bancada compartilhada.

Nas rodadas Ryzen 9 5950X em WSL2, o guest `6.6.87.2-microsoft-standard-WSL2` expôs CPUs lógicas 0–31. O SBC usou 16/18/20/22, o gerador 24/26/28/30 e a captura 14. Nenhum grupo compartilhou irmãos SMT segundo a topologia publicada pelo guest. O inventário registra a afinidade efetiva e a margem de disco, memória e descritores de cada rodada.

## Kernel e provas complementares

Use o [executor P3](../kernel-forwarding/README.md#execução-local-sem-o-servidor-docker) para selecionar o caminho de kernel no guest Debian 13. Ele exerce userspace e as tabelas 43/44 com contadores por fluxo, SIP, RTCP, PCMA, PCMU e G.729. O modo é funcional em QEMU TCG. A comparação de custo e capacidade exige Linux nativo com gerador externo qualificado. O executor userspace inicia com `--table=-1`. A combinação de kernel com P4 exige revalidar roteamento, tabelas e CPU na mesma bancada.

O [canário direcional P8](../results/P8-RC2-ABI.md) cobre PCMA e PCMU nos dois sentidos de transcodificação. Use-o junto ao ensaio de carga PCMA/G.729. Os [gates funcionais P4](../results/P4-BRIDGE-DUAL.md) cobrem CANCEL, re-INVITE, RTCP e continuidade do diálogo sobrevivente. A candidata preserva esses executores para verificar regressões nas combinações antes de aumentar a carga. Tráfego misto tem [harness próprio](../../../lab/run-mixed-cdr-generator.sh) e depende da qualificação do gerador. O Fast Path por sessão segue fora da candidata de carga até reunir as provas de ciclo de vida exigidas. A configuração io_uring com abortos em c500 fica fora dos ajustes disponíveis nesta candidata.

## Rampa e seleção

Comece com 16 chamadas a 4 CAPS, compare a referência e a variante sob uma janela livre e confirme negociação, captura, mídia e zero sessões residuais. Suba para 100 na primeira rampa comparável e avance pelos patamares da missão com recursos, runtime, afinidade, estado do host e limites de geração registrados. Use orçamento e shards iguais nos braços P4. Qualifique novamente os modos quando a combinação alterar o codec, o runtime, a seleção de daemon ou o caminho de mídia. A classificação exploratória não representa capacidade sustentada. Registre o maior patamar diretamente aprovado com margem antes de propor soak ou integração.

### Canário misto em loopback

O executor usa o runtime selado e a biblioteca RC.2 Reference para gerar a fixture. Ele inicia Bridge PCMA e transcodificação PCMA ↔ G.729 ao mesmo tempo, a 4 CPS solicitados por classe. Standard é o padrão. Para Luminor, acrescente `--transcoding-engine luminor --rc2-lib "$optimized_codec"` e preserve o mesmo `--g729-lib "$reference_codec"`. Requer FFmpeg e TShark além das dependências da rodada userspace. Use um diretório novo de evidência e a mesma bancada exclusiva.

```bash
python3 -B "$cand/run_mixed_canary.py" --runtime "$ref" --g729-lib "$reference_codec" \
    --out /mnt/e/Luminor-SBC-evidence/mixed-canary-novo \
    --sbc-cpus 16,18,20,22 --gen-cpus 24,26,28,30 --capture-cpu 14
```

Confira `proof/generator/summary.json` para as contagens por classe e os checks de mídia, `proof/engines.json` para os binários e bibliotecas mapeadas e `proof/ng-after.json` para a drenagem. `execution.json` registra a ocupação da bancada. O escopo é funcional, com tons sintéticos e validação amostral de áudio. A campanha de capacidade mista requer instrumentação de concorrência, latências e margem do gerador.

O canário completou 40 chamadas por classe, sem falhas SIP ou retransmissões. A captura observou 16.040 pacotes RTP de egresso, zero duplicatas nos fluxos reconhecidos e 117 intervalos de 100 ms com RTP nas quatro pernas. O áudio decodificado passou em 40 de 40 janelas amostrais. A captura teve zero descartes e o inventário NG final estava vazio. O monitor teve 23 amostras sem concorrência observada. O manifesto de `E:/Luminor-SBC-evidence/engine-mixed.14529104` tem SHA-256 `afc720c8e99b9d231ee92f31e48686bbd04f1f7a1f029d18bc06c1d1c1cae72a`. A falha de inicialização da captura anterior e a recusa do pré-teste foram preservadas. [Diretórios](../EXECUTION_STATE.json)

Com seleção por variante, Standard e Luminor passaram com a mesma fixture e as bibliotecas efetivas Reference e Optimized, respectivamente. Cada rodada completou 40 chamadas Bridge e 40 de transcoding, 16.040 pacotes RTP de egresso e 40 de 40 janelas de tom. Houve 117/118 intervalos simultâneos, zero descartes de captura e zero sessões residuais. Os dois manifestos de 47 arquivos em `E:/Luminor-SBC-evidence/engine-mixed-rc2-canaries.rv5XGlKH` foram verificados. [Hashes e diretórios](../EXECUTION_STATE.json)

### Primeiro canário na bancada Ryzen WSL2

A implementação partiu de `6743900a`. O inventário anterior à edição está em `.work/experimental-engine-intake-6e327970c79a4353b653efe92028a10f`, com as listas Git e diffs da raiz e da pesquisa. Na raiz havia duas alterações rastreadas e quatro arquivos não rastreados. O worktree da pesquisa iniciou com 9.377 arquivos não rastreados preexistentes e sem alterações rastreadas. O servidor Linux do Docker estava indisponível. O WSL reportou kernel `6.6.87.2-microsoft-standard-WSL2`, sem `/dev/kvm` e sem tabela RTPengine no procfs. As duas bibliotecas RC.2 estavam presentes no runtime privado.

Cada braço abaixo fez 146 chamadas a 4 CAPS e terminou com zero sessões residuais. Os sete executores registraram PASS e a coleta de ocupação não flagrou concorrência. O p99 RTP é o valor amostral de ida do gerador na rodada indicada.

| Modo | CPU RTPengine, % de um núcleo | RSS SBC pico, MiB | SIP p99, ms | RTP p99 de ida, ms | Jitter amostral máx., ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Bridge PCMA | 4,448 | 93,61 | 6,361 | 0,065 | 0,534 |
| Pass-through PCMU | 4,448 | 95,11 | 6,328 | 0,079 | 5,313 |
| Pass-through G.729 | 4,586 | 93,36 | 6,508 | 0,065 | 5,303 |
| Standard | 7,966 | 119,64 | 9,510 | 66,458 | 4,546 |
| Luminor | 7,931 | 117,91 | 8,881 | 66,692 | 5,297 |
| P4 1×4 | 4,103 | 97,91 | 6,356 | 0,083 | 0,498 |
| P4 2×2 | 3,448 | 129,44 | 1,453 | 0,070 | 5,313 |

O replay verificou bytes idênticos em 6.893 pares Bridge PCMA, 7.109 PCMU, 6.141 G.729, 7.109 PCMA em P4 1×4 e 6.894 PCMA em P4 2×2. A egressão transcodificada é avaliada pela negociação, pelas capturas RTP e pelo mapeamento RC.2, complementados pelos testes de áudio decodificado da prova direcional. A diferença de CPU entre Reference e Optimized em c16 é insuficiente para eleger uma vencedora. O RSS maior de 2×2 neste canário exige comparação com carga e orçamento iguais.

As rodadas estão em `E:/Luminor-SBC-evidence/experimental-engine.gIHPqXiW`. O replay em `E:/Luminor-SBC-evidence/engine-canary-audit.uA1z5VOK` selou quinze amostras de payload de Bridge e pass-through, três testes do launcher e 222 regressões gerais. SHA-256 do manifesto `369fa68b2da4a4c0be04ed8bb80633f1a8b46a5bdc258434b2883594b672b7cd`. A cópia P6 corrigida foi montada em `E:/Luminor-SBC-evidence/P6-experimental-runtime-2fdcb89412834ce794940c0d534141fa`, com SHA-256 de `SHA256SUMS` `a8be9a35779574e659af956dea594c8672b2ee603c1a06adf2039315f7048f1c`.

### Primeira rampa Bridge e controle da ordem P4

O Bridge de referência sustentou a média prevista de 100 e 250 chamadas durante as respectivas janelas de 30 s a 10 CAPS. Terminou 452 e 602 chamadas com zero sessões residuais. Em c100/c250, a CPU média do RTPengine foi 22,069/44,379% de um núcleo, o RSS de pico foi 117,86/128,11 MiB e o SIP p99 foi 7,329/14,676 ms. O RTP de ida registrou p50 de 0,029/0,019 ms, p95 de 0,054/0,035 ms e p99 de 0,082/0,045 ms. As três amostras por braço passaram no replay PCMA.

O bloco P4 manteve quatro CPUs SBC, quatro shards, 100 chamadas simultâneas e 10 CAPS nos quatro braços. Cada braço fez 452 chamadas, drenou todas as sessões e teve monitor sem concorrência observada. As 12 amostras totalizaram 176.896 pares PCMA idênticos sem quadro isolado no interior dos trechos comparados.

| Ordem | Topologia | CPU RTPengine por pacote | RSS SBC pico | SIP p99 | RTP p99 de ida |
| --- | --- | ---: | ---: | ---: | ---: |
| Direta | 1×4 | 20,172 µs | 117,16 MiB | 1,545 ms | 0,072 ms |
| Direta | 2×2 | 14,720 µs | 149,94 MiB | 6,060 ms | 0,104 ms |
| Inversa | 2×2 | 14,214 µs | 150,94 MiB | 6,392 ms | 0,124 ms |
| Inversa | 1×4 | 22,170 µs | 115,16 MiB | 2,310 ms | 0,064 ms |

O replay por janela confirmou redução de CPU por pacote de 27,03% e 35,89% para 2×2 nos dois pares. O RSS aumentou 32,78 e 35,78 MiB e o SIP p99 aumentou 4,515 e 4,082 ms. A recomendação experimental é levar 2×2 a degraus maiores com 1×4 como controle e medir o custo de memória e a qualidade de sinalização junto com a capacidade. A rodada c100 não determina o vencedor em outros modos nem o teto sustentado.

As rodadas estão em `E:/Luminor-SBC-evidence/engine-bridge-ramp.TCuO5IuX` e `E:/Luminor-SBC-evidence/engine-p4-reverse.XVLcI8pV`. O [auditor P4](audit_p4.py) reexecuta a agregação CPU/NG dos quatro braços na ordem 1×4, 2×2, 2×2, 1×4. O replay e os PCAPs auditados estão referenciados em `E:/Luminor-SBC-evidence/engine-p4-audit.XJnNQxGM`. SHA-256 do manifesto `d3e036fda621fc7809e8c096ae88becefd74cbd1eb74285eecea07f13e94c2f8`. A fila seguinte começou em c252 para repartir exatamente as chamadas entre os quatro shards.

### Bridge P4 em c252

Os quatro braços a 10 CAPS completaram 604 chamadas cada, sem sessões residuais ou atividade concorrente observada. O replay das janelas de 30 s confirmou os custos abaixo.

| Ordem | Topologia | CPU RTPengine por pacote | RSS SBC pico | SIP p99 | RTP p99 de ida |
| --- | --- | ---: | ---: | ---: | ---: |
| Direta | 1×4 | 17,733 µs | 129,66 MiB | 15,539 ms | 0,119 ms |
| Direta | 2×2 | 11,152 µs | 162,69 MiB | 16,430 ms | 0,583 ms |
| Inversa | 2×2 | 13,355 µs | 161,69 MiB | 18,348 ms | 0,143 ms |
| Inversa | 1×4 | 13,793 µs | 130,66 MiB | 16,308 ms | 0,285 ms |

O 2×2 consumiu 37,11% menos CPU por pacote na ordem direta e 3,18% menos na inversa. O sinal do ganho se manteve, com magnitude sensível à repetição. O RSS aumentou cerca de 31–33 MiB.

As rodadas estão em `E:/Luminor-SBC-evidence/engine-p4-c252.RgVDBYKI` e `E:/Luminor-SBC-evidence/engine-p4-c252-reverse.wGW1PxNl`. O replay agregado de CPU e as 12 amostras de mídia estão em `E:/Luminor-SBC-evidence/engine-p4-c252-audit.vAnH6XRp`, SHA-256 do manifesto `5b46dccd861669cf7a12643233d24bc787d7225e7d7795ce9c9f81a419a93591`. Foram verificados 438.251 pares PCMA idênticos, sem quadro isolado no interior dos trechos comparados. A primeira exportação de mídia reutilizava nomes entre ordens. A reexportação corrigiu os nomes a partir dos PCAPs preservados e confirmou os mesmos valores de CPU.

### Abertura da rampa de codecs

O canário Bridge c16 da cópia P6 executou o binário `0a02fa75827b4ee926fbe13917c7f76eb2c1aa66ce5be0c65e1e16d927a17c82`, com ausência da opção de lote no argv. Com 5 s de settle, completou 158 chamadas a 4 CAPS, SIP p99 de 7,121 ms e zero sessões residuais. O settle difere do primeiro canário da referência. A rodada qualifica a partida até a drenagem da cópia P6.

Os quatro braços c100 seguintes terminaram 452 chamadas a 10 CAPS, sem sessões residuais nem concorrência monitorada. As variantes de transcoding mapearam as bibliotecas esperadas e registraram 200 transcoders ativos.

| Modo c100 | CPU RTPengine, % de um núcleo | RSS SBC pico, MiB | SIP p99, ms | RTP p99 de ida, ms | Jitter amostral máx., ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Pass-through PCMU | 20,621 | 116,61 | 6,374 | 0,060 | 4,549 |
| Pass-through G.729 | 19,345 | 114,11 | 6,020 | 0,050 | 4,548 |
| Standard | 44,069 | 158,14 | 9,176 | 50,415 | 4,546 |
| Luminor | 41,862 | 162,66 | 10,796 | 50,244 | 4,548 |

No primeiro par de transcoding, Luminor registrou 5,01% menos CPU média do RTPengine, com 4,52 MiB a mais de RSS e SIP p99 1,620 ms maior. A ordem inversa foi lançada para verificar repetibilidade. Ainda falta qualificar o áudio decodificado da transcodificação nos degraus de carga.

As rodadas estão em `E:/Luminor-SBC-evidence/engine-codec-ramp.kN0XZ2x6`. O replay verificou 6.677 pares PCMA no P6 com lote desligado, 43.742 pares PCMU e 44.224 pares G.729 sem alteração de payload ou quadros isolados dentro dos trechos pareados. SHA-256 do manifesto em `E:/Luminor-SBC-evidence/engine-codec-audit.uh1yX56m` é `494dacfc8227b2e3586216c2f930447bc115b126a47deb1eed2e69d33605daf0`. [Estado da execução](../EXECUTION_STATE.json)

Na ordem inversa, Luminor e Standard completaram 452 chamadas cada a 10 CAPS, com 200 transcoders ativos e zero resíduos. A CPU média do RTPengine foi 43,345% e 35,828% de um núcleo. O Luminor usou 20,98% mais CPU nessa ordem, ante 5,01% menos na direta. O SIP p99 foi de 10,327/9,720 ms e o RSS de 161,66/155,64 MiB. Standard permanece como referência e Luminor como variante experimental. A evidência em `E:/Luminor-SBC-evidence/engine-rc2-reverse.AsZWncML` foi selada junto à ordem direta em `E:/Luminor-SBC-evidence/engine-rc2-audit.CnZniy5K`, SHA-256 do manifesto `cf2ff83c2c585a24395224ba1a73d063e4b0a30bd65784ea8a325f87d619f340`.

### Áudio decodificado em RC.2 c100

O [auditor de áudio](audit_codec_audio.py) verifica hashes, codec de egresso e duração de quadros. Por amostra e direção, escolhe até oito fluxos distribuídos entre os elegíveis e decodifica o maior trecho com sequência e timestamp RTP contíguos. A análise usa as frequências da fixture de origem, 440 Hz para o lado G.729 e 880 Hz para o lado PCMA, com o limiar espectral do verificador P0. Execute em Linux com FFmpeg disponível.

```bash
python3 -B research/performance-lab-v3/candidate/audit_codec_audio.py RODADA/bridge
```

O replay dos quatro braços Standard/Luminor observou **192 trechos aprovados e 1.143/1.143 janelas sustentadas** com o tom esperado. Foram 12 amostras de captura, sem datagramas de codec divergente nos egressos observados. Isso qualifica as amostras de áudio sintético em regime sustentado.

Na primeira avaliação sem pré-rolagem, apenas 7 das 96 primeiras janelas G.729 passaram. O decoder é iniciado no meio de um fluxo capturado. No controle com a fixture original, cinco trechos de 200 ms passaram após decodificação contínua e os mesmos cinco falharam ao reiniciar o decoder diretamente nesses trechos. Por isso o replay mantém o resultado dos primeiros 200 ms como diagnóstico e aplica o gate às janelas seguintes. A qualidade do início de uma chamada no receptor e a qualidade perceptual com voz real exigem ensaios próprios.

As evidências estão em `E:/Luminor-SBC-evidence/engine-decoded-tones.sujVUbE2`, SHA-256 de manifesto `ee6ca6accfcc5949ed58b9473d5370475629aca4f2d34d79a5fee0baeb8c82af`. O controle da fixture está em `E:/Luminor-SBC-evidence/engine-decoder-start-7f0393a99165489aabeba613a45cf615/control.json`, SHA-256 `53e7736cd8e2fd9fc885d6c743678571d635f21303a6a3af885269bfe27b35e1`. Passaram seis testes da candidata.

### Bridge P4 em c500

Para repetir as duas ordens com o runtime selado e quatro shards, prepare um diretório novo na bancada Linux.

```bash
(
set -e
root=/mnt/e/Luminor-SBC-evidence/bridge-p4-c500-novo
mkdir "$root"
for arm in direto-1 direto-2 inverso-2 inverso-1; do
    python3 -B "$cand/run.py" --runtime "$ref" --mode bridge \
        --calls 500 --caps 10 --window 30 --settle 5 --instances "${arm##*-}" \
        --sbc-cpus 16,18,20,22 --gen-cpus 24,26,28,30 --capture-cpu 14 \
        --out "$root/$arm"
done
python3 -B "$cand/audit_p4.py" "$root/direto-1" "$root/direto-2" \
    "$root/inverso-2" "$root/inverso-1"
)
```

Na ordem direta, 1×4 e 2×2 mantiveram 500 chamadas em média durante 30 s a 10 CAPS e concluíram 852 chamadas cada. Ambos drenaram todas as sessões e o monitor não registrou concorrência. O custo de CPU do RTPengine foi de 18,627 e 12,089 µs por pacote, redução observada de 35,1% no 2×2. O SIP p99 subiu de 16,389 para 18,602 ms, o RTP p99 de ida de 0,060 para 0,272 ms e o RSS SBC de 149,66 para 182,19 MiB.

No par inverso, 2×2 consumiu 10,752 µs por pacote e 1×4 consumiu 16,213 µs, redução de 33,69%. O RSS foi 181,44/147,16 MiB e o SIP p99 foi 16,261/16,299 ms. O RTP p99 de ida foi 1,192/0,069 ms. Nas duas ordens, os quatro braços totalizaram 3.408 chamadas e 892.834 pares PCMA com payload idêntico. O replay encontrou zero quadros sem par no interior dos trechos comparados. Os quatro braços encerraram sem sessões residuais.

| Ordem e topologia | RTPengine, % de um núcleo | CPU ocupada no Linux da bancada | RTP de ida p50/p95, ms | Jitter médio de ida entrada/saída, ms |
| --- | ---: | ---: | ---: | ---: |
| Direta 1×4 | 93,138 | 1,431% | 0,024 / 0,045 | 1,075 / 1,074 |
| Direta 2×2 | 60,448 | 1,303% | 0,029 / 0,152 | 0,818 / 0,820 |
| Inversa 2×2 | 53,758 | 1,217% | 0,179 / 0,891 | 0,937 / 1,086 |
| Inversa 1×4 | 81,069 | 1,675% | 0,023 / 0,049 | 0,908 / 0,907 |

As quatro rodadas observaram 10 tentativas e 10 estabelecimentos por segundo, zero perdas internas estimadas em ambos os sentidos e zero descartes de captura. O recorte principal do braço inverso 2×2 contou 63 e 81 quadros sem par nas bordas em ida e volta. A estimativa de perda cobre o interior dos recortes.

O par direto está em `E:/Luminor-SBC-evidence/engine-p4-c500.59C5zLec` e o inverso em `E:/Luminor-SBC-evidence/engine-p4-c500-reverse.7akTiQrl`. A auditoria das doze amostras e das janelas CPU/NG está em `E:/Luminor-SBC-evidence/engine-p4-c500-audit.lkBVAH6G`, com SHA-256 de manifesto `b160609012f956c11a62bd8e20245a985d017928c903914677c20b166e97c15c`. A rampa seguinte c752 preserva quatro shards iguais.

### Bridge P4 em c752

A primeira tentativa foi invalidada por QEMU concorrente em 4 de 206 amostras. A repetição direta passou a 10 CPS/CAPS observados e manteve 752 chamadas ativas por 30 s. Cada braço concluiu 1.104 chamadas e drenou todas as sessões. O replay confirmou 682.634 pares PCMA idênticos, sem quadros sem par no interior das seis amostras.

| Ordem e topologia | CPU por pacote | CPU RTPengine, % de um núcleo | RSS SBC pico | SIP p99 | RTP de ida p50/p95/p99 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direta 1×4 | 13,202 µs | 99,311 | 167,91 MiB | 15,037 ms | 0,032 / 0,261 / 0,490 ms |
| Direta 2×2 | 12,302 µs | 92,552 | 201,44 MiB | 16,330 ms | 0,043 / 0,321 / 0,503 ms |
| Inversa 2×2 | 14,031 µs | 105,552 | 200,94 MiB | 15,270 ms | 0,029 / 0,239 / 0,459 ms |
| Inversa 1×4 | 15,782 µs | 118,724 | 170,41 MiB | 15,088 ms | 0,030 / 0,258 / 0,487 ms |

O 2×2 reduziu o custo por pacote em 6,81% e 11,10%. O RSS aumentou 33,53 e 30,53 MiB. O jitter máximo amostral no ingresso de ida foi 5,514/5,528 ms na direta e 4,546/4,544 ms na inversa. A estimativa de perda interna foi zero nos dois sentidos de cada braço. O uso agregado de CPU do Linux variou de 6,405% a 18,403%. O monitor de processos somou 822 amostras sem concorrência detectada, com visibilidade limitada ao Linux.

O replay verificou 1.352.174 pares PCMA idênticos nas 12 amostras, zero quadros sem par dentro dos recortes e zero sessões residuais nas 4.416 chamadas. O auditor confirmou o executável e a lista de bibliotecas mapeadas em cada daemon. A evidência agregada está em `E:/Luminor-SBC-evidence/engine-p4-c752-audit.qvQoJzf7`, com SHA-256 de manifesto `21ebaca698b0202f06e69bc0e36caf158d1e948f8cc59dbfc3500361936f16c9`. [Diretórios](../EXECUTION_STATE.json)

### Bridge P4 em c1000

Os braços diretos passaram com 1.000 chamadas ativas por 30 s, 10 tentativas e 10 estabelecimentos por segundo. Cada braço encerrou 1.352 chamadas e drenou as sessões. Os seis recortes de PCMA somaram 914.319 pares com bytes idênticos e zero quadros sem par no interior amostrado.

| Ordem e topologia | CPU por pacote | CPU RTPengine, % de um núcleo | RSS SBC pico | SIP p99 | RTP de ida p50/p95/p99 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direta 1×4 | 13,760 µs | 137,619 | 186,91 MiB | 16,328 ms | 0,032 / 0,239 / 0,448 ms |
| Direta 2×2 | 14,165 µs | 141,654 | 221,19 MiB | 18,755 ms | 0,032 / 0,406 / 0,696 ms |
| Inversa 2×2 | 12,490 µs | 124,896 | 221,19 MiB | 16,304 ms | 0,045 / 0,428 / 0,799 ms |
| Inversa 1×4 | 15,330 µs | 153,310 | 187,91 MiB | 16,382 ms | 0,028 / 0,118 / 0,269 ms |

O 2×2 registrou 2,94% a mais de CPU por pacote na direta e 18,53% a menos na inversa. O RSS adicional foi 34,28/33,28 MiB. O jitter máximo amostral de ingresso foi 4,553/5,788 ms na direta e 4,836/5,180 ms na inversa. O uso agregado de CPU do Linux nos quatro braços variou de 16,789% a 28,222%.

Os quatro braços completaram 5.408 chamadas, com perda interna estimada em zero nos dois sentidos. O replay confirmou 1.795.668 pares PCMA idênticos nas 12 amostras, zero quadros sem par no interior dos recortes e zero sessões residuais. A evidência está em `E:/Luminor-SBC-evidence/engine-p4-c1000-audit.0pOLQt46`, com SHA-256 de manifesto `f5336be77a461fae26e041fa880bb710e25db88a5a7624851b787bd52299c449`. Mantenha 1×4 como controle de c1000 até repetir a comparação em janela de 60 s. [Diretórios](../EXECUTION_STATE.json)

O [auditor offline por DELETE](../multi-instance/audit_delete_rtp_counters.py) vinculou cada confirmação NG ao diálogo SIP e às duas pernas RTP. Conciliou 54.079.228 pacotes de ingresso e o mesmo total de egresso em 10.816 direções, sem erros ou divergências de contadores. A prova cobre a contabilidade interna de pacotes, bytes e último número de sequência e timestamp por SSRC. Entrega no receptor, reordenação no fio e integridade de payload durante toda a chamada exigem cobertura própria. O replay está em `E:/Luminor-SBC-evidence/engine-p4-delete-counters.5cAS2GoS`, com SHA-256 `be3b8176ffd3d13b9b9665c05282f96ccc96f06d3df0dc4af1cc79f205d10193`.

### Bridge P4 em c1000 com 60 s

A primeira tentativa de 60 s passou funcionalmente e foi invalidada pelo QEMU concorrente durante a drenagem. Na repetição direta, 1×4 e 2×2 mantiveram 1.000 chamadas a 10 CAPS. O replay verificou 893.611 pares PCMA íntegros nas seis amostras e 3.304 chamadas encerradas, sem sessões residuais.

| Ordem e topologia | CPU por pacote | CPU RTPengine, % de um núcleo | RSS SBC pico | SIP p99 | RTP de ida p50/p95/p99 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direta 1×4 | 11,649 µs | 116,491 | 189,80 MiB | 14,559 ms | 0,246 / 1,104 / 1,412 ms |
| Direta 2×2 | 12,134 µs | 121,356 | 224,00 MiB | 14,862 ms | 0,040 / 0,328 / 0,557 ms |
| Inversa 2×2 | 12,280 µs | 122,830 | 224,19 MiB | 16,288 ms | 0,045 / 0,410 / 0,679 ms |
| Inversa 1×4 | 13,303 µs | 133,034 | 189,41 MiB | 15,289 ms | 0,032 / 0,270 / 0,491 ms |

O 2×2 registrou 4,16% a mais de CPU por pacote na direta e 7,69% a menos na inversa, com 34,20/34,78 MiB adicionais de RSS. O jitter máximo amostral de ingresso foi de 4,546/5,247 ms na direta e 4,547/4,544 ms na inversa. O CPU médio do Linux nos quatro braços variou de 12,882% a 21,913%.

As 12 amostras confirmaram 1.754.700 pares PCMA íntegros, com zero quadros sem par no interior. Foram 6.608 chamadas concluídas e zero sessões residuais. Os DELETEs NG conciliam 66.078.039 pacotes em cada lado em 13.216 direções, com zero erros e divergências internas. O bloco está em `E:/Luminor-SBC-evidence/engine-p4-c1000-w60-audit.zywwYRpC` e o replay interno em `E:/Luminor-SBC-evidence/engine-p4-delete-counters.gDKMOwow`. A comparação de eficiência continua inconclusiva neste patamar. Mantenha 1×4 como controle para a janela de cinco minutos. [Manifestos](../EXECUTION_STATE.json)

### P4 em pass-through

O layout 2×2 passou em c16 a 4 CAPS com PCMA, PCMU e G.729. Cada rodada concluiu 146 chamadas, com 73 diálogos por daemon e três amostras RTP verificadas. Foram 19.706 pares do mesmo diálogo, sem divergência de payload ou quadros sem par no interior amostrado. O inventário NG final estava vazio e os listeners dos daemons foram encerrados.

| Modo 2×2 | PT | Pares RTP | CPU RTPengine, % de um núcleo | RSS pico | SIP p99 | RTP p99 de ida |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Bridge | 8 | 6.458 | 3,345 | 126,94 MiB | 1,519 ms | 0,094 ms |
| Pass-through PCMU | 0 | 7.109 | 3,345 | 128,44 MiB | 1,639 ms | 0,101 ms |
| Pass-through G.729 | 18 | 6.139 | 3,414 | 129,19 MiB | 1,653 ms | 0,060 ms |

Para reproduzir, use o comando da rodada userspace com `--instances 2`. Selecione `--mode passthrough_g711` para PCMU ou `--mode passthrough_g729 --g729-lib "$reference_codec"` para G.729. O layout P4 exige o mesmo codec nas duas pernas. Transcoding permanece no executor de instância simples.

As rodadas selaram 29 entradas locais de fonte por modo. A revisão no worktree auxiliar foi `b662368d`, verificada no Git do host pelos hashes gravados. A mesma alteração foi integrada como `2dd3adeb`. O replay está em `E:/Luminor-SBC-evidence/engine-p4-codec-audit.7WlyIulD`, com SHA-256 de manifesto `7cdf7fe298ee5b72e44772702603ac57f86fdc76dca51727144707280ca02358`. Passaram 230 testes offline. A comparação de custo sob carga em PCMU e G.729 ainda depende dos pares 1×4 e 2×2. [Diretórios](../EXECUTION_STATE.json)

### PCMU P4 em c100

Os quatro braços mantiveram 100 chamadas por 30 s, a 10 tentativas e 10 estabelecimentos por segundo. Foram 1.808 chamadas, 175.377 pares PCMU com payload idêntico e zero sessões residuais. A estimativa de perda no interior dos recortes foi zero nos dois sentidos.

| Ordem e topologia | CPU por pacote | RSS SBC pico | SIP p99 | RTP p99 de ida | Jitter máximo de ingresso |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direta 1×4 | 20,827 µs | 115,66 MiB | 2,830 ms | 0,105 ms | 0,593 ms |
| Direta 2×2 | 15,203 µs | 149,44 MiB | 7,123 ms | 0,102 ms | 0,551 ms |
| Inversa 2×2 | 13,310 µs | 144,69 MiB | 6,341 ms | 0,225 ms | 0,577 ms |
| Inversa 1×4 | 20,374 µs | 112,41 MiB | 2,458 ms | 0,082 ms | 0,539 ms |

O 2×2 consumiu 27,01% e 34,67% menos CPU por pacote, com 33,78/32,28 MiB adicionais de RSS e aumento de 4,293/3,883 ms no SIP p99. O manifesto em `E:/Luminor-SBC-evidence/engine-p4-codec-c100.g8B4XE8l/passthrough_g711` tem SHA-256 `c33380254ff60a01b3f95a5943ad40de6f6c471fb3018029140a2a54246dde46`.

### G.729 P4 em c100

O par direto passou. O primeiro braço da inversa também passou funcionalmente e sua medição foi invalidada por quatro processos SIPp fora da árvore do ensaio em uma amostra anterior à janela. O par inverso foi refeito por inteiro em outro diretório.

| Ordem e topologia | CPU por pacote | RSS SBC pico | SIP p99 | RTP p99 de ida | Jitter máximo de ingresso |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direta 1×4 | 17,440 µs | 111,91 MiB | 1,801 ms | 0,129 ms | 4,548 ms |
| Direta 2×2 | 14,996 µs | 149,44 MiB | 6,087 ms | 0,079 ms | 0,549 ms |
| Inversa 2×2 | 14,617 µs | 151,69 MiB | 6,291 ms | 0,089 ms | 4,549 ms |
| Inversa 1×4 | 21,719 µs | 110,41 MiB | 1,445 ms | 0,059 ms | 0,534 ms |

O 2×2 reduziu CPU por pacote em 14,01% e 32,70%, com 37,53/41,28 MiB adicionais de RSS. Os quatro braços elegíveis registraram 1.808 chamadas a 10 CAPS, 176.057 pares G.729, zero divergências de payload ou pares isolados no interior das amostras e zero sessões residuais. O manifesto em `E:/Luminor-SBC-evidence/engine-p4-g729-c100-reverse.45crZiOS` tem SHA-256 `b788335ba0c6834239a791b4db5d789983df52f0bbcd686e5948cc0bb5ba692c`. [Diretórios](../EXECUTION_STATE.json)

O auditor por DELETE conciliou 1.807.892 pacotes em cada lado para PCMU e 1.808.164 para G.729 nos oito braços elegíveis. Conferiu também o codec nas duas pernas e os contadores por SSRC, com zero divergências internas. A evidência agregada em `E:/Luminor-SBC-evidence/engine-p4-codec-delete-counters.C6jSHV6o` tem SHA-256 `e723a7588bceaa07da48b259300880d93a939cf23b7ce58c0f654c0e96e7869b`. A verificação no fio segue amostral.

### Pollers em Standard c150

O ensaio manteve uma instância, quatro CPUs de SBC, um epoll de mídia e limite de poller 128. A contagem de pollers observada foi 4 → 2 → 2 → 4. Cada braço registrou 150 chamadas ativas por 30 s a 10 CAPS e concluiu 502 chamadas sem sessões residuais. O replay de áudio confirmou todos os 1.188 trechos de 200 ms avaliados, em 192 fluxos amostrados.

| Ordem e pollers | CPU por pacote | CPU RTPengine, % de um núcleo | RSS SBC pico | SIP p99 | RTP p99 de ida |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direta 4 | 33,126 µs | 49,690 | 160,36 MiB | 14,718 ms | 50,461 ms |
| Direta 2 | 34,299 µs | 51,448 | 158,14 MiB | 15,559 ms | 44,759 ms |
| Inversa 2 | 34,140 µs | 51,207 | 155,89 MiB | 15,018 ms | 50,280 ms |
| Inversa 4 | 42,260 µs | 63,380 | 165,64 MiB | 14,682 ms | 53,367 ms |

Dois pollers registraram +3,54% e −19,22% de CPU por pacote. O RTP p99 de ida caiu 5,702 e 3,087 ms e o RSS diminuiu 2,22 e 9,75 MiB. O efeito em CPU dependeu da ordem. O controle de quatro pollers registrou 27,57% de diferença de custo entre posições. A evidência está em `E:/Luminor-SBC-evidence/engine-standard-poller-c150-audit.MKOSFK1v`, com SHA-256 de manifesto `34637605b5a703cebe1c1ae01c85720229a264b2b17e81c0aa20e7cb569db7ae`. [Diretórios](../EXECUTION_STATE.json)

### Configurações para a próxima comparação

| Modo na bancada Ryzen WSL2 | Configuração a levar ao próximo bloco | Maior patamar elegível nesta campanha |
| --- | --- | --- |
| Bridge PCMA | P4 2×2 reduziu CPU por pacote em ambas as ordens até c752. A escolha em c1000 segue inconclusiva pelo efeito dependente da ordem. | 1.000 a 10 CAPS, 60 s por braço nas duas ordens. |
| Pass-through PCMU | P4 2×2 para avançar a rampa, com P4 1×4 como controle. | 100 a 10 CAPS, 30 s por braço nas duas ordens. |
| Pass-through G.729 | P4 2×2 para avançar a rampa, com P4 1×4 como controle. | 100 a 10 CAPS, 30 s por braço nas duas ordens. |
| PCMA ↔ G.729 | Standard com quatro pollers como controle. Dois pollers reduziram o RTP p99 em c150 e tiveram custo de CPU inconclusivo. | Standard c150 com dois e quatro pollers. Luminor c100. |
| Kernel forwarding | Repetir a prova funcional do guest. Comparar custo em Linux nativo com gerador externo. | Prova funcional, sem patamar de capacidade |

1. Feche a comparação Bridge com as duas ordens, 10 CAPS e quatro shards. Aumente concorrência somente se ambas as classes de evidência, SIP e mídia, passarem com margem de gerador. Preserve perda interna, bordas de captura e p99 por braço.
2. Em cada modo, confirme separadamente a taxa de estabelecimento e a concorrência. A pesquisa prevê janelas de 60 s, cinco minutos e três repetições independentes de 30 minutos. Use gerador externo qualificado para capacidade. Em Linux nativo, compare primeiro userspace e kernel com uma instância e revalide as tabelas ao combinar filas e instâncias.
3. Antes de promover um perfil, repita CANCEL, BYE, re-INVITE, failover, DTMF, RTCP, NAT e isolamento entre chamadas nesse perfil. Inclua áudio real nas duas direções aplicáveis, estabilidade em tráfego misto, o ensaio de 24 horas da pesquisa e o soak de 72 horas do plano P9.
4. Use a configuração registrada como opt-in da homologação. Preserve o perfil de referência para rollback. Mantenha o lote desligado até medir benefício em um cenário de rajadas por tupla. A rampa de tamanhos de poller e o ensaio de kernel nativo têm evidências próprias na [matriz](../TEST_MATRIX.md).

Em c1000, o maior processo SBC abriu 4.006 descritores em 1×4 e 2.006 em 2×2, com limite brando de 10.240. Requalifique os descritores do controle antes dos patamares próximos de 2.500 chamadas e aplique o mesmo limite nos dois braços. Para c4000, quatro shards colocariam o SIPp em 1.000 chamadas por processo, perto do limite documentado de sua versão com `select()`. Qualifique a topologia de oito shards como um bloco próprio antes desse patamar.

#### Perfis a confirmar no Docker do Ryzen

| Modo | Perfil para avançar | Evidência direta |
| --- | --- | --- |
| Bridge PCMA | 2×2 para avançar a sustentação e 4×1 para confirmar economia de CPU com maior RSS. Preserve 1×4 como referência. | c500/300 s a 10 CAPS em 2×2 e 1×4 na ordem direta. c688/90 s em 2×2 e 4×1 com oito shards. 2×2 c256/30 s passou a 160 CAPS em prova separada. |
| Pass-through PCMU | 4×1 para confirmar menor CPU e 2×2 para confirmar menor RTP p99 a c252. Em oito vCPUs, 2×4 e 8×1 são finalistas de latência RTP e CPU. | 1×4, 2×2 e 4×1 aprovaram c252/60 s a 10 CAPS, com CPU de 22,122/18,659/16,232 µs/pacote. As quatro topologias de oito vCPUs aprovaram c128/30 s. |
| Pass-through G.729 | 4×1 para confirmar menor CPU e 2×2 para repetir o par com o controle. Em oito vCPUs, 2×4 teve menor RTP p99 e 8×1 teve menor CPU por pacote. | c252/60 s em 2×2 e 1×4 nas duas ordens históricas. No bloco posterior, 4×1 venceu 1×4 em CPU no par elegível e duas tentativas do 2×2 ficaram inválidas por relógio. As quatro topologias de oito vCPUs aprovaram c128/30 s. |
| Transcoding Standard | Instância única com quatro pollers como referência. Repita o par poller-size 128 e 16. | c150/30 s a 10 CAPS com tons decodificados. |
| Transcoding Luminor | Instância única com quatro pollers e poller-size 128 como candidata para repetir contra Standard. | c150/30 s a 10 CAPS com tons decodificados. O 2×2 de ambas as variantes ainda reprova no gate tonal. |
| Tráfego misto | Preserve o canário Standard de instância única para qualificar contabilidade por classe antes de comparar topologias. | 40 chamadas Bridge PCMA e 40 com transcoding, a 4 CPS solicitados por classe, com drenagem. |

Os blocos de oito vCPUs e suas limitações estão na branch `research/luminor-sbc-docker-topologies`. As medições de escala com o gerador fixo em oito shards usam `research/luminor-sbc-fixed-generator`. A prova de áudio e a comparação de orçamentos do RC.2 ficam em `research/luminor-sbc-docker-rc2`. Para promover um perfil, confirme os ganhos com ordem balanceada, ciclo de chamada completo, capacidade com margem e estabilidade nas janelas do plano.

#### Evidência complementar por máquina

As medições do executor histórico de telefonia estão em `lab/performance/PERFORMANCE_RESULTS.md` e `lab/performance/CAPACITY_REPORT.md` no commit `24aae187`. Os JSONs da tabela pertencem a `lab/performance/evidence/` dessa revisão. Os limites de p99 interno SIP e continuidade do executor histórico são específicos ao ensaio. Use as séries para escolher cargas e condições de reprodução e preserve a série Docker P4 como referência de comparação de topologias.

| Máquina e modo | Evidência diretamente medida | Limite da evidência |
| --- | --- | --- |
| Ryzen Docker, Bridge PCMA | 200 chamadas por 30 min a 40,033 CAPS, mídia íntegra e zero resíduos. A 52 chamadas e 4 CAPS, p99 interno de 3,574 ms por 30 min. | Em c200, p99 interno de 18,904 ms acima da meta de 5 ms. Em c52, a telemetria precisou ser reprocessada e o executor ficou sem o arquivo final de sockets. `bridge-ryzen-200-1800.json` e `bridge-ryzen-52-4-1800.json` |
| Ryzen Docker, Bridge PCMA com quatro CPUs e SHM de 128 MiB | 2.400 chamadas por 60 s a 480,198 CAPS, com SIP e mídia completos. | p99 interno de 96,996 ms. O próximo degrau a 2.600 apresentou quebra de continuidade PCMA. `bridge-ryzen-partitioned.json` |
| Lightsail, Bridge kernel em uma vCPU | Até 80 chamadas por 60 s com SIP e mídia e contadores de kernel verificados. ABBA local a 36 chamadas e 8 CAPS mediu CPU da vCPU SBC de 6,80%, 3,19%, 3,44% e 6,77% em userspace, kernel, kernel e userspace. | A 80 chamadas, p99 interno de 14,249 ms. No ABBA, dois braços excederam a meta de 5 ms. A oferta foi em loopback, com gerador e captura na outra vCPU da VM. `bridge-kernel-lightsail-local.json` e `bridge-kernel-userspace-lightsail-local-abba.json` |
| Hostinger, RC.2 Optimized PCMA ↔ G.729 | Duas janelas locais de 30 min em c50 a 4 CAPS passaram SIP, mídia e drenagem, com p99 interno de 1,879 e 2,203 ms. | As duas provas usam uma instância e uma configuração históricas. O c100 a 8 CAPS falhou no gate de continuidade de saída na janela de 30 min. `rc2-local-pcma-50-4-1800.json`, `rc2-local-pcma-50-4-1800-r2.json` e `rc2-local-pcma-100-8-1800.json` |
| Hostinger, tráfego misto | 100 chamadas oferecidas em 10 s por perfil, com mix Bridge/transcoding de 80/20, 20/80 e 50/50. CPU no cgroup SBC de 1,922 s, 2,533 s e 2,040 s. | Um bloco por perfil, com instrumentação de captura NG no cgroup. A comparação de topologias em tráfego misto sustentado continua pendente. `mixed-profiles-abc-hostinger.json` |

O commit `679c2813` contém o executor histórico de mídia longa por classe. Antes de usá-lo na candidata, preserve as taxas por classe, confirme a associação dos dois fluxos SIP e a integridade de payload por instância e repita a qualificação de gerador e captura no orçamento do P4.

### Bancada dedicada para capacidade

No Docker do Ryzen, use a imagem local `sha256:d5aa1e34af0b3a8482423b6966c4cda8a2533f18e0961cff359607e8b1e94a71`. O executor [docker-isolated.sh](docker-isolated.sh) exige loopback sem rota padrão e mantém a captura em tmpfs antes de copiar as evidências. No PowerShell, defina `$repo` e `$runtime` com os caminhos absolutos do checkout e do runtime selado. Use em `$out` uma pasta nova e vazia de evidências.

```powershell
$image = 'sha256:d5aa1e34af0b3a8482423b6966c4cda8a2533f18e0961cff359607e8b1e94a71'
docker run --rm --pull never --network none --read-only --cap-add NET_ADMIN `
    --cpuset-cpus 14,16,18,20,22,24,26,28,30 --tmpfs /scratch:rw,size=512m --tmpfs /tmp:rw,size=64m `
    --mount "type=bind,source=$repo,target=/repo,readonly" `
    --mount "type=bind,source=$runtime,target=/runtime,readonly" `
    --mount "type=bind,source=$out,target=/evidence" --entrypoint /bin/bash $image `
    /repo/research/performance-lab-v3/candidate/docker-isolated.sh bridge 100 30 1
```

Para Standard c16, acrescente a montagem somente leitura da biblioteca Reference em `/codec` e substitua os argumentos finais por `standard-c16`. O canário completou 158 chamadas, com zero sessões residuais e áudio amostral aprovado. O Docker usa o mesmo kernel WSL2 e mantém outros contêineres do host em execução. Registre a ocupação do host antes de usar as rodadas para comparar eficiência. [Evidências](../EXECUTION_STATE.json)

### Bridge P4 com CDR, API e Console sob carga

Use a imagem `console-gate.Dockerfile` e os binários e volumes do [canário integrado](../results/P4-INVENTORY.md#canário-com-cdr-e-console). Reserve as CPUs 16,18,20,22 para o SBC, 24,26,28,30 para SIPp, 14 para o executor e captura SIP, 12 para a captura RTP, 10 para compressão, 8 para PostgreSQL e 6 para Chromium. Inicie o PostgreSQL com a fixture e um volume vazio por braço. Monte o volume, os binários e o Console no contêiner SBC. Separe a área de captura do disco do projeto e confirme o espaço exigido pelo recorder. No contêiner descartável, use `NET_ADMIN`, `SYS_ADMIN` e `SYS_PTRACE` para controlar namespaces e permitir a leitura de mapas e memória do OpenSIPS com UID dedicado. Mantenha `--network none`.

Use `LUMINOR_DOCKER_P4_FULL=1`, `LUMINOR_DOCKER_P4_SHARD_COUNT=8`, `LUMINOR_DOCKER_WIRE=1`, `LUMINOR_DOCKER_WIRE_FORMAT=gzip`, `LUMINOR_DOCKER_P4_RTP_QUIET=1` e `LUMINOR_DOCKER_P4_SAMPLE_GUARD=1`. Sob a trava Docker da bancada, invoque `unshare --pid --fork --kill-child --mount-proc /bin/bash /repo/research/performance-lab-v3/candidate/docker-isolated.sh bridge 688 90 2 10`. Use `1` para o controle 1×4 e `4` para 4×1. Oito shards distribuem a oferta no mesmo orçamento de quatro CPUs SBC nas três topologias.

O executor verifica projeção CDR e telemetria do Console durante a janela e exige drenagem. Após os BYEs, confronta a cardinalidade de CDR com os sucessos do SIPp e compara os hashes das projeções do journal e do PostgreSQL. O Console verifica disponibilidade operacional em pelo menos 90% das sessões solicitadas. Concorrência, qualidade e capacidade dependem dos gates SIP e RTP. CPU e RSS do SBC incluem OpenSIPS, RTPengine, spool, Node Agent e API. PostgreSQL, navegador, gerador e captura usam orçamentos separados. Registre as amostras de concorrência do host e execute `audit-docker-bridge.sh` após a drenagem. Para verificar a identidade CDR por diálogo, execute `python3 -B ../multi-instance/audit_p4_cdr_origins.py DIRETORIO_DA_RODADA/bridge` a partir do diretório da candidata.

Para repetir com captura monotônica, acrescente a CPU 8 ao cpuset do SBC de laboratório, mova o PostgreSQL para a CPU 4 e mantenha o navegador na CPU 6. Use `LUMINOR_DOCKER_CLOCK_CONTROL=1`, `--cap-add BPF` e `--tmpfs /clock-bin:rw,exec,nosuid,nodev,size=4m` no contêiner sem rede. A CPU 8 fica reservada somente ao sidecar e não integra o orçamento de quatro CPUs do SBC. Após o encerramento, execute `python3 -B audit_clock_lifecycle.py DIRETORIO_DA_RODADA --media --bind-original --validate-payload` a partir do diretório da candidata. O replay exige o mesmo multiconjunto de datagramas SIP e de transações NG relevantes no PCAP do executor e no sidecar. Os três recortes conservam o relógio original de mídia e o gate de p99 de 5 ms em cada direção. O relatório suplementar conserva a classificação do executor.

Execute `sample_docker_lab.ps1 -PreflightOnly` em um arquivo separado antes de iniciar o contêiner. Em seguida, inicie o observador contínuo de host e aguarde a primeira linha válida antes de rodar a carga. O prazo padrão de seis segundos para cada consulta mantém observações faltantes visíveis no TSV. Use `audit_docker_pair.py --require-clock --require-host-coverage` com os diretórios de auditoria. Grave a saída do replay em `clock-audit.json` e a amostra do cpuset do PostgreSQL em `postgres-resources-sample.txt` em cada rodada. O comparador exige o mesmo binário de sonda, CPU reservada, hashes de captura e escopo dos serviços. O relatório inclui CPU total dos processos do SBC por pacote, além do custo isolado do RTPengine.

Depois que a campanha nativa encerrar, use `bash research/performance-lab-v3/candidate/audit-native-sbc.sh DIRETORIO_DA_RODADA CPU_RTP CPU_MONOTONICA DIRETORIO_DOS_AUDITORES` no WSL. Use o diretório `research/performance-lab-v3/candidate` do checkout da própria carga para os auditores. Escolha CPUs de núcleos físicos distintos. A fila exclusiva cobre os dois replays offline. Um processo confere os sete gates do PCAP original e o outro vincula o sidecar monotônico ao PCAP e reconcilia SIP, NG, mídia e CDR. O comparador roda após as duas aprovações e exige cobertura dos monitores. Conserve os relatórios e hashes em seus diretórios na evidência.

Para executar os dois auditores em sequência sob a mesma trava, acrescente `--serial-reuse` antes de `DIRETORIO_DA_RODADA`. Nesse modo, as CPUs podem coincidir. O replay monotônico recebe o relatório RTP somente após o auditor convencional passar. O validador monotônico mantém a conferência de identidade e a leitura integral de cabeçalhos quando o relatório não puder ser reutilizado. Após falha convencional, o modo serial registra a falha e encerra a tentativa.

Se a auditoria de cabeçalhos já passou na mesma rodada, passe `--reuse-wire-report AUDIT/wire.out` ao replay. O auditor reutiliza a leitura do PCAP somente quando os mapas de diálogos projetados e originais coincidem exatamente e os hashes, a janela e a quantidade de registros conferem. Se os mapas divergirem, o replay lê os cabeçalhos novamente. A conferência dos três recortes de payload é executada nas duas situações.

Os diretórios locais das rodadas monotônicas com observação antecipada contêm `launch-command.ps1` com o comando integral, `runner.sh` com a cópia do executor e `launch-profile.json` com o ID da imagem e os hashes das fontes medidas. Execute o launcher a partir da worktree de pesquisa, ajustando os caminhos da bancada conforme necessário. Ele cria um diretório de evidência e um volume PostgreSQL descartável em cada rodada. [Caminhos e hashes](../EXECUTION_STATE.json)

Compare 4×1 com um controle 1×4 do mesmo orçamento e da mesma campanha pelo mesmo comando. O comparador exige quatro CPUs para 4×1 e mantém as chaves `dual_*` nos relatórios históricos de 2×2. Os deltas da candidata 4×1 usam `candidate_*`.

No perfil completo com journal CDR, acrescente `--verify-cdr` ao auditor de relógio com `--bind-original`. A opção concilia os Call-IDs de ingresso no tempo monotônico com as origens presentes no journal confirmado pelo PostgreSQL. O relatório inclui os hashes do journal, do resultado e das capturas, e preserva o veredito original da rodada.

Reserve Linux Debian amd64, com CPU e captura separadas do gerador externo. Para comparar kernel com userspace, confirme o módulo correspondente ao kernel, os contadores de encaminhamento e o retorno ao userspace para fluxos inelegíveis. Registre CPU por processo, CPU total por núcleo, IRQ e softirq. O guest QEMU TCG cobre a prova funcional de P3. A análise de desempenho de kernel exige a bancada nativa.

Em Bridge c1000, a captura contínua das quatro pernas pode produzir cerca de 60 milhões de registros em cinco minutos, antes da rampa e da drenagem. O Docker oferece o recorder opt-in `LUMINOR_DOCKER_WIRE=1`. No comando acima, inclua a CPU 12 no cpuset e monte um volume Linux ext4 vazio em `/wire`. O recorder verifica o parentesco SMT, reserva espaço, grava cabeçalhos de 96 bytes e sela o PCAP, os metadados e o log com SHA-256. O controle comparável usa as mesmas CPUs, perfil e imagem com o recorder desligado.

Para planejar Bridge c500/1.800 s a 10 CAPS, a rodada c500/300 s com intervalo pré-BYE gravou 166.423.002 bytes em `bridge/`, dos quais 103.788.722 eram os três recortes RTP de duração fixa. Escalar o restante de 3.552 para 18.552 diálogos projeta aproximadamente 411 MiB no tmpfs. A mesma razão projeta cerca de 3,80 GiB no gzip. Esses valores são estimativas para essa combinação. Ao reproduzir a rodada de 30 minutos, use captura gzip em `/evidence` e reserve `--tmpfs /scratch:rw,size=768m` nos braços equivalentes para acomodar variação de logs e capturas.

A primeira tentativa c500/1.800 s em 2×2 iniciou às 15h20 no Ryzen, após o pré-teste sem processos de laboratório concorrentes. Duas VMs QEMU iniciaram às 15h22, com consumo observado de 130% e 131% de um núcleo. A rodada recebeu SIGTERM e encerrou às 15h23 como `INVALID_MEASUREMENT`. O recorder reteve 18.787.998 registros e informou 18.630 descartes de captura. O gzip parcial passou na verificação, o manifesto Bridge conferiu e o executor encontrou zero grupos residuais e zero listeners NG próprios após o encerramento. A captura SIP/NG suplementar registrou 34.099 datagramas e zero descartes. Para repetir, combine uma janela livre por toda a execução, acompanhe processos concorrentes e execute os sete gates após a drenagem normal. [Evidências](../EXECUTION_STATE.json)

O observador [sample_docker_lab.ps1](sample_docker_lab.ps1) grava o TSV lido pelo comparador. Em outro terminal, informe a distribuição WSL, o nome Docker exato e o caminho novo `host-observations.tsv` dentro da saída. Comece antes da janela sustentada. A coleta amostra os contêineres de laboratório e os processos do WSL a cada cinco segundos e termina depois da saída do contêiner observado. O teste em contêiner ocioso verificou a coleta antes, durante e depois da execução.

```powershell
& ./research/performance-lab-v3/candidate/sample_docker_lab.ps1 `
    -Distribution LuminorP7Recovery -Container $name `
    -OutputPath (Join-Path $out 'host-observations.tsv')
```

Após a rodada, exporte o conteúdo de `/wire` preservando o manifesto. Audite o PCAP com `python3 -B research/performance-lab-v3/multi-instance/audit_p4_rtp_headers.py BRIDGE_DIR WIRE_DIR`. O auditor verifica marcadores de início e fim, zero descartes e cabeçalhos por diálogo e direção. Os três recortes de payload PCMA e os contadores por DELETE continuam complementares. A prova contínua cobre a interface capturada no loopback. A entrega num receptor externo e a integridade contínua do payload permanecem pendentes.

Com os diretórios `bridge` e `wire` exportados, execute `bash research/performance-lab-v3/candidate/audit-docker-bridge.sh DIRETORIO_DA_RODADA`. O executor imprime o caminho de um diretório de auditoria novo e registra os códigos dos gates em `gates.tsv`. O código 0 exige manifesto íntegro, carga aprovada, contabilidade por DELETE, três recortes de payload e replay contínuo aprovados. As saídas dos auditores e os hashes de suas fontes ficam junto do veredito.

Use `python3 -B research/performance-lab-v3/candidate/audit_docker_pair.py AUDITORIA_ANTERIOR AUDITORIA_POSTERIOR` para comparar 1×4 e 2×2 em ordem cronológica. O comparador repete a janela CPU/NG, exige os gates de mídia e confere o perfil, os binários, as bibliotecas e a captura aplicada. A comparação aceita até 1% de diferença em chamadas ativas, CAPS e pacotes NG por segundo. Com um diretório de auditoria, o comando emite as métricas daquele braço. O resultado cobre a bancada local em loopback.

Em rodadas novas com observação do host, acrescente `--require-host-coverage`. A opção exige amostras no início, durante e no fim da janela sustentada, com intervalos de até 15 segundos entre as observações que a cobrem. Falhas de coleta ou concorrência observada invalidam a comparabilidade. O perfil histórico continua disponível para artefatos sem esse registro.

Para pass-through, substitua `bridge` no comando Docker por `passthrough_g711` ou `passthrough_g729`. Passe o mesmo runtime selado e use a captura contínua. O replay confirma PT, tamanho de datagrama, passos de timestamp RTP de 20 ms e pareamento de cabeçalhos para PCMU ou G.729. A amostragem verifica o payload do codec.

Para experimentar a gravação compactada, acrescente `--env LUMINOR_DOCKER_WIRE_FORMAT=gzip` e a CPU 10 ao cpuset. Mantenha `LUMINOR_DOCKER_WIRE=1` e monte um diretório de evidências gravável em `/evidence`. O `tcpdump` usa a CPU 12, o `gzip -1 -n` usa a CPU 10 e a gravação vai para `/evidence/wire/rtp-headers.pcap.gz`. O mesmo auditor lê esse diretório sem expandir o PCAP em disco. Antes de usar o formato em janelas longas, confira em um canário o manifesto, os marcadores, o replay e os descartes. Use o mesmo formato e as mesmas CPUs nos braços de uma comparação.

Para investigar a transição DELETE em Bridge ou pass-through P4, execute um bloco próprio com `--env LUMINOR_DOCKER_P4_RTP_QUIET=1` e captura contínua. O perfil limita as fixtures à duração nominal de mídia e acrescenta 160 ms à pausa de sinalização do SIPp. Em G.729, cada pacote reúne dois quadros de 10 ms. O replay exige quadros exatos por perna e pelo menos 20 ms antes do primeiro BYE e do pedido NG DELETE nos diálogos inteiramente observados na janela sustentada. Ele informa o denominador avaliado e mantém os gates existentes da janela. O intervalo acrescenta aproximadamente 1,6 chamadas SIP simultâneas a 10 CAPS. Confira os CAPS, a concorrência observada e o volume RTP por perna antes de comparar os braços.

#### Bridge Docker c500 em cinco minutos

O braço 2×2 em userspace completou 3.552 chamadas a 10,003 CAPS, manteve 500–501 chamadas na janela de 300 s e terminou com zero sessões residuais. O RTPengine usou 83,522% de um núcleo, o SBC chegou a 192,66 MiB de RSS, o SIP p99 foi de 4,520 ms, o RTP p99 de ida na amostra foi de 0,301 ms e o jitter máximo de ingresso foi de 4,548 ms. O recorder na CPU 12 usou 9,58 s de CPU e gravou 3.977.859.716 bytes.

O replay contínuo percorreu 35.516.605 registros e 6.962 direções estáveis. O gate retornou `FAIL` por cinco ingressos sem egresso em cinco direções da instância NG 22250. O `tcpdump` registrou zero descartes. Duplicação, reordenação, gaps internos de sequência, discrepâncias de identidade e lacunas de cobertura ficaram em zero. A contabilidade por DELETE conciliou 17.758.299 pacotes em cada lado, e os três recortes confirmaram 224.758 pares PCMA íntegros.

A extração das cinco tuplas em `replay.19912072/unpaired.json` localizou quatro ingressos reversos de 0,280 a 2,903 ms antes do ACK de DELETE e um ingresso direto 0,482 ms depois. O SHA-256 dessa extração é `8c56ab070d35ea8ab54a37b3811faca7927cb16e69b0e790e5244ce1aa407736`. O veredito do replay permanece `FAIL`.

A correlação por cookie NG em `unpaired-with-request-retry.json` mostrou três ingressos de 0,318 a 1,974 ms antes do pedido de DELETE e dois de 0,011 a 0,659 ms depois. A proximidade com o DELETE orienta um ensaio com intervalo controlado entre fim de mídia e BYE. O SHA-256 da correlação é `1687b0bec3172b101ab7be23c3ba206ec644bf1b9e2c4b68b9bd536ab571fdf3`.

O diretório original é `E:/Luminor-SBC-evidence/docker-bridge-c500-w300-i2-wire.07733741`. O SHA-256 do manifesto Bridge é `56d21ce6209021c05c755f232a25f4f4ce6f8a9b71fbd48fcae666c6cfe06628`, o do manifesto do gravador é `147deba6f7458f07eaefdc68598acdc0a0b6ec0a79a4d1d3925bb5c35f6e1ad1` e o do relatório em `replay.19912072/wire-audit.json` é `4c45f27c18ee656b0c5b9e0b2f1989aa45e683a114d6993e542528ff1dd75a86`. [Diretórios](../EXECUTION_STATE.json)

O controle 1×4 com gzip completou 3.552 chamadas a 10 CAPS com 500,0 chamadas ativas em média, zero resíduos, CPU RTPengine de 89,321% de um núcleo e RSS do SBC de 161,14 MiB. SIP p99 foi de 4,000 ms, RTP p99 de ida de 0,225 ms e jitter máximo de ingresso de 4,172 ms. Os DELETEs conciliaram 17.758.171 pacotes por lado, e três amostras confirmaram 222.352 pares PCMA. O replay conferiu 35.516.347 registros e 6.960 direções estáveis, com um ingresso reverso sem egresso e zero descartes. A rodada fica reprovada no gate de mídia, e os dois braços de cinco minutos servem para diagnóstico.

O controle está em `E:/Luminor-SBC-evidence/docker-bridge-c500-w300-i1-wire-gzip.866a512a`. Os SHA-256 do manifesto Bridge, do manifesto do gravador e do replay são `c42efdf1618263e0c7134a4f08d460723e5933fc1386200bcc7babc742f36036`, `34683100d6bd267bde877a190fb9ffef40dc63fc4d286ecde86af0e7d19cda51` e `53cd62ca5f3975bd5527d16f861219a8775837fb916e124316a64e202d35ffd4`. O gzip gravou 793.832.505 bytes com 32,07 s de CPU. O `tcpdump` usou 5,87 s de CPU. [Diretórios](../EXECUTION_STATE.json)

No controle 1×4, o último ingresso reverso observado sem par chegou 0,959 ms antes do pedido NG DELETE e 1,719 ms antes do ACK. O relatório `unpaired-with-request.json` tem SHA-256 `7c7eb03e4dd8a003b6658d17314322ec105f5324c81a483862d187910cf6c56b`.

#### Canário Docker c100 com captura gzip

O controle 1×4 c100/30 s completou 452 chamadas a 10 CAPS e drenou todas as sessões. O arquivo gzip de 18.892.967 bytes passou no replay de 903.082 registros e 760 direções estáveis, sem descartes. O controle histórico com PCAP bruto gravou 101.223.764 bytes em 903.784 registros. O gzip consumiu 0,86 s de CPU, e o `tcpdump` consumiu 0,19 s na rodada compactada.

O benchmark foi `INVALID_MEASUREMENT` por duas amostras PCMA incompletas. A segunda registrou quatro inversões temporais e ingressos sem par. O `PASS` do replay qualifica a gravação e a leitura gzip nesse canário. A aferição completa de mídia exige repetição. O manifesto do recorder tem SHA-256 `22c79d84f29059b9f19d59a0b493ed6f3a3b2778631b25751bda1edad971635c` e o relatório de replay `023cdc8fca2d1f8e5cabd76ccf1ec96e845ad5ae9686606fe24fe0494c4a5236`. [Diretórios](../EXECUTION_STATE.json)

A repetição passou nos gates de carga e mídia e no replay de 903.332 registros e 760 direções estáveis. As 452 chamadas terminaram com zero resíduos. CPU do RTPengine de 27,172% de um núcleo, RSS de 125,89 MiB, SIP p99 de 3,890 ms, RTP p99 de 0,137 ms e jitter máximo de ingresso de 3,517 ms. O gzip gravou 18.984.701 bytes, cerca de 81% a menos que o PCAP bruto histórico. A compressão usou 0,84 s de CPU e o `tcpdump` 0,19 s. O manifesto do recorder tem SHA-256 `d9bc37296aa379eca32c8277b414e01fbac360a17ff298860ceecf63245455c1` e o relatório `65c2e375d1fd084aa0defc7e2cd44d4e24c5134a3313c8b49f0b04b770955e71`. [Diretórios](../EXECUTION_STATE.json)

#### Canário Docker c100 com intervalo pré-BYE

O canário 1×4 completou 452 chamadas a 10 CAPS, com 101,0 chamadas ativas em média e zero sessões residuais. CPU do RTPengine foi de 24,448% de um núcleo, RSS de 124,89 MiB, SIP p99 de 2,185 ms, RTP p99 de 0,090 ms e jitter máximo de ingresso de 0,569 ms. Três amostras passaram com 43.955 pares PCMA. O replay passou com 904.002 registros, 762 direções estáveis e zero descartes. Nos 196 diálogos inteiramente observados na janela, as 392 direções tiveram 500 quadros por perna. O menor intervalo observado foi de 145,979 ms até o primeiro BYE e de 146,561 ms até o pedido NG DELETE. O gate pré-BYE abrangeu esses diálogos completos.

O manifesto do recorder tem SHA-256 `8d1423685a13d6af9391557392cf93f39df2581f96921d22ccc99f3e9f4c71f3` e o replay `bb802bb4969f92fd51802eef4397a781dd4b1a39cc3c0fcec89154bfd209d360`. [Diretórios](../EXECUTION_STATE.json)

#### Bridge Docker c500/60 s com intervalo pré-BYE

O 2×2 completou 1.152 chamadas a 10 CAPS e manteve 501,025 chamadas SIP em média. Restaram zero sessões. CPU RTPengine de 84,508% de um núcleo, RSS de 190,66 MiB, SIP p99 de 16,447 ms, RTP p99 de ida de 0,325 ms e jitter máximo de ingresso de 4,548 ms. Os DELETEs conciliaram 5.760.000 pacotes por lado. Quatro processos SIPp sinalizaram aviso de mídia. Os três replays independentes confirmaram 225.160 pares PCMA íntegros.

O replay contínuo passou com 11.520.002 registros, 2.162 direções estáveis, zero descartes e zero ingressos sem par na janela. Nos 96 diálogos inteiramente observados, as 192 direções tiveram 2.500 quadros por perna. O menor intervalo foi de 145,203 ms até BYE e 145,598 ms até o pedido DELETE. O SHA-256 do manifesto do recorder é `1db64d34cb02f0d1a4bb3ca5480d95896a916d8d360946df41776397f5c721a6` e o do replay é `fe41d681bca338de13e41e7244c98bea6fe32c3eb90c32b72ea6f32a8282b6f3`. [Diretórios](../EXECUTION_STATE.json)

#### Bridge Docker c500/300 s com intervalo pré-BYE

O 2×2 completou 3.552 chamadas, com média de 501,055 chamadas SIP simultâneas a 10,003 CAPS e zero resíduos. O sampler confirmou 247,67 s de CPU do RTPengine e 14.950.222 pacotes NG na mesma janela. O custo foi de 16,566 µs por pacote, com 82,833% de um núcleo e RSS do SBC de 193,41 MiB. SIP p99 de 6,053 ms, RTP p99 de ida de 0,361 ms e jitter máximo de entrada de 4,546 ms. As três amostras confirmaram 225.589 pares PCMA e os DELETEs conciliaram 17.760.000 pacotes por lado.

Os sete gates da auditoria passaram. O replay de 35.520.002 registros cobriu 6.962 direções estáveis sem ingressos sem par, duplicação, reordenação, gaps de sequência ou descartes. Nos 2.496 diálogos inteiramente observados na janela, as 4.992 direções tiveram 2.500 quadros por perna e um intervalo de ao menos 139,5 ms até BYE e 139,930 ms até o pedido DELETE. O veredito é exploratório e depende da observação em loopback. O SHA-256 do manifesto Bridge é `11cce611fd9fdb11c9dd5808de2176aca5dcb82c51719d317a735da61f6b4aea`, o do manifesto do gravador é `6874d285c7c9fd743fa586a51530c19578248e77bc177cb90246e90c0dbb3925` e o do replay é `c83bcfcfe6a84c0267ce4a4144b68830db48524eed4a96a7103ad67f2d0096b2`. [Diretórios](../EXECUTION_STATE.json)

O controle 1×4 também passou nos sete gates, com 3.552 chamadas a 10 CAPS, média de 501,005 chamadas SIP e zero resíduos. As amostras confirmaram 222.609 pares PCMA e os DELETEs conciliaram 17.760.000 pacotes por lado. O replay de 35.520.002 registros confirmou zero ingressos sem par e, nas 4.992 direções de diálogos inteiramente observados, o intervalo mínimo foi de 125,184 ms até BYE e 125,780 ms até o pedido DELETE.

| Métrica a 500 chamadas no Ryzen | Candidata 2×2 | Controle 1×4 |
| --- | ---: | ---: |
| CPU RTPengine por pacote NG | 16,566 µs | 23,408 µs |
| CPU RTPengine média em um núcleo | 82,833% | 117,037% |
| RSS pico do SBC | 193,41 MiB | 159,14 MiB |
| SIP p99 | 6,053 ms | 4,997 ms |
| RTP p99 de ida | 0,361 ms | 0,078 ms |
| Jitter máximo amostrado de ingresso | 4,546 ms | 4,544 ms |

A diferença observada de CPU por pacote foi de −29,23% no 2×2, com 34,27 MiB adicionais de RSS. O custo por minuto variou de 16,44 a 16,74 µs no 2×2 e de 23,34 a 23,50 µs no 1×4. São recortes do mesmo par, e a repetição em ordem inversa permanece pendente. O SIPp consumiu 279,30 e 358,37 s de CPU nos respectivos braços. Os contadores por vCPU do guest não reconciliaram o tempo dos processos e servem como contexto, sem estimar CPU total do Windows. A auditoria verificou executáveis, bibliotecas, parâmetros, fixtures, afinidade e limites do contêiner. O primeiro braço foi lançado antes da inclusão do arquivo de proveniência da imagem e das fontes.

O replay do cgroup na mesma janela registrou 568,708 s de CPU no contêiner 2×2 e 749,235 s no 1×4. O custo total foi de 38,040/50,116 µs por pacote NG, diferença de −24,10% nesse par. O pico amostrado de memória do cgroup foi de 385,18/373,50 MiB. Os totais incluem SBC, gerador, captura e demais processos do contêiner, com a diferença de custo do SIPp já observada. O SHA-256 de `paired-resource-comparison.json` é `cbf2de8c35a22ef239814bd85ac144787e15a252327b9dbade4f5c41fb8a007f`.

O controle e o comparativo estão em `E:/Luminor-SBC-evidence/docker-bridge-c500-w300-i1-wire-gzip-quiet160.2d8ae142/audit.Ki9c7fL5`. Os SHA-256 do replay, do comparativo e dos recortes por minuto são `381083a363115dd347eb30046c9cea6454ae72fa25590bc922e49146d0a01946`, `c1d437b4e889897e789f450219180c99d55bdd4ad9cc7873aeaabe914590c1c8` e `5b8aea3e237e396f568d1df8cac7a4d3cd5d533a13885e0a434d8167b0870fe7`. [Diretórios](../EXECUTION_STATE.json)

Na tentativa em ordem inversa, o controle 1×4 concluiu 3.552 chamadas a 10 CAPS, drenou todas as sessões e ficou `INVALID_MEASUREMENT`. O primeiro recorte marcou dois egressos com timestamps 1,002 e 1,024 ms anteriores aos ingressos. O cruzamento com o gravador contínuo encontrou os mesmos timestamps. Nas duas capturas, os registros de egresso aparecem após os de ingresso e os payloads do recorte coincidem. O SHA-256 do cruzamento é `07d1a9b7ffa619084122e54785dfd8aabc9bb953a31a5ecfee6320d9168ccd8d`. [Diretórios](../EXECUTION_STATE.json)

O gate de cabeçalhos dessa tentativa passou nos 35.520.002 registros, sem descartes ou ingressos sem par. Nas 4.992 direções completas, o menor intervalo até BYE foi de 141,145 ms, com 2.500 quadros por perna. O gate do recorte continua inválido. O SHA-256 do replay contínuo é `cb67692826ee7d3692d6702615c45b73026e81145dfa45e00f96b018a6d38ee9`. [Diretórios](../EXECUTION_STATE.json)

A repetição inversa 1×4 voltou a ficar `INVALID_MEASUREMENT` após 3.552 chamadas estabelecidas e drenadas. O diagnóstico em `ng-cycle-diagnostic.json` encontrou 10.656 pedidos NG distintos em 3.552 diálogos. O diálogo divergente continha `offer → answer → delete` na ordem dos registros, com os três ACKs `ok` e a mesma porta NG. O timestamp do pedido `answer` ficou 0,433 ms antes do `offer`. Entre as duas amostras do sampler que abrangem o evento, `CLOCK_REALTIME` recuou 1,46 ms em relação ao monotônico. Na primeira tentativa inversa, a mudança durante o recorte RTP foi de 1,06 ms, coerente com as duas inversões observadas. A classificação da repetição foi preservada e o replay de cabeçalhos fica sem associação validada por diálogo, pois o gate SIP/NG interrompeu a emissão desse inventário.

O [auditor de relógio](../capacity/audit_guest_clock.py) verificou os hashes dos samplers e encontrou 9–10 mudanças negativas acima do limiar diagnóstico de 0,25 ms em cada uma das quatro rodadas de cinco minutos, com maior magnitude de 2,372 ms. Os intervalos entre as detecções ficaram de 29,998 a 29,999 s após arredondamento. Nos dois braços aprovados, os três recortes RTP de cada um ficaram fora dos intervalos detectados. O artefato `guest-clock-sample-overlap.json` tem SHA-256 `5bfbb4c1404226fb20eba5290940f1e84aaf1f314529dfb472f0b1853ffbfabb` e o diagnóstico NG tem SHA-256 `7f640132bc6df1e583deaa8024efab509dc291a7e7747f0407ea0313a2afb8c9`. [Diretórios](../EXECUTION_STATE.json)

#### Bridge c500/300 s com relógio monotônico na sinalização

O controle 1×4 passou nos sete gates, com 3.552 chamadas a 10 CAPS, média de 501,023 simultâneas e zero sessões residuais. O replay RTP verificou 35.520.002 registros sem perda detectada, duplicação, reordenação ou lacunas de sequência. Nas 4.992 direções completas, houve 2.500 quadros por perna, com mínimo de 138,626 ms entre a última mídia e BYE.

O sidecar conciliou 61.232 datagramas em 427,176 s, sem descartes. A auditoria de sinalização confirmou 10.656 operações NG e 7.104 pernas SIP com BYE/200 no relógio monotônico. O offset de parede teve 12 mudanças negativas e uma positiva acima de 0,25 ms. A captura RTP usou a base temporal do ensaio original com margem nos recortes.

O controle usou 25,470 µs por pacote no RTPengine e 55,232 µs por pacote no cgroup. O SBC chegou a 161,89 MiB de RSS e o cgroup a 412,23 MiB de pico amostrado. SIP p99 foi 5,806 ms. RTP p95 e p99 foram 0,063 e 0,091 ms, e jitter de ingresso máximo foi 5,436 ms. [Diretórios e hashes](../EXECUTION_STATE.json)

O 2×2 executado em seguida completou 3.552 chamadas a 10,0033 CAPS e drenou todas as sessões. Os três recortes de payload passaram. A execução permanece `INVALID_MEASUREMENT` por falha de correlação SIP/NG no relógio de parede. Em um diálogo do shard 0, BYE e 200 OK de entrada ficaram invertidos em 0,670 ms nesse relógio. Nos mesmos datagramas, o sidecar mediu o 200 OK 0,822 ms após BYE. O replay monotônico confirmou 10.656 operações NG, 7.104 pernas SIP e 1.776 chamadas por daemon. Usou 62.073 datagramas sem descartes. Na perna SIP de entrada, os p95/p99 monotônicos foram 2,280/5,820 ms no 1×4 e 2,318/5,271 ms no 2×2. [Diagnóstico por evento](../EXECUTION_STATE.json)

Os valores brutos do 2×2 foram 18,909 µs de CPU RTPengine por pacote, 42,480 µs no cgroup e RSS de 194,91 MiB. RTP p99 amostral foi 0,247 ms e jitter máximo de ingresso 4,548 ms. O delta diagnóstico de CPU RTPengine foi −25,76%, acompanhado de 33,02 MiB adicionais de RSS. A comparação convencional continua inelegível porque os gates de contagem DELETE e captura contínua dependem do inventário SIP/NG que o executor original deixou de emitir.

O replay suplementar do 2×2 associou o RTP aos diálogos validados no monotônico e usou as datas originais de parede dos datagramas correspondentes para a janela de mídia. Capturou 35.520.002 registros com zero perdas detectadas, duplicações ou reordenações e conciliou 17.760.000 pacotes por lado nos DELETEs. Nas 4.992 direções completas, o menor intervalo calculado até BYE foi 140,622 ms. Essa folga usa o menor timestamp de parede dos dois BYEs. A revisão independente confirmou que isso reduz a folga em 0,867 ms no diálogo divergente e que o número continua sujeito a deslocamentos de relógio entre RTP e SIP. Os marcadores tiveram os mesmos bytes nas duas capturas e diferença de até 1 µs no timestamp. Use o [auditor suplementar](audit_clock_lifecycle.py) com `--media`; o resultado original permanece `INVALID_MEASUREMENT`. [Diretórios e hashes](../EXECUTION_STATE.json)

#### Campanha de taxa de estabelecimento

O executor Docker P4 aceita um quinto argumento opcional com a taxa solicitada em CAPS. Reproduza `bridge 128 30 2 10` e depois `bridge 128 30 2 20` no mesmo perfil. A concorrência-alvo de mídia e o orçamento do SBC permanecem fixos. O gerador reduz a duração da mídia em cada chamada à medida que aumenta a taxa. Registre separadamente CPS, CAPS, simultaneidade SIP efetiva e contadores de mídia. A margem pré-BYE, quando ativada, permanece em 160 ms e pode aumentar a simultaneidade SIP observada nos degraus de maior taxa.

Com a margem pré-BYE, a duração de mídia deve corresponder a um número inteiro de quadros de 20 ms. Mantenha o mesmo runtime, topologia, captura e gerador em cada braço. Avance para o próximo degrau somente após verificar as perdas, a capacidade do gerador e a drenagem no atual. A maior taxa diretamente aprovada caracteriza o patamar e a duração medidos.

| CPS e CAPS observados | Ativas SIP | Chamadas concluídas | Pacotes RTP/s no contador NG | CPU RTPengine (µs/pacote) | RSS (MiB) | SIP p99 (ms) | RTP p95 / p99 (ms) | Estado convencional |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 10 | 129 | 480 | 12.802 | 21,144 | 161,66 | 22,938 | 0,079 / 0,144 | PASS nos sete gates |
| 20, primeira tentativa | 131 | 830 | 12.799 | 21,607 | 181,41 | 6,198 | 0,095 / 0,238 | INVALID_MEASUREMENT no gate SIP/NG |
| 20, repetição | 131,016 | 830 | 12.807 | 23,156 | 176,16 | 7,307 | 0,076 / 0,138 | PASS nos sete gates |
| 40, repetição | 135 | 1.530 | 12.809 | 22,937 | 222,16 | 3,347 | 0,077 / 0,159 | PASS nos sete gates |
| 80 CPS e 79,967 CAPS | 141,164 | 2.930 | 12.806 | 26,443 | 308,16 | 2,971 | 0,153 / 0,334 | PASS nos sete gates. Sidecar inválido |

Os degraus zeraram as sessões residuais. Até 40 CAPS, o processo SIPp de maior média usou 4,310% de um núcleo. O replay suplementar da primeira tentativa a 20 CAPS confirmou sinalização, contadores e 1.062.402 registros RTP, com os marcadores exatos. A repetição aprovou os sete gates e a mesma quantidade de registros RTP. A primeira tentativa a 40 CAPS ficou inválida por uma inversão de 1,309 ms no primeiro recorte RTP, com payload idêntico e egresso dois registros após o ingresso no PCAP. A amostragem do guest encontrou um recuo de offset de 1,3314 ms nesse intervalo. Os cabeçalhos contínuos e os contadores passaram. Preserve o resultado inválido junto da repetição aprovada. [Diretórios](../EXECUTION_STATE.json)

O degrau de 80 CPS passou nos sete gates com 937.602 registros contínuos e jitter máximo de ingresso de 3,519 ms. O SIPp de maior média usou 4,931% de um núcleo. O coletor SIP/NG independente invalidou o próprio relatório por um empate monotônico entre dois datagramas SIP de shards distintos. Os 50.032 datagramas de controle passaram no pareamento prévio por bytes, e o tcpdump do sidecar registrou zero descartes. O executor terminou com código 1 do sidecar. O veredito dos sete gates convencionais consta no diretório de auditoria, e a ordem estrita de controle continua pendente nesse patamar. [Diretórios](../EXECUTION_STATE.json)

O replay suplementar com `--allow-independent-sip-ties --media` preservou o empate nos shards 3 e 0 e confirmou 8.790 operações NG, 5.860 pernas SIP encerradas e a mídia. O modo exige peers SIP de shards diferentes e identificadores SIP locais e vinculados disjuntos. As âncoras BYE e 200 OK no replay RTP usam a identidade da trama original. A coleta ao vivo continua usando o critério estrito. A reprodução de 80 CPS com CPU reservada concluiu 2.930 chamadas a 80,033 CAPS, porém ficou inválida no gate de correlação SIP/NG pelo relógio de parede. [Diretórios](../EXECUTION_STATE.json)

#### Pressão de portas a 160 CPS

Com a reserva padrão de 25%, o 2×2 c128/30 s ficou `DEGRADED`. Concluiu 5.727 de 5.730 tentativas, entregou 160 CPS e 160 CAPS na janela sustentada e zerou as sessões residuais. Na estabilização, o OpenSIPS registrou três erros `Ran out of ports` devolvidos pelos RTPengines e o SIPp recebeu SIP 503. As faixas eram 32000–32319 e 32320–32639. Os samplers registraram até 78 sessões por daemon na janela. O maior consumo médio de um SIPp foi 5,621% de um núcleo. O RSS do SBC chegou a 489,41 MiB. A falha do aplicativo corresponde ao esgotamento de portas observado nos logs.

Com `LUMINOR_DOCKER_P4_PORT_RESERVE_PCT=100`, o c128/30 s concluiu todas as 5.730 chamadas a 160,033 CPS e CAPS, sem resíduo. As faixas verificadas foram 32000–32511 e 32512–33023. A média ativa foi 154,639, com RSS de 486,91 MiB, SIP p99 de 4,047 ms, RTP p99 amostral de 0,160 ms e jitter de ingresso de 5,306 ms. O replay DELETE conciliou 458.400 ingressos e 458.400 egressos, com zero erros, e as três amostras de payload passaram. A qualidade contínua ficou indeterminada. O auditor exige pelo menos uma sobreposição sustentada superior a 1 s e a mídia de c128 a 160 CPS dura 0,8 s. A captura de controle teve 94.863 descartes no tcpdump e o replay monotônico a recusou. O degrau com oferta de 160 CPS e c256 preserva os gates com 1,6 s de mídia por chamada. [Artefatos](../EXECUTION_STATE.json)

Em c256/30 s, a reserva de 100% passou nos sete gates a 160 CPS e 160 CAPS. Foram 5.858 de 5.858 chamadas, 282,148 ativas em média e zero sessões residuais. O replay aprovou 1.874.562 registros RTP com zero perda detectada, duplicação ou reordenação. O mínimo até BYE foi 141,686 ms em 8.954 direções completas. A CPU RTPengine foi 24,761 µs por pacote, a do contêiner 62,222 µs por pacote, RSS 496,91 MiB, SIP p99 5,516 ms, RTP p95/p99 0,134/0,342 ms e jitter de ingresso máximo 4,379 ms. O maior consumo médio de um SIPp foi 8,517% de um núcleo. O perfil reservou a CPU do coletor suplementar sem iniciá-lo. A comparação de reservas em c128 documenta a falha de portas na configuração de 25%. O c256 é uma prova separada de qualidade a 160 CAPS sob maior simultaneidade. [Auditoria e hashes](../EXECUTION_STATE.json)

A repetição c256 entregou 160 CAPS, concluiu 5.858 chamadas e passou nos sete gates. O replay aprovou 1.874.562 registros RTP, com zero perdas detectadas, duplicações ou reordenação. A VM QEMU 67864 iniciou durante a janela sustentada, às 15h29min18s, e o monitor observou sua presença a partir de 15h29min23s. O braço conserva valor funcional e fica excluído da comparação de capacidade e CPU. O comparador lê `host-observations.tsv` quando presente. O arquivo sem cabeçalho registra em cada linha timestamp ISO 8601 com fuso, nomes dos contêineres de laboratório, código de saída de `pgrep` e PIDs do WSL, separados por TAB. Cada lista usa vírgulas. O verificador rejeitou essa repetição com a evidência real e aceitou a execução anterior. Amostras sem concorrência observada fornecem cobertura somente nos horários coletados. [Diretórios e hashes](../EXECUTION_STATE.json)

O executor aceita `LUMINOR_DOCKER_P4_PORT_RESERVE_PCT=100` para qualificar uma reserva maior no perfil P4 exploratório. Nesse c128 em 2×2, o plano passa a usar 32000–32511 e 32512–33023. A opção preserva a concorrência, a taxa, as CPUs por papel e os critérios de medição. Use o mesmo controle e documente a reserva efetivamente aplicada na reexecução. [Diretórios](../EXECUTION_STATE.json)

Para reproduzir o c256/30 s, use o comando Docker da [bancada](#bancada-dedicada-para-capacidade) com `--cpuset-cpus 8,10,12,14,16,18,20,22,24,26,28,30`, `--cap-add BPF`, `--tmpfs /clock-bin:rw,exec,nosuid,nodev,size=4m` e os argumentos abaixo. As opções de BPF reservam o mesmo perfil do contêiner original. Mantenha `LUMINOR_DOCKER_CLOCK_CONTROL` ausente. Use um diretório de saída novo e passe o diretório ao auditor após a drenagem.

```text
--env LUMINOR_DOCKER_WIRE=1
--env LUMINOR_DOCKER_WIRE_FORMAT=gzip
--env LUMINOR_DOCKER_P4_RTP_QUIET=1
--env LUMINOR_DOCKER_P4_SAMPLE_GUARD=1
--env LUMINOR_DOCKER_P4_PORT_RESERVE_PCT=100
```

Finalize a invocação do Docker com `/repo/research/performance-lab-v3/candidate/docker-isolated.sh bridge 256 30 2 160`.

#### Pass-through Docker c100 com captura contínua

Em PCMU, o 2×2 completou 452 chamadas a 10 CAPS, manteve 100,0 chamadas em média e drenou todas as sessões. CPU do RTPengine foi de 18,621% de um núcleo, RSS do SBC de 158,66 MiB, SIP p99 de 6,984 ms, RTP p99 de ida de 0,090 ms e jitter de ingresso de 3,519 ms. Os sete gates passaram, com 903.220 registros auditados, 760 direções estáveis, 44.173 pares de payload verificados e 451.609 pacotes conciliados em cada lado. O replay registrou zero descartes e zero ingressos sem par. O SHA-256 do replay é `ffc04140a7d08197513afddc55c6bf3bd9ec2b41ef851167270996960804cf11` e o do manifesto do gravador é `20652eefaae41de9772ccd6bd9a2ba781608bc7299150700d388a0b513f39230`. [Diretórios](../EXECUTION_STATE.json)

Em G.729, o 2×2 completou as mesmas 452 chamadas a 10 CAPS com 100,0 ativas em média e zero resíduos. CPU do RTPengine foi de 18,276% de um núcleo, RSS do SBC de 154,41 MiB, SIP p99 de 6,696 ms, RTP p99 de ida de 0,126 ms e jitter de ingresso de 3,150 ms. Os sete gates passaram, com 902.866 registros auditados, 760 direções estáveis, 43.806 pares de payload verificados e 451.432 pacotes conciliados por lado. O replay registrou zero descartes e zero ingressos sem par. O SHA-256 do replay é `71625387f127c500e488e55af5604b750d4acc2fce6ac991a3f8e5ab75239440` e o do manifesto do gravador é `af7eb8dffb3a36470f72ce50a6461a8d251b8a40d368a546124a46c5961c8be8`. [Diretórios](../EXECUTION_STATE.json)

#### Pass-through Docker c252 em 60 s

O G.729 2×2 pré-BYE com o recorte original ficou inválido no gate de vinculação da segunda amostra. O replay contínuo passou com 4.556.162 registros, sem descartes, perdas ou duplicações. As 688 direções de diálogos completos tiveram 1.260 quadros por perna e um mínimo de 144,272 ms do último quadro até BYE. Os 97 egressos ausentes no recorte aparecem na captura contínua entre 0,093 e 3,481 ms após o último registro do recorte. O diagnóstico está em `sample-2-cross-capture.json`, SHA-256 `d358f5b2f7cf1b61aa047c158b1dd4caf8991e345bcdf1ab67522b067b676917`. [Diretórios](../EXECUTION_STATE.json)

O perfil opt-in `LUMINOR_DOCKER_P4_SAMPLE_GUARD=1` exige `LUMINOR_DOCKER_WIRE=1` e topologia P4. Ele conserva 250 ms de captura antes e depois de cada janela nominal. O gate mantém os pares com pelo menos uma perna na janela nominal, exige cobertura RTP de pelo menos 100 ms em cada margem e verifica tupla negociada, diálogo e payload. Compare apenas braços com o mesmo perfil. A margem não corrige os recuos de relógio observados no Bridge de cinco minutos.

Para reproduzir o G.729 com margem, use a imagem e as montagens do [executor isolado](#bancada-dedicada-para-capacidade), o cpuset `10,12,14,16,18,20,22,24,26,28,30` e 512 MiB em `/scratch`. Configure `LUMINOR_DOCKER_WIRE=1`, `LUMINOR_DOCKER_WIRE_FORMAT=gzip`, `LUMINOR_DOCKER_P4_RTP_QUIET=1` e `LUMINOR_DOCKER_P4_SAMPLE_GUARD=1` com `docker run --env`. Passe `passthrough_g729 252 60 2` ao script, e use `1` no último argumento para o controle. Após a drenagem, execute `bash research/performance-lab-v3/candidate/audit-docker-bridge.sh DIRETORIO_DA_RODADA`.

O 2×2 com margem passou nos sete gates em `5c7c9ad0`, com 904 chamadas a 10 CAPS, 253,017 chamadas ativas em média e zero resíduos. O RTPengine usou 47,034% de um núcleo, com RSS do SBC de 172,16 MiB, SIP p99 de 16,575 ms, RTP de ida p50/p95/p99 de 0,027/0,092/0,157 ms e jitter máximo de ingresso de 3,519 ms. O replay aprovou 4.556.162 registros sem perdas, duplicações ou reordenação na janela. O gate amostral verificou 90.684 pares no mesmo diálogo. As 688 direções completas tiveram 1.260 quadros por perna e intervalo mínimo de 146,032 ms até BYE e 146,399 ms até o pedido DELETE. O SIPp emitiu um aviso interno de mídia no UAS 2. Os gates de mídia independentes passaram. SHA-256 do replay `c128efdb7002584c1d9134c69d476334dd0443e3759c23a5f77087e7c4a51b5e` e do manifesto do gravador `557ac1a2c40a93c49f117ea191ef16c584ee1ea6015a1c6ce82b3e8d463d0a83`. [Diretórios](../EXECUTION_STATE.json)

O 2×2 PCMU concluiu 904 chamadas a 10 CAPS, manteve 252 ativas em média e drenou todas as sessões. CPU RTPengine de 40,678% de um núcleo, RSS do SBC de 171,16 MiB, SIP p99 de 15,919 ms, RTP p99 de ida de 0,156 ms e jitter de ingresso de 4,546 ms. Os sete gates passaram. O replay auditou 4.555.690 registros e 1.664 direções estáveis, sem ingressos sem par. Os DELETEs conciliaram 2.277.844 pacotes por lado e as amostras confirmaram 111.183 pares de payload. O SHA-256 do replay é `cf0732c88f7cbbd2932bb2cf4d0802a82e7b72f1bfb70e382db9a51bfb0700b7`. [Diretórios](../EXECUTION_STATE.json)

O 2×2 G.729 completou as mesmas 904 chamadas a 10 CAPS, manteve 252 ativas em média e drenou todas as sessões. CPU RTPengine de 45,576% de um núcleo, RSS de 173,41 MiB, SIP p99 de 15,556 ms, RTP p99 de ida de 1,144 ms e jitter de ingresso de 4,548 ms. A auditoria aprovou 4.555.988 registros e 1.664 direções estáveis, sem ingressos sem par. Os DELETEs conciliaram 2.277.993 pacotes por lado e as amostras confirmaram 110.562 pares de payload. O SHA-256 do replay é `4ef9391d1a8b147b522ae3044368703b482c13ea75272b998874a531c354cea4`. A comparação com o controle de cada codec segue pendente. [Diretórios](../EXECUTION_STATE.json)

O controle PCMU 1×4 também passou nos sete gates, com 904 chamadas, 4.555.562 registros contínuos, 110.974 pares de payload amostral, 2.277.780 pacotes conciliados por lado e zero sessões residuais. Em ordem 2×2 → 1×4, o RTPengine consumiu 16,144/20,488 µs por pacote NG, diferença exploratória de −21,20%. O custo do contêiner foi de 38,557/45,208 µs por pacote, diferença de −14,71%. RSS do SBC foi de 171,16/137,14 MiB, SIP p99 de 15,919/7,399 ms, RTP p99 de 0,156/0,097 ms e jitter máximo amostral de 4,546/3,519 ms. O auditor da janela encontrou dois recuos de relógio em cada braço, com zero interseções entre os intervalos detectados e os recortes RTP. A ordem inversa continua pendente. O SHA-256 do comparativo é `ca8ed8a915c35f98969d61625ae08028f949d40f47d4abce2956de1deeab7837`. [Diretórios](../EXECUTION_STATE.json)

No G.729 1×4 sem pré-BYE, 904 chamadas foram concluídas e drenadas. O replay de 4.555.951 registros reprovou por um ingresso reverso sem egresso 1,280 ms antes do pedido DELETE, com zero descartes de captura. A primeira tentativa do perfil pré-BYE foi recusada antes de gerar tráfego porque o gerador acrescentava um pacote G.729 de 20 ms à fixture. O perfil pré-BYE passou a gerar exatamente 1.260 pacotes por perna em c252. O perfil padrão mantém sua folga de 20 ms na fixture. [Diretórios](../EXECUTION_STATE.json)

O controle G.729 1×4 pré-BYE aprovado concluiu 904 chamadas a 10 CAPS, manteve média de 253,008 chamadas SIP e drenou todas as sessões. CPU RTPengine de 55,729% de um núcleo, RSS de 137,64 MiB, SIP p99 de 8,761 ms, RTP p99 de ida de 0,249 ms e jitter de ingresso de 3,518 ms. Os sete gates passaram com 4.556.162 registros e 1.666 direções estáveis, zero ingressos sem par, 2.278.080 pacotes conciliados de cada lado e 110.963 pares de payload amostral. Nas 688 direções de diálogos completos, houve 1.260 pacotes por perna, intervalo mínimo de 145,940 ms até o primeiro BYE e 146,323 ms até o pedido DELETE. SHA-256 do replay `dc8ce9f0f5635e5bbb7b118ef18cb0372da4142119bf830b74f79103ba493028` e do manifesto do gravador `9ed53c86880fac1191dfbfd81b22b803ea0893e7fb872d95d2428046180a3d00`. [Diretórios](../EXECUTION_STATE.json)

O controle G.729 1×4 com margem concluiu 904 chamadas a 10 CAPS, com média de 253,264 chamadas ativas e zero sessões residuais. Os sete gates passaram. A captura contínua confirmou 4.556.162 registros sem perdas, duplicação ou reordenação na janela e 688 direções completas com 1.260 quadros por perna. O menor intervalo observado foi de 145,366 ms até BYE e 145,810 ms até DELETE. Os recortes confirmaram 90.870 pares no mesmo diálogo. O SIPp emitiu três avisos internos de mídia, com verificação independente aprovada. SHA-256 do replay `628bad74f01be1a657e815144a91f9279affa1b28c013c95b79a46b3087e6dda` e do manifesto do gravador `52e05435bb9deada6e04a0c32b3574e4631c8027ab97e6d4db51a71489a3b9af`. [Diretórios](../EXECUTION_STATE.json)

| G.729 c252/60 s com margem na ordem 2×2 → 1×4 | 2×2 | 1×4 |
| --- | ---: | ---: |
| CPU RTPengine por pacote NG | 18,662 µs | 27,568 µs |
| CPU RTPengine média em um núcleo | 47,034% | 69,475% |
| CPU contêiner por pacote NG | 44,231 µs | 58,209 µs |
| RSS pico do SBC | 172,16 MiB | 138,64 MiB |
| Memória pico amostrada do contêiner | 217,20 MiB | 208,30 MiB |
| SIP p99 | 16,575 ms | 8,064 ms |
| RTP de ida p50 / p95 / p99 | 0,027 / 0,092 / 0,157 ms | 0,048 / 0,438 / 1,671 ms |
| Jitter máximo de ingresso | 3,519 ms | 5,194 ms |

O replay verificou mesma imagem, fontes, hashes do runtime, bibliotecas mapeadas, afinidade, coletor e limites. Neste par, 2×2 usou 32,31% menos CPU do RTPengine e 24,01% menos CPU total do contêiner por pacote NG, com 33,52 MiB adicionais de RSS e SIP p99 8,511 ms maior. O custo do SIPp foi 21,688/26,626 µs por pacote e a ocupação amostrada das vCPUs selecionadas foi de 5,436/7,777%. Outros contêineres permaneceram ativos, com carga variável entre as rodadas. O par é exploratório. Repita na ordem inversa e com ambiente estável para confirmar o efeito. SHA-256 do comparativo `1912df80fdb57c72c819d05cf7ad2ef05be1462d64b2d86a637c16a89e910f83`. [Diretórios](../EXECUTION_STATE.json)

A ordem inversa 1×4 → 2×2 confirmou 904 chamadas por braço a 10 CAPS, sete gates aprovados, 4.556.162 registros contínuos por braço e zero resíduos. Em 1×4/2×2, o custo RTPengine foi de 24,666/19,974 µs por pacote e o custo total do contêiner de 54,441/45,737 µs por pacote. O 2×2 usou 19,02% menos CPU do RTPengine e 15,99% menos CPU do contêiner por pacote. RSS foi de 137,64/172,41 MiB, SIP p99 de 7,479/15,468 ms, RTP p99 de 1,526/0,400 ms e jitter máximo de ingresso de 4,544/4,547 ms. O menor intervalo até BYE foi de 146,816/144,401 ms em 688 direções completas por braço. Os dois pares apontam economia de CPU em 2×2 com maior RSS e SIP p99. A bancada compartilhada e as duas repetições de 60 s delimitam a conclusão a c252 exploratório. SHA-256 do comparativo `d289ffc92e9d33ddf7370020c442c975f9c504934120856dc53d8344ccd243be`. [Diretórios](../EXECUTION_STATE.json)

#### Standard RC.2 c150 no Docker, tamanho de poller

Em ordem 128 → 16, ambos os tamanhos passaram a 150 chamadas por 30 s a 10 CAPS, com 502 chamadas concluídas e zero sessões residuais por braço. O executor confirmou quatro workers e a biblioteca Reference da release privada nas duas execuções. O áudio decodificado aprovou 48 trechos por braço, totalizando 289 e 296 janelas de tom, respectivamente.

| Métrica | Poller 128 | Poller 16 |
| --- | ---: | ---: |
| CPU RTPengine por pacote NG | 53,376 µs | 49,698 µs |
| CPU RTPengine média em um núcleo | 80,069% | 74,517% |
| RSS pico do SBC | 173,39 MiB | 171,64 MiB |
| SIP p99 | 15,221 ms | 14,778 ms |
| RTP p99 de ida | 44,641 ms | 41,835 ms |
| Jitter máximo amostrado de ingresso | 7,068 ms | 2,706 ms |

O poller 16 reduziu o custo de CPU por pacote em 6,89% neste par exploratório. A ordem inversa permanece pendente. A comparação em `docker-standard-c150-w30-i1-poller16.b0c0bf4d/paired-comparison.json` tem SHA-256 `02802351863e886d973fee5e636e54e8c829ffe40817c1256c876a4b171b1047`. Os relatórios de áudio têm SHA-256 `f66c5ac3f482c3f765206cbeef768ed92cd6a43919f621714b6d816e9da273dd` e `7d20d9306116d456deb9acfd143b6104562234a144ee31421fd5ece9fd57677a`. O executor está no ramo experimental `research/luminor-sbc-docker-rc2`, a partir de `93cd3a53`. [Diretórios](../EXECUTION_STATE.json)

#### Luminor RC.2 c150 no Docker, poller 128

O canário Luminor 128 passou a 150 chamadas por 30 s a 10 CAPS, com 502 chamadas concluídas, zero resíduos e 302 janelas de tom verificadas em 48 trechos nas duas direções. O RTPengine mapeou a biblioteca Optimized com hash de release conferido. A biblioteca Reference no gerador produziu fixtures PCMA e G.729 com os mesmos hashes da rodada Standard 128.

O Luminor usou 79,828% de CPU do RTPengine em um núcleo, 53,246 µs por pacote NG e RSS de 177,64 MiB. SIP p99 de 15,281 ms, RTP p99 de ida de 52,270 ms e jitter máximo de ingresso de 3,519 ms. Frente ao Standard 128 anterior, o custo por pacote variou −0,24%, o RSS cresceu 4,25 MiB e o RTP p99 de ida cresceu 7,629 ms. O resultado direto é exploratório, com diferença de CPU pequena e RTP p99 maior no Luminor. O manifesto tem SHA-256 `9776726e473d99b3ddae956ad00824be52b8e1e038c9c85880fe218991dbed56` e a auditoria de áudio `a199535d41a8ce7865e2ac855e2162c3261945a409e73d3aca859e5aeF1dc3dc`. [Diretórios](../EXECUTION_STATE.json)

## Contraprova do escalonamento G.729 c2000

Use a revisão arquivada [cddaec02](https://github.com/rafaelvalquer/Luminor_SBC/commit/cddaec02)
em uma worktree experimental. Aplique o [patch do coletor](g729-c2000-scheduler-events-only.patch)
nessa base. Ele habilita somente os eventos de troca e despertar do escalonador
para este perfil G.729. As outras modalidades mantêm a configuração anterior.
O mesmo binário RTPengine, as quatro CPUs, o tap passivo e os gates de mídia
continuam no perfil selado.

O auditor exige zero eventos sobrescritos. O campo `softirq` será `null` nessa
contraprova. O tempo atribuído pelo escalonador pode incluir softirq executada
no contexto de uma tarefa e a espera pronta mede apenas o intervalo até o
despacho da tarefa. A coleta permanece diagnóstica.

## Prioridade experimental da Management API

Aplique [g729-c2000-management-api-nice.patch](g729-c2000-management-api-nice.patch) após o patch da sonda sem softirq na base cddaec02. O patch inclui a seleção de qualquer NG da mesma rodada selada. O lançador local aceita `LUMINOR_NATIVE_MANAGEMENT_API_NICE=0|5` e registra o valor. Use 0 no controle e 5 na contraprova. O auditor verifica as duas amostras de prioridade e os gates RTP, SIP, CDR e Console permanecem ativos. As amostras não cobrem toda a janela.

## Refinamento G.729 selado em 1.720 chamadas

Na base cddaec02, aplique, nesta ordem, [a sonda reduzida](g729-c2000-scheduler-events-only.patch), [a opção experimental de prioridade](g729-c2000-management-api-nice.patch) e [o perfil c1720](g729-sealed-c1720.patch). O refinamento executa 300 s a 10 CAPS, com quatro instâncias e teto de dois milhões por recorte. Deixe as sondas de escalonamento, UDP, SIP e prioridade da API desligadas. Reutilize o runtime, SIPp 3.8.1, afinidade da bancada e admissão selada do c1640. Exija os replays convencional e monotônico no volume exclusivo de captura.

### Contraprova de afinidade G.729 c1720

Após aplicar o perfil c1720, aplique [a rotação diagnóstica](g729-c1720-rotation.patch), SHA-256 `f7d1d217f40e414982fbb35ad4ac8186790b7928f7991cff963becfe20103f88`.
Acrescente `LUMINOR_NATIVE_G729_C1720_SWAP_RELAY_CPUS=1` ao comando nativo do perfil anterior, com novo diretório de saída.
O ensaio usa SBC completo, SIPp 3.8.1, CDR com nice 5 e captura padrão com teto de 2.000.000 de pacotes por recorte.
Mantenha a bancada exclusiva e os observadores de interferência ativos. A rotação altera a associação de CPUs aos relays
NG 22250–22253 de 16, 18, 20, 22 para 20, 22, 16, 18. Confira a afinidade dos pollers e das threads auxiliares na partida e
durante a sustentação. A execução declara `capacity_eligible: false`.

Com as duas capturas encerradas, execute de um diretório fora dos checkouts. Use primeiro a implementação do auditor
da revisão ensaiada, seguida pelo diretório do comparador na branch de pesquisa.

```bash
PYTHONPATH="$CHECKOUT_ENSAIO/research/performance-lab-v3/candidate:$CHECKOUT_PESQUISA/research/performance-lab-v3/candidate" \
    python3 -B -m compare_g729_c1720_rotation "$DIRETORIO_CONTROLE" "$DIRETORIO_ROTACAO"
```

O relatório compara o p99 direcional e a proporção de fluxos acima de 5 ms por shard e CPU.
Uma única rotação pode indicar se a cauda acompanha os shards ou as CPUs. A atribuição causal exige confirmação.

### Contraprova da fase do Console G.729 c1720

Após aplicar o patch da rotação, aplique [o deslocamento do Console](g729-c1720-console-delay.patch),
SHA-256 `813e21099909c057581837f4b6bac84cfb2caf4a389b3a3f5d48b7d3bd3354fb`. Execute o mesmo perfil c1720 numa pasta nova com
`LUMINOR_NATIVE_G729_C1720_CONSOLE_DELAY=1`. Deixe a rotação de CPUs desligada e mantenha os observadores
da bancada. O canário do Console inicia a +148 s, mantendo todos os serviços ativos, as consultas de CDR
e os três recortes RTP. Com os manifestos fechados, use o comando do comparador anterior e acrescente
`--console-delay`, informando o diretório deste diagnóstico como segundo argumento.
A rodada permanece inelegível para capacidade.

### Eventos do canário do Console G.729 c1720

Aplique [o patch de horários](g729-c1720-console-timing.patch) após o patch de deslocamento do Console. SHA-256 `588811bec3b297391a23380234f377841dbda9e4ebcaa6e7380555f7b9d210b9`.
Execute o mesmo diagnóstico de +148 s em um diretório de saída novo. O canário registra apenas os horários
de eventos Playwright e seus status HTTP. Os deltas monotônicos em microssegundos são ancorados em
`Date.now()`, com o intervalo de leitura registrado. Os eventos representam a entrega dos callbacks ao
processo do canário. A resolução do relógio civil é um milissegundo.

Depois de conferir os manifestos e gerar os laudos de pausa com `audit_bridge_pause_drain.py`, use
o mesmo `PYTHONPATH` do comparador anterior. Execute `python3 -B -m audit_g729_console_timing CONTROLE MEDIDO LAUDOS... --sip-ng-replay REPLAY.json`
de um diretório fora dos checkouts. O controle é a rodada +148 s sem o patch de horários. O auditor exige
mesmos runtime, serviços, afinidades e perfis, com hash distinto somente para a sonda entre os componentes
executados. O replay deve vincular SIP/NG e CDR ao resultado e à captura original. O auditor preserva a classificação bruta e recusa usar esta comparação para capacidade.

### Management API na CPU administrativa do G.729 c1720

Aplique [o patch de afinidade da API](g729-c1720-api-cpu6.patch) após instrumentar o canário.
SHA-256 `652d0dbf21604678f6e00eaca2cba4f900e9dc72abebb6bec7f9936573bf29c9`. Reutilize o perfil do canário em +148 s e acrescente
`LUMINOR_NATIVE_G729_C1720_API_CPU6=1`. A CPU 6 permanece reservada ao navegador nos dois braços.
Apenas a Management API é movida para essa CPU. O Node Agent, CDR, PostgreSQL, captura, Compressor, SIPp
e os quatro relays preservam suas afinidades. O executor verifica todas as threads da API na partida,
no início e no fim do canário e nos dois segundos finais da sustentação. A medição soma os segundos
de CPU da API ao SBC mesmo fora das quatro vCPUs dos relays.

Com os manifestos fechados, produza os replays SIP/NG e CDR vinculados para ambos os braços. Execute
`audit_g729_console_timing` com `--api-cpu6 --control-sip-ng-replay CONTROLE.json --sip-ng-replay API_CPU6.json`.
O controle usa o mesmo canário instrumentado. O comparador exige cpusets, cotas e limites de memória iguais e tolera até 1% de diferença em chamadas ativas, CAPS e pacotes NG/s. O laudo separa CPU dos processos do SBC da CPU do cgroup com captura e gerador, e preserva as classificações dos braços.

### Reconciliação monotônica do G.729 RC.1

Aplique [o patch de reconciliação](g729-monotonic-adjudication.patch) após o patch da API CPU 6.
SHA-256 `c32335cee54b59c616ec57a9965682a6711e62fd2ac8a30271a15f82f1dcbca5`. Use a revisão resultante para reauditar o diretório imutável da rodada.
Execute com a trava exclusiva da bancada:

```bash
python3 -B audit_clock_lifecycle.py "$RUN" --reconcile-wall-sip-ng --bind-original --media --validate-payload --verify-cdr --allow-independent-sip-ties > "$REPLAY"
python3 -B qualify_g729_monotonic.py "$RUN" "$REPLAY"
```

O replay estrito produz JSON e encerra com código 1 quando um critério de qualidade reprova.
Use um caminho novo em armazenamento privado e preserve esse JSON para o qualificador mesmo
quando a qualidade reprovar. O qualificador verifica a identidade do resultado original, o selo RC.1,
a admissão, os observadores, a topologia e os mesmos deltas NG usados pelo executor.
Preserva no relatório o veredito bruto e a inelegibilidade do diagnóstico.

### Par prospectivo G.729 RC.1 com afinidade da Management API

Aplique [o patch do par prospectivo](g729-prospective-api-pair.patch) após o patch de reconciliação monotônica.
SHA-256 `90d6236318c3addb9dc0ca9be784ac129c5306b34aa73e8fdc078f910ae61db0`. Use o executor nativo RC.1 de sempre, com quatro shards e instâncias,
SIPp 3.8.1 auditado, CDR com nice 5, MI selado, captura de 2.000.000 de pacotes por recorte
e observador externo. Acrescente `LUMINOR_NATIVE_G729_API_PAIR=shared` no controle
e `LUMINOR_NATIVE_G729_API_PAIR=cpu6` na candidata. Use primeiro 1.720 chamadas, 300 s,
10 CAPS e um diretório novo por braço. O perfil aceita também c2000 com os demais
parâmetros idênticos. Nos dois, o canário instrumentado ocorre em +148 s.
Aguarde a drenagem e a liberação da trava entre braços. Registre a ordem e use ordem invertida
em uma repetição antes de tomar uma decisão de capacidade.

Gere um replay estrito por braço com o comando da seção anterior. Do checkout ensaiado,
execute `python3 -B compare_g729_capacity_pair.py CONTROLE REPLAY_CONTROLE CANDIDATA REPLAY_CANDIDATA`.
O comparador aceita apenas braços prospectivos declarados no manifesto e no resultado. Exige mesmo orçamento,
coletores, binários, serviços, mapa de relays e carga observada dentro de 1%. Verifica afinidade efetiva da API,
ocupação da CPU 6 e CPU do cgroup. O replay não muda o resultado bruto. O laudo permite avaliar capacidade
somente para o braço que satisfizer todos os critérios, dentro da janela medida.

#### Revisão do laudo prospectivo

Aplique [a validação detalhada do laudo](g729-prospective-evidence-validation.patch) sobre a revisão do par prospectivo em
um checkout de auditoria separado. SHA-256 `d85a32ffe92b32c5a4bb758c40d911c3c381d8a519d5844da3628beab2ddb6cf`. O executor do SBC continua na
revisão `115bf0fb` nos dois braços. Use a revisão `c54977bb` para os replays e o laudo.
O comparador recalcula os gates a partir da evidência detalhada e exige kernel, modelo de
CPU, fixture e hash do executor iguais, além de um delta positivo do contador do cgroup.

Aplique também [a correção do perfil de afinidade por trunk](g729-rc1-trunk-affinity-adjudication.patch) no checkout do auditor.
SHA-256 `8acdfdaf2ecaba10b8db6cfe78f3c9d8b346c26b34f90a97877fe479b6d75c04`. A revisão final do auditor é `c322df06`. O selo RC.1 de 1.720 ou 2.000
chamadas usa `trunk_affinity`, quatro relays e os pools fixos. O qualificador revalida os mesmos
contadores e critérios monotônicos desse perfil. Preserve a revisão de carga `115bf0fb`.

A revisão `bf40eb68` acrescenta a [prova de ordem das confirmações NG](g729-prospective-ng-ack-clock.patch).
SHA-256 `7b571e20cfe2c5c57e07b99cb51c2bdf0ef7332d6fcd95278602238394d31bb8`. Quando o veredito bruto cita operação NG fora da janela de captura,
o laudo exige requisição e resposta anteriores ao marcador final em ordem de quadro.
Cada resposta invertida no relógio civil deve ter os mesmos datagramas vinculados em
ordem estrita no coletor monotônico. Ausência de prova mantém o caso inelegível.
A revisão de carga e o resultado bruto permanecem preservados.

Aplique [as métricas de mídia do laudo](g729-prospective-media-metrics.patch) depois da prova de inversão NG.
SHA-256 `df95ec2105aeddc416b7c96c1d73eb18403af9ec1875ded81d96039645eaef89`. Na revisão `dc0ebfa6`, o comparador confere o p99 por direção com o
replay e publica percentis, jitter por perna, perdas, CPU e memória de ambos os braços.
A revisão da carga permanece `115bf0fb`.

### Janela prospectiva de 600 s

Em um checkout limpo de `dc0ebfa6168886a380b5b2294c7263a748486a67`, use
`git apply --check /caminho/g729-prospective-sustained-600.patch` e aplique
[o patch da confirmação sustentada](g729-prospective-sustained-600.patch). O SHA-256 é
`6772b6d5deb5842354a8794b7986a2b9d306c760391e1abd199dafda981a2958`. A revisão verificada foi `ce6b60f9941d0be1fa25084769c72ff9c797312b`.

Reutilize o executor nativo e os insumos selados do par prospectivo. Fixe a revisão nova,
selecione `LUMINOR_NATIVE_G729_API_PAIR=shared` ou `cpu6` e passe 600 como
janela no lugar de 300. São aceitos c1720 e c2000 em 4×1 a 10 CAPS. Reserve pelo
menos 38.682.112.000 bytes para c1720 ou 47.488.000.000 para c2000, além da
margem da bancada. Execute os braços em série, no mesmo orçamento e com o mesmo
gerador. O canário instrumentado fica em +298 s e a captura RTP intermediária
precisa cobrir o login. O perfil de 300 s conserva +148 s.

Produza os replays estritos e execute o mesmo comparador prospectivo da seção
anterior na revisão nova. Os manifestos e resultados precisam registrar a mesma
janela e fase. A elegibilidade vem do laudo pareado. Passaram 82 testes Linux e
o preflight de insumos dos quatro braços. A confirmação em carga segue pendente.

### Laudo exploratório c2000

Com a captura c2000/300 s a 10 CAPS do braço CPU 6 e seu replay estrito já
publicado no diretório privado, execute o laudo em modo offline. Defina
`AUDITOR` como o diretório `research/performance-lab-v3/candidate` da revisão
`ce6b60f9941d0be1fa25084769c72ff9c797312b`, `RUN` como o diretório da rodada e
rode a partir da raiz da branch de pesquisa.

```sh
PYTHONPATH="$AUDITOR" python3 -B \
  research/performance-lab-v3/capacity/assess_g729_prospective_c2000.py \
  "$RUN" "$RUN/exploratory-c2000-replay.json"
```

O laudo reaplica os critérios de mídia, SIP, fase do Console, CPU, orçamento e
afinidade do comparador prospectivo sem alterar a evidência original.
O resultado individual mantém `capacity_eligible: false`, inclusive
quando todos os critérios passam. A elegibilidade depende da comparação pareada.

### Recorte do login do Console

No c1720/300 s do braço CPU 6, o replay estrito passou, e a resposta do login
chegou 60,497 ms depois do fim do recorte RTP central. O braço ficou inelegível.
Aplique [o ajuste de recorte](g729-prospective-console-recut.patch) sobre `ce6b60f9941d0be1fa25084769c72ff9c797312b`.
O SHA-256 é `cc85754ff0f745a7941920263ea5af0932f54bad2637abfb688a542a60e7e6de`. A revisão testada é `5e33f1c747915d581e1a2a6975cd806c1e50a034`.

O executor desloca o segundo recorte em +700 ms nos dois braços prospectivos,
em 300 e 600 s. Conserva três recortes de 1,2 s, a guarda e o cronograma do
Console. Registre os horários efetivos e aceite o braço somente se o login
inteiro couber no segundo recorte. Compare os braços da mesma revisão.
Passaram 33 testes offline. A carga de confirmação segue em fila.

### Admissão da exploração c2000

Use o diretório CPU 6 do par corrigido c1720/300 s como `ISOLATED` e o
diretório de auditoria da revisão corrigida como `AUDITOR`. O controle da
mesma execução é resolvido pelo identificador de rodada.

```sh
PYTHONPATH="$AUDITOR" python3 -B \
  research/performance-lab-v3/capacity/check_g729_c2000_readiness.py \
  "$ISOLATED" 5e33f1c747915d581e1a2a6975cd806c1e50a034
```

A abertura exige os hashes do resultado e do replay dos dois braços,
captura do login inteiro nos dois e todos os critérios aprovados no
braço CPU 6. Use a mesma revisão e o mesmo orçamento no c2000 exploratório.
O laudo de um braço individual mantém `capacity_eligible: false`.

### Atribuição passiva dos TIDs no Bridge

Aplique [o patch do inventário](bridge-native-service-roster.patch) sobre `98ad64113cc8d353703668f3e9059e1529d88eb2`.
SHA-256 `64b4382943687fd06f133758601ac30ec4b89c1a489074b935cf0233a18048e5`. Depois aplique [o reforço do encerramento](bridge-native-service-roster-cleanup.patch), SHA-256 `c7ce5ce299b201172e70993e3e2f7f64c024d59856c7c7874e46d311891f2dec`. A revisão final é `4b2fcd052272f1c57106f07db3bfbcea3018d843`. A limpeza dos serviços prossegue se a gravação do manifesto do inventário falhar.

No launcher nativo Bridge c1000/120 s, com 4×1 e 10 CAPS, habilite
`LUMINOR_NATIVE_BRIDGE_SERVICE_ROSTER=1` junto de
`LUMINOR_NATIVE_UDP_STAGE_DIAGNOSTIC=bridge-c1000`. O inventário roda na
CPU administrativa 2 e registra apenas TIDs dos três executáveis do
SBC vinculados por dispositivo, inode, geração e cgroup. A amostra é
coletada a cada 500 ms. O tracefs conserva sua redação e seu próprio
escopo. O PostgreSQL usa a CPU 4 e o navegador usa a CPU 6 neste perfil.

Após gerar o `sched.json` com o auditor de escalonamento existente,
execute na raiz do checkout experimental, com `RUN` apontando para o
diretório privado da nova execução.

```sh
python3 -B research/performance-lab-v3/network/audit_bridge_service_wait.py \
  "$RUN" /caminho/sched.json
```

O laudo soma apenas tempos de TIDs com identidade estável em amostras
anteriores e posteriores à espera. O restante permanece sem atribuição.
O manifesto preserva a identidade do boot e o SHA-256 do inventário.
Passaram 54 testes Linux e o preflight sem carga. O diagnóstico instrumentado
continua inelegível para comparação de capacidade.

### Recepção RTP na aplicação SIPp

Aplique [o patch de recepção SIPp](g729-sipp-application-receive.patch) sobre `5e33f1c747915d581e1a2a6975cd806c1e50a034`.
O SHA-256 do patch é `105908e6523c6d380359cbc5c47535d6278383189ce3f535405f5a519365f816`. A execução usa a revisão `20f258e134af41146debfe5f9f2414cec8f9d287`.

Defina `LUMINOR_NATIVE_SIPP_RECEIVE_STATS=1` junto do perfil G.729
prospectivo nativo e use o binário SIPp 3.8.1 selado. O XML ativa
`rtp_stats` em UAC e UAS, sem eco. Cada chamada emite ID, quantidade de
pacotes recebidos e primeiro PT em um log local do processo. Os logs
ficam na evidência privada e o manifesto vincula seus hashes. Valide
a quantidade planejada de diálogos, RTP não vazio, PT 18 e zero
`RcvbufErrors` no namespace. O laudo pareado reaplica o critério e conserva
os controles usuais de PCAP, SIP, CDR, drenagem e latência.

O canário `benchmarks/capacity-cps10/generator/smoke_sipp_receive.py`
usa apenas loopback em namespace dedicado. Ele recebe o caminho do SIPp,
o diretório das duas fixtures sintéticas G.729 e uma nova pasta de saída.
No canário válido, o PCAP registrou 101 pacotes em cada direção. O SIPp
contou 101 no UAC e 100 no UAS antes do encerramento. A diferença de um
pacote ficou dentro da guarda de duas tramas para o snapshot pré-BYE.
Os erros de buffer UDP e os descartes de captura ficaram em zero.

A condição de partida do c2000 exige a prova de recepção exata da
aplicação nos dois braços. Use a revisão de execução
`20f258e134af41146debfe5f9f2414cec8f9d287` para conferir a identidade
dos dois braços em andamento.

### Contagem exata na aplicação SIPp

Aplique [o patch de contagem exata](g729-sipp-exact-receive-counts.patch) sobre `20f258e134af41146debfe5f9f2414cec8f9d287`.
SHA-256 `5c37dbd8bcae1316ff68487d3246ba2e0f15ef5e73a3fb18c454f53bde0aaf37`. A revisão de auditoria é `52b3680853282d7743bb782ac9de25709116503f`.
O laudo recalcula a recepção de cada diálogo com os quadros previstos
na fixture selada. Em c1720 a 10 CAPS são 8.600 quadros por ponta.
A guarda existente de 160 ms permite ler os últimos pacotes antes
do snapshot do gerador. A verificação mantém a exigência de PT 18,
um registro por chamada, hashes e zero descartes de fila no namespace.

Mantenha a execução em `20f258e134af41146debfe5f9f2414cec8f9d287` durante o par ativo.
Quando os dois replays estritos estiverem publicados, execute o comparador
da revisão nova com os diretórios e replays compartilhado e CPU 6.
Grave o resultado adicional como `prospective-pair-exact-verdict.json`
no diretório CPU 6, preservando o laudo original. Esse é o arquivo exigido
pela condição de partida do c2000. Os 28 testes offline passaram.

O laudo individual do c2000 usa o auditor com contagem exata e exige
10.000 quadros por chamada em cada ponta, a 20 ms. O resultado continua
exploratório até uma comparação pareada com os mesmos insumos e critérios.
A sessão de partida aguarda o laudo exato vinculado ao identificador
c1720 e exige recepção integral nos dois braços, além dos critérios da
candidata CPU 6.

### Prova de ordem de probes NG no arranque

Aplique [o patch de prova do arranque](g729-startup-ng-probe-clock-proof.patch) sobre `52b3680853282d7743bb782ac9de25709116503f`.
SHA-256 `76fe4f7694d7c5df62e095099fa1db1e4cfeed34fb3e6632316aad2fabaa57c3`. Revisão de auditoria `e630484ae4544aafd78cb52aad484c864fdc4ef4`.
A revisão de carga do par anterior permanece `20f258e1`.

Quando o gravador de controle recusar a ordem após a carga, preserve o
resultado e os arquivos do gravador. O replay estrito pode receber
`--allow-startup-ng-probe-order` apenas neste perfil completo G.729.
O modo exige igualdade byte a byte, respostas de `list` ou `ping`
em daemons distintos, pedidos positivos e únicos, e ocorrências
anteriores ao primeiro SIP e ao primeiro evento de ciclo NG nos
dois coletores. Uma inversão física só é aceita entre duas respostas
adjacentes cuja independência foi comprovada. O replay conserva os
timestamps, os critérios SIP/NG, a cobertura e os artefatos originais.

Use `audit_clock_lifecycle.py` com `--reconcile-wall-sip-ng --bind-original
--media --validate-payload --verify-cdr --allow-independent-sip-ties`
e a opção adicional quando o manifesto de protocolo original estiver
ausente por esse diagnóstico. Grave o laudo derivado em arquivo separado. O comparador recalcula
a prova sobre os hashes originais. O teste real vinculou 86.538
datagramas no escopo de protocolo. O replay integral segue em execução.

### Verificação da cobertura externa do Bridge histórico

Depois de conferir o perfil do braço, passe o resultado do Bridge,
o launch-profile e o diretório de observação ao verificador.
Execute no PowerShell.

    ./bind-bridge-external-contention.ps1 -Result $result -LaunchProfile $profile -ObservationDirectory $observations

O verificador exige amostras limpas em ordem, cobrindo do início ao
fim da janela sustentada, com intervalo máximo de 15 s e laudo PASS.
Ele grava os SHA-256 do resultado, perfil, laudo e amostras junto ao
launch-profile. Retorno 2 e o marcador de medição inválida registram
falha desse critério. O retorno 0 cobre apenas a observação externa.

Quando a janela de laboratório tiver um Khomp explicitamente
congelado, informe o nome exato do contêiner em PausedKhomp tanto
ao observador quanto ao verificador. Essa opção verifica o estado:
ela não pausa ou retoma nenhum serviço. Todas as amostras precisam
mostrar o mesmo contêiner pausado, sem outro Khomp ativo. Eventos
de retomada, início, reinício ou renomeação continuam invalidando
a cobertura. Os demais gates da bancada continuam aplicáveis.

### Diagnóstico tracefs para Bridge 2×2 c1000

Em um checkout isolado da revisão
0b9acc60569177a1876ccb5e27100c6293b3ed57, aplique
[bridge-c1000-2x2-sched-first-recut.patch](bridge-c1000-2x2-sched-first-recut.patch)
com git apply. Use os mesmos insumos do perfil histórico selado.
Ao chamar run-full-sbc-docker.ps1, acrescente -SchedDiagnostic
-SchedRtpSample 1 ao perfil Bridge com 2 instâncias, 1.000 chamadas,
10 CAPS e janela de 120 s. As três camadas continuam recusando
outras combinações acima do teto histórico. Esse perfil está
marcado como diagnóstico e o comparador de capacidade o rejeita.

A coleta existente usa um tracefs próprio, com seis segundos
ancorados ao primeiro recorte. O coletor seleciona os TIDs do
OpenSIPS e das duas instâncias RTPengine e registra a porta NG
de cada relay. A janela se destina a observar o pico por volta de
+2,603 s da sustentação. A combinação mantém os pollers em suas
afinidades originais, sem observadores concorrentes. O trace
diagnostica estados e espera observados no guest. A ocupação real
no host ainda requer instrumentação própria.

Confira o arquivo de perfil, a calibração do relógio, os TIDs
registrados, a perda do trace e o custo observado antes de
associar esperas a um recorte. O preflight offline não garante
esses gates durante uma rodada. Mantenha o checkout histórico
de capacidade e seus hashes preservados.

[Admissão offline](../results/ryzen-bridge-c1000-trace-admission.json)

#### Segundo recorte e buffer de trace ampliado

Após o patch do primeiro recorte, aplique
[bridge-c1000-2x2-sched-central-recut.patch](bridge-c1000-2x2-sched-central-recut.patch)
no mesmo checkout diagnóstico. Use -SchedDiagnostic -SchedRtpSample 2
com Bridge 2×2 c1000/120 s a 10 CAPS. O shell solicita 8 MiB por
CPU para o recorte central. O gerador rejeita esse mesmo recorte
se o valor solicitado for diferente. O primeiro recorte permanece
com a configuração anterior. A duração do trace segue em seis segundos.

Na tentativa anterior, a CPU 16 reteve 70.841 eventos e
sobrescreveu 32.351. O dobro do buffer é o próximo ponto
de qualificação, sem pressupor distribuição constante de
tamanho ou taxa dos eventos. Execute audit_bridge_engine_sched.py
com --rtp-sample 2 e o diretório bridge da rodada para verificar
zero perdas e cobertura do relógio. Use somente como diagnóstico.

[Admissão offline](../results/ryzen-bridge-c1000-central-trace-admission.json)

#### Recortes inicial e central na mesma rodada

Após os dois patches anteriores, aplique
[bridge-c1000-2x2-sched-two-recuts.patch](bridge-c1000-2x2-sched-two-recuts.patch)
e informe -SchedDiagnostic -SchedFirstAndCentral no mesmo perfil.
A opção exige 2×2 c1000, 10 CAPS e 120 s. Use-a sem
-SchedRtpSample. A calibração de TIDs é compartilhada e cada
recorte usa uma instância tracefs de seis segundos com seu buffer
de 8 MiB por CPU. Os dois buffers permanecem até a drenagem.
A exportação ocorre depois da carga e o fechamento de cada
instância é independente. Uma falha central preserva o
primeiro trace já completado.

Execute audit_bridge_engine_sched.py duas vezes sobre o diretório
bridge, com --rtp-sample 1 e --rtp-sample 2. Os arquivos com sufixos
-rtp1 e -rtp2 mantêm âncoras, contadores de perda e conteúdo
separados. O auditor confere o ordinal, o SHA-256 do PCAP e a
cobertura de cada janela. As verificações offline exercitaram
os contratos de admissão, a ligação dos arquivos ao recorte,
as janelas em uma simulação e o fechamento com falha. A carga
real e o custo simultâneo dos dois buffers ainda requerem prova.

[Admissão e regressões](../results/ryzen-bridge-c1000-dual-trace-admission.json)

### Diagnóstico tardio do envio SIPp no G.729 c1720

Aplique, nesta ordem, `g729-c1720-late-sipp-send-trace.patch` e
`g729-c1720-late-send-capacity-guard.patch` sobre o executor nativo
`20f258e134af41146debfe5f9f2414cec8f9d287`. Marque a rodada diagnóstica com
`LUMINOR_NATIVE_G729_LATE_SEND_TRACE=1` no perfil de recepção SIPp exata,
API na CPU 6 e quatro instâncias. A oferta é c1720 a 10 CAPS por 600 s.
A revisão local preparada aplica as duas mudanças em um worktree em E:.

No Ryzen, o launcher local aceita `-LateSendTrace -Arm cpu6 -Calls 1720
-Window 600 -Revision 3452573610adb02b22538e47cf4fbb5ec356b521
-CheckInputsOnly`. O preflight termina antes de criar a rodada. Para o
diagnóstico em janela exclusiva, a opção de preflight é omitida. Preserve
o resultado e os JSONs do coletor para conciliar envios do SIPp, entrada e
saída do SBC com o auditor publicado. O comparador de capacidade recusa
as rodadas instrumentadas.

[Evidência e hashes](../results/ryzen-g729-c1720-late-send-launch-preflight.json)
