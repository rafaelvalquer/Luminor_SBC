# Próxima ação

Nota: a matriz EXP-EPOLL-001 (10 cenários × 3 repetições: Controle 32/1, A 16/1, B 8/1, C 4/1, D 2/1, E 32/32, F 16/16, G 8/8, H 4/4, I 2/2) está concluída; evidências em `benchmarks/capacity-cps10/results/profiling/expoll001/` (README.md no diretório). A matriz `expoll-codex-matrix` segue em execução.

## Matriz em execução

Consulte o contêiner luminor-expoll-codex-matrix com docker logs e docker inspect. A saída durável está em benchmarks/capacity-cps10/results/profiling/expoll-codex-matrix. plan.json fixa a ordem. Cada rodada tem result.json, sampler.jsonl, capturas e manifest.sha256. Preserve os brutos no ambiente de teste.

Após o término, execute python research/performance-lab-v2/tools/analyze_epoll_matrix.py benchmarks/capacity-cps10/results/profiling/expoll-codex-matrix. Confira ordem, hashes, exclusões, ptime e cobertura de CPU. Se uma tentativa deixar só log, a opção --resume repete sem sobrescrever esse log. Se deixar artefato parcial ou topologia inválida, preserve esse diretório e investigue a causa antes de preparar nova tentativa.

Confirme os finalistas em blocos ABBA independentes. Aplique o perfil comparativo apenas após liberar a trava do Ryzen e use a mesma topologia e a mesma build. Conte syscalls:sys_enter_epoll_ctl quando o tracepoint estiver disponível. Compare callee/caller de ep_send_events, softirq, trocas de contexto, migrações, IPC e ciclos por pacote. Verifique os timestamps do perfil contra result.window. Não trate grupo de amostras como percentual de ganho de CPU.

## Dependências seguintes

- P2. Compare 1×4, 2×2 e 4×1 com OpenSIPS no mesmo orçamento. Reutilize seleção de set, compilador de trunks e a prova funcional de daemons RC.2. Qualifique as duas pernas e o teardown antes de medir escala.
- P3. O kernel da Hostinger está sem headers e sem módulo. Reproduza a prova funcional em VM Debian 13 isolada com módulo correspondente. A autorização para alterar um servidor compartilhado depende do responsável.
- P4. Reutilize os ensaios Ryzen de 4–12 cores em lab/luminor-performance-benchmark. A escala 16c/32t exige gerador externo qualificado para PCMA, com provas de integridade em ambas as direções.
- P5. Implemente componentes estruturais separadamente quando o gargalo restante justificar.
- P6. Depois de escolher o dataplane, compare original e vencedor com Standard e RC.2. Use o verificador de accounting RC.2 para PCMA e PCMU como qualificação, seguido pela matriz cruzada e testes de áudio.
