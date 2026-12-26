# P2.2 — Replay de alerta de stall

O modo opcional LAB_P2_PERF do executor Hostinger usa um perf local já disponível e um pacote do observador que inclua profile_opensips.py. O launcher cria namespaces privados de PID e rede e monta o procfs correspondente antes de executar a carga e o coletor. Após conferir o evento cpu-clock:u, agenda 52 s de coleta a partir do offset de 45 s da primeira amostra. O script revalida PID/start_ticks, usuário e hash do OpenSIPS ao iniciar e ao encerrar. O JSON registra a janela monotônica real, contagens por PID e limites da cobertura amostral. A interpretação requer alinhar a cobertura com o episódio do replay. O arquivo de dados contém amostras de pilha em userspace por DWARF e deve permanecer no diretório autorizado da rodada. A resolução de símbolos requer os ELFs de build ID idêntico. A rodada instrumentada serve para diagnóstico e pode introduzir overhead. [Perf record no Debian 13](https://manpages.debian.org/trixie/linux-perf/perf-record.1.en.html) · [Perf script](https://manpages.debian.org/trixie/linux-perf/perf-script.1.en.html)

O verificador analyze_identities.py interpreta o CSV de origens e a captura produzidos pela branch experimental research/luminor-sbc-performance-v3-p2-identities. Ele valida manifesto, ordem pelo tag da chamada e cobertura de INVITEs, e registra os buckets das offers no log inteiro. Chaves observadas podem ser reutilizadas no teardown e o relatório de buckets é agregado.

O executor run-recovery-abba.ps1 compara a incidência do stall em três blocos controle–recovery–recovery–controle. Ambos os braços usam transcoding Luminor, c350, 10 CAPS, janela de 60 s e uma origem. As cinco bibliotecas do recovery são verificadas e instaladas somente na cópia temporária da rodada. Analyze_recovery_abba.py recebe o diretório de saída, confere manifestos, parâmetros de carga, configuração e arquivos de captura, faz replay por identidade e registra a elegibilidade de cada bloco. O objetivo da série é diagnóstico. A estimativa de incidência com três blocos independentes precisa de intervalo de incerteza.

replay_stall.py usa a biblioteca padrão do Python e lê o sampler.jsonl e os
CSVs de UAC de uma rodada já encerrada. Os valores de PID e start_ticks vêm
do executor que iniciou os processos. Passe a identidade exata do RTPengine e
um par identificado por CSV de SIPp. Repita --uac quando houver shards.
O relatório usa tempos relativos e contadores agregados. A análise conserva
os arquivos brutos, consulta somente artefatos locais e filtra a telemetria
das identidades selecionadas.

~~~powershell
$p = 'D:/Projetos/Luminor_SBC/benchmarks/capacity-cps10/results/hostinger/luminor/c350/w1800-r1'
python research/performance-lab-v3/opensips/replay_stall.py --sampler "$p/sampler.jsonl" --uac "370959:131486096=$p/uac.csv" --rtpengine 370923:131485825
~~~

O relógio monotônico do sampler define as janelas. CurrentTime, emitido pelo
SIPp como timestamp Unix ao final do campo, fornece a leitura mais recente do
CSV para cada amostra do sampler. O replay exige relógios de parede comparáveis
na mesma máquina e mantém limite para o desvio observado entre o monotônico e o
relógio de parede. Um CSV de outro host exige evidência prévia de comparabilidade
dos relógios. O sampler deve ter sido configurado com a porta NG da instância
de RTPengine indicada. A proveniência do CSV e da porta NG vem do executor.

O alerta padrão exige 15 s contíguos e pelo menos 20 tentativas novas enquanto
SuccessfulCall(C), sessionsown e managedsessions permanecem iguais. Mudança
de identidade, NG indisponível, contadores ausentes, retrocesso ou hiato maior
do que 3 s interrompem a janela. O limite padrão de desvio do relógio é 0,25 s.
Cada evento guarda o instante de alerta, o último instante observado, a
contagem de tentativas e a circunstância de fim. O diagnóstico considera
chamadas inteiramente concluídas e o estado agregado do NG. Eventos que ocorrem
entre duas amostras ou progresso parcial do SIP exigem análise de SIP/NG por
etapa para atribuir a causa.

- STALL_SUSPECT indica episódio compatível com a regra.
- NO_STALL_OBSERVED indica ausência de episódio dentro da cobertura elegível.
- INSUFFICIENT_EVIDENCE indica cobertura ou atividade aquém dos limiares.
- INPUT_ERROR indica falha ao ler ou validar as séries.

Os dois primeiros estados retornam código 0 após concluir o replay. Os demais
retornam código 2. Esses estados servem para investigação do ensaio, com a
homologação e qualquer ação operacional decididas a partir das demais
evidências.

## Verificação offline

~~~powershell
python research/performance-lab-v3/opensips/test_replay_stall.py
~~~

As fixtures cobrem alerta e recuperação, progresso normal, ociosidade, surtos
curtos, identidade de PID trocada, NG ausente e desvios dos relógios. A série
original Luminor c350 apresentou um alerta com 351 sessões NG, registrado a 70 s
do início da coleta. A série Standard c350 teve cobertura elegível e ficou sem
alerta. As duas continuam com seus vereditos originais FAIL e DEGRADED.

## Coleta passiva de tarefas

Quando o executor P2 autorizar uma coleta na bancada Linux, passe os
PID:start_ticks dos próprios processos OpenSIPS. Repita --opensips para incluir
os workers iniciados pelo ensaio. O coletor deve executar sob o mesmo UID
efetivo do OpenSIPS, dentro do namespace de PIDs em que os pares foram
registrados. Use um arquivo novo a cada captura.

~~~bash
timeout 5s python3 -B research/performance-lab-v3/opensips/collect_threads.py \
    --opensips "$OPENSIPS_PID:$OPENSIPS_START_TICKS" > "$NEW_THREAD_EVIDENCE"
~~~

collect_threads.py ancora os diretórios de processos e tarefas com descritores
de arquivo e confere PID, start_ticks, nome do processo e UID antes de ler
wchan e stack. As tarefas também passam por uma conferência de grupo e
identidade após as leituras. Uma divergência da identidade do processo invalida
a captura inteira dele. Os resultados registram o relógio monotônico e a
duração da coleta, ticks de CPU, estado, CPUs permitidas e trocas de contexto.
wchan e stack usam nomes de símbolos sanitizados. Se o kernel negar acesso ou
não fornecer esses campos, o resultado indica o motivo da indisponibilidade.

O coletor usa leitura passiva de procfs, sem anexar depuradores e sem sinais aos
processos do ensaio. O código de saída 0 indica que as identidades dos processos
foram verificadas. Consulte o estado de cada tarefa e de cada campo para saber
a cobertura. Código 1 indica processo rejeitado ou indisponível. Código 2
indica erro de CLI ou indisponibilidade do procfs. O timeout do comando acima
limita apenas o coletor.

As fixtures com procfs artificial cobrem PID e TID reciclados durante a leitura,
UID e grupo estrangeiros, indisponibilidade e sanitização dos símbolos.

~~~powershell
python -B research/performance-lab-v3/opensips/test_collect_threads.py
~~~

## Programar capturas junto a um ensaio

watch_threads.py acompanha samplers append-only no Linux. A automação que
orquestra a rodada deve registrar MONO_ANCHOR em segundos com time.monotonic()
no mesmo ambiente do sampler, usando o evento de referência definido para a
rodada. Passe a identidade da raiz OpenSIPS lançada por esse executor e use um
caminho novo para sampler e saída. Os offsets abaixo são relativos à âncora.
O watcher executa sob o mesmo UID efetivo e namespace de PIDs da engine.

~~~bash
python3 -B research/performance-lab-v3/opensips/watch_threads.py \
    --sampler "$RUN_DIR/sampler.jsonl" --out "$RUN_DIR/threads.jsonl" \
    --opensips-root "$OPENSIPS_PID:$OPENSIPS_START_TICKS" \
    --anchor-mono "$MONO_ANCHOR" --at 30 --at 45 --at 60
~~~

A ferramenta espera a última linha completa com ts_mono dentro da janela de
cada offset. A janela padrão tem 2 s de tolerância e se encerra sem captura
quando a telemetria válida chega tarde. Os limites são 12 offsets no intervalo
de 0 a 1800 s, com janelas disjuntas. A fonte precisa registrar
process_scope=pid_start_ticks_tree_session. A raiz e cada processo selecionado
precisam pertencer à mesma identidade scope_root_pid:scope_root_start_ticks
indicada pelo executor. A checagem em procfs ocorre antes da coleta e a raiz
é conferida novamente antes de publicar o snapshot.

A saída JSONL tem uma linha sanitizada por offset, com a hora relativa da
amostra e a coleta ou o motivo de indisponibilidade. Processos e campos
indisponíveis no snapshot têm seus próprios estados. Uma substituição, redução
ou inversão de relógio no arquivo de entrada termina o acompanhamento. Código
0 indica que cada janela gerou snapshot, 1 indica janela indisponível e 2
indica erro de entrada ou de gravação. Este watcher apenas lê o sampler e o
procfs. As janelas disparadas e a coleta de tarefas são independentes do
veredito de desempenho.

~~~powershell
python -B research/performance-lab-v3/opensips/test_watch_threads.py
~~~
