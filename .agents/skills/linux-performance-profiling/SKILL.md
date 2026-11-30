---
name: linux-performance-profiling
description: "Identifique gargalos em Linux, concorrência, Kernel Fast Path, latência ou escalabilidade multicore."
---

# linux-performance-profiling

## Procedimento

Capture o baseline com a mesma build, CPUs, codecs, tráfego e caminho de mídia. Meça ciclos por pacote ou frame, cache misses, contenção, alocações, cópias e syscalls com ferramentas disponíveis. Compare efeitos de batching, workers, afinidade de CPU e IRQ somente quando ligados à hipótese.

## Aceitação

Quantifique a alteração com repetição e controle de perdas e latência. Demonstre o caminho de kernel com contadores por fluxo e PCAP.

## Restrições

Use a Lightsail para funcionalidade. Meça capacidade em bancada dedicada conforme o plano mestre.
