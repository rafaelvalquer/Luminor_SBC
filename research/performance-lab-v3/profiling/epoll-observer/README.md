# P1.2 · Resumo de epoll_wait por thread

O interpositor de diagnóstico acompanha apenas `epoll_wait` no novo processo iniciado pelo operador. Os argumentos, retorno, eventos e `errno` da chamada libc são preservados. O objeto resolve o símbolo com `RTLD_NEXT`, e o caminho ativo usa dois carimbos monotônicos e contadores por thread, sem lock ou escrita em disco por chamada. O registro de uma thread pode alocar TLS na libc uma única vez. O interpositor não precisa de root, instalação, módulo de kernel ou acesso a outros processos.

Compile e execute o teste autônomo em Linux amd64 com libc glibc, compilador C, Bash e Python 3.

```bash
bash ./test_epoll_observer.sh
```

O teste cria epoll e eventfds privados e verifica lote cheio e parcial, timeout, EINVAL, EBADF, EINTR e preservação de `errno`. Cobre cancelamento, exclusão do worker ainda ativo no encerramento, exclusão do processo filho criado por fork e espera chamada por destrutor TLS após a publicação do slot. Também verifica relatório novo restrito a 0600 e preservação de arquivo existente e de alvo de symlink.

Para diagnosticar uma instância própria descartável, use o caminho canônico do seu executável, inicialização com `--foreground` e um caminho absoluto ainda inexistente para o relatório. Aplique estas variáveis somente ao comando que inicia sua instância. O executável precisa resolver dinamicamente `epoll_wait`.

```bash
cc -std=c11 -O2 -Wall -Wextra -Werror -Wpedantic -shared -fPIC -pthread \
  epoll_observer.c -ldl -o epoll_observer.so
binary=$(realpath /lab/runtime/bin/rtpengine)
lib=$(realpath ./epoll_observer.so)
env LD_PRELOAD="$lib" LUMINOR_EPOLL_OBSERVER_EXE="$binary" \
  LUMINOR_EPOLL_OBSERVER_OUTPUT=/lab/evidence/p1-control-epoll.tsv \
  "$binary" <argumentos da instância de bancada>
```

Por thread, o TSV informa chamadas com eventos, vazias, erros e EINTR, total e pico de eventos, retornos que preencheram `maxevents`, tamanho solicitado mínimo/máximo e somado, tamanho inválido e tempo monotônico total e máximo. Os histogramas registram contagens em 1, 2, 3–4, 5–8, 9–16, 17–32, 33–64, 65–128 e acima de 128. O histograma de retornos cobre chamadas positivas. A linha final `end` informa quantas threads foram relatadas e quantas ficaram fora, inclusive acima dos 128 slots. Ausência de rodapé, omissão ou duração não medida precisa aparecer na análise.

O resumo é gravado no encerramento normal. Threads já encerradas publicam seus contadores. A thread que encerra o processo publica os próprios contadores. Uma thread ainda ativa pode ficar sem linha, e cancelamento, `_exit`, SIGKILL ou crash podem interromper a evidência. O arquivo nunca é sobrescrito. O relatório agrega todas as esperas por thread, incluindo epolls auxiliares. O interpositor não alcança `epoll_pwait`, `epoll_pwait2` ou syscall direta.

A duração monotônica inclui espera, desescalonamento e retorno para userspace. Ela não representa CPU consumida. Os carimbos, atualizações de cache e registro de thread perturbam a medição e podem alterar a cauda. Use a instrumentação para diagnosticar distribuição de lotes e waits. Compare a sobrecarga com execuções pareadas do mesmo binário sem o interpositor antes de usar os números para interpretar desempenho.

## Verificação P1.2

Em 26/12/2026, no Linux WSL2 6.6.87.2 amd64 com GCC 14.2.0, glibc 2.41 e Python 3.12.15, o unitário passou com `TMPDIR=/dev/shm` e `PYTHONOPTIMIZE=1`. O verificador Python usa modo isolado para manter as asserções ativas. A revisão independente identificou que o rascunho permitia escrever depois de publicar o slot. O mesmo teste rejeitou o rascunho por divergência na contagem da thread que executa o destrutor tardio.

O ELF de bancada com SHA-256 `702e6f7fd98f1827bcea8fa7256316cd95bd05b7c9be1dbebc9282506a0356f8` importa `epoll_wait@GLIBC_2.3.2`. A revisão verificou o ciclo de vida do slot e o unitário cobriu retorno, errno, saída e isolamento de processo. Os gates de mídia e desempenho ficam pendentes até o canário no RTPengine com cobertura dos pollers, `omitted=0`, `dropped=0` e comparação da sobrecarga.

### Canário de controle NG

A segunda tentativa em namespace privado WSL2, com apenas loopback, passou 24 pings NG sem interpositor e 24 com interpositor. Ambos os daemons saíram com código 0. Os quatro TIDs de `poller` e o de `cpoller` coincidiram com a lista de threads do processo observado. O `cpoller` retornou 24 lotes de um evento, sempre com `maxevents=128`. Os pollers de mídia registraram zero retornos, como esperado para o canário sem RTP. Rodapé com cinco threads, `omitted=0` e `dropped=0`. Na primeira tentativa o controle ficou em 0/24 pings, com causa indeterminada. O resultado confirma o caminho NG e a emissão do relatório. Falta exercitar os pollers de mídia com RTP e comparar a sobrecarga.

Artefatos locais em `.work/p1-epoll-daemon-20261226-013636`. SHA-256 de `canary.json` é `1b8bf0fdc77e8ecd86952d89a9d83562442c83dda194367e57d204fb7c246002` e de `observed.tsv` é `f4fefe38c23eee33f5e8990419aae46efd748307207e433df6345ab826f475b7`.

### Canário PCMA bidirecional

No Debian local, o mesmo binário com quatro pollers encaminhou 160 pacotes PCMA por braço, 80 em cada direção, com bytes RTP completos e portas de origem verificados. Os dois braços encerraram o daemon com código zero e deixaram o namespace de PID sem processos filhos ou listener NG. As duas sessões sintéticas ainda estavam no inventário antes do encerramento do daemon.

O braço observado comprovou o carregamento da biblioteca em `/proc/<pid>/maps` e relatou os cinco TIDs esperados. Um dos quatro pollers devolveu 160 eventos em 83 chamadas positivas, com até dois eventos por retorno. Os outros três tiveram zero retornos. O cpoller teve 17 eventos. A contagem cobre a vida do daemon e pode agrupar notificações. A prova de integridade do RTP vem da comparação dos datagramas. A sobrecarga e a distribuição dos pollers sob carga exigem ensaio separado.

Em Linux com iproute2, GCC, Python com pidfd e suporte a namespaces de usuário, rode no diretório do repositório com um bundle e um diretório de saída ainda inexistente.

```bash
timeout 70 python3 -B research/performance-lab-v3/profiling/epoll-observer/verify_rtp_canary.py \
  --runtime /lab/runtime --out /lab/evidence/epoll-rtp
```

Os artefatos da rodada em `.work/p1-epoll-rtp-20261226-014232` têm SHA-256 `0363ed110dbf61b2d0dea007a331464314067cff58af9e3d8cecd5f8eee4bf46` (`result.json`) e `9d625ed2463cb41bed7de6521e8bad516ac99d348317d97b7b36ad0da8f4d7bc` (`observed.tsv`). O verificador rejeitou cópias alteradas com slot omitido, TID divergente e ausência de prontidão de mídia. As tentativas anteriores expuseram a visão incorreta de interfaces via `/sys` e o uso de um argumento ausente no cliente NG. Os dois problemas tiveram regressões adicionadas à suíte multi-instance.

## Sobrecarga com chamadas Bridge

O ensaio diagnóstico usa o mesmo RTPengine 12.5.1.31 com 32 pollers em um epoll, limite de 128 eventos por espera, 128 chamadas PCMA a 10 CAPS e janela de 30 s. Cada braço roda em namespace descartável. Use ordem controle → observado → observado → controle para estimar a variação entre braços e examinar a deriva dos controles. As CPUs de mídia, gerador e coleta seguem a reserva usada na campanha c1000.

Os gates incluem topologia e afinidade observadas, binários e configurações iguais, sucesso SIP, correlação dos BYEs e DELETEs por identidade, inventário NG vazio ao fim e três amostras RTP com captura íntegra e limites do Bridge. No braço observado, valide o hash da biblioteca, o mapeamento no daemon, a identidade do PID medido, todos os pollers presentes na topologia e a cobertura do encerramento. O epoll compartilhado concentra mídia e controle nos mesmos workers. O relatório integral do interpositor informa eventos por espera e por worker ao longo da vida do daemon. Os p99 de mídia e as métricas da janela sustentada vêm do benchmark. Tempo de processamento por lote, justiça entre sessões e espera por pacote exigem evidência adicional.

O diagnóstico estima CPU e p99 com a instrumentação. A magnitude deve ser analisada junto à variação dos controles. Uma rodada WSL2 continua exploratória. Após quantificar a perturbação, use o mesmo desenho para os tamanhos 16, 32, 64, 128 e 256 suportados pelo binário.

```bash
set -e
exec 9>>/dev/shm/luminor-epoll-abba.lock
flock -n 9
runner=research/performance-lab-v3/capacity/run_local_bridge_diagnostic.sh
export LUMINOR_P1_EPOLL_OBSERVER=/lab/observer/epoll_observer.so
export LUMINOR_P1_POLLER_SIZE=128
bash "$runner" /lab/runtime /lab/evidence/control-a bridge-no-stdin c128-epoll
bash "$runner" /lab/runtime /lab/evidence/observed-a observed-no-stdin c128-epoll
bash "$runner" /lab/runtime /lab/evidence/observed-b observed-no-stdin c128-epoll
bash "$runner" /lab/runtime /lab/evidence/control-b bridge-no-stdin c128-epoll
python3 -B research/performance-lab-v3/capacity/audit_epoll_observer_bridge.py /lab/evidence --size 128
```

### Primeiras janelas c128

No diretório `.work/wsl-p1-2-observer-c128-20261226-early`, o primeiro braço observado gerou o TSV, mas o executor falhou ao gravar o metadado de saída do daemon após reusar a variável para a análise RTP. O TSV parcial foi preservado com SHA-256 `f34a8324c23a5908e6192b1131cf9147f28c00d1c3a66099c1dbfab8a925fdfe`. A coleta do código de saída passou para o teardown.

Em `.work/wsl-p1-2-observer-c128-20261226-retry1`, os quatro braços concluíram 380/380 chamadas cada. O replay SIP e NG confirmou as 1.520 identidades, com ambas as transações BYE/200 e DELETE por sessão. Os braços observado B e controle B cobriram 18,995 s e 18,999 s, abaixo dos 19 s exigidos na janela de 20 s. O bloco ficou fora da comparação de CPU. A repetição usa janela de 30 s e preserva a exigência de 95% de cobertura.

### Janela de 30 s no Debian WSL2

Os quatro braços tiveram 29 s de cobertura de CPU na janela sustentada e concluíram 480/480 chamadas a 10 CAPS por rodada. O auditor cruzou 1.920 diálogos com as respectivas duas transações BYE/200 e o DELETE NG. As amostras independentes verificaram 225.170 pares PCMA, sem alteração de payload ou lacuna interna nas janelas dos SSRCs observados.

| Braço | CPU RTPengine (% de um núcleo) | p99 SIP (ms) | Maior p99 RTP interno (ms) |
| --- | ---: | ---: | ---: |
| Controle A | 27,828 | 14,803 | 0,102 |
| Observado A | 29,793 | 14,976 | 0,106 |
| Observado B | 28,552 | 15,037 | 0,058 |
| Controle B | 30,104 | 23,327 | 0,059 |

Os deltas de CPU foram +7,06% e −5,16%, com variação de +8,18% entre os controles. Os deltas de p99 RTP foram +0,004 ms e −0,001 ms. A coleta é funcional e a sobrecarga de CPU permanece inconclusiva. Use os contadores instrumentados para diagnóstico de lotes e mantenha a comparação de CPU em braços sem o observador.

Os TSVs tinham 32 TIDs cada, sem omissões ou descartes. Os braços observados registraram 615.209 e 615.245 eventos, com média de 1,054 evento por espera que retornou atividade. Os máximos foram 45 e 18 eventos, com dois retornos acima de 16 por braço e nenhum retorno cheio em 128. O total por worker variou entre 6.349 e 40.112 no braço A e entre 6.944 e 33.112 no B. A distribuição mede os workers, e a justiça entre sessões exige dados por fluxo.

A revisão independente levou à aplicação do preload no comando do RTPengine após `taskset`. O auditor vincula o relatório ao PID usado na amostragem e aos TIDs do snapshot, inclusive quando o observador registra a thread antes da renomeação para `poller`. Os controles negativos rejeitaram um PID estrangeiro e um pico de eventos acima do tamanho configurado, mesmo após recalcular os hashes.

O resultado está em `.work/wsl-p1-2-observer-c128-20261226-w30/overhead-audit.json`, SHA-256 `380213be77fcfa1c0490d6226f78752ad5bea32ecb3b7d0e3ed906705af02957`. A compactação de 27 PCAPs da P1.2 preservou os hashes e recuperou 173.658.112 bytes no destino durante a operação. O próximo canário usa tamanho 16 para medir quantas esperas preenchem o lote e validar o limite aplicado.

### Canário com limite de 16 eventos

O canário c128 no Debian WSL2 concluiu 480 chamadas e confirmou as 480 identidades SIP/NG e seus DELETEs, sem sessões residuais. A CPU do RTPengine foi de 30,003% de um núcleo, o p99 SIP foi 22,602 ms e o maior p99 RTP interno foi 0,067 ms. A auditoria verificou 56.458 pares PCMA nas três amostras, sem alteração de payload ou lacuna interna.

Os 32 pollers registraram 587.148 esperas e 615.235 eventos. O maior lote teve 16 eventos e duas esperas preencheram o limite. A medição confirma a aplicação do tamanho pelo daemon e exercita a condição de lote cheio. A comparação de eficiência entre tamanhos exige controles adicionais.

Os artefatos estão em `.work/wsl-p1-2-poller16-c128-20261226`. SHA-256 de `poller16-audit.json` `6059eda53cf6b95f2c86f4ab31a697bb79033cf7a89b9adca94378f6a79b44eb` e de `bridge/result.json` `36524a87b3b51292713ea578e89b5481255b7e7b21fe6089b1ff57bc87a287e9`. A compactação de nove PCAPs verificou os hashes e recuperou 354.099.200 bytes, registrada em `capture-storage-ntfs.json`.

### Triagem dos cinco tamanhos no c128

Os seis braços instrumentados passaram com 480/480 chamadas cada, 10 CAPS, 128 chamadas simultâneas e cobertura de CPU de pelo menos 28,997 s em 30 s. Os seis usaram o mesmo binário, a mesma configuração Bridge, a mesma biblioteca de observação e a mesma afinidade. A lista de bibliotecas mapeadas e os hashes das entradas também conferiram. O limite de lote foi a única diferença no comando do RTPengine.

| Limite de eventos | Maior lote observado | Retornos com lote cheio | CPU observada (% de um núcleo) | Maior p99 RTP interno (ms) |
| --- | ---: | ---: | ---: | ---: |
| 16 | 16 | 2 | 30,003 | 0,067 |
| 32 | 15 | 0 | 28,724 | 0,059 |
| 64 | 13 | 0 | 30,586 | 0,064 |
| 128 (dois braços) | 18–45 | 0 | 28,552–29,793 | 0,058–0,106 |
| 256 | 19 | 0 | 28,898 | 0,059 |

A auditoria correlacionou 2.880 encerramentos SIP e DELETEs NG, com zero sessões residuais, e verificou 337.662 pares PCMA sem divergência de payload ou lacuna interna nas amostras. Os histogramas do observador cobrem a vida do daemon. O lote de um evento predominou nas rodadas, e o limite de 16 foi alcançado duas vezes. Os valores de CPU são descritivos porque há uma observação por tamanho fora da referência de 128 e a sobrecarga do interpositor ainda varia entre pares.

Os resultados dos limites 64, 32 e 256 estão em `.work/wsl-p1-2-poller-matrix-20261226`, com SHA-256 dos respectivos relatórios `1fb23b952d7b209f9caf4ed8dcb9bb93bd07cce8a9899a1afe0daeee2027a714`, `b2909f59535aa2d524b48d53c0902704959c8b3a0d0b33c200eb44c045a81f4f` e `e81827742fd14880b11ee5fc129ef570f3cfdb9afefa6e6652bd1dc6ac93e389`.

A compactação NTFS dos nove PCAPs RTP da triagem preservou todos os hashes e recuperou 58.060.800 bytes. O recibo `capture-storage-ntfs.json` registrou 728.793.088 bytes livres no destino após a operação.

O perfil `c1000-epoll` testa a incidência de lotes cheios no c1000, começando pelo limite 16. O desenho usa os mesmos 32 pollers em um epoll, 10 CAPS, dois shards SIPp e 60 s de janela com três amostras RTP. O braço observado confirma o limite e os contadores. A latência e a CPU comparáveis exigem controles pareados sem o interpositor. Tempo de processamento por lote, espera por pacote, justiça entre sessões e saturação por worker seguem como medidas próprias.

Para uma rodada instrumentada do perfil c1000, passe `--calls 1000 --size 16 --single` a `capacity/audit_epoll_observer_bridge.py`. A opção `--stream-delays` de `regression-tests/audit_pcma_payload.py` resume o p95 de encaminhamento de cada SSRC dentro do shard e da direção. O relatório indica quantos SSRCs têm pelo menos 20 pares na amostra e apresenta a distribuição de p95 entre esses fluxos. Assim cada fluxo elegível tem peso igual no resumo, e trechos com poucos pares ficam identificados na cobertura. O resultado descreve a dispersão na janela observada.

### Limite de 16 eventos em c1000

O canário de 60 s manteve 1.000 chamadas PCMA a 10 CAPS e conferiu 1.652 diálogos com as duas transações BYE/200 e seus DELETEs NG. Ao final ficaram zero sessões. A CPU instrumentada do RTPengine foi de 212,237% de um núcleo e o p99 SIP foi 4,248 ms. O p99 RTP interno máximo foi 0,734 ms. Dois processos SIPp sinalizaram aviso interno de mídia. A captura independente verificou 433.344 pares de payload PCMA, sem alteração de bytes ou lacunas internas nas amostras.

Os 32 pollers reportaram 16.523.283 eventos e 10.201.819 esperas, com 33.056 lotes cheios e pico de 16 eventos. A amostra inclui toda a vida do daemon. O número de eventos por worker variou de 490.653 a 552.649. Nos três trechos RTP, 6.035 das 6.079 observações de SSRC por direção, shard e amostra tiveram pelo menos 20 pacotes pareados. O maior p95 de encaminhamento entre elas foi 1,461 ms.

A auditoria ficou em `.work/wsl-p1-2-poller16-c1000-20261226/observer-audit.json`, SHA-256 `a8e0ac23103f2d8a539a75b4c665a69eb3a92365a79a08aa7f3cc016e87b0ca4`. O SHA-256 de `bridge/result.json` é `e6c17b0f27952ca49ded52f73ddc7f4a1f1a36721aa6c421ccbe8fed6bcd9af4`. Os hashes dos três PCAPs foram preservados após compactação, que recuperou 143.560.704 bytes. O braço de limite 128 usa o mesmo perfil e serve para comparar o tamanho dos lotes de forma descritiva. Ganhos de CPU ou latência precisam de pareamento com a instrumentação desativada.

### Afinidade visível ao guest e caches do host

No Ryzen 9 5950X da bancada, a API Win32 `GetLogicalProcessorInformation` retornou dois domínios L3 de 32 MiB. Um abrange as CPUs lógicas 0–15 e o outro as CPUs 16–31, na numeração nativa do Windows. A sondagem `lscpu` no Debian WSL2 registrou 16 núcleos, 32 CPUs lógicas e um único identificador L3 compartilhado. [Estrutura Win32 usada na leitura](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-system_logical_processor_information)

A reserva separa SBC, SIPp e captura na topologia observada pelo Linux. A correspondência entre vCPUs e domínios de cache do host precisa ser demonstrada para atribuir efeitos de CCD, afinidade física ou SMT. Os artefatos `host-cpu-native-topology.json` e `guest-cpu-topology.json` estão na campanha c1000 de limite 128, com SHA-256 `fc2e5bad347a4f0c2b681f47d4169529d64016950478ba955d919400b89d3a2a` e `260cf3480514d452067813db7720967feff3597d52b1362fa30261aea0f4d369`.

### Comparação descritiva dos lotes de 16 e 128 em c1000

Os dois braços instrumentados usaram a mesma build, as mesmas bibliotecas, os mesmos parâmetros de tráfego e a mesma afinidade. O limite de lote foi a única diferença nos argumentos do RTPengine. Cada braço completou 1.652 chamadas e DELETEs NG com zero resíduos. A janela útil do sampler foi de 59 s em cada braço, com 5.899.129 e 5.899.624 pacotes encaminhados, respectivamente.

| Limite | Esperas com eventos | Eventos | Lotes cheios | Maior lote | CPU instrumentada (% de um núcleo) | Maior p99 RTP interno (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 16 | 10.201.805 | 16.523.283 | 33.056 | 16 | 212,237 | 0,734 |
| 128 | 11.491.270 | 16.523.670 | 2 | 128 | 228,966 | 0,379 |

No braço de 128, 398 esperas devolveram mais de 16 eventos e duas atingiram o limite. O replay verificou 440.320 pares PCMA nesse braço. Das 6.083 observações de SSRC por direção, shard e amostra, 6.038 tinham pelo menos 20 pares. O maior p95 de encaminhamento por SSRC foi 0,523 ms. Um processo SIPp emitiu aviso interno de mídia, e as capturas independentes verificaram bytes e continuidade na amostra. Os deltas entre braços instrumentados são descritivos.

O laudo do braço de 128 fica em `.work/wsl-p1-2-poller128-c1000-20261226/observer-audit.json`, SHA-256 `04d54d6c422d5ce2756aab099a37c3e46df51f4d2cbcba91f41c152f96ba3fb9`. O SHA-256 de `bridge/result.json` é `e67a2d0f2e99844f68ef02aebe124a419eb963bd166980515be426eb08168a20`. A compactação dos três PCAPs desse braço e de 12 PCAPs históricos de G preservou os hashes, recuperou 686.796.800 bytes e deixou 1.088.872.448 bytes livres em D:.

### Primeiro bloco ABBA sem o observador

A hipótese é que reduzir o limite de 128 para 16 altera o custo de CPU e a cauda de encaminhamento sob o mesmo tráfego. A ordem do primeiro bloco é 128 → 16 → 16 → 128. O perfil mantém 32 pollers em um epoll, 1.000 chamadas PCMA a 10 CAPS, uma janela de 60 s, as quatro CPUs lógicas do SBC e três trechos RTP. Os dois braços são controle do mesmo executável, com o observador desativado.

Cada rodada exige os gates do Bridge, cobertura do sampler, mesma proveniência de binários e bibliotecas, confirmação dos DELETEs por identidade e zero resíduos. O bloco inicial estima a diferença pareada de CPU e p99 e registra a variação entre os dois controles de 128. A confirmação de ganho segue o critério P1 de três blocos, redução média de pelo menos 5% e IC95% abaixo de zero. As rodadas WSL2 continuam diagnósticas.

O primeiro par, na ordem 128 → 16, concluiu 1.652 chamadas e DELETEs por braço a 10 CAPS, com zero resíduos. O replay conferiu 873.590 pares PCMA sem alteração de payload ou lacunas internas nas amostras.

| Limite | CPU RTPengine (% de um núcleo) | p99 SIP (ms) | Maior p99 RTP interno (ms) | Maior p95 por SSRC (ms) |
| --- | ---: | ---: | ---: | ---: |
| 128 | 231,323 | 2,433 | 0,780 | 0,587 |
| 16 | 222,932 | 3,315 | 0,692 | 0,715 |

O delta de CPU foi −3,63% no primeiro par. O auditor registrou `INCONCLUSIVE` com 1/2 pares elegíveis no bloco. O executor interrompeu a primeira tentativa de `size16-b` antes da carga, com 325.169.152 bytes livres no destino. O log está preservado em `attempt-size16-b-storage-20261226`, com SHA-256 `928ca13ddd6719d007d9bc41855cebac0bf83a49156045e4cb90f5a91f6a3d4b`.

Durante a interrupção, a prova funcional Bridge 4×1 usou a mesma trava da bancada e encerrou antes da retomada. A compactação de 100 PCAPs e logs de campanhas encerradas recuperou 394.928.128 bytes sem alterar os hashes. O recibo fica em `closed-evidence-ntfs.json` na campanha. A retomada verifica os hashes do primeiro par, mantém sua evidência e executa apenas os braços 16 → 128.

### Resultado do primeiro bloco sem observador

O terceiro braço passou na retomada. A checagem de espaço interrompeu a primeira tentativa do último controle antes da carga, com 383.070.208 bytes livres. O log arquivado em `attempt-size128-b-storage-20261226` tem SHA-256 `80ca42aea853339c2d55c336209d4a6f7e75e3dc265e4df5da7e32d5a01eb1e5`. A prova P4 com quatro diálogos iguais encerrou durante esse intervalo. A compactação de 25 arquivos de profiling recuperou 97.062.912 bytes sem mudança de hash. A sessão final executou somente o último controle após conferir os hashes dos três braços anteriores.

| Braço | CPU RTPengine (% de um núcleo) | p99 SIP (ms) | Maior p99 RTP interno (ms) | Maior p95 por SSRC (ms) |
| --- | ---: | ---: | ---: | ---: |
| 128 A | 231,323 | 2,433 | 0,780 | 0,587 |
| 16 A | 222,932 | 3,315 | 0,692 | 0,715 |
| 16 B | 193,441 | 4,191 | 1,772 | 2,362 |
| 128 B | 218,525 | 2,020 | 0,270 | 0,393 |

Os quatro braços passaram nos gates exploratórios com 6.608 chamadas e DELETEs confirmados por identidade, zero sessões residuais e 1.750.129 pares PCMA sem alteração de bytes ou lacuna interna nas amostras. O limite 16 mediu −3,63% de CPU no par A e −11,48% no B, média de −7,55%. Os controles variaram −5,53% entre si. Os deltas de p99 RTP foram −0,088 ms e +1,502 ms. As pausas para recuperar espaço e a execução funcional entre pares devem acompanhar a interpretação do bloco.

O auditor emitiu `PASS_EXPLORATORIO` para o bloco elegível. A confirmação permanece pendente de dois blocos adicionais em uma reserva de bancada que comporte as capturas. O limite 128 permanece como referência. O laudo `abba-audit-final.json` tem SHA-256 `dd3b58581fd27d23449b27923da75f1970005ec71811050deb59aa207b177eb2`.
