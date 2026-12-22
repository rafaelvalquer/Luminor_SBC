# Limites e Restrições Conhecidas

> Documento vivo. Limites oficiais só serão declarados com evidência das rodadas completas; abaixo estão as restrições de infraestrutura/metodologia já observadas e os limites provisórios de qualificação.

## 1. Limites de infraestrutura

### Ryzen local (compartilhado)
- Máquina compartilhada com containers de outros projetos; possível interferência de CPU/RAM. Afinidade fixa SBC `16,18,20,22` e gerador em 12 núcleos físicos (`0,2,4,6,8,10,12,14,24,26,28,30`, UAC `0,2,4,6,8,10`, UAS `12,14,24,26,28,30`); baseline e contaminação registrados por rodada.
- Gerador SIPp com sharding (um processo UAC e um UAS por shard). O teto de descritores do SIPp (~1014 por processo, `FD_SETSIZE`) é o primeiro limite do gerador; com sharding ele passa a suportar c2000. Acima dele a falha será atribuída ao gerador, não ao SBC.
- **RC.2 nas VPS:** rodadas Standard/Luminor podem abortar na partida quando o health-check do módulo `rtpengine` do OpenSIPS pinga o socket RC.2 não utilizado (22231 no Standard, 22230 no Luminor) e o desabilita, seguido de falha ao criar instância b2b. Rodadas abortadas assim não têm `result.json` e são descartadas (ex.: Hostinger Standard c550). Mitigação pendente: iniciar as duas instâncias RC.2 ou configurar apenas o socket ativo.
- **Gerador SIPp / portas RTP:** a faixa `2*C+200` esgotava em janelas longas (“Could not bind port for RTP streaming after 800 tries”), derrubando CAPS e concorrência e sendo confundida com falha do SBC. O executor agora usa `4*C+4000` por shard (fallback para `2*C+200` se não couber em 65535), com IPs distintos por shard.
- **SIPp 3.7.3 (imagem):** causa raiz dos SIGSEGV no encerramento do thread RTP, corrigida upstream na v3.7.5 (#755 “rtpstream: Fix crash on rtp thread exit”), com também regressões do RTPCHECK (#798) e melhoria de encerramento (#788). O SIPp 3.7.9 foi compilado do tarball oficial (`sha256:764f4f06…`), binário `d903da29…`, versão `SIPp v3.7.9-TLS-SCTP-PCAP-SHA256`; a série 3.8.x não foi usada porque altera o formato do `-trace_stat` consumido pelo analisador. Após o upgrade, o SIGSEGV não foi mais observado. O `Failed to delete FD from epoll` é apenas WARNING do teardown e não define o código de saída; nas janelas longas da Lightsail o `rc=1` correlaciona com 1–3 chamadas falhas (de ~18 mil), registradas como DEGRADED com métricas SIP/RTP válidas.
- Volume Docker e host Windows podem adicionar jitter de agendamento; atraso RTP p99 de encaminhamento em bridge na qualificação foi ~0,112 ms, indicando ambiente adequado para baixa carga.

### Hostinger
- 4 vCPUs AMD EPYC 9355P sem SMT (`0-3`); SBC e gerador compartilham os 4 núcleos: **SBC `0,1` e gerador `2,3`** (UAC `2`, UAS `3`). Essa é a configuração dos resultados de 2026-12-21/22 e deve ser citada junto de qualquer número comparativo. Uma campanha com 4 vCPUs para o SBC exige gerador externo e ainda não foi validada.
- Código da campanha em `/tmp/luminor-cps10-src`; SIPp 3.7.9 em `/tmp/luminor-cps10-gen/sipp` (`d903da29…`); smoke c20 executado em namespace isolado (Bridge PASS, steal médio ~0,9%).
- `ulimit -n` soft 1024 (a ajustar via `prlimit`/shell no namespace, se permitido, sem alterar configuração persistente do host).
- Runtime disponível em `/tmp/luminor-25375d0-runtime` (hashes a verificar antes do uso); runtimes antigos em `/var/tmp` não devem ser usados sem verificação.

### AWS Lightsail
- 2 vCPUs / 939 MiB RAM / sem swap: inadequada para homologação comercial de alta capacidade; espera-se limite baixo por CPU/memória.
- Instância `luminor-sbc-lab` reinstalada limpa em 2026-12-21 com backup completo preservado fora da instância; SSH/DNS mantidos. Código em `/var/tmp/luminor-cps10/src`, execução em namespace via `sudo -n unshare -n`, saídas em `/var/tmp/luminor-cps10/runs`.
- Slice residual `system-luminor\x2dsbc\x2dmedia\x2drc2.slice` e unidades mascaradas (`opensips.service`, `rtpengine*.service`, `system-postgresql.slice`) após purge; arquivos antigos em `/var/tmp` ocupam disco (~2,9 GB livres). Preservados por segurança.
- Créditos burst/throttling sem telemetria (`AccessDeniedException`); conclusões de sustentabilidade na Lightsail ficam condicionadas a essa limitação.

## 2. Limites de metodologia

- Captura SIP/RTP em máquinas remotas: o runtime do SBC inclui um `libpcap.so.0.8` incompatível com o `tcpdump` do sistema; quando `LD_LIBRARY_PATH` do runtime é herdado pelo `tcpdump`, a captura falha (“failed to map segment from shared object”). O executor passou a remover `LD_LIBRARY_PATH` apenas nos processos de captura e a classificar como DEGRADED rodadas sem dados SIP/RTP verificáveis. As duas rodadas afetadas ficam preservadas como `w60-capture-failed` e não são usadas como evidência de capacidade.

- A campanha mede com CAPS contínuo fixo em 10; portanto a duração da chamada cresce linearmente com a concorrência (`D = concorrência/10`). Patamares altos exigem janelas longas (rampa + janela + drenagem). Qualquer redução de janela será registrada e o patamar não será tratado como homologado.
- A análise RTP usa amostra curta de PCAP na janela (1–2 s) para limitar volume; perda/jitter/atraso são representativos da janela, com validação adicional por contadores NG e logs do RTPengine. Truncamento de captura invalida a estimativa de perda da amostra.
- `voip_metrics` do NG (perda/jitter/RTT por RTCP) não teve amostras porque o SIPp não envia RTCP; jitter/perda RTP são calculados diretamente dos pacotes capturados.
- Latência de mídia é medida como atraso de encaminhamento entrada→saída do RTPengine no mesmo relógio local; não substitui latência de rede real entre hosts distintos.
- Fixtures G.729 são geradas com a biblioteca RC.2 privada fornecida no ambiente, sem armazenar segredos no Git.

## 3. Limites provisórios já verificados (qualificação)

| Modo | Limite de qualificação (não homologado) | Observações |
| --- | --- | --- |
| Bridge | ≥ 10 chamadas sustentadas em 15 s, PASS | CPU SBC 1,43% de 4 CPUs; gerador 1,16% |
| Pass-through G.711 | ≥ 5 chamadas em 12 s, PASS | CPU SBC 1,11%; gerador 1,00% |
| Pass-through G.729 | ≥ 5 chamadas em 12 s, PASS | CPU SBC 1,02%; gerador 0,98% |
| Standard RC.2 | ≥ 5 chamadas em 12 s, PASS | CPU SBC 1,93%; RTPengine 1,66%; transcoding 10 pernas |
| Luminor RC.2 | ≥ 5 chamadas em 12 s, PASS | CPU SBC 2,09%; RTPengine 1,73%; transcoding 10 pernas |

### Exploração de capacidade Ryzen Bridge (CAPS 10, janela 60 s; não homologa)

| Alvo | Chamadas criadas | Falhas | CAPS obs. | Conc. média | RTPengine (% de núcleo) | SIPp máx./processo | RTP perda fwd/rev | Classe | Causa |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| 500 | 1112 | 0 | 10,0 | 500,3 | 146,0 | 89,2 | 0/0 | PASS | SBC |
| 500 (G.711) | 1112 | 0 | 10,0 | 500,0 | 142,6 | 85,7 | 0/0 | PASS | SBC |
| 500 (G.729) | 1112 | 0 | 10,0 | 500,0 | 143,0 | 85,3 | 0/0 | PASS | SBC |
| 1000 | 1612 | 0 | 10,0 | 1000,3 | 274,8 | 89,3 | 0/0 | PASS | SBC |
| 2000 | 2612 | 0 | 10,017 | 2000,0 | 321,3 | 81,8 | 0/0 | PASS | SBC |
| 2500 | 3112 | 0 | 10,0 | 2500,0 | 351,6 | 56,9 | 0/0 | PASS | SBC |
| 3000 | 3612 | 3292 | 10,0 | 2928,8 | 384,1 | 65,39 | 4/3 (captura) | FAIL | Gerador+SBC (SBC a 99,4% das 4 CPUs) |

Esses valores são apenas smoke funcional; não representam capacidade. Os limites reais serão atualizados após a descoberta e os patamares oficiais.
