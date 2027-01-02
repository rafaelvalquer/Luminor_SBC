# P8 · ABI e atividade RC.2 no SBC real

As bibliotecas Reference e Optimized conferiram nos manifestos locais e da Hostinger. Ambas declaram ELF64 x86-64, SONAME libbcg729.so.0, dependência libc.so.6, GLIBC_2.2.5 e os mesmos sete nomes de funções exportadas.

Canário de transcodificação PCMA ↔ G.729 a 64 chamadas e 10 CAPS, em namespace de rede próprio e com escopo de processos verificado. A Reference gerou o sinal G.729 nas duas rodadas. O mesmo RTPengine iniciou 2 pollers e 2 epolls e registrou a biblioteca escolhida em /proc/PID/maps. Cada modo teve 316/316 chamadas e zero sessões residuais.

| Modo | Biblioteca observada | Pacotes PCMA→G.729 no NG | Pacotes G.729→PCMA no NG | SIP p99 |
| --- | --- | ---: | ---: | ---: |
| Standard | Reference d710246a… | 57.451 | 57.394 | 15,377 ms |
| Luminor | Optimized 0e681d98… | 57.429 | 57.514 | 16,342 ms |

Etapa de ABI e accounting em PASS. A captura independente de RTP foi desabilitada para este canário de ABI. Qualidade perceptual, PCMU, identidade por sessão no ambiente final e a matriz cruzada de eficiência continuam pendentes.

Os SHA-256 de result.json conferiram nos manifestos. Standard 52578ab2736f904f6888f48a189fd55d4c9beead3b61f9ee2923cf82f545057c. Luminor 5cc678279407c90511961fae268498223a0343ba0c63d8bfc0796b77fd2d69f0. Dados brutos em /tmp/luminor-codex-rc2.fRTuYX e cópia local em .work/hostinger-rc2-abi-20261225-222101.

## Coortes direcionais históricas da Hostinger

A auditoria recuperou 32 rodadas nativas do executor de 20/12, nos diretórios `hostinger-native-cohorts-dec20` e `hostinger-native-expanded-dec20` do worktree performance-rc2-stage. Cada patamar cruzou PCMA e PCMU, encoder e decoder G.729, Reference e Optimized. O SHA-256 de cada PCAP conferiu com piloto.json. A auditoria verificou os dois fluxos ativos de 200 pacotes por chamada, as verificações de tom e a drenagem NG. A coorte entregou quatro segundos de mídia.

| Coorte | Perfis | p99 SIP interno da entrada à saída | Resultado pelo gate histórico de 5 ms |
| ---: | ---: | ---: | --- |
| 10 | 8 | 1,391–1,964 ms | 8/8 PASS_EXPLORATORIO |
| 14 | 8 | 1,229–3,158 ms | 8/8 PASS_EXPLORATORIO |
| 15 | 8 | 16,071–36,103 ms | 8/8 FAIL_P99_INTERNO |
| 25 | 8 | 16,263–28,162 ms | 8/8 FAIL_P99_INTERNO |

O p99 dessa coorte é da sinalização, entre o INVITE aceito no ingresso e seu egresso. O ensaio em todos os patamares teve zero sessões NG residuais. O executor histórico usa OpenSIPS c6466285…, RTPengine bcd7265c… e SIPp 3.7.7. Os ensaios 3.0 atuais usam os binários 29f2d909… e 702e6f7f… com SIPp 3.7.9. A comparação direcional de custo de CPU e a qualificação com o runtime atual continuam pendentes. [Resultados direcionais e hashes](p8-coortes-hostinger.csv)

## Canário direcional do runtime 3.0 no Ryzen

O canário local com a Reference concluiu uma chamada de encoder PCMA para G.729. O PCAP registrou 200 pacotes PCMA no ingresso e 200 pacotes G.729 no egresso, 440 Hz em 20/20 janelas verificadas e zero descartes de captura. SIP INVITE→200 de 11,088 ms e zero sessões NG residuais. O executável SIPp local foi verificado pelo hash 172f9e32… e a biblioteca mapeada pelo hash d710246a…. SHA-256 de call.pcap 1e0b0e6b2224bf00a215cc830f7ea0869105c0037a6410ec1eb58f8148419673, conferido em piloto.json. Dados em .work/p8-direction-smoke-20261226-001810/PCMA-encoder-reference-c1. A prova autoriza avançar às oito coortes locais c10. A requalificação nativa da Hostinger permanece pendente.

## Coortes direcionais do runtime 3.0 no Ryzen

O reteste local completou 8/8 coortes e 80/80 chamadas. Cada coorte cruzou uma direção e uma biblioteca com dez chamadas, quatro segundos de áudio por chamada, 2.000 pacotes na entrada e 2.000 na saída ativa. Os oito PCAPs passaram em SHA-256, sem descarte do tcpdump. Todos os ciclos NG foram encerrados e as bibliotecas mapeadas conferiram com Reference e Optimized. O p99 SIP interno ficou entre 1,446 e 1,941 ms.

| Codec e sentido | Reference p99 SIP interno ms | Optimized p99 SIP interno ms |
| --- | ---: | ---: |
| PCMA encoder | 1,836 | 1,673 |
| PCMA decoder | 1,801 | 1,870 |
| PCMU encoder | 1,920 | 1,941 |
| PCMU decoder | 1,626 | 1,446 |

A primeira série c10 parou porque a suíte arquivada deixou de incluir check-p7-media-call-correlation.py, importado pelo verificador de ciclos NG. A suíte recomposta vem do mesmo commit 2899e98d e tem SHA-256 c005735e8a5ec4a0ad701260be1936a522a166c5c916090524ddc1c18951bc09. A repetição completa foi feita em .work/p8-direction-cohorts-retry-20261226-002850. Há uma repetição por combinação e o custo de CPU variou entre 0,19 e 0,28 s por coorte. A série sustenta a prova direcional e a latência amostral. A comparação de eficiência precisa de repetições pareadas com janela sustentada. [Amostras e hashes](p8-coortes-ryzen.csv)

## Latência RTP nas capturas direcionais do Ryzen

O replay reconciliou 16.000 pares RTP por tupla SIP/NG, sequência e relógio
de mídia. O tempo registrado mede o intervalo entre a captura de ingresso e
a captura de egresso no SBC. Inclui a espera pelo processamento e pela
packetização. As duas variantes produziram o mesmo payload de egresso em
todas as trilhas verificadas.

| Direção | Reference p99 RTP (ms) | Optimized p99 RTP (ms) |
| --- | ---: | ---: |
| PCMA → G,729 | 51,43 | 20,04 |
| G,729 → PCMA | 20,09 | 20,18 |
| PCMU → G,729 | 53,49 | 54,05 |
| G,729 → PCMU | 22,84 | 62,90 |

Cada p99 usa a janela SIP original de dois segundos e uma coorte de dez chamadas. As caudas favoreceram variantes diferentes conforme a direção. A comparação de capacidade ainda depende de rodadas pareadas. [Evidência](./ryzen-rc2-directional-rtp-transit.json)
