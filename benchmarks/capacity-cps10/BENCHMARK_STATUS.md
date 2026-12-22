# Status da Campanha CAPS 10

**Data de referência:** 2026-12-21  
**Branch:** `benchmark/capacity-cps10` (base `origin/main` `55daf2c`; HEAD `29b9801` publicado)  
**Estado geral:** em andamento — qualificação funcional concluída nas três máquinas (smoke c20 em Hostinger/Lightsail); exploração de capacidade Ryzen em curso (c500/c1000 PASS, c2000 em execução); patamares oficiais, repetições e gráficos pendentes.

## 1. Concluído

- Leitura dos documentos e skills aplicáveis (`sip-load-testing`, `aws-lab-operations`).
- Inventário inicial das três máquinas (Ryzen, Hostinger, Lightsail) e baselines registrados em `BENCHMARK_INFRASTRUCTURE.md`.
- Executor de rodada (`generator/experiment.py`), cenários/fixtures, análise SIP, análise RTP em amostra, amostragem de sistema, cliente NG e sumarizador.
- Qualificação funcional local nos cinco modos (Bridge, pass-through G.711, pass-through G.729, Standard RC.2, Luminor Engine RC.2), com CAPS efetivo 10, RTP real nos quatro sentidos, zero perda, transcoding confirmado no NG e drenagem limpa. Evidências em `results/qualification/`.
- Qualificação do gerador UAC→UAS direto: c100, c500 e c1000 PASS; c1500 FAIL por `FD_SETSIZE` (~1014 descritores/processo); c2000 PASS com sharding de 3 shards.
- Sharding do gerador implementado e validado em rodada real com SBC (c300, 2 shards, concorrência exata, RTP casado).
- SIPp: causa raiz dos SIGSEGV no teardown identificada no upstream (correção de crash do thread RTP na v3.7.5, #755, além de regressões do RTPCHECK #798 e melhoria de encerramento #788). SIPp 3.7.9 compilado do tarball oficial (`764f4f06…`, binário `d903da29…`) e validado em teste direto c100 e com SBC c50 (PASS, sem avisos de mídia).
- Reinstalação limpa da Lightsail executada com backup completo preservado localmente; SSH/DNS mantidos; runtime e bundle frescos em `/var/tmp/luminor-cps10`.
- Código da campanha sincronizado e validado (`py_compile`) em Hostinger e Lightsail.
- Smoke Bridge c20 PASS em Hostinger (steal ~0,9%) e Lightsail (steal 0%); exploração curta reexecutada com captura válida: Hostinger c100 PASS (steal 3,0%) e Lightsail c50 PASS (steal 1,276%).
- Exploração de capacidade Ryzen: Bridge c500–c2500 PASS (RTPengine 146%→351,6% de um núcleo); c3000 FAIL com SBC a 99,4% das 4 CPUs e timeouts SIP. Joelho observado entre 2500 (PASS, 88,6% das 4 CPUs) e 3000 (FAIL). Pass-through G.711 e G.729 a c500 PASS (RTPengine ~142,6%/143,0%, RTP sem perda).
- Primeiros patamares oficiais Ryzen Bridge (janela 300 s): c500 com 3/3 PASS; c1000 com 2/3 PASS limpas, 1 SIGSEGV do gerador no teardown e 1 stall do OpenSIPS sob carga do host; c2000 com 1/1 PASS; c2500 com 1/1 PASS com o SBC a 97,5% das 4 CPUs (joelho confirmado entre 2500 e 3000).
- Escada VPS (Bridge, 60 s): Hostinger c100/c250/c500 PASS; Lightsail c50/c75/c100/c150 PASS, CAPS 10 e RTP sem perda.
- Sustentado de 30 min (Bridge c500): r1 com janela completa mas SIPp com SIGSEGV no encerramento; r2 PASS (0 falhas, CAPS 10,0006, RTP sem perda, 38,5% das 4 CPUs).
- VPS em janelas de 5 min: Hostinger Bridge c2000 PASS (91,5% das 4 CPUs) e c2500 FAIL (99,7%, SIP 7/5532); Lightsail Bridge c500 PASS (73,2% das 2 CPUs) e c625 DEGRADED (90,9%).
- Nível C Hostinger: **3/3 repetições de 30 min PASS** em Bridge c2000 (86,1% médio das 4 vCPUs), Standard c100 (19,2%), Luminor c100 (18,3%) e Pass-through G.711 c500 (31,1% médio).

## 2. Em andamento / próximos passos

1. Concluir a escada exploratória Ryzen Bridge (c3000 em execução) e identificar o limite por modo.
2. Estender a exploração aos demais modos (pass-through G.711/G.729, Standard RC.2, Luminor RC.2) e executar os patamares oficiais (≥ 5 min; 10–15 min perto do limite; 3 repetições; ≥ 30 min no limite estável).
3. Hostinger: executar qualificação e campanha em namespace isolado, registrando steal.
4. Lightsail: executar qualificação e campanha em namespace isolado, com saída em `/var/tmp/luminor-cps10/runs` e cópia de resultados de volta.
5. Regenerar os 10 gráficos obrigatórios a cada novo dado real (gerados em `results/graphs/` com manifesto), preencher resultados oficiais, comparação, limites, matriz e respostas finais.

## 3. Bloqueios e pendências

- **Resolvido em 2026-12-21 — captura remota:** `LD_LIBRARY_PATH` do runtime carregava um `libpcap` incompatível no `tcpdump`; capturas de Hostinger/Lightsail falhavam. Executor corrigido para remover `LD_LIBRARY_PATH` só nos processos de captura; rodadas afetadas preservadas como `w60-capture-failed` e não usadas como capacidade.
- **Limitação conhecida — créditos AWS Lightsail:** `AccessDeniedException` impede telemetria de créditos/throttling; registrar como limitação se persistir.
- **Resolvido em 2026-12-22 — inputs RC.2:** o artefato interno `luminor-transcoding-engine-1.0.0-rc.2-linux-x86-64-internal.tar.gz` (SHA-256 `63792ebd...`) foi recuperado e extraído em diretório persistente fora do Git. As bibliotecas foram verificadas contra o `SHA256SUMS`/manifesto oficial: reference `d710246a...` e optimized `0e681d98...`. As bibliotecas privadas não são publicadas no GitHub.
- **Pendência operacional — Lightsail:** slice residual `system-luminor\x2dsbc\x2dmedia\x2drc2.slice` e unidades mascaradas após o purge; arquivos/runtime antigos em `/var/tmp` ocupam disco (~2,9 GB livres). Preservar por segurança e monitorar espaço.
- **Risco — Ryzen compartilhado:** containers de outros projetos podem consumir CPU/RAM; monitorar baseline e contaminação por rodada.
- **Escopo temporal:** a campanha completa (5 modos × 3 máquinas × repetições) não cabe no tempo disponível; priorizar rodadas reais faseadas e registrar honestamente o que não foi homologado.

## 4. Artefatos e referências

- Infraestrutura: `BENCHMARK_INFRASTRUCTURE.md`
- Plano: `MASTER_BENCHMARK_PLAN.md`
- Metodologia: `BENCHMARK_METHODOLOGY.md`
- Resultados: `BENCHMARK_RESULTS.md`
- Limites: `BENCHMARK_LIMITS.md`
- Comparação: `BENCHMARK_COMPARISON.md`
- Matriz: `TEST_MATRIX.md`
- Dados: `results/` (`summary.csv`, `summary.json`, `qualification/`)
- Referência histórica (não homologa a campanha atual): campanha anterior em `lab/performance/` e artefatos temporários locais.

## 5. Checkpoints

| Data | Checkpoint |
| --- | --- |
| 2026-12-21 | Estrutura da campanha, executor, análise SIP/RTP/sistema e qualificação local dos 5 modos concluídos; resultados publicados em `results/qualification/` e consolidados em `results/summary.*`. |
| 2026-12-21 | Gerador qualificado com sharding (c2000 local PASS; c1500 limitado por FD_SETSIZE sem sharding); código publicado em `f463952`. |
| 2026-12-21 | Lightsail reinstalada com backup, smokes c20 PASS em Hostinger/Lightsail, exploração Ryzen Bridge c500/c1000 PASS; evidências publicadas em `29b9801`. |
| 2026-12-22 | RC.2 recuperado e verificado nas três máquinas; escada Hostinger/Lightsail iniciada; tratamento de teardown do SIPp revisado (DEGRADED com causa `generator`, sem FAIL automático do SBC). |
