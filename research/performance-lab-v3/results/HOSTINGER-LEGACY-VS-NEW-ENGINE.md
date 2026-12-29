# Hostinger: SBC legado e nova engine

Campanha `HOSTINGER-NEW-ENGINE-20261228`. O preflight encontrou a VPS EPYC 9355P com quatro vCPUs, sem processos de carga visíveis e com 894 MiB livres no único volume de dados. O inventário posterior mediu cerca de 184 GiB em `/var/tmp`. A reinstalação foi autorizada e depende de uma cópia verificável fora da VPS, em armazenamento privado independente do Ryzen.

## Controle histórico da Hostinger

Os resultados brutos estão fixados na revisão `3dc3922265982c3d118e52e5fbaa35b042e61593`. Cada resultado tem caminho e SHA-256 no [manifesto da campanha](HOSTINGER-NEW-ENGINE-20261228.json). A tabela mostra os intervalos das três rodadas históricas aprovadas. O G.729 também teve duas rodadas anteriores excluídas da referência de aprovação, uma degradada e uma reprovada, que permanecem no manifesto.

| Modalidade | Legado Hostinger | Nova engine | Repetições aprovadas | CPU legado | CPU nova | Memória legado | Memória nova | Resultado |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Bridge PCMA | 2.000 | — | 0/3 | 82,776–88,143% | — | 301,76–316,69 MiB | — | Aguardando preflight |
| Pass-through G.711 PCMU | 1.000 | — | 0/3 | 51,568–53,134% | — | 1.149,18–1.156,98 MiB | — | Aguardando preflight |
| Pass-through G.729 | 1.000 | — | 0/3 | 49,444–55,730% | — | 1.147,05–1.152,83 MiB | — | Aguardando preflight |
| Transcoding Standard | 100 | — | 0/3 | 18,666–19,621% | — | 194,68–212,07 MiB | — | Aguardando preflight |
| Transcoding Luminor | 100 | — | 0/3 | 18,166–18,517% | — | 203,82–209,84 MiB | — | Aguardando preflight |

Cada rodada tem 10 CAPS e janela sustentada de 1.800 s, depois da rampa e de 3 s de estabilização. O histórico usou CPUs 0–1 para o SBC e 2–3 para o gerador. Usou sinalização capturada, RTP amostral de 1 s e 3, 2, 2, 1 e 1 shards nas cinco modalidades, respectivamente. A conversão usa PCMA e G.729. O contrato do PostgreSQL, a afinidade dos serviços e os insumos da candidata ainda exigem conferência na VPS limpa. [Controle histórico](https://github.com/rafaelvalquer/Luminor_SBC/blob/3dc3922265982c3d118e52e5fbaa35b042e61593/benchmarks/capacity-cps10/BENCHMARK_RESULTS.md)

## Preparação da candidata

O canário histórico fornece uma referência 1×2 para duas vCPUs. A topologia 2×1 segue em avaliação, pois o planejador P4 disponível trabalha com quatro ou oito vCPUs atribuídas ao SBC. A aprovação da instalação e das bibliotecas deve anteceder a escolha de topologia. A variante de prioridade do CDR spool ainda exige prova funcional e de persistência. Para Luminor, use RC.2 apenas na VPS privada autorizada, com a procedência e o mapeamento das bibliotecas verificados.

O executor monomodo legado reproduz 10 CAPS e a janela de 1.800 s. A receita histórica do Perfil F mantém a observabilidade completa, mas o wrapper misto atual exige duas classes positivas, limita cada classe a 5.100 chamadas e reserva apenas uma vCPU para geração. É necessário integrar e qualificar os cenários monomodo no executor com observabilidade e duas vCPUs para geração. A verificação de mídia e os critérios de latência devem conservar a referência de cada modalidade Hostinger. [Executor Perfil F](../full-sbc/README.md) · [Controle da RC.2](HOSTINGER-RC2-BYE.md)

| Modalidade | Ryzen legado | Ryzen nova engine | Hostinger legado | Hostinger nova engine |
| --- | ---: | --- | ---: | --- |
| Bridge | 2.000 | Campanha independente | 2.000 | Pendente |
| G.711 PCMU | 500 | Campanha independente | 1.000 | Pendente |
| G.729 | 500 | Campanha independente | 1.000 | Pendente |
| Transcoding Standard | 200 | Campanha independente | 100 | Pendente |
| Transcoding Luminor | 200 | Campanha independente | 100 | Pendente |

As janelas históricas do Ryzen têm durações e orçamentos próprios. O comparativo final deve usar os pares válidos de cada máquina. Os gráficos da nova rodada dependem de resultados observados. A CPU usa o denominador do SBC de cada referência, e p95 e p99 de jitter dependem de amostras por fluxo. [Consolidação por máquina](CONSOLIDACAO-FINAL.md#comparativo-por-máquina)
