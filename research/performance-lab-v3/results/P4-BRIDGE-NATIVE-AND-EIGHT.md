# P4 · Seleção nativa e orçamento de oito CPUs

## Seleção 2×2

O controle usa a seleção nativa do módulo RTPengine do OpenSIPS 3.6.
Os dois sockets recebem peso igual no mesmo set. No braço por trunk,
cada shard recebe um set com um socket. A definição de set é a mudança
entre os braços. Os dois mantêm 640 portas RTP/RTCP, CPUs 16, 18, 20 e 22,
quatro shards SIPp e 128 chamadas PCMA a 10 CAPS por 30 s. [Módulo RTPengine do OpenSIPS 3.6](https://docs.opensips.org/manual/3-6/modules/rtpengine/)

| Seletor | Shard 0 | Shard 1 | Shard 2 | Shard 3 |
| --- | --- | --- | --- | --- |
| Por trunk | 120 / 0 | 0 / 120 | 120 / 0 | 0 / 120 |
| Nativo | 60 / 60 | 60 / 60 | 60 / 60 | 60 / 60 |

Cada célula indica chamadas nas portas NG 22250 / 22251. As duas pernas,
o offer, o answer e o DELETE de cada chamada mantiveram a mesma instância.
A auditoria do seletor nativo exige mais de um socket usado em cada
shard. Cada braço concluiu 480/480 chamadas, confirmou 1.440 operações NG
e encerrou com os dois inventários vazios.

| Seletor | Sessões sustentadas por daemon | CPU RTPengine (% de um núcleo) | RSS SBC (MiB) | SIP p99 (ms) | RTP p99 máximo (ms) | Pares PCMA por diálogo |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Por trunk | 64–64 | 18,724 | 149,08 | 14,981 | 0,137 | 56.669 |
| Nativo | 62–66 | 24,000 | 144,55 | 14,797 | 0,056 | 56.457 |

A ordem por trunk → nativo foi fixa. A rodada verifica a distribuição e a
afinidade, sem atribuição causal dos deltas de CPU, memória ou latência.

Artefatos em `.work/wsl-p4-native-eight-first-20261226`.

| Braço | SHA-256 de result.json | SHA-256 do replay da seleção |
| --- | --- | --- |
| Por trunk | `dc0c81abff098a598624ec0749f884ebb30e5efb2859320748851454d186d916` | `bd451bc2771f1720c65b98fffb693072e3495d1d1c444c044bb5cef4b4f031c4` |
| Nativo | `e1f0e2a5c76b59f93b24617e3e38cb65fc2897cf4c94a305581ff55d0853fc52` | `11a8cc2d507115a882e3299cde363d9782155a93e4039fc2d33478ac67046965` |

## Orçamento de oito CPUs

Os braços reservam as vCPUs 4, 6, 8, 10, 16, 18, 20 e 22 do WSL2 para
o SBC. Usam oito shards PCMA e 16 processos SIPp nas vCPUs 24, 26, 28 e 30.
A coleta roda na vCPU 14. A configuração totaliza as mesmas 640 portas
32000–32639 em cada braço. A janela sustentada é de 30 s e o alvo é de
128 chamadas a 10 CAPS. A série usa reserva e gerador próprios. O
mapeamento das vCPUs para topologia física ainda exige prova.

Na primeira execução do 8×1, todas as 480 chamadas e os contadores NG
passaram. A segunda captura teve um SSRC com um pacote de ingresso sem
par. O único pacote desse SSRC ficou a 0,057 ms do fim do PCAP. A rodada
ficou `INVALID_MEASUREMENT` pelo gate de mídia e o replay preservou a
ocorrência em `ssrc-unmatched-diagnostic.json`.

| Braço | Resultado | Evidência |
| --- | --- | --- |
| 1×8 | `PASS` exploratório | 480/480 chamadas, 60 por shard, 128 sessões no daemon, zero resíduos, 56.023 pares PCMA por diálogo. CPU RTPengine 40,621% de um núcleo, RSS SBC 127,02 MiB, SIP p99 7,295 ms e RTP p99 máximo 0,098 ms. |
| 2×4 | Interrompido | SIPp UAC do shard 2 saiu com SIGBUS. A cópia da área temporária retornou erro de I/O. O log foi preservado e a recuperação das capturas pelo compartilhamento WSL falhou. |
| 4×2 | Pendente | A precondição de armazenamento impediu o início. |
| 8×1 | `INVALID_MEASUREMENT` | Topologia, 480 chamadas, oito inventários e drenagem verificados. A amostra RTP 2 deixou um SSRC sem par pela regra vigente da captura. Requer repetição. |

| Artefato | SHA-256 |
| --- | --- |
| `1x8/bridge/result.json` | `d8fab80c4cadc22d32547e58b87bab27d1783aaec4a8be88e5345070deb173d7` |
| `8x1/bridge/result.json` | `d24dad2f8f53cf20fdc364ddd64ec776a741b535ddbb0c65d25ac7aefe2638a3` |
| `8x1/ssrc-unmatched-diagnostic.json` | `e32911bf791ce4991234175737585655aeec191427db7b8431ad754b28068cdb` |
| `2x4.launch.log` da repetição | `944eba8200e18c080d0faf77982a5f2cce92615e93c34c471a1b0c422837444e` |

O log 2×4 está em `.work/wsl-p4-eight-final-20261226-2x4`. A
compactação de 61 artefatos encerrados recuperou 141.688.832 bytes e
preservou todos os hashes. A distribuição continuou retornando erro
de I/O, encerrou sozinha e a tentativa de retomada falhou com
`Wsl/Service/CreateInstance/E_FAIL`, etapa 2. O runner passou a
conferir 100 MiB livres na área temporária, destino e volume do
runtime antes de iniciar c128 P4. A conferência foi validada em Bash
pelo Git para Windows. Das 121 regressões offline, 120 passaram e
uma de descritores do `/proc` ficou pendente no Windows.

## Matriz completa após recuperação do Debian

Os quatro braços sustentaram 128 chamadas PCMA a 10 CAPS por 30 s
com oito shards, a mesma reserva de vCPUs e 640 portas de mídia.
Cada braço completou 480/480 chamadas, confirmou 1.440 operações NG,
manteve um epoll de mídia por daemon e encerrou com inventários vazios.
A auditoria verificou 12 amostras RTP, 225.805 pares PCMA no diálogo
correto e 271 arquivos registrados nos manifestos.

| Braço | CPU RTPengine (% de uma CPU) | RSS SBC (MiB) | SIP p99 (ms) | RTP p99 máx. (ms) | Jitter máx. por fluxo (ms) | Pares PCMA |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1×8 | 43,862 | 130,27 | 6,775 | 0,110 | 4,153 | 56.455 |
| 2×4 | 30,621 | 161,02 | 14,784 | 0,076 | 4,062 | 56.456 |
| 4×2 | 20,414 | 228,55 | 22,481 | 0,157 | 3,660 | 56.020 |
| 8×1 | 16,965 | 360,86 | 19,346 | 0,271 | 3,545 | 56.874 |

O 8×1 apresentou a menor CPU do RTPengine e o maior RSS entre os
quatro braços. A série em ordem fixa é exploratória. O degrau c128
fica verificado sob esse perfil. A capacidade limite e a atribuição
causal de ganho exigem cargas e controles adicionais.

O relatório consolidado está em `.work/wsl-p4-eight-restored-20261226/matrix-audit.json`,
SHA-256 `b74714ece375c84412a8ac054e63ccabe3aa1ce4ce0ed97d59568b46ef864873`.
A compactação de 16 PCAPs preservou os hashes e recuperou 91.279.360 bytes.

| Braço | SHA-256 de result.json |
| --- | --- |
| 1×8 | `6e8663492a26b5452e490d6156fc4d7fe2573b85ce7b3898c2668a4a84c7e730` |
| 2×4 | `aebaedf577e681cc71912419fe27fd37cab8897cab10b3a3467faa910417ee51` |
| 4×2 | `656060d5c443e37088bd82b8c14bead4aa46ee061243d8e0c6e2f43d9a46d61f` |
| 8×1 | `2d265dc03041645850c49c3eea580e32bd97f4ffeb63664ec67f4ef8c80337f9` |

As 147 regressões de rede, mídia, capacidade, OpenSIPS e RC.2 passaram no Debian. O log está em `.work/wsl-p4-rc2-restored-tests-verified.log`.
