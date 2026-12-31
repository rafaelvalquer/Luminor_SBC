# Packet Capture no Console 2.0

O executor local usa `tcpdump` e o Console chama a Management API. A API autentica a sessão, verifica a permissão da ação e transmite o PCAP por streaming. A identidade do serviço da API recebe acesso ao socket sem capabilities de rede. O PCAP fica em armazenamento privado do nó e tem acesso por proprietário. O instalador e o login conservam a captura desabilitada até o provisionamento explícito abaixo.

## Provisionamento do nó

1. Use um bundle verificado que inclua `bin/luminor-packet-capture`, `units/luminor-packet-capture.service` e `sysusers/luminor-packet-capture.conf`. O instalador Alpha aplica o schema 23. Em atualização da integração `615a2f00`, ele identifica a migração legada pelo catálogo PostgreSQL, completa as tabelas RTCP do Core e preserva a auditoria, as concessões e as revogações anteriores. Preserve o backup anterior à atualização para recuperar o schema anterior.
2. Provisione um filesystem dedicado em `/var/lib/luminor-packet-capture`, separado do sistema, banco, CDR e journals. O diretório de estado deve pertencer a `luminor-capture` com modo 0700. Monte com `nosuid,nodev,noexec`. O executor reserva espaço antes de iniciar, mede o espaço durante a captura e exclui arquivos expirados.
3. Defina `/etc/luminor/sbc/packet-capture.json` como arquivo regular `root:root` 0644, com a identificação do nó e o inventário aprovado a partir da configuração instalada e ativa. Cruze endereços com `ip -br addr`, listeners com os artefatos OpenSIPS aplicados e intervalos RTP e RTCP com a configuração efetiva do RTPengine. Inclua somente endereços locais dedicados ao serviço. O executor confere o SHA-256 dos arquivos, as portas SIP e a faixa de mídia declaradas e o vínculo endereço–interface no Linux. Refaça o inventário após mudanças. Para SIP TLS, inclua o listener em `sip_tcp`. A captura conserva os dados cifrados. Para RTP e RTCP separados, declare intervalos sem sobreposição. Para mídia multiplexada na mesma faixa, use o perfil combinado. Perfis sem parâmetros verificáveis ficam indisponíveis. A configuração de mídia atual usa `interface`, `port-min` e `port-max` explícitos no arquivo efetivo do daemon principal.
4. Instale os componentes na janela de manutenção. O grupo de acesso ao socket pertence exclusivamente à API. Preserve os grupos Linux de suporte existentes.

```bash
release=/opt/luminor/sbc/alpha/current
sudo systemd-sysusers "$release/sysusers/luminor-packet-capture.conf"
sudo chown luminor-capture:luminor-capture-api /var/lib/luminor-packet-capture
sudo chmod 0700 /var/lib/luminor-packet-capture
sudo install -m 0644 "$release/units/luminor-packet-capture.service" /etc/systemd/system/
sudo install -d /etc/systemd/system/luminor-sbc-api.service.d
printf '[Service]\nSupplementaryGroups=luminor-capture-api\n' |
  sudo tee /etc/systemd/system/luminor-sbc-api.service.d/packet-capture.conf >/dev/null
sudo systemctl daemon-reload
sudo systemctl start luminor-packet-capture.service
sudo systemctl restart luminor-sbc-api.service
```

Exemplo de estrutura. Substitua os endereços, portas e hashes pela configuração efetiva, incluindo as interfaces autorizadas de cada instância quando aplicável.

```json
{
  "node": "sbc-01",
  "allow_any": false,
  "allow_general": false,
  "config_sha256": {
    "opensips.cfg": "SHA256_DE_ETC_LUMINOR_SBC_OPENSIPS_CFG",
    "rtpengine.conf": "SHA256_DE_ETC_LUMINOR_SBC_RTPENGINE_CONF"
  },
  "bindings": [{
    "interface": "ens18.100",
    "address": "192.0.2.20",
    "sip_tcp": [5081],
    "sip_udp": [5080],
    "rtp": [{"from": 42000, "to": 42099}],
    "rtcp": [{"from": 42100, "to": 42199}]
  }]
}
```

A política aceita `default_seconds`, `max_seconds`, `default_bytes`, `max_bytes`, `retention_seconds`, `total_bytes` e `min_free_bytes`. Os valores iniciais são 60 segundos, 300 segundos, 100 MB, 500 MB, 24 horas, 1 GB e 512 MiB de reserva. Tempo, tamanho, retenção e volume total podem ser reduzidos. O piso de espaço livre pode ser aumentado. Há uma captura ativa e até dois downloads simultâneos por executor. Um limite de tamanho preserva apenas registros PCAP completos. O armazenamento físico continua vinculado ao volume dedicado durante reinicializações.

## Operação da captura

Abra **Diagnóstico → Packet Capture**. Selecione uma interface disponível, confira o perfil SIP e limite o escopo aos endpoints da ocorrência. Use o botão **Iniciar captura** somente após conferir o escopo. Fechar o navegador preserva a tarefa no executor. Use o histórico para acompanhar tempo, bytes e contadores, parar, baixar o PCAP ou excluir o registro. As capturas valem a partir do início e o filtro por endpoint pode incluir diálogos simultâneos.

Administração do nó é requisito. A migração concede ações básicas ao papel `admin`. A autorização adicional `packetcapture:full` deve ser concedida pelo mantenedor da política de identidade para mídia, `any`, TCP e UDP genéricos, tráfego geral e métricas do nó. Capturas amplas podem incluir voz e sinalização sensível. `any` e tráfego geral dependem também de consentimento explícito na configuração do nó. Em instalações multi-tenant, habilite somente para administradores de infraestrutura autorizados a ver o tráfego do nó. O fluxo atual representa um nó local. Arquivos baixados permanecem sujeitos à política de armazenamento e retenção do suporte.

Para desativar o serviço, pare `luminor-packet-capture.service` e retire o drop-in específico da API. Recarregue o systemd e reinicie a API. O executor encerra o subprocesso, preserva os arquivos finalizados e reconcilia capturas interrompidas ao voltar. Encaminhe os logs operacionais e eventos de auditoria apenas ao armazenamento autorizado. [Management API](management-api.md#packet-capture) · [Node Agent](node-agent.md#executor-local-de-packet-capture)

Na Hostinger, o manifesto `676f10f1` confirmou o provisionamento temporário, a captura Somente SIP no loopback, o download autenticado, a exclusão e a revogação. A desmontagem preservou os processos de telefonia e a revisão aplicada. [Evidência de instalação e captura](v0.1.0-qualification-report.md#packet-capture-no-console-da-composição-676f10f1)

## Prova instalada no bundle 43a924bf

No Ryzen, uma VM Debian 13 sem NIC instalou `43a924bf` e provisionou o executor em filesystem ext4 separado, com a API e a unidade systemd da candidata. Os hashes dos dois processos em execução conferiram com os binários empacotados. A captura SIP restrita ao loopback recebeu as seis mensagens OPTIONS da fixture.

A API respondeu 401 às consultas anônimas de opções e download. O download autenticado retornou 200 e o PCAP foi validado pelo identificador SIP da fixture. A exclusão retornou 204 e uma nova tentativa autenticada de download recebeu 404. A VM e o executor retornaram zero. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-sec2-packet-capture.VT1pey/evidence.hMlBni/SHA256SUMS` tem SHA-256 `5f0cc165d2bda0e8f9585cb595a1996c782bfd0d0b44db916356df5fa7a1d452`. A prova pela interface do Console permanece vinculada à instalação da Hostinger em que foi executada.
