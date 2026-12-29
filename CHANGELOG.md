# Histórico de versões

## v0.1.0 · candidata interna 85ad1e3f

### Telefonia e mídia

- Integra OpenSIPS 3.6 LTS com B2BUA, RTPengine e políticas de roteamento publicadas pelo plano administrativo. O ensaio integrado confirmou manipulação de números, failover após SIP 503, rollback e continuidade de uma chamada durante a parada da API, do Node Agent e do PostgreSQL. [Ensaio integrado](docs/installation/v0.1.0-qualification-report.md#ssh-console-e-recuperação-no-ensaio-integrado-de-85ad1e3f)
- Valida PCMA e PCMU com transcodificação fixa para G.729, SDP nas duas pernas, RTP e RTCP bidirecionais e retorno à ponte G.711 após rollback. A ordem RTP após renegociação PCMU ↔ G.729 conserva um critério próprio na matriz. [Prova das chamadas de oferta inicial](docs/installation/v0.1.0-qualification-report.md#chamadas-g711-e-g729-no-manifesto-85ad1e3f)
- Valida PCMA ↔ Opus nas duas orientações, com renegociação, RTP, RTCP e associação de listeners nomeados ao SIP Ladder. [Chamadas e ciclo de rollback](docs/installation/v0.1.0-qualification-report.md#pcma-e-opus-com-listeners-nomeados-em-85ad1e3f)
- Valida SIP mTLS e mídia RTP em endereços separados após restauração e reboot. A chamada de controle confirmou TLS 1.3 nas duas pernas SIP, RTP bilateral e SIP Ladder. [Prova em duas VMs](docs/installation/restored-clean-debian13.md#restauração-mtls-e-endereços-sip-e-rtp-em-85ad1e3f)

- Valida PCMA sobre SRTP nas duas pernas de uma chamada mTLS 1.3 entre redes privadas roteadas. A captura confirmou ancoragem no SBC, áudio bidirecional e remoção da sessão após BYE. [Prova instalada](docs/installation/v0.1.0-qualification-report.md#mtls-e-srtp-em-redes-privadas-roteadas)

- Valida DTMF RFC 4733 direto em SRTP. A conversão com SIP INFO reproduziu SIP 503 sob a admissão W2 nos dois arranjos de perna e bloqueia a homologação dessa funcionalidade. [Provas e hashes](docs/installation/v0.1.0-qualification-report.md#conversão-dtmf-sob-admissão-de-codecs)

### Administração e observabilidade

- Integra Management API, Node Agent, Console 2.0 e `luminorctl`. A CLI consulta o estado do cluster PostgreSQL efetivo. A validação local confirmou RBAC, TOTP e revogação de sessões. [API](docs/installation/management-api.md) · [CLI](docs/installation/luminorctl.md) · [Console](docs/development/console-v2/ENTREGA.md)
- Integra CDR, SIP Ladder e Routing Trace. O snapshot integral conserva configurações, journals, filas e o histórico no PostgreSQL. O destino limpo conciliou três arquivos e dez tabelas do ensaio integrado e completou uma nova chamada. [Recuperação](docs/installation/restored-clean-debian13.md#snapshot-integral-da-candidata-85ad1e3f) · [Destino do ensaio integrado](docs/installation/v0.1.0-qualification-report.md#ssh-console-e-recuperação-no-ensaio-integrado-de-85ad1e3f)

### Instalação e distribuição

- Empacota a instalação offline para Debian 13 amd64 com 32 pacotes Debian, os utilitários de recuperação e os inventários de licenças. O instalador recusa a montagem de observabilidade quando apenas root pode atravessar a raiz. [Guia de instalação e operação](docs/installation/unified-debian13.md) · [Arquivo e SBOM da distribuição](docs/installation/v0.1.0-qualification-report.md#candidata-interna-com-a-validação-da-montagem)
- Vincula o SBOM da instalação a 501 pacotes verificados nas duas VMs do ensaio de recuperação. Os nove binários Go foram analisados contra a revisão registrada do catálogo oficial. [SBOM instalado](docs/installation/v0.1.0-qualification-report.md#sbom-da-instalação-de-85ad1e3f) · [Varredura dos binários](docs/installation/v0.1.0-qualification-report.md#varredura-dos-binários-go-da-candidata-85ad1e3f)

### Critérios pendentes de homologação

Esta candidata destina-se à validação interna. A entrega comercial exige concluir o cenário na topologia candidata, os critérios residuais de SIP e mídia e os controles externos previstos na matriz. A distribuição da RC.2 usa autorização própria. A etapa de 72 horas está dispensada e as medições históricas de capacidade continuam vinculadas às topologias e aos manifestos em que foram realizadas. [Matriz de aceite](TEST_MATRIX.md#rastreabilidade-da-definition-of-done-v010) · [Procedência da RC.2](docs/installation/transcoding-rc2.md)
