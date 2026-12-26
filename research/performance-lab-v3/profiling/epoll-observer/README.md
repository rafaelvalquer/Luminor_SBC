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
