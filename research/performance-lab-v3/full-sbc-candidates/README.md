# Variante de poller para o Perfil F

O executor histórico da Hostinger usa um RTPengine, duas vCPUs para o SBC e os serviços administrativos e de observabilidade do Perfil F. A variante muda somente o limite de eventos que o poller lê a cada iteração. O controle conserva o padrão 128 e o candidato solicita 16. Ambos usam o mesmo binário histórico e registram o argv efetivo, o hash do executável e os mapeamentos de `libbcg729` observados no início e no fim da carga.

A opção aparece na ajuda do binário histórico e na documentação `docs/rtpengine.md` da fonte local `rtpengine-mr12.5.1.31`. A campanha P4 anterior motivou a comparação. A eficácia com a composição completa do Perfil F ainda precisa ser medida.

Em Linux com Python 3.12 ou posterior, use o arquivo original da suite, sua sobreposição histórica de seis arquivos e o binário apontado pelo relatório. Os dois destinos devem ser novos.

```bash
historico=/var/tmp/luminor-p8-capture.6pLLLfUp
python3 -B prepare_profile_f.py \
  --archive "$historico/suite.tar.gz" \
  --overlay "$historico/overlay.tar.gz" \
  --rtpengine "$historico/combined/bin/rtpengine" \
  --destination "$CONTROLE_NOVO" --variant reference
python3 -B prepare_profile_f.py \
  --archive "$historico/suite.tar.gz" \
  --overlay "$historico/overlay.tar.gz" \
  --rtpengine "$historico/combined/bin/rtpengine" \
  --destination "$CANDIDATO_NOVO" --variant poller16
```

O preparador verifica os hashes históricos, confirma `--poller-size` na ajuda do executável e extrai a suite em diretório privado. O hash da sobreposição fica em `profile-f-variant.json`, junto com os hashes da suite base e do verificador efetivamente instrumentado. A saída JSON informa `manifest_sha256`, que autentica `MANIFEST.sha256` para o executor. Use a raiz preparada no parâmetro `--candidate-suite` e esse hash em `--candidate-manifest-sha256`. Separe os diretórios de evidências e reutilize o runtime original, as mesmas reservas de CPU, o gerador, a configuração administrativa, os coletores e o roteiro de navegador.

O verificador grava o argv e o SHA-256 em `state/media-process.json` antes de liberar a carga. Preserve esse arquivo junto ao `result.json`. Ele contém também os mapeamentos do codec no início e no fim do teste. A variante é opt-in e o rollback do laboratório consiste em selecionar a cópia `reference`.

A verificação offline compilou o verificador histórico modificado, provou a diferença de um único argumento e validou a extração privada, os hashes do manifesto e a recusa de um destino existente com um arquivo sintético. O [canário da Hostinger](../results/SBC-COMPLETO.md#primeira-comparação-completa-em-carga-mista) confirmou a flag e a biblioteca no processo.
