# Plano Mestre — Campanha de Capacidade CAPS 10

## 1. Objetivo

Medir a capacidade máxima estável do Luminor SBC com **CAPS contínuo fixo em 10 chamadas novas por segundo**, em três máquinas (Ryzen 9 5950X local, VPS Hostinger e AWS Lightsail `luminor-sbc-lab`), nos modos Bridge, pass-through G.711, pass-through G.729, transcoding padrão (RC.2 Standard) e Luminor Engine (RC.2 Optimized), separando o limite do SBC de causas externas (gerador, rede, steal, créditos AWS, memória/disco) e publicando toda a infraestrutura, evidências e relatório na branch `benchmark/capacity-cps10`.

Esta campanha **não altera código nem configuração de produção do SBC**. Somente infraestrutura de teste, scripts, cenários, medições e documentação em `benchmarks/capacity-cps10/` são adicionados.

## 2. Escopo e restrições

- Fluxo Git: branch exclusiva `benchmark/capacity-cps10`, commits pequenos e descritivos, push para `origin`, sem force push, sem sobrescrever histórico e sem merge automático na `main`.
- Nenhuma chave privada, senha, token ou segredo no Git. Acesso às máquinas somente por aliases SSH já configurados e em modo `BatchMode` / não interativo.
- Rede de teste isolada em `lo` dentro de container Docker (Ryzen) ou namespace de rede próprio (Hostinger), com endereços `192.168.56.10` (UAC), `192.168.56.20` (SBC) e `192.168.56.30` (UAS), sem rota padrão. SSH, firewall, interfaces, rotas e discos dos hosts não são alterados.
- Destinos SIP/RTP restritos ao laboratório; nenhuma configuração de open relay.
- Na Lightsail, qualquer remoção/reinstalação da instalação existente `lab18.1` exige **backup completo e autorização explícita** do responsável. A autorização foi registrada e a reinstalação limpa concluída em 2026-12-21, com backup preservado fora da instância.
- Métricas de créditos/throttling da AWS Lightsail estão indisponíveis por `AccessDeniedException`; isso será registrado como limitação se persistir.

## 3. Topologia de referência

```
SIPp UAC 192.168.56.10:5060  <-->  OpenSIPS 192.168.56.20:5060  <-->  SIPp UAS 192.168.56.30:5060
             |                              |
             |                        RTPengine (NG 127.0.0.1:2223 bridge / 22230 Standard / 22231 Optimized)
             +------- RTP real --------<-->-------- RTP real --------+
```

- RTP bidirecional real em todas as chamadas: fixture PCMA 8 kHz (pt 8) no UAC e PCMA ou G.729 (pt 18, sem Annex B) no UAS conforme o modo, com `rtp_stream` do SIPp 3.7.3.
- RC.2: Standard usa `libbcg729.so.0` reference `d710246a...`; Optimized usa `libbcg729.so.0` private optimized `0e681d98...`; ambos com `--rc2-affinity`, `mpath` e flags `codec-mask-PCMA codec-transcode-G729`.
- Relógio único de captura local (loopback no mesmo host do SBC), permitindo correlação temporal de SIP, NG e RTP na janela de medição.

## 4. Máquinas

| Máquina | Hardware | SO / kernel | vCPUs visíveis | RAM | Alocação SBC / gerador | Estado |
| --- | --- | --- | --- | --- | --- | --- |
| Ryzen local | AMD Ryzen 9 5950X 16C/32T | Windows 11 + Docker Desktop (Linux 28.4.0) | 32 threads, SMT 2 por núcleo | 24 GiB no container | SBC: CPUs `16,18,20,22`; gerador: 12 núcleos físicos `0,2,4,6,8,10,12,14,24,26,28,30` (UAC `0,2,4,6,8,10`, UAS `12,14,24,26,28,30`) | Frente ativa |
| Hostinger (`luminor-hostinger-vps`) | 4 vCPUs AMD EPYC 9355P, sem SMT | Debian 13, kernel 6.12.118 | 4 | 16 GB, sem swap | SBC 2 vCPUs, gerador 2 vCPUs (a fixar no launcher) | Limpa de pacotes Luminor; runtime em `/tmp/luminor-25375d0-runtime`; smoke c20 PASS |
| AWS Lightsail (`luminor-sbc-lab`) | 2 vCPUs Intel Xeon Platinum 8259CL | Debian 13, kernel 6.12.116 | 2 | 939 MiB, sem swap | 1 vCPU por lado (referência) | Reinstalada limpa em 2026-12-21; smoke c20 PASS; campanha pendente |

## 5. Modelo de carga (CAPS contínuo 10)

- Taxa de abertura fixa: **10 chamadas/s** (`-r 1 -rp 100` no SIPp 3.7.3, que abre 1 chamada a cada 100 ms).
- Duração-alvo de cada chamada: `D = concorrência_alvo / 10` segundos, aplicada por `<pause/>` com `-d D*1000` ms.
- Em regime permanente, a concorrência ativa é `≈ 10 × D = concorrência_alvo`. O aquecimento/rampa leva `D` s; a medição ocorre após `D + settle`; a drenagem leva aproximadamente `D` s.
- Duração total aproximada de uma rodada: `2D + settle + janela`.
- Cada chamada permanece estabelecida com RTP real bidirecional durante `D`; o BYE encerra a chamada e o UAC continua abrindo novas chamadas até 10 CAPS.

## 6. Patamares e janelas

1. **Qualificação do gerador e da topologia**: smokes funcionais curtos e validação de CAPS efetivo, concorrência, RTP, CPU do gerador, memória, sockets, perdas e drenagem NG. Resultados em `results/qualification/`.
2. **Descoberta**: patamares progressivos ilimitados — 100, 250, 500, 750, 1000, 1500, 2000, 3000, 4000, 5000, 7500, 10000 chamadas — com janela curta inicial (60 s) para estimar a fronteira, interrompendo quando houver falha atribuível ao SBC.
3. **Patamares oficiais**: mínimo de **5 min de janela estável** por patamar; **10–15 min** perto do limite; **3 repetições** nos patamares relevantes; média/mediana/mín/máx.
4. **Validação sustentada**: janela **≥ 30 min** no limite estável recomendado (e teste de margem de segurança quando aplicável).
5. Cada rodada registra durações reais (`started_utc`, `ended_utc`, `call_duration_s`, janela efetiva, drenagem).

## 7. Coleta e métricas

- **SIP**: PCAP filtrado UDP/5060 analisado por `sip_analysis.py` — tentativas, estabelecidas, concluídas, retransmissões, códigos de resposta, concorrência ativa (média/mín/máx), CAPS/CPS observados, latência INVITE→200 (min/avg/p50/p95/p99/max), por perna UAC→SBC e SBC→UAS.
- **RTP**: amostra curta de PCAP na janela (`rtp_analysis.py`) — fluxos e SSRCs por perna, pacotes/pps/bitrate, payloads, perda por sequência no interior do fluxo, duplicatas, fora de ordem, jitter RFC 3550, atraso de encaminhamento casando SSRC/sequência entrada×saída do RTPengine, além de contadores NG `relayedpackets`, erros, sessões e `transcodedmedia`.
- **Sistema**: amostragem a 1 Hz em `/proc` (`system_sampler.py`) — CPU por CPU selecionada, frequência, load, context switches, processos, steal, iowait, memória disponível, swap, RSS/HWM, descritores, threads, rede `lo`, UDP SNMP (`InErrors`, `RcvbufErrors`, `SndbufErrors`), NG statistics.
- **RTPengine/NG**: logs, `list` pós-drenagem (`ng_calls_after_bye`), estatísticas finais, `transcoders` por cadeia PCMA↔G.729.
- **Identidade**: SHA-256 dos binários (OpenSIPS, RTPengine, SIPp, `compile-trunks.py`, libs privadas e fixtures), configuração compilada, versões, cenários e manifesto de arquivos por rodada.

## 8. Classificação PASS / DEGRADED / FAIL

- **FAIL**: erro de execução; sucesso SIP < 99,5%; erros de relay NG; perda RTP estimada na amostra completa (sem truncamento de captura); ausência de tráfego RTP em uma perna; queda de processo; drenagem com sessões residuais ou falha.
- **DEGRADED**: CAPS observado fora de ±5% do alvo; concorrência média abaixo de 90% do alvo; p99 INVITE→200 > 200 ms; demais critérios parciais documentados.
- **PASS**: todos os critérios anteriores atendidos.
- **Causa do limite**: separar `generator` (CPU do SIPp/gerador, sockets, portas, fixture), `sbc` (CPU do SBC, erros NG, falha SIP/RTP atribuível ao SBC, memória), `external_or_none` (rede, steal, créditos, captura, host). Saturação do SBC ≥ 95% é registrada como indicador de fronteira; a confirmação do limite exige falha no próximo patamar.
- Amostra RTP truncada por `-c`/drop de captura é registrada e não atribui perda ao SBC.

## 9. Critérios de conclusão da missão (seção 17)

1. Infraestrutura e scripts versionados e reproduzíveis por máquina/modo.
2. Inventário/baseline das três máquinas e backups antes de operação destrutiva; autorização explícita registrada para a reinstalação Lightsail (concluída em 2026-12-21).
3. Gerador qualificado (CAPS 10, concorrência, RTP real, CPU, sockets, perdas, drenagem) e primeiro limite registrado incluindo eventual limite do gerador.
4. Patamares progressivos executados com durações reais registradas; patamares oficiais com ≥ 5 min; limite com 10–15 min; sustentado ≥ 30 min; repetições nos patamares relevantes.
5. Evidências reais de SIP, RTP, CPU, memória, rede, NG e transcoding para cada patamar oficial.
6. Tabela consolidada por máquina/modo apenas com resultados homologados; 10 gráficos obrigatórios gerados exclusivamente com dados reais coletados.
7. Documentos obrigatórios completos (`MASTER_BENCHMARK_PLAN.md`, `BENCHMARK_STATUS.md`, `BENCHMARK_RESULTS.md`, `BENCHMARK_METHODOLOGY.md`, `BENCHMARK_INFRASTRUCTURE.md`, `BENCHMARK_LIMITS.md`, `BENCHMARK_COMPARISON.md`, `TEST_MATRIX.md`, `results/`).
8. Respostas aos 8 itens finais com evidência e limitações remanescentes declaradas; nenhuma homologação declarada sem dados reais.

## 10. Fases e marcos

| Fase | Conteúdo | Estado inicial |
| --- | --- | --- |
| F0 | Inventário, baseline e documentação das máquinas | Concluída: Ryzen, Hostinger e Lightsail inventariadas; Lightsail reinstalada limpa com backup |
| F1 | Executor, cenários, análise SIP/RTP/NG e qualificação funcional local | Qualificação local concluída nos 5 modos (ver `BENCHMARK_RESULTS.md`) |
| F2 | Qualificação do gerador (incluindo teste direto UAC→UAS) e limites do gerador | Parcial: c100/c500/c1000 PASS; c1500 FAIL por FD_SETSIZE; c2000 PASS com 3 shards |
| F3 | Descoberta progressiva Ryzen | Em andamento: Bridge c500–c2500 PASS e c3000 FAIL; G.711/G.729 c500 PASS; Standard/Luminor pendentes de inputs RC.2 |
| F4 | Patamares oficiais, repetições e sustentado Ryzen | Em andamento: Bridge c500 3/3 PASS, c1000 2/3 limpas, c2000 1 rep PASS; sustentado de 30 min executado mas inconclusivo por SIGSEGV do SIPp (retry em execução) |
| F5 | Hostinger: runtime/SIPp isolado, qualificação e campanha | Parcial: ambiente validado e smoke c20 PASS; campanha pendente |
| F6 | Lightsail: backup, autorização, reinstalação limpa e campanha | Reinstalação e smoke c20 PASS; campanha pendente |
| F7 | Consolidação, 10 gráficos, documentos finais e respostas | Pendente |
