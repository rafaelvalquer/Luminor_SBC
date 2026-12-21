# Resultados da Campanha CAPS 10

> Atualizado em 2026-12-21. Somente dados reais coletados. Resultados de qualificação não homologam capacidade.

## 1. Qualificação funcional local (Ryzen / Docker, CAPS 10)

Rodadas em `results/qualification/local_*_q1/`, executadas com `--qualification`, container isolado `--network none --cap-add NET_ADMIN`, SBC em CPUs `16,18,20,22`, gerador em `24,26,28,30`, UAC `24`, UAS `26`.

| Rodada | Modo | Alvo (conc.) | D (s) | Janela (s) | Chamadas criadas/OK | CAPS obs. | Conc. média | SIP p99 (ms) | CPU SBC % (alloc) | RTPengine % | OpenSIPS % | Gerador % | NG transc. máx | RTP perda fwd/rev | Atraso RTP p99 (ms) | Jitter médio UAC→SBC (ms) | Drenagem NG | Classe |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `local_bridge_q1` | bridge | 10 | 1,0 | 15 | 192/192 | 10,0 | 10,0 | 6,592 | 1,429 | 1,107 | 0,321 | 1,161 | 0 | 0/0 | 0,112 | 1,092 | 0 | PASS |
| `local_passthrough_g711_q1` | passthrough_g711 | 5 | 0,5 | 12 | 157/157 | 10,0 | 5,0 | 9,529 | 1,114 | 0,795 | 0,318 | 1,000 | 0 | 0/0 | 0,112 | 1,116 | 0 | PASS |
| `local_passthrough_g729_q1` | passthrough_g729 | 5 | 0,5 | 12 | 157/157 | 10,0 | 5,0 | 6,919 | 1,023 | 0,750 | 0,273 | 0,977 | 0 | 0/0 | 0,112 | 0,603 | 0 | PASS |
| `local_standard_q1` | standard (RC.2 ref.) | 5 | 0,5 | 12 | 157/157 | 10,0 | 5,0 | 3,515 | 1,932 | 1,659 | 0,273 | 1,023 | 10 | 0/0 | 20,054 | 1,511 | 0 | PASS |
| `local_luminor_q1` | luminor (RC.2 opt.) | 5 | 0,5 | 12 | 157/157 | 10,0 | 5,0 | 10,652 | 2,091 | 1,727 | 0,364 | 1,114 | 10 | 0/0 | 20,084 | 1,469 | 0 | PASS |

Evidências por rodada: `result.json` (SIP, RTP, sistema, NG, classificação), PCAP SIP integral (`capture.pcap`), amostra RTP (`rtp_sample.pcap`), logs (`opensips.log`, `rtpengine.log`, `uac.log`, `uas.log`, `*_errors.log`, `*_capture.log`), configurações (`opensips.cfg`, `profile.json`, `uac.xml`, `uas.xml`), estatísticas SIPp (`uac.csv`, `uas.csv`), amostragem (`sampler.jsonl`), fixtures e `manifest.sha256`.

### Observações da qualificação

- CAPS efetivo medido no PCAP = 10,0 em todas as rodadas; concorrência ativa constante igual ao alvo em todas.
- RTP real nos quatro sentidos: 22–27 fluxos por perna na amostra de 1–2 s (chamadas ativas/abertas no intervalo), payloads esperados por modo (`[8]`, `[0]`, `[18]` e `[8,18]` nos modos com transcoding), zero perda interna, zero duplicatas/fora de ordem, atraso de encaminhamento p99 ~0,112 ms em bridge/pass-through e ~20 ms nos modos com transcoding G.729.
- NG confirmou `transcodedmedia` até 5 chamadas × 2 pernas = 10 em Standard e Optimized, com cadeias `PCMA/8000 -> G729/8000` e `G729/8000 -> PCMA/8000`.
- Drenagem NG limpa: `ng_calls_after_bye = 0` e `ping` NG ativo até o encerramento dos processos.
- A rodada antiga `local_bridge_smoke1` foi descartada por bug de unidade na consolidação de CPU (sampler sem dados de CPU por núcleo antes da correção); não integra os resultados.
- A classificação de limite/desempenho ainda depende das rodadas oficiais (patamares longos, repetições e sustentado).

## 2. Resultados oficiais

Pendentes de execução. Serão preenchidos somente com rodadas `qualification=false`, janelas ≥ 5 min e evidências correspondentes em `results/<máquina>/<modo>/`.

## 3. Consolidação

- `results/summary.csv` e `results/summary.json`: todas as rodadas com métricas e classificação.
- `results/groups.csv`: agregação por máquina/modo/concorrência/janela (média/mediana/mín/máx) para rodadas oficiais.
- Atualizar com `python scripts/summarize.py`.
