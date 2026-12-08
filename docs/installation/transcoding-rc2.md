# Transcoding Engine RC.2 no laboratório

## Verificação do artefato

Use a [release privada v1.0.0-rc.2](https://github.com/rafaelvalquer/Luminor_Transcoding_Lab/releases/tag/v1.0.0-rc.2). A API autenticada confirmou a release `473687981`, marcada como pré-release, e a tag apontou para `3161bd6052fb5babdaa524b3e787462204447393`. Guarde o tarball, seu `SHA256SUMS` externo e as evidências em área privada excluída do Git. A distribuição é interna e o manifesto tem `external_distribution_authorized=false`.

Em Linux com Python 3 e binutils, execute:

```bash
python3 installer/verify-transcoding-rc2.py \
  /private/luminor-transcoding-engine-1.0.0-rc.2-linux-x86-64-internal.tar.gz \
  /private/SHA256SUMS
```

O tarball conferiu com o digest do asset autenticado e com a soma externa. O verificador confirmou o inventário dos dois prefixos, o manifesto, o SBOM CycloneDX 1.5, os arquivos de licença, os checksums das bibliotecas estáticas e os dois links `libbcg729.so → libbcg729.so.0`. Os dois ELFs são x86-64, têm SONAME `libbcg729.so.0`, dependem de `libc.so.6` e requerem `GLIBC_2.2.5` em suas tabelas de símbolos. A troca de um byte no tarball e a lista de somas externa inválida foram recusadas em Debian 13.7 com binutils 2.44.

| Arquivo | SHA-256 |
| --- | --- |
| Tarball interno | `63792ebdd7a6df3b4a11950c7d03f15eba1016529cc35256ed5a72769f104f50` |
| `reference/lib/libbcg729.so.0` | `d710246a5350d00055d171c01b7446c2151b074d24f85cb87d0082fa3de08d8d` |
| `optimized/lib/libbcg729.so.0` | `0e681d9805e787a8976a9b655225dad75c410800b07ee747fdb1ef0e9db4b33b` |

O upstream Belledonne Communications aponta a tag `1.1.1` para `faaa895862165acde6df8add722ba4f85a25007d`, presente no manifesto das duas variantes junto do backport `53d06732711b8b03d292a4218c9570ec464cb751`. As variantes exportam as sete funções da biblioteca Debian `1.1.1-3+deb13u1` instalada na bancada. A correspondência de símbolos comprova compatibilidade estática de ABI para esse conjunto. A equivalência de áudio e a qualificação comercial da Reference aguardam comparação funcional no SBC.

## Prova local de dois processos

Execute apenas em namespace descartável com loopback ativo, sem rede externa e com `/tmp` executável em tmpfs. O tmpfs fornece dispositivo e inode comparáveis ao cruzar `/proc/PID/maps` com o arquivo aberto. No overlay da bancada, o número do dispositivo divergiu e a verificação recusou a identidade.

```bash
docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges \
  --tmpfs /tmp:rw,exec,nosuid,nodev,mode=1777,size=32m \
  -e PYTHONDONTWRITEBYTECODE=1 -v "$PWD:/src:ro" -v "$RC2_ASSETS:/private:ro" \
  --entrypoint python3 luminor-sbc-lab:candidate-20261129 \
  /src/lab/verify-rc2-dual-rtpengine.py \
  /private/luminor-transcoding-engine-1.0.0-rc.2-linux-x86-64-internal.tar.gz \
  /private/SHA256SUMS
```

Em duas execuções, RTPengine 12.5.1.31-1 com glibc 2.41 abriu NG em `127.0.0.1:22230` para Reference e `127.0.0.1:22231` para Optimized. As ofertas G.729 alocaram nas faixas 30000–30099 e 30100–30199, respectivamente. Cada processo exibiu no mapa somente seu ELF e o SHA-256 medido coincidiu com a tabela. A consulta da sessão cruzada falhou e ambos os processos ficaram sem sessões após DELETE. Os três testes existentes de decisão de encaminhamento passaram.

Evidências locais em `.worktrees/rc2-private-artifact` nesta bancada:

| Registro | SHA-256 |
| --- | --- |
| `artifact-verification.json` | `43f2a17bbb434875a9520363964fa320e1b4c87924f989114c579e86a0629719` |
| `dual-rtpengine.json` | `01dbdd938ec24265c67ce85fcae26910b10f889d36abf18407c02a288bd29c22` |
| `dual-rtpengine-repeat.json` | `a1616f44f67a2f32be376b1f650887ce010c648f148fad298e17f0568bdd028d` |

## Operação e pendências

A prova de bancada cobre carga ELF e controle NG em USERSPACE. O próximo incremento comprova a instalação imutável em `/opt/luminor/transcoding-engine/1.0.0-rc.2`, saúde por instância, sandbox systemd e tabelas kernel exclusivas. Mantenha o serviço legado até validar a migração e observar a drenagem. A ativação persistente depende ainda de afinidade OpenSIPS, cancelamento, rollback, comparação de áudio, SRTP e CAC por recurso. Use a fila exclusiva para homologação funcional na Lightsail e bancada dedicada para capacidade e ISA.
