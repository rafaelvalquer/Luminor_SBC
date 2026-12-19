# Node Agent local

O Node Agent consulta as unidades do OpenSIPS e do RTPengine e o controle NG local. Ele oferece `GET /v1/health`, `GET /v1/media/sessions` e `POST /v1/config/compile` por HTTP sobre socket Unix. A saúde retorna 200 quando as duas unidades estão ativas e o RTPengine responde, ou 503 quando essas condições falham.

No host de build com Go 1.26.12 ou compatível, gere o binário.

```bash
GOOS=linux GOARCH=amd64 CGO_ENABLED=0 go build -trimpath \
  -o luminor-node-agent ./apps/node-agent
```

Na VM Debian 13, provisione o usuário de sistema `luminor-agent` e o grupo `luminor-control`. Instale o binário em `/opt/luminor/sbc/bin/luminor-node-agent` e a unidade `infrastructure/systemd/luminor-sbc-agent.service` no systemd. A unidade cria `/run/luminor-sbc-agent` com permissão 0750. O agente abre o socket com modo 0660. Conceda acesso ao grupo somente às contas que devem consultar o estado operacional.

Durante a validação na bancada, inicie as engines e o agente e consulte com uma conta autorizada:

```bash
curl -i --unix-socket /run/luminor-sbc-agent/control.sock http://localhost/v1/health
curl --unix-socket /run/luminor-sbc-agent/control.sock http://localhost/v1/media/sessions
```

Repita a consulta de saúde com uma engine indisponível e verifique 503. Confirme que um usuário sem acesso ao grupo não consegue abrir o socket. Para montar o compilador, instale o Python 3 e mantenha os arquivos e diretórios graváveis apenas por root.

- `engines/opensips/compile-trunks.py` → `/opt/luminor/sbc/lib/opensips/compile-trunks.py`
- `engines/opensips/routing_numbers_v2.py` e `routing_plan_v2.py` → `/opt/luminor/sbc/lib/opensips/`
- `engines/opensips/templates/p0.cfg` → `/opt/luminor/sbc/lib/opensips/templates/p0.cfg`

O agente recebe um perfil JSON nessa operação, compila o perfil em um diretório temporário e retorna o artefato.

O DEB e o bundle Alpha incluem os módulos Python junto ao compilador. O ensaio conferiu o manifesto, o hash legado com `python3 -I` após extrair o DEB e a lista do bundle reconstruído para `6be1872`. Essa verificação testa os artefatos, sem instalá-los na Lightsail.

## Validação de configuração OpenSIPS

O usuário do agente precisa ler os módulos e executar o inicializador do OpenSIPS instalado pelo pacote de configuração. A rota local `POST /v1/config/validate` recompila o perfil e compara seu artefato com `X-Luminor-Artifact-SHA256`. O inicializador verifica o manifesto dos módulos e executa `opensips -C` em um arquivo temporário privado. O executor publica o artefato compilado byte a byte. A variável `LUMINOR_OPENSIPS_MODULE_DIR` é opcional e permite reconhecer revisões gravadas pelo executor anterior com um prefixo `mpath`.

A validação nativa utiliza o preparador em /usr/lib/luminor/sbc/opensips-runtime.sh, distribuído pelo pacote de configuração. Instale o pacote de módulos da mesma versão. O preparador valida os hashes e prioriza esses módulos, usando a mesma ordem de busca da unidade de sinalização. Arquivos ausentes ou divergentes tornam a validação indisponível.

## Executor local de Packet Capture

O executor irmão `luminor-packet-capture` usa um socket Unix próprio em `/run/luminor-packet-capture/control.sock`. Somente a identidade administrada da API entra no grupo exclusivo do socket. O agente de status e configuração conserva sua unidade e seu conjunto de capabilities. O executor e seu subprocesso `tcpdump` executam como `luminor-capture` com `CAP_NET_RAW`, sem shell e com `NoNewPrivileges`. A interface real, os filtros e a política de configuração são validados no nó antes de iniciar a coleta.

O executor registra no journal as transições por identificador e responsável, sem payload SIP/RTP, filtro ou caminho privado. As métricas agregam atividade, bytes utilizados, descartes, estados e motivos de limite. A recuperação após reinicialização marca registros deixados ativos como falhos e remove PCAPs cuja finalização ficou interrompida. [Provisionamento do executor](packet-capture.md)
