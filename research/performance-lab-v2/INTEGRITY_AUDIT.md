# INTEGRITY_AUDIT.md — Auditoria inicial do repositório

Data da auditoria: 2026-12-22
Escopo: branches, worktrees, alterações locais, baseline e ambiente.

## 1. Branches existentes (antes da criação das branches de pesquisa)

Branches locais e remotas identificadas:

- `main`
- `feature/luminor-sbc-v0.1`
- `integration/luminor-sbc-v0.1`
- `benchmark/capacity-cps10`
- dezenas de branches `codex/*`, `feature/*`, `lab/*`, entre outras.

Branches protegidas (não devem ser modificadas):

- `main`
- `feature/luminor-sbc-v0.1`
- `integration/luminor-sbc-v0.1`
- `benchmark/capacity-cps10`

## 2. Commits atuais das branches protegidas

| Branch | Commit |
| --- | --- |
| `main` | `2f6d866d96b34f7828786eb12a12d7c026e0e57b` |
| `feature/luminor-sbc-v0.1` | `1f9e42ff8bce572ff9709c2a98b2c0983d3226dd` |
| `integration/luminor-sbc-v0.1` | `615a2f00243ab98ab8f88b25e2d86498b906a692` |
| `benchmark/capacity-cps10` | `f1199856783d83824b46d8afa18bb8b3c331aa1c` |

## 3. Worktrees existentes antes da pesquisa

Muitos worktrees já estavam registrados em `.git/worktrees`, incluindo:

- `D:/Users/Asus/.codex/worktrees/*` (várias)
- `D:/Projetos/Luminor_SBC/.worktrees/*` (várias)
- `C:/Users/Asus/AppData/Local/Temp/opencode/perf-ref` (detached)

Nenhum deles foi alterado por esta pesquisa.

## 4. Alterações locais

Antes da criação das branches de pesquisa, o diretório principal
(`D:\Projetos\Luminor_SBC`) estava em branch `benchmark/capacity-cps10` com working tree
limpo (`nothing to commit, working tree clean`). Nenhuma alteração local foi feita.

## 5. Baseline efetiva dos benchmarks

O status da campanha `benchmark/capacity-cps10` registra: `base origin/main 55daf2c`.
Logo, a baseline congelada é `55daf2c190dffe94be1d90b7129c36ad043c922e`
(ver `BASELINE.md`). O commit de referência informado na missão
(`55daf2c190dffe94be1d90b7129c36ad043c922e`) é idêntico a esse commit.

## 6. Criação das branches e worktrees de pesquisa

Branches criadas:

- `research/performance-lab-v2` (central) — worktree `D:\Projetos\Luminor_SBC_Performance_Lab`
- `research/perf-rtp-fastpath` (experimental) — worktree `D:\Projetos\Luminor_SBC_RTP_Lab`

Base de criação: baseline `55daf2c190dffe94be1d90b7129c36ad043c922e`.

Branches protegidas permanecem intactas.

## 7. Ambiente — Ryzen (host local Windows com WSL2)

Inventário parcial (via Win32_Processor):

- Modelo: AMD Ryzen 9 5950X
- Núcleos físicos: 16
- Threads lógicas: 32
- Arquitetura: Zen 3
- AVX2 disponível (suportado pela arquitetura)
- AVX-512: não suportado

WSL2: apenas `docker-desktop` registrado; nenhuma distro Linux utilizável. Consequência:
profiling Linux (perf, bpftrace, valgrind, sysctl de afinidade) e microbenchmarks em VM Linux
estão bloqueados neste ambiente; devem ser registrados como limitação e executados em
ambiente Linux autorizado quando disponível.

### 7.1 Topologia detalhada (lscpu em container WSL2)

- Arquitetura: x86_64; Vendor: AuthenticAMD; Model: AMD Ryzen 9 5950X (family 25, model 33)
- CPU(s): 32 on-line (0-31); Thread(s) per core: 2; Core(s) per socket: 16; Socket(s): 1
- SMT: 2 threads por núcleo
- L1d cache: 512 KiB (16 instances); L1i cache: 512 KiB (16 instances)
- L2 cache: 8 MiB (16 instances); L3 cache: 32 MiB (1 instance)
- NUMA node(s): 1
- Flags incluem AVX2; não incluem AVX-512
- Virtualização: AMD-V; hypervisor vendor: Microsoft; tipo: full
- Vulnerabilidades com mitigação observada: Meltdown/Md/Mmio (sem mitigação adicional no
  host), Spectre v1/v2 mitigados por retpoline/IBP (status pode variar).

## 8. Ambiente — Hostinger (via SSH)

- Hostname: `srv2250218` (resolução do nome de host `luminor-hostinger-vps`)
- Kernel: `6.12.118+deb13-amd64` (Debian 13)
- vCPUs: 4 (cpu0–cpu3; `online` = 0-3)
- RAM: 15 GiB
- NUMA: 1 nó (`node0`)
- SMT: controle presente (`/sys/devices/system/cpu/smt/control`)
- Flags de CPU incluem AVX2 e AVX-512 (EPYC 9355P), conforme `/proc/cpuinfo` (vendor AMD)
- Memória swap: 0 B
- Módulos: nenhum módulo XDP/eBPF carregado (`lsmod` e `/sys/module`); suporte pode estar
  embutido no kernel e não foi verificado

Acesso SSH validado com `BatchMode=yes` (sem credenciais armazenadas).
- Diretório de módulos do kernel presente (`/lib/modules/6.12.118+deb13-amd64`);
  disponibilidade de módulos de kernel não verificada.

## 9. Conclusão da auditoria

- Nenhuma alteração foi feita nas branches protegidas.
- Nenhum reset, checkout destrutivo, clean ou alteração no diretório do desenvolvimento atual.
- Baseline congelada registrada em `BASELINE.md` e `BASELINE_MANIFEST.json`.
- Worktrees de pesquisa criados em diretórios independentes.

## 10. Binários e bibliotecas pré-compilados

- Nos diretórios do repositório (`apps`, `engines`, `installer`) não há binários Go,
  OpenSIPS ou RTPengine pré-compilados; `engines/opensips` contém fontes, patches e
  templates; `engines/rtpengine` contém patches e templates.
- Bibliotecas privadas do transcoding (por exemplo, artefatos RC.2 fora do Git) não são
  versionadas.
- Logo, não foi possível registrar hashes de binários/bibliotecas neste ambiente; registrar
  hashes quando houver builds reproduzíveis.
