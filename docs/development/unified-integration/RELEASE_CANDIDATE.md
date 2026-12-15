# Candidato à integração

O candidato reúne a baseline do Core, as histórias preservadas da CLI e do Console, o empacotamento unificado e a documentação de instalação e rollback. O [estado do projeto](PROJECT_STATUS.md) identifica o checkout compilado e a [matriz](TEST_MATRIX.md) vincula as verificações às revisões.

| Artefato | Procedência |
| --- | --- |
| CLI Linux amd64 | Recompilar `./apps/luminorctl` com Go 1.26.12, `CGO_ENABLED=0`, `-mod=readonly -trimpath -buildvcs=false` e `-ldflags '-s -w -X main.version=0.1.0-unified-rc'`. |
| Console 2.0 e Alpha | Build estática da mesma revisão, com lockfile compartilhado e publicação desabilitada. |
| Bundle Debian | Tar administrativo, sete pacotes .deb, scripts e manifestos. RC.2 segue o fluxo de artefatos licenciados. |

O commit compilado é `e27017579380bcde4eabfe8790934c2808964176`. O bundle local fica em `.worktrees/unified-integration-evidence/luminor-sbc-unified-e270175.tar.gz`. Compare o digest externo antes da extração e o digest do manifesto raiz antes da instalação.

| Arquivo | SHA-256 |
| --- | --- |
| `luminor-sbc-unified-e270175.tar.gz` | `ba0c76761325ed7e2be3e2c313bd0a1f51353a20745f6ed71ca196de8d9c7eb3` |
| `SHA256SUMS` raiz | `19a26a50b8477e463d93e03408bbd2c218df20fbb4d091f3b4b24be45bcc1f5d` |
| `alpha.tar.gz` | `c6b89a037187e7f320904e14bf09085827268baea0b511618ec3f9f7f532494b` |
| `installer/install-v0.1.sh` | `b8cd2ca61f29b72a293e53ccf77c6bebdd781fd1a13df7c1338da19148512b66` |
| `bin/luminorctl` no tar administrativo | `dff36b7f3ed1788c17bd326b08de3b2b1874a511039f93ea70d5926f3d0f6da2` |
| `luminor-cdr-spool` no pacote Debian | `d4234850c07e4110b3c34d75e2edfba39587ee504de30b11042c701ab3237ceb` |

O pacote de configuração e o spool são `0.1.0~unified4`. SIP Trace permanece `0.1.0~unified2`. Os quatro pacotes-base conferiram com o inventário existente, incluindo OpenSIPS `3.6.10-1` e a dependência RTPengine `12.5.1.31-1`. Os manifestos interno e externo e a leitura consultiva da CLI conferiram. O tar local fica no ambiente de integração.

A disponibilidade comercial depende da homologação integral e das decisões de release do responsável. O PR segue em draft enquanto houver bloqueios da [matriz](TEST_MATRIX.md).
