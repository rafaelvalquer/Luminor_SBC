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

## Reancoragem do mesmo diálogo

O guest Debian repetiu PCMA, PCMU e G.729 e passou a sonda de reoferta PCMA na tabela 43. A tabela 44 ficou sem sessão e sem fluxo durante a sonda. A reoferta manteve o Call-ID e as tags NG, atualizou a versão SDP e trocou os sockets RTP e RTCP de uma perna. As respostas NG preservaram a sessão. O parceiro recebeu o RTP no endpoint novo com bytes, sequência, timestamp e SSRC verificados. O endpoint antigo permaneceu sem mídia.

| Fase | Evidência de encaminhamento |
| --- | --- |
| Kernel estável | 240→260 pacotes PT8 em cada uma das duas portas |
| Aprendizado após reoferta | 20 pacotes por perna e +40 no contador relayedpackets_user. Nenhum alvo na tabela e ambos os streams sem kernelização nos dois snapshots. |
| Kernel após reaprendizado | 520→540 pacotes PT8 nas duas portas negociadas após a reoferta |

O intervalo entre o início da reoferta e a leitura final da fase userspace foi de 0,523 s. Essa medida cobre o lote de verificação e não mede o tempo total até reoffload. SR/RR e SDES passaram com bytes exatos antes e após a reoferta. A exclusão encerrou a sessão e removeu os fluxos. A lista de regras do guest permaneceu idêntica.

Evidências em .work/p3-qemu-hybrid-20261226-001713/kernel-proof.ZBHjURyu. Os 77 hashes do manifesto conferiram. SHA-256 de guest/hybrid-reoffer/result.json 4731c7a72958eecf2f7aa9b8d27092e50835fc9eba88ac263ee20e5849329936. A prova isolada usa o daemon Debian 12.5.1.31 e QEMU TCG. Comparação de capacidade e política AUTO de produção continuam pendentes.

## Sessões simultâneas e exclusão seletiva

Sobre `f6623824`, o guest Debian 13 com kernel `6.12.122+deb13-amd64` e RTPengine/DKMS `12.5.1.31-1+deb13u1` passou com 16 diálogos simultâneos. O servidor Linux do Docker não respondeu. A execução usou uma raiz Debian descartável preparada em RAM no WSL2 com `debootstrap` e pacotes Debian oficiais. A primeira montagem falhou na configuração de pacotes porque o tmpfs bloqueou dispositivos da raiz temporária. A segunda montagem vinculou apenas `null`, `zero`, `random` e `urandom` durante a instalação num namespace de montagem privado. O launcher executou QEMU TCG sem NIC e o guest confirmou que apenas `lo` estava disponível.

| Fase | Tabela 43 | Tabela 44 | Pacotes RTP registrados em cada fluxo |
| --- | ---: | ---: | ---: |
| Aquecimento | 8 sessões, 16 fluxos RTP | 8 sessões, 16 fluxos RTP | 240 |
| Todas as sessões ativas | 8 sessões, 16 fluxos RTP | 8 sessões, 16 fluxos RTP | 260 |
| Após `DELETE` seletivo e retomada | 4 sessões, 8 fluxos RTP | 4 sessões, 8 fluxos RTP | 280 |
| Encerramento | 0 | 0 | Tabelas vazias |

O verificador comparou **8.640 pacotes RTP** e **96 pacotes RTCP** com os bytes enviados e o endereço de origem esperado. A sonda NG confirmou o isolamento de Call-IDs e a retirada dos fluxos das oito sessões removidas antes de retomar a mídia. Os dois daemons encerraram, as tabelas deixaram de existir e as regras do guest conferiram antes e depois. PCMA, PCMU, pass-through G.729 e a reoferta kernel → userspace → kernel também passaram na mesma inicialização. São 217 regressões gerais e três testes offline do diretório P3 aprovados.

Os 112 arquivos do guest conferiram com o manifesto em `E:/Luminor-SBC-evidence/P3-kernel-cohort.bTEque0k/kernel-proof.m9Uycjel`. SHA-256 de `manifest.sha256` `afedadbb375190c8851a22a401aa3f55d115447e2a781606aa476f228280b771` e de `guest/cohort/result.json` `52fe9301c4a48a6226f0a1b704e38010fe40bf46bbb33c38c12aa845e4ae4719f`. A prova mede a correção do encaminhamento, dos contadores e da drenagem em QEMU TCG. Capacidade e custo por pacote em kernel exigem execução nativa com gerador qualificado.

## Controle userspace/kernel e contadores de CPU

Sobre `ff20c142`, o guest Debian 13 sem NIC executou oito sessões PCMA por braço, com a mesma build do daemon. O controle usou `table=-1`, socket NG 22232 e portas RTP numa faixa própria. O braço kernel usou a tabela 43 no mesmo guest. Os dois braços entregaram 1.920 pacotes RTP cada com payload e origem verificados, zero erros e zero sessões residuais. Os contadores NG atribuíram todos os pacotes de cada braço exclusivamente ao caminho esperado. No braço kernel, os contadores por porta e o estado por perna também confirmaram o modo.

| Braço | Janela | Pacotes userspace/kernel | Ticks RTPengine | Ticks ocupados no guest | Ticks de softirq do guest |
| --- | ---: | ---: | ---: | ---: | ---: |
| Userspace | 3,115 s | 1.920 / 0 | 24 | 86 | 5 |
| Kernel | 3,003 s | 0 / 1.920 | 0 | 58 | 7 |

O coletor preservou os snapshots brutos com `SC_CLK_TCK=100`. O processo RTPengine armou os fluxos em kernel durante o aquecimento. A ausência de ticks do processo na janela medida tem resolução de 10 ms e coexistiu com 58 ticks ocupados no guest. A carga do gerador compartilhou o guest e está incluída nesses 58 ticks. Assim, o teste qualifica as fontes de contagem e os limites da janela. Os tempos TCG e a CPU total dessa montagem ficam fora da estimativa de capacidade e de ganho nativo.

A fila iniciou a execução após o QEMU anterior sair da bancada. PCMA, PCMU, pass-through G.729, reoferta e a coorte de 16 chamadas passaram no mesmo boot. O manifesto verificou 134 arquivos em `E:/Luminor-SBC-evidence/P3-kernel-cohort.hZaIaKx1/kernel-proof.KWwNmfKA`, com SHA-256 `a4f140c349893de67ca812a75833a33511b48bbe314146e46a74dbcc5ff61bdf`. O SHA-256 de `guest/cpu-control/result.json` é `70dd19ee8a93a4ebc908521c889f4f2090a2ce9767a143bfc3be106d97f43e27`. As 217 regressões gerais e os cinco testes P3 passaram.

## Repetição com o executor local versionado

Sobre `4ce263b4`, o executor montou uma raiz Debian descartável em RAM no WSL2 e iniciou QEMU sem NIC, após a saída da VM concorrente. O kernel `6.12.122+deb13-amd64` registrou `xt_RTPENGINE` 12.5.1.31. A prova encerrou com código zero e marcador PASS. O controle repetiu 1.920 pacotes PCMA por modo e registrou 21 ticks do processo no braço userspace e zero no braço kernel. Os ticks se referem ao guest emulado. A execução avulsa no namespace padrão retornou 2 antes de preparar a raiz.

O manifesto de 134 entradas em `E:/Luminor-SBC-evidence/P3-kernel-local.myNPom5i/kernel-proof.G2eWZtSh` conferiu com SHA-256 `77171c50b97b3c07f17fe3ba6418f6051304c5be5ab9a6c12ce16f21f073e5e2`. O manifesto de dez entradas das fontes conferiu com SHA-256 `5f6dbf5ae78b151ccbc6a0f3e9543bc81750bde9ea44cefd7e63fdb1b294ae2e`. Passaram 217 regressões gerais e cinco testes P3. [Executor](../kernel-forwarding/README.md#execução-local-sem-o-servidor-docker)

## Chamada SIP via OpenSIPS B2BUA

Sobre `d4d7e828`, o guest Debian 13 sem NIC executou OpenSIPS 3.6.10 e RTPengine Debian 12.5.1.31. Os 173 arquivos do manifesto do runtime OpenSIPS conferiram com o pacote P10. O perfil Bridge passou em `opensips -C`. O OpenSIPS negociou duas pernas com Call-IDs distintos e correlação recíproca. A sessão NG própria foi conciliada pelas duas portas RTP negociadas. Na primeira tentativa, a prova rejeitou incorretamente a identidade NG por exigir o Call-ID SIP de entrada. A correção preservou a exigência de uma única sessão e verificou a associação com os dois fluxos.

O fio entregou 520 pacotes PCMA e quatro RTCP íntegros. As portas RTP 30012 e 30046 da tabela 43 avançaram de 240 para 260 pacotes por fluxo. As consultas NG registraram ambas as direções em kernel e zero erros. A troca BYE/200 nas duas pernas deixou a lista NG e a tabela vazias. As regras nftables conferiram antes e depois de todas as fixtures no guest. A revisão independente levou aos controles de correlação, SDP e partida. Passaram 217 regressões gerais e sete testes P3, incluindo PT 8 explícito, redefinido e duplicado.

Os arquivos estão em `E:/Luminor-SBC-evidence/P3-kernel-local.6VEDrbcp/kernel-proof.xI0rBOvR`. O manifesto de 151 entradas tem SHA-256 `16d19e3f6ae60951533f61924ddf44ad976cd44c13d3f3fb1852cb667729f32b`. O SHA-256 de `guest/sip/result.json` é `1516cdbb4693ef7a9d4046ad1fe971652d6f8c91948bd90c6d66c6e485940d24`. A execução qualifica o caminho SIP e o encaminhamento em kernel. A medição de chamadas por núcleo requer CPU nativa e um gerador externo qualificado.

## Três codecs pelo OpenSIPS B2BUA

O guest Debian 13 com OpenSIPS B2BUA confirmou kernel forwarding PCMA, PCMU e G.729 em três diálogos executados em sequência. Foram 520 pacotes RTP e quatro RTCP íntegros por diálogo, contadores da tabela 43 de 240 para 260 por sentido, BYE/200 e zero sessões residuais. As regras nftables permaneceram iguais. A prova funcional em QEMU TCG não cobre tráfego misto simultâneo nem capacidade nativa.

A raiz Debian veio da imagem P3 local já verificada. O guest encerrou com código zero e 169 arquivos passaram no manifesto. O host preservou o Khomp ativo. Passaram oito testes offline P3. [Resultado e hashes](../results/p3-kernel-sip-three-codecs.json)

## Tráfego misto simultâneo com BYE seletivo

PCMA, PCMU e G.729 passaram simultaneamente pelo OpenSIPS B2BUA e pela tabela 43 de kernel no guest Debian 13. O teste verificou 1.640 pacotes RTP e 20 RTCP. Após o BYE seletivo de PCMA, PCMU e G.729 passaram de 260 para 280 pacotes por perna no kernel. As regras nftables permaneceram iguais e a drenagem final deixou zero sessões. Capacidade nativa e CPU por chamada continuam pendentes.

Os 194 arquivos de evidência passaram na verificação do manifesto. Os oito testes offline P3 passaram. [Evidência](../results/p3-kernel-sip-mixed-codecs.json)
