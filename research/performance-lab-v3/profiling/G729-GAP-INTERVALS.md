# Intervalos dos hiatos G.729 c1720/600 s

## Resultado com leitura restrita aos fluxos afetados

O replay Python com instrumentação carregada terminou por falha de alocação.
O scanner Go releu a captura e verificou o SHA-256 e os 267.356.802 registros.
Qualificou 98 fluxos, duas pernas de cada uma das 49 direções que reprovaram,
com as mesmas contagens e os mesmos maiores hiatos do laudo integral.

Os 49 hiatos de egresso da NG 22253 se concentraram entre 589,273 e
589,553 s da sustentação. Todos também tiveram hiatos de ingresso
sobrepostos. O egresso retomou entre 88,210 e 94,976 ms depois do ingresso,
com mediana de 91,883 ms. Os intervalos ficaram fora das sondas de CDR e
Console registradas. O amostrador UDP não registrou incremento de erros
entre as amostras que delimitam o evento. Esses dados localizam a ampliação
do hiato no caminho observado. Atribuir a causa ao gerador, à VM ou ao
processamento da instância ainda exige instrumentação no mesmo intervalo.
[Resultado](../results/ryzen-g729-c1720-w600-gap-intervals.json)

Na raiz da branch de pesquisa, use `run` para o diretório privado da
rodada 20270101-101000 e `scratch` para um diretório novo no volume de
laboratório. A entrada com as tuplas e a saída anotada permanecem privadas.

```sh
lab=research/performance-lab-v3
ref="$lab/results/ryzen-g729-c1720-w600-integral-summary.json"
python3 -B "$lab/profiling/prepare_g729_gap_targets.py" "$run" "$ref" > "$scratch/targets.json"
go build -o "$scratch/gap-scan" "$lab/profiling/gap-scan/main.go"
"$scratch/gap-scan" "$scratch/targets.json" "$run/wire/rtp-headers.pcap.gz" > "$scratch/intervals.json" &&
  printf '%s\n' 0 > "$scratch/exit_code"
python3 -B "$lab/profiling/finish_g729_gap_targets.py" "$run" "$scratch" "$ref"
```

O laudo original registrou 49 direções com o maior hiato acima de 250 ms somente
no egresso da NG 22253. O diagnóstico verifica se os maiores hiatos dessas
direções se sobrepõem. O limite de latência e o veredito original permanecem.

Aplique `g729-c1720-historical-gap-intervals.patch` em uma cópia descartável
de 20f258e134af41146debfe5f9f2414cec8f9d287. A mudança preserva os timestamps
dos dois pacotes que delimitam o maior hiato de cada perna. Ela só acrescenta
intervalos às direções já reprovadas pelo gate de hiato. Use o auditor dessa
revisão, pois o vínculo SIP/NG da revisão atual recusou esta captura histórica.

Da raiz do checkout histórico instrumentado, aponte `run` ao diretório
privado da rodada 20270101-101000. Execute no Linux, com a bancada livre e sob
a trava da fila quando disponível.

```sh
lab=research/performance-lab-v3
PYTHONPATH="$lab/multi-instance:$lab/candidate:benchmarks/capacity-cps10/generator:lab" \
  python3 -B "$lab/candidate/audit_clock_lifecycle.py" "$run" \
  --media --allow-independent-sip-ties --bind-original --verify-cdr \
  --validate-payload --reconcile-wall-sip-ng > "$scratch/replay.json"
```

Quando o checkout histórico precisar ficar intacto, copie apenas o
`audit_p4_rtp_headers.py` instrumentado para um diretório de overlay.
Com o mesmo `PYTHONPATH`, use
`load_rc1_historical_gap_replay.py OVERLAY AUDITOR ARGS...`. O loader
confere se o auditor usa a função daquele arquivo antes de ler a captura.
O primeiro replay conferiu o resultado dos 267.356.802 cabeçalhos
RTP e reproduziu os 49 hiatos, mas o import deixou a instrumentação fora
do processo e o laudo não trouxe intervalos. [Verificação](../results/ryzen-g729-c1720-w600-gap-replay-first-attempt.json)

O código 1 é esperado quando o replay produz JSON e o gate de mídia reprova.
Use `audit_g729_gap_intervals.py` da branch de pesquisa para confrontar os
dois relatórios, fornecendo a referência publicada e o resultado bruto.

```sh
python3 -B "$research/profiling/audit_g729_gap_intervals.py" \
  "$run/exploratory-c1720-replay.json" "$scratch/replay.json" \
  "$research/results/ryzen-g729-c1720-w600-integral-summary.json" \
  "$run/bridge/result.json"
```

O comparador exige os hashes publicados e igualdade integral do laudo após
retirar os novos campos. Agrupa intervalos conectados por porta NG e calcula
quantas direções estavam simultaneamente no maior hiato em cada grupo. Os
tempos saem relativos ao início da sustentação. O relatório cruza esses
hiatos com as consultas CDR e com o intervalo de supervisão do Console
gravados no resultado. O intervalo do Console inclui a espera do supervisor.
A sobreposição no PCAP identifica simultaneidade na interface observada.
Explicar a causa no guest ou no daemon requer evidência de escalonamento
ou de filas.

## Coortes de diagnóstico ao redor do hiato

A janela central usa somente o interior do intervalo comum de silêncio de
entrada. O pacote na borda inicial fica fora. Os flancos têm a mesma
duração, e a seleção exige reserva ativa até depois do último flanco.
A saída separa os sentidos inversos das mesmas chamadas que reprovaram e
conta, por tupla, as que tiveram RTP nos dois flancos. Os fluxos com
hiato conhecido servem de controle da leitura. A distribuição nos demais
fluxos delimita o alcance do evento na captura.

O scanner continua exigindo o SHA-256 da captura e o total de registros.
Os arquivos com as tuplas e contagens individuais ficam na área privada.
Os contadores de host delimitam o evento com cerca de um segundo de
resolução. Os deltas do loopback, do UDP, do limite do cgroup e de memória
ficaram a zero para erros, descartes, throttling e OOM. O caso segue
reprovado para capacidade. [Amostras](../results/ryzen-g729-c1720-w600-sampler-around-gap.json)

```sh
lab=research/performance-lab-v3
p="$lab/profiling"
python3 -B "$p/g729_gap_cohort.py" prepare "$run" \
  "$lab/results/ryzen-g729-c1720-w600-integral-summary.json" \
  "$lab/results/ryzen-g729-c1720-w600-gap-intervals.json" \
  "$scratch/cohort.json" > "$scratch/targets.json"
go build -o "$scratch/cohort-scan" "$p/gap-scan/main.go"
"$scratch/cohort-scan" "$scratch/targets.json" \
  "$run/wire/rtp-headers.pcap.gz" > "$scratch/observations.json"
python3 -B "$p/g729_gap_cohort.py" summarize "$scratch/cohort.json" \
  "$scratch/observations.json" > "$scratch/report.json"
```

## Replay de coortes

O replay G.729 c1720/600 s verificou 267.356.802 registros. Durante 166,012 ms, os 49 fluxos de ida afetados ficaram sem RTP no ingresso da NG 22253. Os 379 controles de ida da mesma instância e os sentidos reversos das 49 chamadas receberam RTP nessa janela. A mesma instância apresentou 47 egressos de ida dos fluxos afetados e 50 egressos reversos de controle sem RTP na janela. Houve pausas em outras instâncias. A rodada permanece FAIL. O padrão descarta um silêncio de toda a instância nessa janela. O PCAP registra o tráfego observado no ponto de captura e não resolve a causa no emissor nem nas filas de recepção. [Evidência](../results/ryzen-g729-c1720-w600-gap-cohort.json)

## Ordem das chamadas e próxima instrumentação

A pausa G.729 c1720/600 s alinhou-se à ordem de abertura das chamadas. Os 49 fluxos com hiato de egresso na NG 22253 ocuparam 49 das posições 1500–1549, com contagem iniciada em zero. A chamada restante registrou um único pacote de ingresso durante a janela de 166,012 ms e hiato de 151,854 ms. Na NG 22251, 48 fluxos sem ingresso se concentraram em outro bloco de 50. Os blocos coincidem com o limite padrão de tarefas RTP por worker no SIPp. A atribuição a um worker exige observar o TID de envio. A rodada continua FAIL e c1640/600 s a 10 CAPS permanece a referência sustentada. [Evidência](../results/ryzen-g729-c1720-w600-gap-offer-order.json)

O tamanho 50 vem de `DEFAULT_RTP_THREADTASKS` em `include/sipp.hpp` na fonte local do SIPp v3.8.1 (`edf1cc7b1d66d16ea0d680e86ecd94acc97be82f`). O código atribui novas tarefas a threads disponíveis e recicla vagas. A ordem de oferta permite detectar um bloco, mas não prova essa atribuição. Na NG 22253, outro bloco perdeu egresso reverso com ingresso observado, de modo que o diagnóstico continua incluindo a recuperação do relay.

Na próxima campanha do G.729, instrumente o envio do SIPp e o ingresso e egresso do RTPengine no mesmo relógio, na janela de 589 s. Vincule cada tupla ao TID emissor e verifique se um recorte sem envio coincide com a lacuna observada na rede. Preserve o limite de 50 tarefas e compare com uma rodada equivalente sem instrumentação antes de atribuir o efeito ao gerador. [Controle 50/25](../results/ryzen-g729-direct-c2000-worker-pacing-pair.json)

Reproduza a associação a partir da captura já auditada, com `cohort.json`, `targets.json` e `observations.json` preservados no diretório privado:

```sh
lab=research/performance-lab-v3
python3 -B "$lab/profiling/g729_gap_offer_order.py" "$run" "$scratch" \
  "$lab/profiling/g729-gap-offer-order-inputs.json"
```

## Sonda de envio UDP

O coletor `network/sipp_send_trace.py` vincula portas locais ao inode e ao descritor UDP em um processo gerador. A calibração passiva associa os TIDs visíveis no WSL aos TIDs do tracefs sem enviar sinais. O recorte marca a entrada e a saída de `sendto` em relógio monotônico e registra os endereços dos sockets selecionados e os retornos dos syscalls. Os registros privados ficam no disco de evidências.

Aplique primeiro a um conjunto pequeno que contenha fluxos afetados e fluxos de controle. Antes do recorte, verifique que o PID, as portas e os sockets conectados pertencem ao processo SIPp previsto. Use uma instância privada de tracefs no namespace de montagem, com o helper `virtio_sched_tid.c` compilado. Agende o início do trace com `--start-ns` no relógio monotônico da sustentação e compare com os marcadores da captura RTP. O coletor rejeita troca de inode ou TID, descarte de eventos, ausência de qualquer envio observado e atraso de abertura superior a 5 ms. Um recorte de 0,05 a 2 segundos aceita até 64 portas de origem de um processo. O canário `network/check_sipp_send_trace_loopback.py` comprova o vínculo e o filtro. [Evidência](../results/ryzen-g729-sipp-send-trace-canary.json)

## SIPp real em loopback

A sonda passou com o SIPp G.729 da rodada c1720 em loopback isolado, sem SBC. Cada braço teve duas chamadas de 8 s e 400 quadros recebidos por direção por chamada. Com uma tarefa por worker, os dois fluxos usaram dois TIDs. Com 50, usaram um TID. Em cada braço, 60 envios corresponderam univocamente ao PCAP, com diferenças máximas de 94,147 µs e 25,662 µs. Uma tentativa com desvio de 2,456 ms no relógio foi preservada como inválida. O diagnóstico de carga do SBC ainda precisa medir o recorte de 589 s. [Evidência](../results/ryzen-g729-sipp-send-trace-real-canary.json)

O canário `network/check_sipp_send_trace_g729.py` reutiliza as fixtures e utilitários do checkout do qualificador direto em `1e18fe4382737d8090f297a9f75e99d33998794d`. Deve ser executado com a trava nativa e um namespace novo de rede contendo apenas loopback, e com o tracefs montado no namespace privado de montagem. O controle reduziu as tarefas por worker para uma apenas para comprovar duas threads distintas. A configuração de 50 permanece a referência dos testes de carga.

## Integração no executor nativo

Preparado o braço diagnóstico G.729 4×1 c1720/600 s a 10 CAPS com a API na CPU 6. O coletor arma 950 ms a partir de 588,900 s no relógio monotônico da sustentação, observa o shard 3 e grava a evidência após o recorte. Na captura histórica, a seleção de 64 portas cobriu os 49 fluxos afetados. A cobertura tem de ser confirmada novamente pelo replay SIP/NG e RTP. O patch passou nos controles de perfil e de seleção, e ainda aguarda validação em carga. [Evidência](../results/ryzen-g729-c1720-late-send-trace-preparation.json)

Use `git apply --check` e aplique o [patch](../candidate/g729-c1720-late-sipp-send-trace.patch) em checkout descartável de `20f258e134af41146debfe5f9f2414cec8f9d287`. Ative `LUMINOR_NATIVE_G729_LATE_SEND_TRACE=1` no wrapper nativo selado com G.729 c1720/600 s, 4×1 e API na CPU 6. Preserve `g729-late-sipp-send.json`, `g729-late-sipp-plan.json`, o log do coletor e a captura contínua privada. O coletor compartilha a CPU 14 com a captura auxiliar. Trate a rodada inteira como diagnóstica e use uma rodada equivalente sem a sonda para capacidade.

## Auditoria do recorte SIPp e RTPengine

A auditoria do recorte tardio G.729 passou com uma captura sintética de 64 fluxos e 5.888 registros. Vinculou 46 envios por fluxo, cruzou ingresso e egresso por SSRC e sequência, marcou cobertura indeterminada quando faltou um evento e rejeitou hash divergente e salto de relógio acima de 100 µs. A validação no SBC completo depende da rodada diagnóstica. A carga Bridge permanece primeira na fila, aguardando a janela autorizada. [Evidência](../results/ryzen-g729-c1720-late-send-audit-synthetic.json)

Após o diagnóstico opt-in, use o SHA-256 do PCAP contínuo registrado no manifesto privado verificado da rodada. O scanner lê todo o PCAP comprimido e confirma hash, registros e recorte. O auditor confere o hash do trace, os contadores de descartes, os pares de relógio e a reserva SIP/NG por tupla antes do pareamento. Sem o vínculo da reserva ou com perda de trace, a associação fica recusada. O relatório de diagnóstico não altera o veredito original de mídia.

```sh
lab=research/performance-lab-v3
go build -o "$scratch/gap-scan" "$lab/profiling/gap-scan/main.go"
python3 -B "$lab/profiling/audit_g729_late_send.py" "$run" \
  "$scratch/gap-scan" "$capture_sha256" "$scratch" > "$scratch/late-send-report.json"
```
