# Limites das evidências

| Frente | Limite | Evidência exigida para avançar |
| --- | --- | --- |
| P0/P1 · Matriz inicial no Ryzen | O executor corrigiu a topologia e preservou métricas amostrais. O teto de retenção da versão congelada removeu PCAPs RTP maiores do que 20 MiB. | Confirmação pareada com três arquivos RTP preservados por rodada, além da continuidade sustentada em bancada qualificada. |
| P1 · Contenção e escala | A triagem mantém o orçamento de quatro CPUs lógicas. No WSL2, a sondagem encontrou PMU básico e o tracepoint epoll_ctl ficou indisponível. | Perfil do controle e do candidato no mesmo patamar, contadores válidos por intervalo e medições de capacidade conforme núcleo físico e SMT. |
| P2 · OpenSIPS | O stall é intermitente. As pilhas em userspace apontam espera por locks B2BL e B2BE. O perfil não mostra os proprietários dos buckets. | Comparação com a variante recovery, perfil com pilhas completas, repetição contrabalançada e regressões do ciclo B2B. |
| P3 · Offload | A Hostinger carece do módulo e dos headers adequados. O Docker Desktop local não expôs /dev/kvm. | Prova funcional no guest Debian 13 em TCG. CPU total e capacidade em kernel exigem bancada Linux dedicada com NIC e gerador qualificados. |
| P4/P5 · Multicore e NIC | O layout de faixas é de bancada. O canário de contadores usou loopback isolado e o enlace histórico entre gerador local e Hostinger teve lacunas RTP no controle de baixo volume. | Afinidade B2B exercitada em múltiplos daemons, enlace externo calibrado, driver e filas identificados e capacidade por topologia. |
| P6 · Protótipo | Os controles de integridade passaram em fixtures. Uma extensão do TSan terminou por mapeamento incompatível antes de executar a fixture. | Execução concorrente completa com sanitizador em Linux compatível, seguida de comparação UDP e integrada. |
| P7 · io_uring | A triagem c500 com quatro workers e buffer 512 abortou duas vezes por falta de SQE. A ativação foi demonstrada em c64. | Qualificação da alternativa com controle de pressão de fila antes de qualquer reavaliação comparativa. |
| P8 · RC.2 | ABI e atividade dos transcoders nos dois sentidos foram demonstradas para PCMA ↔ G.729. | Coortes por direção, PCMU, confirmação do áudio completo e capacidade nas mesmas condições. |
| P9–P11 · Modelos e capacidade | A telemetria de mídia e os modelos descrevem pontos já observados. Um patamar oferecido a um número fixo de CPUs não identifica a capacidade máxima. | Tetos sustentados em múltiplas topologias, teste de CAPS separado e erro preditivo em carga fora do ajuste. |
| Candidata RC.1 | Sem configuração promovida após todos os gates. | Ganho confirmado, perfil de regressões e degradações, homologação de 24 h, instalação e rollback. |
