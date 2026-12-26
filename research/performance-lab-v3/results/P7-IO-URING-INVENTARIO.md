# P7 · Inventário do io_uring

readelf confirmou liburing.so.2 na lista NEEDED do RTPengine de controle atual (SHA-256 702e6f7fd98f1827bcea8fa7256316cd95bd05b7c9be1dbebc9282506a0356f8). Também confirmou a dependência no candidato histórico sob .work/rtpengine-build/rtpengine-uring (SHA-256 5bf6abd6269c3eed3e6b66c0f054a6197a72d0581eaf5a691c51c98da2c17d25). O inventário atual permite testar epoll e io_uring com o mesmo binário.

O upstream mr12.5.1.31 separa a flag de ativação da opção de tamanho de buffer. Para qualificar o caminho, o executor exige argv de ativação e descritores de io_uring no processo. A biblioteca ELF vinculada é evidência de build. O caminho efetivo depende da verificação de runtime. [RTPengine auxlib.c](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/lib/auxlib.c#L192)

Os comparativos integrados antigos ignoraram as flags e permanecem INVALIDATED. A prova funcional da ativação precede uma campanha de eficiência. O teste deve manter as políticas de segurança do ambiente.

## Qualificação nativa

Canário Bridge c64 em /tmp/luminor-codex-v3.qJBhHv, com o mesmo binário 702e6f7f e o executor 5bdf3376. O processo recebeu --io-uring e --io-uring-buffers=512, apresentou rings em /proc na partida e na janela sustentada e zero epolls de mídia. A configuração foi verificada. O resultado PASS registrou 316/316 chamadas, p99 SIP 12,773 ms, zero sessões residuais e três amostras de RTP sem perda interna estimada ou descarte da captura.

A execução comprova ativação e funcionamento em pequena carga. A comparação de eficiência requer blocos pareados e controle de steal. SHA-256 do result.json b74963d11eb816edbf5e6de25696d5d1c017410c6954f0c7d831936a6dc91ffa. Brutos no diretório remoto e metadados em .work/hostinger-uring-20261225-215534.

Foram observados 16 descritores de ring e liburing.so.2 mapeada no processo. O kernel do host foi usado com a política existente, sem alteração de sysctl.
