# ARCHITECTURE.md — Arquitetura do SBC na baseline

Base: `55daf2c190dffe94be1d90b7129c36ad043c922e`

## 1. Visão geral

O SBC é composto por:

- **OpenSIPS 3.6 LTS** (B2BUA) — processamento de SIP, sinalização, SDP, admission control e
  controle de chamadas.
- **RTPengine** — processamento de RTP/RTCP, encaminhamento de mídia, codecs (G.711, G.729,
  Standard, Luminant) e possibilidade de kernel forwarding do encaminhamento RTP.
- **Plano de controle (Go)** — aplicativos: `admin-bootstrap`, `cdr-spool`, `config-deploy`,
  `luminorctl`, `management-api`, `node-agent`, `sip-trace-collector`, `web-console`.
- **Banco de dados** — identity e configuration (PostgreSQL via pgx/sqlc conforme o plano).
- **Infraestrutura** — instalação Debian 13, systemd, firewall, Caddy.

## 2. Módulos de mídia (modos de chamada)

- Bridge (pass-through de mídia, sem codec).
- Pass-through G.711.
- Pass-through G.729.
- Transcoding Standard (codecs externos).
- Transcoding Luminant (engine interna RC).

## 3. Kernel Fast Path

Modos declarados: `AUTO`, `KERNEL`, `USERSPACE`.

- No modo `AUTO`, o sistema deve detectar o módulo de kernel e distinguir sessões
  efetivamente aceleradas de sessões processadas em userspace.
- Transcoding permanece em userspace.
- O módulo de kernel não pode ser exigido para instalação básica.
- O Fast Path da Performance Lab 2.0 recebe somente fluxos explicitamente autorizados;
  fluxos não elegíveis permanecem no caminho convencional.

## 4. Responsabilidades preservadas pela linha de pesquisa

A primeira linha tecnológica (**Luminor Media Fast Path**) não substitui o dataplane
convencional; ela busca reduzir o custo computacional de encaminhamento RTP sem alterar o
conteúdo do áudio nem as responsabilidades de um Session Border Controller (segurança,
routing, sessões, SDP, DTMF, RTCP, renegociação, fallback, observabilidade e encerramento).

## 4.1 Estrutura do código na baseline

- `apps/`: `admin-bootstrap`, `cdr-spool`, `config-deploy`, `luminorctl`, `management-api`,
  `node-agent`, `sip-trace-collector`, `web-console` (plano de controle em Golang).
- `engines/opensips/`: fontes, patches e templates do OpenSIPS 3.6 LTS (trunks e rotas).
- `engines/rtpengine/`: patches e templates do RTPengine.
- `database/migrations/`: migrações do banco administrativo (identity e configuration).
- `infrastructure/systemd/`: unidades systemd do SBC (signaling, media, rtcp, routing,
  cdr-spool, deploy, etc.).
- `internal/`, `lab/`, `docs/`, `installer/`: utilitários, scripts de laboratório, documentação
  e instalação.
- `MASTER_DEVELOPMENT_PLAN.md.txt`, `PROJECT_STATUS.md`, `TEST_MATRIX.md`: documentos de
  referência do plano e matriz de testes.

## 5. Fontes

- `MASTER_DEVELOPMENT_PLAN.md.txt` (seção 8 e 17.5).
- Documentação de OpenSIPS e RTPengine utilizados na homologação.
- `PROJECT_STATUS.md` e `TEST_MATRIX.md` do baseline.
