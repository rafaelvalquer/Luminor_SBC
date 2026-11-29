# Node Agent local

O Node Agent consulta as unidades do OpenSIPS e do RTPengine e o controle NG local. Ele oferece `GET /v1/health`, `GET /v1/media/sessions` e `POST /v1/config/compile` por HTTP sobre socket Unix. A saúde retorna 200 quando as duas unidades estão ativas e o RTPengine responde, ou 503 quando essas condições falham.

No host de build com Go 1.24 ou compatível, gere o binário:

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

Repita a consulta de saúde com uma engine indisponível e verifique 503. Confirme que um usuário sem acesso ao grupo não consegue abrir o socket. Para montar o compilador, instale o Python 3 e copie os dois arquivos do repositório para estes caminhos, com diretórios e arquivos graváveis apenas por root:

- `engines/opensips/compile-trunks.py` → `/opt/luminor/sbc/lib/opensips/compile-trunks.py`
- `engines/opensips/templates/p0.cfg` → `/opt/luminor/sbc/lib/opensips/templates/p0.cfg`

O agente recebe um perfil JSON nessa operação, compila o perfil em um diretório temporário e retorna o artefato.

## Validação de configuração OpenSIPS

O usuário do agente precisa ler os módulos e executar o inicializador do OpenSIPS instalado pelo pacote de configuração. A rota local `POST /v1/config/validate` recompila o perfil e compara seu artefato com `X-Luminor-Artifact-SHA256`. O inicializador verifica o manifesto dos módulos e executa `opensips -C` em um arquivo temporário privado. O executor publica o artefato compilado byte a byte. A variável `LUMINOR_OPENSIPS_MODULE_DIR` é opcional e permite reconhecer revisões gravadas pelo executor anterior com um prefixo `mpath`.

A validação nativa utiliza o preparador em /usr/lib/luminor/sbc/opensips-runtime.sh, distribuído pelo pacote de configuração. Instale o pacote de módulos da mesma versão. O preparador valida os hashes e prioriza esses módulos, usando a mesma ordem de busca da unidade de sinalização. Arquivos ausentes ou divergentes tornam a validação indisponível.
