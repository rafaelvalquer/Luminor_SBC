# Performance e estabilidade

A baseline comparável é `dd1216c51883d25af4cbd831d2d6e975ba76f6e3`. A passagem funcional em QEMU Debian 13.7 observou duas chamadas PCMA simultâneas em cada condição. A janela de sobreposição foi 7,263 s em referência e 7,274 s com diagnósticos. INVITE a 200 foi 15,373 e 20,547 ms em referência, e 12,878 e 20,726 ms com diagnósticos. Os fluxos tiveram áudio bilateral e drenagem completa. Esses dados pertencem ao primeiro ensaio funcional da CLI integrada.

| Cenário de capacidade | Estado |
| --- | --- |
| Pass-through em userspace | BLOCKED para capacidade. Há recorte funcional no guest. |
| Pass-through no kernel | BLOCKED para capacidade. A VM confirmou pacotes nas duas pernas no módulo kernel e áudio PCMA com e sem diagnósticos. |
| Transcoding Standard | BLOCKED até medir em bancada, com versão e pacote licenciados fixados. |
| Transcoding Luminor Optimized | BLOCKED nas mesmas condições e com identificação da engine efetiva. |
| Soak de 72 h da composição final | BLOCKED. Requer nova campanha dedicada. |

Na bancada de 8 vCPU, 16 GB e 1 Gbps do plano mestre, fixe afinidade, build, kernel, perfis, codecs, duração, rede, retenção, instrumentação e geradores externos. Repita cada modo com janelas A/B/B/A de carga equivalente e progredindo pela rampa existente. Registre CPS oferecido e CAPS, concorrência, P50/P95/P99 de INVITE a 200 e p99 interna do roteamento, CPU por processo e por sessão, RAM, perda e duplicação por direção, sessões residuais, fila CDR e custo da observabilidade. Compare em condições com e sem as consultas da CLI e do Console. Registre taxas e tempos das consultas. Capture quiescência entre rodadas. Use o amostrador e o procedimento da CLI para registrar as janelas e o efeito dos diagnósticos.

Preserve as metas do plano mestre, incluindo 500 sessões sem transcoding, 100 sessões G.711/G.729, 50 CAPS, p99 de roteamento de até 5 ms e soak de 72 h. [Plano mestre](../../../MASTER_DEVELOPMENT_PLAN.md.txt) · [Procedimento do amostrador](../cli-v2/INTEGRATION_PLAN.md#amostragem-da-cli-durante-a-carga)
