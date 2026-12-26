# P3 · Kernel forwarding no guest Debian 13

O guest Debian 13 inicializou sob QEMU 10.0.13 TCG em Docker local, sem adaptador de rede e com loopback como única interface. O kernel `6.12.122+deb13-amd64` carregou `xt_RTPENGINE` 12.5.1.31. O daemon e o DKMS vieram dos pacotes Debian `12.5.1.31-1+deb13u1`. Os dois daemons usaram o mesmo binário, instâncias NG distintas e as tabelas de kernel 43 e 44. As regras foram limitadas às duas faixas RTP internas e conferiram no início e no fim.

| Tabela | Portas RTP locais | PCMA registrado pelo kernel em cada fluxo |
| --- | --- | ---: |
| 43 | 30084, 30092 | 240 |
| 44 | 30108, 30188 | 240, depois 260 |

Foram comparados byte a byte 960 pacotes PCMA durante as duas sessões simultâneas. A ordem, sequência e SSRC conferiram. Ao remover a sessão da tabela 43, sua lista de fluxos ficou vazia. A tabela 44 encaminhou mais 20 pacotes por sentido, contabilizados no kernel. Ambos os sockets NG ficaram sem sessões e as listas de fluxos esvaziaram no teardown. Os dois daemons terminaram de forma limpa e suas tabelas deixaram de existir.

O console do guest emitiu LUMINOR_KERNEL_PROOF=PASS e QEMU retornou zero. Os 26 arquivos conferiram com o manifesto. A imagem local tem ID `sha256:a2f60057d61759e3ec45151f05d1a0202bf9fb09966f0d992b5e5abde532b9b9`. O arquivo kernel-flow.json tem SHA-256 `1e3fed3c80f95a9b8f530663540c4ecd3568c30be9ee1963a2166c133ce7876a`. Os logs e contadores brutos estão em `.work/p3-qemu-guest-20261225-232412/kernel-proof.rIPC919L`.

Este ensaio valida funcionalidade e isolamento de tabelas em loopback. A relação entre CPU e capacidade em kernel depende de uma bancada nativa com gerador e interface qualificados.

## PCMU, G.729 e RTCP

A prova ampliada retornou PASS para PCMA, PCMU (PT0) e pass-through G.729 (PT18). Por codec adicional, foram verificadas duas sessões simultâneas e os quatro fluxos RTP entregaram 260 pacotes íntegros cada. A sessão sobrevivente entregou mais 20 em cada sentido. Os contadores do módulo acompanharam os dois incrementos. O ensaio G.729 usou a fixture sintética da qualificação anterior, empacotada a 20 ms e conferida por SHA-256. A prova compara o transporte de bytes e cobre a sessão inteira deste ensaio funcional.

Os controles RTCP SR e RR com SDES atravessaram as duas pernas com bytes idênticos. O egresso NG registrou dois compostos e 132 bytes por perna das duas instâncias. Na sobrevivente, o egresso acumulou quatro compostos e 264 bytes por perna. O ingresso NG registrou três e depois sete, sem erro indicado. A conferência usa os datagramas recebidos e o egresso esperado. O mecanismo que eleva os contadores de ingresso está em aberto.

Cada DELETE foi confirmado pelo NG. As pernas da sessão removida foram monitoradas durante o lote da sobrevivente, sem datagramas inesperados. As listas NG e as tabelas de fluxos ficaram vazias e as regras do guest conferiram antes e depois.

Os 58 arquivos da prova ampliada conferiram com o manifesto em `.work/p3-qemu-guest-20261225-233340/kernel-proof.Twi9zrws`. A imagem tem ID `sha256:3479be91ed91ca7a6ee08cd6332c58c0633cdda544b1125a161063c735ecaa6b`. Os SHA-256 dos resultados são `29ad524c816a901292743429933362e325d64fb32d5cb84a7a7f76d1dc472dfc` (PCMU) e `753873355ca209808aa50989460d78ef7f399bb167aa8cf2001eb6cf8f5b4366` (G.729).
