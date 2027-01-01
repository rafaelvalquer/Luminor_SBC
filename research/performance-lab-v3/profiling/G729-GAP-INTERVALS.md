# Intervalos dos hiatos G.729 c1720/600 s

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
  --validate-payload > "$scratch/replay.json"
```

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
