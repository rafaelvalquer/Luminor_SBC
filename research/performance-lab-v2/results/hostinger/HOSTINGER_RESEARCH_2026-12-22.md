# HOSTINGER_RESEARCH_2026-12-22.md — Primeira rodada da linha de pesquisa na Hostinger

Ambiente: `luminor-hostinger-vps` (`srv2250218`), AMD EPYC 9355P, 4 vCPUs, 15 GiB,
Debian 13, kernel 6.12.118. Runtime `/tmp/luminor-25375d0-runtime` e infraestrutura da
campanha já presentes na máquina (reutilizados, sem modificação). SBC em vCPUs 0,1;
gerador em 2,3; CAPS 10; janela 60 s; Bridge c500.

## Resultado

Classificação: **PASS** (`run_id hostinger-bridge-c500-w60-r1-f192832f`).

| Métrica | Valor |
| --- | ---: |
| Chamadas | 1.152 criadas / 1.152 sucesso / 0 falhas |
| Retransmissões SIP | 0 |
| Setup p99 (SIP) | 60,7 ms |
| RTPengine | 66,7% de 1 núcleo |
| SBC total (4 vCPUs) | 34,6% |
| Perda RTP (ambos os sentidos) | 0 |
| Jitter médio | ~10,5 ms |
| Atraso de encaminhamento p99 | 1,936 ms |
| RSS do SBC | 1.096 MB |
| Steal | 6,77% |
| Threads do SBC | 136 |

## Observações

- Primeira validação da linha de pesquisa em hardware comercial virtualizado (EPYC):
  funcionalmente PASS com 0 perda RTP e sem retransmissões.
- Comparado ao Ryzen (c500 Bridge: RTPengine 129,7% de núcleo, RSS 223 MB,
  jitter 5,1 ms, p99 SIP 13,6 ms), a Hostinger mostra: menor custo por chamada no
  RTPengine (66,7%), maior p99 SIP (60,7 ms), maior jitter (10,5 ms), maior RSS
  (1.096 MB) e steal de 6,8%. Diferenças atribuíveis a virtualização/KVM, modelo de CPU
  e configuração de memória do runtime; não devem ser interpretadas como capacidade
  superior/inferior sem repetições.
- Load average 0,07 antes da execução; nenhum benchmark concorrente ativo no momento;
  dois processos rtpengine residuais de rodadas antigas foram preservados (não tocados).

## Limitações

- 1 execução; sem repetições e sem intervalo de confiança.
- Fontes/runtime da campanha na máquina correspondem a um estado anterior à baseline
  congelada; não é comparação formal com `55daf2c`.
- Transcoding não executado (bibliotecas RC.2 não configuradas nesta rodada).

## Próximos passos

1. Repetições (3×) e patamares superiores (c1000) na Hostinger quando a fila estiver livre.
2. Comparação formal com a baseline congelada usando o mesmo runtime em ambas as máquinas.
3. Transcoding com as bibliotecas RC.2.
