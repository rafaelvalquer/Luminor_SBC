# UPSTREAM_ANALYSIS.md — O que o RTPengine do SBC já possui

Data: 2026-12-22
Fonte: clone raso de https://github.com/sipwise/rtpengine na tag `mr12.5.1.31`,
correspondente ao runtime do SBC (`Version: 12.5.1.31-1` em `/assets/bin/rtpengine`).
Runtime: `/assets/bin/rtpengine` (SHA-256 `702e6f7f…`) + `/assets/modules/rtpengine.so`.

## 1. io_uring já existe no upstream

- `daemon/main.c`: `uring_poller_loop`, selecionado por `rtpe_config.common.io_uring`;
  `lib/uring.c` implementa o poller com liburing.
- Opção de linha de comando em `lib/auxlib.c`: `--io-uring-buffers INT`
  (padrão 16384 quando 0).
- **Porém**: `readelf -d /assets/bin/rtpengine` não lista `liburing` entre as NEEDED →
  o binário do SBC foi compilado **sem** liburing; io_uring não está disponível como
  distribuído. Avaliá-lo exige recompilar o RTPengine com liburing.

Consequência: o candidato FP-E (io_uring) **não é uma otimização nova a implementar**;
é habilitar uma capacidade upstream e medir. Nenhuma inovação própria deve ser
reivindicada nesse item.

## 2. Kernel forwarding já existe no upstream

- `daemon/kernel.c`: `kernel_poller_loop` e integração com o módulo.
- `kernel-module/xt_RTPENGINE.c`: código completo do módulo de kernel nesta versão.
- Estado no ambiente: módulo não carregado; sem headers para compilá-lo nas máquinas
  usadas (WSL2 e Hostinger); carregar módulo em máquina compartilhada exige autorização.

Consequência para EXP-RTP-001: tecnicamente implementável (fonte disponível), bloqueado
por ambiente/autorização. O plano correto é compilar o módulo em ambiente isolado,
validar em VM própria e, só então, propor medição na Hostinger.

## 3. Implicações para os candidatos do plano

| Candidato | Situação real |
| --- | --- |
| FP-A (event loop) | Otimizável de fato; porém parte do ganho pode vir de habilitar o poller io_uring existente |
| FP-B (multisocket batching) | Otimizável; validar com o MultiSocket Benchmark |
| FP-C (session-aware multicore) | Otimizável; evidência própria: sharding por Call-ID |
| FP-D (memória/cache) | Otimizável; evidência própria: hot/cold, pools por worker |
| FP-E (io_uring) | Recompilar com liburing e medir; não é inovação |
| FP-F (kernel/híbrido) | Habilitar kernel forwarding; bloqueado por ambiente/autorização |

## 4. Próximos passos técnicos

1. Recompilar o RTPengine com liburing em container e comparar com o binário atual no SBC
   real (mesma versão mr12.5.1.31). **Atenção:** o runtime é Debian 13; compilar em
   bookworm produz binário incompatível (glibc 2.38+ exigida pelas libs do runtime e
   sonames divergentes - `libhiredis.so.0.14` vs `..so.1.1.0`, `libwebsockets.so.17` vs
   `..so.19`, `libavcodec.so.59` vs `..so.61`). O build deve usar a mesma base Debian 13
   do runtime.
2. Para o kernel module: obter headers correspondentes em ambiente isolado e compilar;
   carregar apenas em VM dedicada.
3. Só depois buscar otimizações além do que o upstream já oferece.
