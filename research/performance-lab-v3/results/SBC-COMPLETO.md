# Comparação de capacidade com o SBC completo

Campanha de engenharia convencional iniciada em 27/12/2026 na branch `research/luminor-sbc-performance-v3`. A decisão exige OpenSIPS/B2BUA, RTPengine, geradores e receptores de laboratório, além dos serviços administrativos e de observabilidade do perfil registrado. Os resultados anteriores definem onde começar e quais condições reproduzir.

## Patamares de partida

`A` indica homologação ou sustentação repetida no escopo declarado. `B` indica aprovação experimental direta. `C` indica pico, evidência insuficiente ou carga que ultrapassou um gate. `A legado` usa os critérios do antigo executor e RTP amostral. O Perfil F é a referência disponível com administração e observabilidade completas. A campanha ainda carece de homologação comercial.

As tabelas usam `chamadas a CAPS por janela`. O [CSV legado em 3dc39222](https://github.com/rafaelvalquer/Luminor_SBC/blob/3dc3922265982c3d118e52e5fbaa35b042e61593/benchmarks/capacity-cps10/results/summary.csv) registra CAPS observados, CPU, RSS, SIP, RTP e caminho de cada JSON. O [CSV nativo em 2899e98d](https://github.com/rafaelvalquer/Luminor_SBC/blob/2899e98d4136c12284dc0cb519949e9742b5f21a/lab/performance/evidence/capacity-consolidated.csv) aplica p99 interno de 5 ms, métrica distinta do p99 INVITE→200. Nenhuma linha monomodo abaixo demonstra os serviços completos sob a mesma carga.

O [extrato das âncoras legadas](sbc-completo-ancoras-legadas.csv) preserva as 29 rodadas dos 15 patamares selecionados, inclusive repetições reprovadas, com os hashes dos resultados e dos componentes, afinidade, amostragem e medições originais.

### Ryzen 9 5950X

| Cenário | Referência de concorrência | Limite e ponto de partida |
| --- | --- | --- |
| Bridge PCMA | B legado em c2000 a 10 CAPS por 300 s, 4 CPUs SBC, 3 shards, RTP amostral. B nativo em c50 a 4 CAPS por 3 × 1.800 s sob gate de p99 interno. B v3 em c688 a 10 CAPS por 90 s, 2×2 e 4×1, oito shards, mídia contínua | c2500/300 s é C por CPU de 97,5% e captura limitada. O diagnóstico particionado c2400 a 480,198 CAPS por 60 s manteve SIP e mídia, com p99 interno de 96,996 ms. A prova plena deve recompor controle e gerador antes de começar em c2000. Quando o gerador ou a topologia não puderem ser igualados, c688 é a âncora v3 comparável na mesma oferta de 10 CAPS. |
| Pass-through PCMU | B legado c500 a 10 CAPS por 60 s, SIP p99 8,373 ms e RTP p99 0,072 ms amostral. B v3 c252 a 10 CAPS por 60 s em 1×4, 2×2 e 4×1 com auditoria contínua | Iniciar em c500 se o perfil completo reproduzir a oferta e a qualidade. |
| Pass-through G.729 | B legado c500 a 10 CAPS por 60 s, SIP p99 3,842 ms e RTP p99 0,206 ms amostral. B v3 c252 a 10 CAPS por 60 s | Iniciar em c500 se comparável, com verificação PT18 e payload integral nos recortes. |
| Standard PCMA ↔ G.729 | B legado c200 a 10 CAPS por 60 s. B v3 c150 a 10 CAPS por 30 s com tons decodificados | Qualificar Standard 1×4 e iniciar em c200. A candidata 2×2 fica fora da carga até resolver a falha tonal. |
| Luminor PCMA ↔ G.729 | B legado c200 a 10 CAPS por 60 s. B v3 c150 a 10 CAPS por 30 s com tons decodificados | Qualificar 1×4 Optimized com a biblioteca comprovada e iniciar em c200. O gate tonal também bloqueia 2×2. |

O WSL2 expõe vCPUs e grupos SMT. O pareamento v3 de c688 mede quatro vCPUs SBC e o ensaio de escala compara quatro com oito em pares separados. O estado de concorrência deve ser monitorado antes e durante a execução. As duas tentativas Docker de 30 minutos foram interrompidas por QEMU de outra frente.

No preflight atual, o Docker Desktop 28.4.0 expôs 32 vCPUs e 23,42 GiB no kernel `6.6.87.2-microsoft-standard-WSL2`. Havia workloads ativos de outras frentes e uma VM Hyper-V. A oferta e o isolamento do gerador para c2000 com o Perfil F ainda precisam ser comprovados.

### Hostinger

| Cenário | Referência de concorrência | Limite e ponto de partida |
| --- | --- | --- |
| Bridge PCMA | A legado c2000 a 10 CAPS por 3 × 1.800 s com 2 vCPUs SBC e 2 do gerador. B nativo c200 a 4 CAPS por 3 × 1.800 s, p99 interno entre 2,253 e 4,637 ms | c2500/300 s falhou no legado. A margem nativa c160 a 4 CAPS excedeu p99 interno. Só reproduzir c2000 com o gerador e a observabilidade qualificados; c200/4 é o maior ponto sustentado com o gate nativo. |
| Pass-through PCMU | A legado c1000 a 10 CAPS por 3 × 1.800 s | c1450/60 s degradou no legado. c496 é uma coorte nativa de 4 s com p99 interno de 24,962 ms. |
| Pass-through G.729 | A legado c1000 a 10 CAPS por 3 × 1.800 s depois de tentativas degradada e reprovada | c1750/60 s degradou no legado. c496 é uma coorte nativa de 4 s com p99 interno de 53,636 ms. |
| Standard PCMA ↔ G.729 | A legado c100 a 10 CAPS por 3 × 1.800 s | c525 degradou. Começar em c100 quando o perfil completo estiver disponível em carga monomodo. |
| Luminor PCMA ↔ G.729 | A legado c100 a 10 CAPS por 3 × 1.800 s. B nativo Optimized c44 a 4 CAPS por 3 × 1.800 s, p99 interno entre 1,843 e 2,166 ms | c525 falhou no legado. A janela nativa Optimized c100 a 8 CAPS reprovou continuidade de saída. Usar a referência equivalente ao contrato do ensaio. |

**Perfil F completo, B experimental de taxa mista.** A janela de 300 s passou com 16 CAPS Bridge PCMA e 16 CAPS PCMA ↔ G.729, 9.600 chamadas e pico NG amostrado de 117 sessões. p99 interno de 4,503 ms, CPU do slice de 203,071 s e pico de 1.118.117.888 bytes. A 34 CAPS, p99 interno de 5,025 ms excedeu 5 ms. Em janela separada de 1.800 s, passou a 2+2 CAPS, com 7.200 chamadas e pico de 16 sessões. [Prova 32/300](https://github.com/rafaelvalquer/Luminor_SBC/blob/2899e98d4136c12284dc0cb519949e9742b5f21a/lab/performance/evidence/observability-full-profile-32-caps-300s-hostinger.json) · [Prova 4/1.800](https://github.com/rafaelvalquer/Luminor_SBC/blob/2899e98d4136c12284dc0cb519949e9742b5f21a/lab/performance/evidence/observability-full-profile-4-caps-1800s-hostinger.json)

As engines usam CPUs 0–1, PostgreSQL CPU 2 e SIPp CPU 3, com veth em namespaces locais. A comparação imediata do Perfil F preserva observabilidade, versões, fixture, orçamento e a janela de 16+16 CAPS. A prova funcional terá 1+1 CAPS por 10 s antes do ensaio de 300 s. Para usar a campanha como base de concorrência monomodo, qualifique um gerador com mídia de duração adequada e coleta operacional na mesma configuração. Compare uma variante de poller sob as mesmas duas vCPUs antes de avaliar P4 com quatro vCPUs disponíveis para o SBC.

O preflight atual conferiu o arquivo retido da suíte `846242e3…`, OpenSIPS `29f2d909…`, RTPengine `79c51373…`, biblioteca G.729 `3c8586e4…`, Management API `72ab40ff…`, Node Agent `13830997…` e coletor SIP Ladder `18a5d5b6…`. O kernel observado foi `6.12.118+deb13-amd64`, com 4 vCPUs, cerca de 8,75 GiB de RAM disponível e 28,3 GiB livres. A preparação reutiliza os ativos privados já presentes no host. O navegador local se conecta somente ao socket UNIX da fixture por túnel SSH em loopback.

O canário da referência passou a 1+1 CAPS por 10 s, com 20 chamadas completas, PT8/PT18 conforme o trecho, 1.000 pacotes por classe e perna, tons bidirecionais de 440/880 Hz, 100 registros CDR e 100 mensagens SIP Ladder. A drenagem e a reversão da fixture passaram. As duas primeiras tentativas pararam antes da sinalização por acesso do PostgreSQL à pasta do ensaio e pelo comprimento do caminho do socket UNIX. A execução aprovada está em `/var/tmp/lf.sgozzUbP/luminor-p7-native.24ew1nAX/1-individual`, com SHA-256 do relatório `8640baa4720b63f5938d9606c9bebcfba25a896f8d6760df4b3874778ab64dc2`.

As variantes de poller foram preparadas na Hostinger a partir da suíte e do overlay históricos conferidos. O preparador registra argumentos e bibliotecas carregadas nos dois braços. Os SHA-256 dos manifestos são `f143fb9ede35d42962b5d197092a4a3f5c467449ef3304e2f4d580057479f2f8` no controle e `d02d46d2967a24cfabf616d5a298c6e34d796853abc4d2b4ce3424a1bce6b2bd` em poller 16. Consulte a [reprodução do Perfil F](../full-sbc/README.md) e o [preparo da candidata](../full-sbc-candidates/README.md).

#### Primeira comparação completa em carga mista

| Braço | CAPS observados | Janela | Concluídas | Pico NG amostrado | CPU do slice | Pico de memória | SIP interno p50 / p95 / p99 | Situação |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| Perfil F histórico | 16+16 | 300 s | 9.600 | 117 | 203,071 s | 1.118.117.888 B | 1,199 / 2,505 / 4,503 ms | PASS exploratório |
| Perfil F reproduzido | 16+16 | 300 s | 9.600 | 116 | 195,063 s | 1.093.615.616 B | 1,099 / 2,379 / 4,248 ms | PASS exploratório no mesmo degrau |
| Poller 16 | 1+1 | 10 s | 20 | — | — | — | — | PASS funcional |
| Poller 16 | 16+16 | 300 s | — | — | — | — | — | Execução iniciada |

Na reprodução de referência, o p99 interno foi 4,365 ms no Bridge e 4,150 ms no Standard. Foram observados 480 mil pacotes recebidos por classe e perna e zero duplicatas ou retransmissões nas quatro pernas. As 40 janelas de áudio amostradas passaram. A captura operacional reteve 3.840.000 pacotes de mídia, com multiset igual ao PCAP de qualificação e zero descartes. Foram reconciliados 48 mil marcos CDR e 48 mil mensagens SIP Ladder, 30 observações Health, 100 observações API/CLI, 149 amostras Prometheus e cinco consultas no Console com HTTP 200 e logout 204. Zero sessões residuais e zero throttling. Jitter, latência RTP p50/p95/p99, CPU por processo e margem do SIPp ainda precisam de aferição própria para a comparação final.

O relatório da referência atual está em `/var/tmp/lf.dtHdU1f2/luminor-p7-native.54o10GGZ/1-individual/result.json`, SHA-256 `5605fdac0b257252051025f703e7a5dacfccb8ddf901424cd434d63468dc81da`. A auditoria histórica de rota validou todos os 9.600 percursos SIP/NG contra os hashes `79c9d0098aef84cda5f347b696e2ccfc97ee4c142837227716511ab2294595c9` (SIP/RTP) e `08d2f7ca06d75c2757b05bd7f857824828f79e9beff9657fca6fb30acd3506b6` (NG). Entre as duas referências, o slice consumiu 3,94% menos CPU nesta repetição. O par é uma medida de dispersão da referência e deve orientar o filtro de 5%.

O canário de poller 16 passou com 20 chamadas e zero resíduos em `/var/tmp/lf.jOXt8bDM/luminor-p7-native.cL4RtGLJ/1-individual`. O `state/media-process.json` confirmou `--poller-size=16`, executável `79c51373…` e biblioteca Standard `3c8586e4…` no início e no fim. O SHA-256 do resultado foi `3fb828158f3af29495d1c55199c1b2baaafb95004c07b3f2ac64694bd0c0a44e`. O primeiro preflight recusou o manifesto antes da carga porque o leitor aceitou só três árvores. A correção local passou a conferir a lista completa selada, incluindo Console, operações e metadados. A criação e validação da candidata reutilizaram o overlay histórico de seis arquivos.

### AWS Lightsail

| Cenário | Referência de concorrência | Limite e ponto de partida |
| --- | --- | --- |
| Bridge PCMA | B legado c625 a 10 CAPS por 60 s, RTP amostral. B nativo Userspace c125 a 25 CAPS por 60 s com p99 interno de 4,490 ms | c750 degradou no legado. c137/28 excedeu 5 ms no nativo. |
| Pass-through PCMU | B legado c50 a 10 CAPS por 60 s | c500/1.800 s falhou. Coortes nativas acima do gate interno de 5 ms são C para qualidade. |
| Pass-through G.729 | B legado c500 a 10 CAPS por 60 s | c500/1.800 s degradou. Coorte nativa c150/4 s preservou mídia e excedeu a meta de p99. |
| Standard PCMA ↔ G.729 | B legado c100 a 10 CAPS por 60 s, uma rodada PASS entre casos degradados | Os perfis nativos ampliados precisam comprovar a mesma qualidade com administração e observabilidade. |
| Luminor PCMA ↔ G.729 | B legado c100 a 10 CAPS por 60 s, uma rodada PASS entre casos degradados | No ABBA local c10 a 2 CAPS por 60 s, mídia passou e o p99 interno ficou acima de 5 ms em parte das rodadas. |

A Lightsail é laboratório funcional. A fila exclusiva respondeu livre no preflight. Tinha 2 vCPUs, 939 MiB de RAM total e cerca de 2,1 GB livres em disco. O executor Perfil F pede pelo menos 6 GiB de RAM para carga ampliada. A telemetria histórica de créditos foi negada, e não há comprovação atual de créditos neste checkpoint. Sem infraestrutura adicional, a prova completa e sua capacidade nesse servidor continuam pendentes.
