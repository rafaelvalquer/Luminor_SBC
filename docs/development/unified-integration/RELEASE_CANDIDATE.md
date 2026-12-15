# Candidato à integração

O candidato reúne a baseline do Core, as histórias preservadas da CLI e do Console, o empacotamento unificado e a documentação de instalação e rollback. O [estado do projeto](PROJECT_STATUS.md) identifica o checkout compilado e a [matriz](TEST_MATRIX.md) vincula as verificações às revisões.

| Artefato | Procedência |
| --- | --- |
| CLI Linux amd64 | Recompilar `./apps/luminorctl` com Go 1.26.12, `CGO_ENABLED=0`, `-mod=readonly -trimpath -buildvcs=false` e `-ldflags '-s -w -X main.version=0.1.0-unified-rc'`. |
| Console 2.0 e Alpha | Build estática da mesma revisão, com lockfile compartilhado e publicação desabilitada. |
| Bundle Debian | Tar administrativo, sete pacotes .deb, scripts e manifestos. RC.2 segue o fluxo de artefatos licenciados. |

O commit compilado é `538e692ca2fa54d3c04c9fd7b67218b51d1786bd`. O bundle local fica em `.worktrees/unified-integration-evidence/luminor-sbc-unified-538e692.tar.gz`. Compare o digest externo antes da extração e o digest do manifesto raiz antes da instalação.

| Arquivo | SHA-256 |
| --- | --- |
| `luminor-sbc-unified-538e692.tar.gz` | `12922d71b6d055166aacc6cc5ddce1c157e5f8a0d79df8ee5a88c5d8adf6ae41` |
| `SHA256SUMS` raiz | `f5ca7d9feba6e3830254d30664a7419b88d2b7fad3131596d0b87ba52abd8615` |
| `alpha.tar.gz` | `94a6c1cc22256c9316740f923936ba16db065151c6784add0199da346094717e` |
| `installer/install-v0.1.sh` | `e1a1c72e2e6fa6f1eb290d28d915cfe694d8ad9111a89e73eb95652f04f52448` |
| `bin/luminorctl` no tar administrativo | `dff36b7f3ed1788c17bd326b08de3b2b1874a511039f93ea70d5926f3d0f6da2` |
| `luminor-cdr-spool` no pacote Debian | `0eda6de8eb349b3e0f1b21d0837e830e4299bed94fafe144a83c81e55b0cd68e` |

O pacote de configuração e o spool são `0.1.0~unified6` e o SIP Trace é `0.1.0~unified2`. Os quatro pacotes-base conferiram com o inventário existente, incluindo OpenSIPS `3.6.10-1` e a dependência RTPengine `12.5.1.31-1`. Os manifestos interno e externo e a leitura consultiva da CLI conferiram. O binário CLI recompilado manteve o SHA-256 de `b8dec36`.

A instalação do bundle anterior `b8dec36` retornou `CLEAN_INSTALL_RESULT=0` com chamada PCM A-law, CDR, Ladder e rollback do frontend verificado. A saída serial `guest-b8.serial.log` tem SHA-256 `0497b5213a909937d6f36cdb784e037742ed5552fd8474fe2b1775eb3b21de7c`. Os relatórios do anterior ficam em `clean-b8/evidence`, na área local.

No bundle atual, `CLEAN_CDRV2_RESULT=0` confirmou instalação, validação dos frames, replay PostgreSQL, fallback sem volume e rollback para Alpha. A saída serial local `guest-cdr-v2-ordered.serial.log` tem SHA-256 `984a5739d105776baa836de330ede1c4076a1d5b741ea6fb32fa649d7888a02c`. O PCAP e os relatórios estão em `clean-cdr-v2-ordered/evidence`. Os avanços posteriores da branch incluem verificadores de laboratório e documentação. O diff confirmou as mesmas fontes dos binários, frontends e instalador.

A disponibilidade comercial depende da homologação integral e das decisões de release do responsável. O PR segue em draft enquanto houver bloqueios da [matriz](TEST_MATRIX.md).

## Bundle com ferramentas de diagnóstico

A revisão `5e16fe07690c89b6a863873abc6941bae17602b0` recompilou o tar administrativo e inclui os pacotes `htop` `3.4.1-5` e `sngrep` `1.8.2-1` baixados pelo APT do Debian Trixie amd64. Os componentes de telefonia conservam os pacotes do candidato anterior. O bundle fica em `.worktrees/unified-integration-evidence/installer-diagnostics/final/luminor-sbc-diagnostics.tar.gz`.

| Arquivo | SHA-256 |
| --- | --- |
| `luminor-sbc-diagnostics.tar.gz` | `561e23c6066bd58908afe891a6d2acea5cba1cd7ebdab155f921870f6fd5a761` |
| `SHA256SUMS` raiz | `5a64cc04648904c6ba906b9559becb2c9ad3dc83b00dfcfc16967823af3ab94a` |
| `alpha.tar.gz` | `9cd1c0eaa0fef10c39af2075ef8889f4654f2baf04c7518101e61400a517377e` |
| `htop_3.4.1-5_amd64.deb` | `42725cc15e215e9286bf169fe734fbf47826dae209f319f6d0370cb950112fbf` |
| `sngrep_1.8.2-1_amd64.deb` | `b0f0a8bd61440542054fe2e7b19a4f5fd058fdbe815768656861e5e5db724271` |

O `upgrade --check` recompilado aprovou 16 arquivos do bundle atual e 14 do bundle legado. O inventário incompleto e a adulteração do `.deb` de `sngrep` foram recusados. [Guia de instalação](INSTALLATION_GUIDE.md) · [Quality First 626](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49593138482)

## Bundle do Toolkit e Packet Capture

O tar administrativo de `6122fba9c82ce06bf211d098f3b5e210c9079bc4` inclui Console 2.0, Management API, migração `00017`, executor e unidade opt-in. A distribuição contém 29 pacotes Debian, dos quais 22 são os do catálogo autenticado. O instalador aprovou `--validate-input` sem rede e a CLI aprovou os 37 arquivos do manifesto. O pacote incompleto com apenas o Toolkit foi recusado pelo empacotador.

| Arquivo | SHA-256 |
| --- | --- |
| `luminor-sbc-6122fba-diagnostics.tar.gz` | `7b82ec290c8fc426174ecf65ea4f01aa98eaabffa5e3033b9291eac3513f60f8` |
| `SHA256SUMS` raiz | `262b8af0db28a8e2a70b04c44932efc24a6f85fdf82f1cef449c9e793d52ea7f` |
| `alpha.tar.gz` | `212ac2d011672c12b1008663a89424300f7e99111b5503342f43353ae0ce8712` |

O tar fica em `.worktrees/unified-integration-evidence/packet-capture/luminor-sbc-6122fba-diagnostics.tar.gz`. A instalação offline do Toolkit em QEMU utilizou uma compilação administrativa anterior. A API, o executor e o Console foram verificados juntos em contêineres isolados. O executor compilado de `6122fba` também foi ativado em uma VM Debian 13 dedicada, com a continuidade da captura confirmada durante o restart do Node Agent. O aceite operacional depende dos casos pendentes na [matriz](TEST_MATRIX.md#diagnostics-toolkit-e-packet-capture).
