# P8 · ABI e atividade RC.2 no SBC real

As bibliotecas Reference e Optimized conferiram nos manifestos locais e da Hostinger. Ambas declaram ELF64 x86-64, SONAME libbcg729.so.0, dependência libc.so.6, GLIBC_2.2.5 e os mesmos sete nomes de funções exportadas.

Canário de transcodificação PCMA ↔ G.729 a 64 chamadas e 10 CAPS, em namespace de rede próprio e com escopo de processos verificado. A Reference gerou o sinal G.729 nas duas rodadas. O mesmo RTPengine iniciou 2 pollers e 2 epolls e registrou a biblioteca escolhida em /proc/PID/maps. Cada modo teve 316/316 chamadas e zero sessões residuais.

| Modo | Biblioteca observada | Pacotes PCMA→G.729 no NG | Pacotes G.729→PCMA no NG | SIP p99 |
| --- | --- | ---: | ---: | ---: |
| Standard | Reference d710246a… | 57.451 | 57.394 | 15,377 ms |
| Luminor | Optimized 0e681d98… | 57.429 | 57.514 | 16,342 ms |

Etapa de ABI e accounting em PASS. A captura independente de RTP foi desabilitada para este canário de ABI. Qualidade perceptual, PCMU, identidade por sessão no ambiente final e a matriz cruzada de eficiência continuam pendentes.

Os SHA-256 de result.json conferiram nos manifestos. Standard 52578ab2736f904f6888f48a189fd55d4c9beead3b61f9ee2923cf82f545057c. Luminor 5cc678279407c90511961fae268498223a0343ba0c63d8bfc0796b77fd2d69f0. Dados brutos em /tmp/luminor-codex-rc2.fRTuYX e cópia local em .work/hostinger-rc2-abi-20261225-222101.
