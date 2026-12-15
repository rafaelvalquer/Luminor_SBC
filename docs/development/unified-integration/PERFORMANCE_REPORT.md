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

Para CDR com journal persistente, repita a mesma carga com v1 e v2 e registre o custo da geração de SHA-256 por evento, a vazão de replay, a ocupação das filas e o tempo até recuperar o atraso. Preserve o mesmo perfil de observabilidade entre as condições.

O Core publicou uma comparação local A/B/B/A em `0ee55b35baacd936292111ac343989afeef20042`. Foram 384 chamadas, 1.920 marcos CDR e 384 tentativas nas condições de ponte PCMA e PCMA–G.729. A mediana do journal subiu de 110.952 para 152.649,5 bytes por bloco (37,6%). A CPU variou de 2,927 para 2,983 CPU-s nas medianas, dentro da variação entre os blocos v1. Esse ensaio do Core ainda usa gerador e SBC no mesmo host. A campanha da composição unificada e o soak seguem pendentes. [Método e evidência do Core](../call-health-intelligence.md#comparativo-local-dos-journals-cdr-v1-e-v2)

Em `287368637ebff49b013c941456ac98fd8df959fc`, o Core registrou uma série de 16 CPS com SIPp 3.7.7, 2.304 chamadas e 11.520 marcos CDR. A mediana da CPU subiu 4,6% entre os formatos no perfil Standard, com pico de 58 sessões e zero residuais. A série anterior, com SIPp 3.7.3, foi excluída da comparação após falhas de RTP. O novo resultado segue como comparativo local do Core. [Ensaio a 16 CPS](../call-health-intelligence.md#oferta-de-16-chamadas-por-segundo)
