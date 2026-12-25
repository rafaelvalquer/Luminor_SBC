# Qualificação Funcional Local — 2026-12-21

Registro da validação executada em container Docker isolado (`--network none --cap-add NET_ADMIN`) na máquina Ryzen 9 5950X.

## Ambiente

- Imagem: `luminor-sbc-lab:candidate-20261129` (`sha256:691f8c48...`).
- Runtime: `/assets` (OpenSIPS 3.6.10, RTPengine 12.5.1.31, SIPp 3.7.3).
- Bibliotecas RC.2 privadas montadas read-only: reference `d710246a...`, optimized `0e681d98...`.
- CPUs: SBC `16,18,20,22`; gerador `24,26,28,30`; UAC `24`; UAS `26`.
- Rede: endereços `192.168.56.10/20/30` em `lo`, sem rota padrão.

## Procedimento

1. `scripts/local_qualify.sh` executou cinco rodadas curtas com `--qualification`, captura SIP integral e amostra RTP.
2. Cada rodada compilou `opensips.cfg` a partir de `profile.json` via `engines/opensips/compile-trunks.py`; nos modos RC.2 usou `--rc2-affinity`, `mpath` e flags de codec.
3. O executor subiu RTPengine, OpenSIPS, UAS SIPp e UAC SIPp; coletou amostragem de sistema a 1 Hz, PCAP SIP e amostra RTP de 2 s no meio da janela.
4. Após o término, consultou NG (`ping`, `list`, `statistics`), analisou SIP/RTP e gerou `result.json` + `manifest.sha256`.

## Resultado

Todas as cinco rodadas foram classificadas **PASS**:

- CAPS observado = 10,0 em todas; concorrência ativa = alvo (10 ou 5).
- 100% de sucesso SIP (192/192 e 157/157), zero retransmissões, latência p99 3,5–10,7 ms.
- RTP real nas quatro direções, payloads esperados por modo, zero perda interna, jitter médio por fluxo ≤ 2,0 ms.
- Transcoded media confirmado no NG (`PCMA/8000 -> G729/8000` e `G729/8000 -> PCMA/8000`) nos modos Standard e Luminor, ausente nos modos bridge/pass-through.
- Drenagem NG limpa (`ng_calls_after_bye = 0`).

## Limitações

- Rodadas curtas (12–15 s) e concorrência baixa (5–10 chamadas): servem para validar o executor, cenários, RTP real, transcoding e classificação; **não medem capacidade**.
- O resultado completo está consolidado em `results/qualification/` e `results/summary.*`.
- O bug de unidade de CPU nas primeiras execuções foi corrigido em `system_sampler.py` (amostras sem `cpu_selected` passam a invalidar a janela em vez de gerar percentuais absurdos); as rodadas anteriores foram removidas.
