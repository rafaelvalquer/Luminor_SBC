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
