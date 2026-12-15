# Estado do Performance Lab

Checkpoint de 15/12/2026. Trabalho de engenharia convencional. Referência do Core validada no GitHub durante o inventário em `9ce3c1744d85bc00feae68e2681fae94373be468`.

| Etapa | Estado | Evidência ou dependência |
| --- | --- | --- |
| P0 Inventário | PARCIAL | Inventário das três máquinas coletado. A Lightsail validou o pacote de configuração construído do Core fixado com as engines pareadas verificadas. A Hostinger recebeu a mesma composição em diretório isolado. Faltam a disponibilização no Ryzen, a telemetria de burst e os limites de rede. |
| P1 Infraestrutura | PARCIAL | Planejador offline, verificação de evidências, exportação, executor local e calibração roteada PCMA. Faltam os executores de capacidade e a instrumentação dos demais modos. |
| P2 Calibração | PARCIAL | Prova PCMA na Lightsail, 40 chamadas mistas locais na Hostinger e blocos de 120, 240 e 480 chamadas PCMA com UAC/UAS na Lightsail e SBC na Hostinger. O candidato pareado passou a 4 CAPS e foi invalidado a 8 CAPS por déficit RTP entre o gerador e a entrada do SBC. Falta qualificação na carga alvo e nos demais modos. |
| P3–P9 Capacidade | BLOCKED | Dependem da qualificação P2 por modo e máquina. O Ryzen está reservado pelo soak da frente principal. |
| P10 Consolidação | PARCIAL | Relatório preliminar com dados reais. Tabelas e gráficos de capacidade aguardam campanhas válidas. |

O planejamento de capacidade identifica o commit do Core, e os pilotos registram hashes dos runtimes existentes. A correspondência integral entre esses binários e o commit ainda precisa de manifesto autenticado. Os primeiros pilotos ficam registrados no [relatório de evidências](PERFORMANCE_RESULTS.md).

QG1 teve revisão independente antes do diff. QG2, QG3, QG5, QG6 e QG8 têm cobertura parcial nos testes do orquestrador e nas provas isoladas. Nove regressões do analisador, cinco regressões de captura e a sintaxe dos quatro scripts Bash passaram. A suíte ampla do Core encontrou dependências POSIX ausentes no Windows e passou com 97 testes na Hostinger Debian, em namespace de rede isolado. SHA-256 de `linux-regression.log` é `67509e725424634093f0636468906aa9e6e9998956f0322282f0b6195500e286`. QG7 de capacidade depende de gerador externo, instrumentação qualificada e repetições. QG10 de homologação depende do manifesto dos binários, da revisão final da automação e da matriz completa.
