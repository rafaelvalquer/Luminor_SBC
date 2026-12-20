# Inventário de hardware

Leituras em 15/12/2026 via CIM, Docker, WSL e aliases SSH existentes. Na Lightsail a leitura usou a trava da fila. A utilização observada é pontual.

| Campo | Ryzen 9 5950X | Hostinger | AWS Lightsail |
| --- | --- | --- | --- |
| CPU reportada | AMD Ryzen 9 5950X, 16 núcleos e 32 threads | AMD EPYC 9355P, 4 vCPUs expostas, 1 thread por núcleo virtual | Intel Xeon Platinum 8259CL a 2,50 GHz, 2 vCPUs, 2 threads por núcleo virtual |
| Sistema | Windows 11 Pro 10.0.26300, WSL2 Linux 6.6.87.2 | Debian 13, Linux 6.12.118+deb13-amd64 | Debian 13, Linux 6.12.116+deb13-cloud-amd64 |
| Ambiente | Docker Desktop Linux em WSL2, 32 CPUs e 25.147.064.320 bytes alocados | KVM | KVM |
| Memória | 50.238.824 KiB visíveis, 7.566.316 KiB livres na leitura | 15.997 MiB, 15.095 MiB disponíveis na leitura, sem swap | 939 MiB, 401 MiB disponíveis na leitura, sem swap |
| Disco | Pendente | 200 GiB reportados pelo dispositivo, 150 GiB livres na raiz | 40 GiB reportados pelo dispositivo, 5,3 GiB livres na raiz |
| Controle do fast path RTPengine | Pendente | `/proc/rtpengine/control` ausente na verificação | Controle acessível e encaminhamento verificado com o candidato no namespace de ensaio |
| Rede | Intel Wi-Fi 6 AX200 ativa a 130 Mb/s, Realtek PCIe GbE desconectada na leitura. Rendimento e NIC virtual pendentes | virtio_net, velocidade efetiva pendente | ENA, velocidade efetiva pendente |
| Ocupação | Soak do Core ativo, SBC usa CPUs 0–7 e 16 GiB, gerador usa 8–11 e 2 GiB. Outros serviços Docker também ativos | Sem motores persistentes encontrados na leitura. Suíte nativa usou a reserva existente | Alpha ativo. Fila livre durante inventário e piloto |
| Frequência | CIM retornou 3401 MHz. Frequência efetiva sob carga e mapa CCD/SMT pendentes | Pendente no guest | Pendente no guest |

O Ryzen será identificado como Docker Desktop/WSL2 nas medições dessa instalação. A lista WSL mostrou apenas `docker-desktop` em execução. O guest WSL2 apresenta AVX2, FMA, BMI2, SSE4.2 e 32 CPUs lógicas. O par de irmãos reportado para CPU 0 é 0–1. A disponibilidade de Linux nativo, o vínculo entre as vCPUs do guest e os núcleos do host, e os limites de NIC permanecem pendentes. O kernel dos guests reportou contadores cumulativos de steal e zero eventos de throttling no cgroup consultado. Uma amostra de um segundo apresentou delta de steal zero nas duas VPSs. A capacidade sustentada exige coleta contínua. A identidade AWS respondeu sob a conta de bancada, mas as permissões da instância retornaram `AccessDeniedException` para `GetInstance` e para `GetInstanceMetricData` nos indicadores `BurstCapacityPercentage`, `BurstCapacityTime` e `CPUUtilization`. Créditos, classificação da janela em burst ou baseline e curvas de rede permanecem pendentes. [Métricas disponíveis na Lightsail](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-viewing-instance-health-metrics.html)

Para o diagnóstico Bridge local no Ryzen, o Docker reportou 32 CPUs lógicas e 25.147.064.320 bytes de RAM. O kernel do contêiner registrou 6.6.87.2-microsoft-standard-WSL2. A afinidade do ensaio admitiu 16, 18, 20 e 22, com pares SMT do guest 16–17, 18–19, 20–21 e 22–23. O limite do contêiner foi 1 GiB. O Docker registrou o fim da última janela de soak às 21:09 UTC, com código 1 nos dois contêineres. Os diagnósticos começaram em contêiner diferente após esse encerramento. [Identidade e evidência](evidence/bridge-ryzen-local.json)

Na comparação de quatro e oito CPUs, o `lscpu` do WSL2 expôs 32 CPUs lógicas, 16 grupos de irmãos de duas CPUs, um socket, um nó NUMA e um único identificador de L3. As afinidades verificadas em `/proc` distinguem os núcleos que o guest apresenta. A separação por CCD e o pinning no host Windows continuam sem prova.

A leitura nativa do Windows pelo `GetLogicalProcessorInformationEx` observou 16 núcleos com dois threads lógicos por núcleo e dois domínios de cache L3 de 32 MiB. As máscaras do grupo 0 cobrem CPUs 0–15 e 16–31. O guest Docker/WSL2 informou pares SMT e um único domínio L3 cobrindo 0–31. A diferença impede usar a numeração do guest como mapa de cache físico. A leitura da classe térmica ACPI retornou uma exceção do CIM. A temperatura dos núcleos continua sem série nativa. [Inventário medido](evidence/ryzen-windows-topology.json) · [API de cache do Windows](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-cache_relationship) · [Especificações do Ryzen 9 5950X](https://www.amd.com/en/products/processors/desktops/ryzen/5000-series/amd-ryzen-9-5950x.html)
