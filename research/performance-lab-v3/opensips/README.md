# P2.2 — Replay de alerta de stall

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
