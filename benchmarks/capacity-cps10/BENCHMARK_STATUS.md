# Status da Campanha CAPS 10

**Data de referência:** 2026-12-21  
**Branch:** `benchmark/capacity-cps10` (base `origin/main` `55daf2c`)  
**Estado geral:** em andamento — qualificação funcional local concluída; campanhas oficiais e Hostinger pendentes; Lightsail bloqueada por autorização.

## 1. Concluído

- Leitura dos documentos e skills aplicáveis (`sip-load-testing`, `aws-lab-operations`).
- Inventário inicial das três máquinas (Ryzen, Hostinger, Lightsail) e baselines registrados em `BENCHMARK_INFRASTRUCTURE.md`.
- Executor de rodada (`generator/experiment.py`), cenários/fixtures, análise SIP, análise RTP em amostra, amostragem de sistema, cliente NG e sumarizador.
- Qualificação funcional local nos cinco modos (Bridge, pass-through G.711, pass-through G.729, Standard RC.2, Luminor Engine RC.2), com CAPS efetivo 10, RTP real nos quatro sentidos, zero perda, transcoding confirmado no NG e drenagem limpa. Evidências em `results/qualification/`.
- Primeira consolidação em `results/summary.csv`/`summary.json` (5 rodadas de qualificação, 5 PASS).

## 2. Em andamento / próximos passos

1. Qualificação do gerador em concorrência crescente e teste direto UAC→UAS para estabelecer o teto do gerador.
2. Campanha Ryzen: descoberta progressiva (janela curta), depois patamares oficiais (≥ 5 min; 10–15 min perto do limite; 3 repetições; ≥ 30 min no limite estável) para os 5 modos.
3. Hostinger: empacotar SIPp 3.7.3 + bibliotecas para Debian 13, validar runtime `/tmp/luminor-25375d0-runtime` e RC.2 em namespace isolado, executar qualificação e campanha.
4. Lightsail: preparar plano de backup e remoção/reinstalação, solicitar autorização explícita; somente então executar.
5. Gerar 10 gráficos obrigatórios com dados reais, preencher resultados oficiais, comparação, limites, matriz e respostas finais.

## 3. Bloqueios e pendências

- **BLOCKED — Lightsail:** reinstalação limpa/remoção de instalação existente exige backup completo e autorização explícita do usuário. Nenhuma operação destrutiva foi feita.
- **Limitação conhecida — créditos AWS Lightsail:** `AccessDeniedException` impede telemetria de créditos/throttling; registrar como limitação se persistir.
- **Pendente — confirmação de bundle oficial:** artefatos locais encontrados são de commits antigos (`8aad674`/`4d09`); origem `main` está em `55daf2c`. Confirmar com o responsável qual artefato usar na reinstalação Lightsail/Hostinger (ou usar runtime verificado local para bancada sem instalar pacotes).
- **Risco — Ryzen compartilhado:** containers de outros projetos podem consumir CPU/RAM; monitorar baseline e contaminação por rodada.
- **Dependência — Hostinger:** sem `sipp` nativo e sem quatro bibliotecas; empacotar do container Debian 13 antes da campanha.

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
