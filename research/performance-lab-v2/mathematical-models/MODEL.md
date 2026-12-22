# mathematical-models/ — Modelos matemáticos de processamento

Modelos da Parte IV da missão (seção 16) e orçamento de processamento do dataplane RTP.

## 1. Orçamento geral

```
CPU_total = CPU_fixa + CPU_SIP + CPU_RTP + CPU_codec + CPU_kernel + CPU_outros
```

- `CPU_fixa`: custo fixo por processo/SBC (inicialização, configuração, schedulamento).
- `CPU_SIP`: custo de sinalização, proporcional a `CAPS × ciclos_por_estabelecimento`.
- `CPU_RTP`: custo de encaminhamento de RTP, `CPU_RTP ≈ PPS × ciclos_por_pacote`.
- `CPU_codec`: custo de transcoding, `CPU_codec ≈ frames_por_segundo × ciclos_por_frame`.
- `CPU_kernel`: custo de syscalls, interações kernel/userspace e I/O.
- `CPU_outros`: CDR, logs, observabilidade, alocação e demais custos.

## 2. Eficiência e Lei de Amdahl

Para uma otimização que afeta uma fração `f` da carga (`0 ≤ f < 1`), o speedup máximo teórico é:

```
speedup_max = 1 / ((1 - f) + f / speedup_otimizacao)
```

Frações típicas a medir (ver experimentos): syscalls por pacote (EXP-RTP-002),
cópias de buffer (EXP-RTP-003), alocação/liberacção (EXP-RTP-004), misses de cache por
pacote (EXP-RTP-005), migração de sessões (EXP-RTP-006) e custo de fila (EXP-RTP-007).

## 3. Escalabilidade multicore

Para uma dada arquitetura de fila e afinidade, medir `Capacidade_N` (chamadas simultâneas
sustentadas com N vCPUs/núcleos) e calcular:

```
Eficiência_multicore = Capacidade_N / (N × Capacidade_1)
```

O modelo deve ser ajustado com dados reais (média, mediana, desvio e intervalos de confiança
quando houver amostras).

## 4. Latência próxima da saturação (análise de fila)

Para filas FIFO com taxa de serviço `μ` e taxa de chegada `λ`:
- Se `λ < μ`: operação está fora de saturação; latência média `1/(μ-λ)`.
- Se `λ ≥ μ`: saturação; a latência cresce sem bound (teoria M/M/1), indicando que a
  capacidade máxima está entre os pontos de investigação (joelho) medidos.

## 5. Batching adaptativo (EXP-RTP-014)

Modelo simples e determinístico: o tamanho ideal de lote `B` é função de PPS, ocupação das
filas e orçamento máximo de latência `L_max`:

```
B = clamp(B_min, B_max, f(PPS, ocupação, L_max))
```

O algoritmo deve consumir menos recursos do que economiza; validar em baixa e alta carga.

## 6. Medição

Cada modelo deve ser ajustado com as medições dos experimentos; nenhum valor é declarado
como fato sem evidência. Ver `results/`, `experiments/` e os relatórios finais.
