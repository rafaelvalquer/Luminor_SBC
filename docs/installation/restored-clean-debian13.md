# Restauração integrada em Debian 13 limpo

## Restauração da composição Standard/W2

O snapshot dual de bancada usa `--include-alpha` e formato 3. Preserve o digest confiável do manifesto e provisione o destino com o mesmo trio, a composição habilitada e os mesmos recursos SIP e RTP. A captura exige que a sinalização, os dois relays e os gravadores estejam parados. O restore valida os três arquivos de configuração com o digest autenticado, mantém as unidades guardadas durante a transação e usa a testemunha do PostgreSQL para retomar após uma interrupção. Use `--recover` no mesmo destino quando houver estado pendente. A prova com cortes no Ryzen aprovou a retomada em três cenários com o mesmo backup somente leitura. [Contrato e evidências](../architecture/standard-w2-media-composition.md#instalação)

Na bancada Ryzen com o manifesto de distribuição `91ac0f0b`, a origem instalada publicou a revisão, completou as chamadas Standard SRTP e W2 PCMU/G.729 e projetou uma tentativa de cada relay no PostgreSQL. A captura formato 3 inventariou 15 arquivos, incluindo `opensips.cfg`, `rtpengine.conf` e `rtpengine-standard.conf`. O manifesto do snapshot tem SHA-256 `45e7970bde48c90f319d6ebb5fc4a76c11b6b41262ed05b3298ab013294a555e`. A imagem foi verificada no diretório privado de `LuminorP7Recovery:/root/luminor-p7/v010-dual-restore-proof.OOYFBGfP`. A primeira tentativa de restauração foi recusada antes de publicar os arquivos porque a unidade Standard ainda não satisfazia a checagem de quiescência. Na repetição, a fixture completou a partida e confirmou a parada das unidades antes de chamar o restaurador.

### Restauração e reboot em b84b7053

Duas VMs Debian 13 sem NIC no Ryzen instalaram o arquivo `b84b7053` com Alpha `739e57ce`. A origem confirmou uma chamada por relay e capturou um snapshot formato 3 com 14 arquivos. O destino recusou o digest incorreto sem alterar o inventário nem o histórico. Com o digest correto, restaurou as três configurações de telefonia e os registros da origem.

Standard SRTP e W2 PCMU ↔ G.729 passaram após a restauração e após o reboot. A revisão e as configurações conferiram entre os dois boots do destino. O PostgreSQL registrou três tentativas por relay e as portas NG 2223 e 2224 terminaram sem sessões. A API mostrou as duas instâncias opcionais RC.2 fora de escopo e zero incidentes abertos para elas nos dois boots. A CLI instalada conferiu com o pacote.

O host e os três estágios da VM retornaram zero. O manifesto do backup tem SHA-256 `13044af91b2b680f0cce2926a43111c29b4c1d7d290cf1f1891d2792db8bafbd`. O backup montado somente para leitura manteve o SHA-256 `184a2786f7ea3a11436eb5cc361ed2bf18a231fbb7f25983086cdc22c7a075e8`. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-b84b-recovery.Ys3Dda/evidence.KgHggu/SHA256SUMS` tem SHA-256 `f656c6e7a7d4338728343cca1fb742d371063c955b2df1eaea503d46ba723673`.

O inventário pós-reboot registrou 501 identidades Debian. As duas gerações do SBOM instalado no Ryzen conferiram, com 606 componentes e SHA-256 `25997b0a119580b2a3f9c2de7c0bbedc61ef99c5e05f201748576275766a7e5d`. O inventário e o SBOM ficam ao lado dos arquivos da Hostinger na cópia de entrega.

### Restauração e reboot em c2c15fee

Duas VMs Debian 13 sem NIC no Ryzen instalaram o arquivo exato `c2c15fee` com Alpha `0a42ebcf`. A origem criou um snapshot de formato 3 com 14 arquivos. O destino limpo recusou um digest incorreto antes de restaurar a configuração e o histórico com o digest correto.

Standard SRTP e W2 PCMU ↔ G.729 passaram depois da restauração e após um novo boot. Os IDs de boot foram distintos, e o estado persistido conferiu entre ambos. O PostgreSQL terminou com três tentativas por relay, e as portas NG 2223 e 2224 ficaram sem sessões. O SHA-256 da CLI instalada conferiu, e o inventário pós-reboot coincidiu com as 501 identidades Debian do SBOM instalado.

O host e os três boots retornaram zero. O SHA-256 da imagem de backup, montada somente para leitura, permaneceu `58b28dc36dacbfc47c8d1729f84f970aa80c806963789a6a3cefaba757c2b0d9`. O manifesto do snapshot tem SHA-256 `312d95e0e1ace7b6ce6400a8802e4356853ffb4b76c75c26c9c52903cadaedbe`. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-pcma2-cli-recovery.arudvl/evidence.jBrT2c/SHA256SUMS` conferiu com SHA-256 `c400d6d69795f220929426175d2d69162f12c9071b460869d40ca03355f04ae2`.

### Cortes e retomada da candidata 91ac0f0b

Os três cenários usaram o mesmo backup formato 3 com SHA-256 `d14790b3c156aeb10bf9dcf1399b6dfa62c051424b275cd997968d2aec353453` da imagem e `bf2dbb9079a98f2ea3add5fa065f0d53998354be92e26116f7a226dc5e95bac0` do manifesto. O Standard ficou impedido de iniciar durante a recuperação. Cada destino recuperado voltou com código 0 e respondeu `No pending observability restore` na segunda execução de `--recover`.

| Cenário | Resultado após reiniciar | Índice SHA-256 verificado |
| --- | --- | --- |
| Corte entre os dois arquivos de mídia | O rollback recuperou o inventário e os inodes do destino vazio. Uma nova chamada em cada relay gravou uma tentativa por modo no PostgreSQL | `833e630f4d4daa4ee14ff30510ae6f382d7498a0d4978bfb0a1b23c3a6a93e5b` |
| Novo corte durante o rollback | O rollback reiniciado recuperou o mesmo inventário. As duas chamadas pós-recuperação passaram com uma tentativa por modo | `77026c7ca33a3a5cd25872117a66052e06f28dbf12480f2ac24abb777144992b` |
| Corte após o commit PostgreSQL | A recuperação preservou os arquivos autenticados e os registros do snapshot. As chamadas pós-recuperação passaram e o PostgreSQL ficou com duas tentativas por modo | `216b4551bc7774c279a0bcf690e7b706cd351586a7b1d3fcad39865d3fbd8cd8` |

As evidências ficam em `LuminorP7Recovery:/root/luminor-p7/v010-dual-restore-proof.bVdMuyxJ/verified-prefix.sha256`, `LuminorP7Recovery:/root/luminor-p7/v010-dual-restore-resumed.YdbcX5DR/verified-rollback.sha256` e `LuminorP7Recovery:/root/luminor-p7/v010-dual-restore-commit.Xkb7YPMx/SHA256SUMS`. No segundo corte, o terminal escreveu o marcador após o prompt de login na mesma linha. O corte controlado preservou uma cópia verificada dos discos, e a retomada usou essa cópia. O ensaio pós-commit aceitou ambos os formatos do marcador. Os logs originais e os índices dos três cenários foram preservados.

### Restauração e reboot em be0404a1

Duas VMs Debian 13 sem NIC no Ryzen instalaram o manifesto `be0404a1`. A origem publicou a revisão com Standard SRTP e W2 PCMU/G.729, completou uma chamada em cada relay e capturou um snapshot formato 3 com 16 arquivos. O roteiro incluiu as três configurações de sinalização e mídia.

O destino recusou o digest incorreto e preservou o inventário de configuração e o histórico inicialmente vazio. Com o digest correto, restaurou uma tentativa de cada relay e os três arquivos de configuração. Concluiu uma chamada Standard e outra W2 antes e depois do reboot, com relays iniciados automaticamente. Após as chamadas posteriores à reinicialização, o PostgreSQL registrou três tentativas por relay e as duas portas NG terminaram com zero sessões. Os IDs de boot foram distintos. Os hashes das três configurações e o UUID do volume conferiram entre os boots.

O host e os três boots retornaram zero. A imagem de backup montada somente para leitura permaneceu com SHA-256 `691a03f967ce785d0f61a809e1530fdb3bb16ff1b5fa380f9277dfe7d863b88a`. O manifesto do snapshot tem SHA-256 `089d7c4371f51f6a18ba8edb4240f2fadd71243f57db84da41dedcfb7056ff85`. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-dual-be0404a1-recovery-r3.OcQWK7/evidence.HEhUhL/SHA256SUMS` foi verificado com SHA-256 `db63ad4b26fd3c35a60fd4dfabaaffc333dfda54710a46ddf1f9b14dd24b81fe`.

### Restauração e reboot em a83325aa

Duas VMs Debian 13 sem NIC no Ryzen instalaram o arquivo exato `a83325aa`, com Alpha `6fa02609`. A origem completou uma chamada Standard SRTP e uma W2 PCMU/G.729 e capturou um snapshot formato 3 com 14 arquivos, incluindo as três configurações. Na captura, o PostgreSQL tinha uma tentativa por relay e quatro observações RTCP. O roteiro rejeitou, em uma execução preliminar, o digest de `be0404a1` que ainda estava fixado no disco de entrada. Na repetição, o host gravou na entrada o digest que acabara de conferir no arquivo da candidata.

O destino recusou o digest incorreto do snapshot e preservou a configuração e o histórico inicial. Com o digest correto, restaurou as três configurações e uma tentativa por relay e completou uma nova chamada em cada relay. Após o reboot, os serviços iniciaram automaticamente. A VM repetiu as duas chamadas, confirmou os hashes de configuração e o UUID do volume e chegou a três tentativas por relay. Ambos os controles NG terminaram com zero sessões.

Host e os três boots retornaram zero. O manifesto do snapshot tem SHA-256 `f968836bd7044c298ac7499737899dd9b11ee340dd6bad31e7832e70913bf86e`, e a imagem do backup somente leitura manteve SHA-256 `0ca7a9a2a3b30296d450bc59a84a116a50a485d0a61331c1780321dc268b28b9`. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-dual-a83325aa-recovery-r2.q9Ck3a/evidence.QNQM3v/SHA256SUMS` tem SHA-256 `036d0dbc56159dfddcf63f7a35f46f0da7c222c4c3eed83cfc91a87ebcc77cff`. O marcador final do roteiro herdou o nome `BE0404A1_RECOVERY`. Os hashes de entrada e a verificação do Alpha em cada instalação identificam o ensaio como `a83325aa`.

### Restauração e reboot em b6216561

Duas VMs Debian 13 sem NIC no Ryzen instalaram o arquivo `b6216561` e confirmaram o Alpha `dd0dded7`. A origem completou uma chamada Standard SRTP e uma W2 PCMU ↔ G.729 e capturou um snapshot formato 3 com 14 arquivos, incluindo as três configurações. O destino recusou o digest incorreto com o estado preservado. Com o digest correto, recuperou as três configurações e uma tentativa por relay.

As chamadas Standard e W2 passaram antes e depois do reboot. Os IDs de boot foram distintos, os hashes de configuração e o UUID do volume permaneceram iguais, e o PostgreSQL avançou de uma para três tentativas por relay. Os dois controles NG terminaram com zero sessões. O host e os três boots retornaram zero.

O manifesto do snapshot tem SHA-256 `d99abc8b1ac553ae18434c8510ad5021df1ab7ecd16b089b140585bc7e5c57cf`. A imagem do backup somente leitura manteve SHA-256 `eead2ea17ca1d482e4c61dca05adceab9671bf62ee3a00a148c700eac58b7d78`. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-dual-b6216561-recovery.JQ7zT8/evidence.W60Ikl/SHA256SUMS` tem SHA-256 `12269600441d4662685514977a8c050eba70f35ad37c438254c249eeebf27d69`.

### Restauração e reboot em 096f7a68

Duas VMs Debian 13 sem NIC no Ryzen instalaram o arquivo PCMA2 `096f7a68`. A origem publicou a revisão, completou chamadas Standard SRTP e W2 PCMU ↔ G.729 e capturou 14 arquivos no formato 3 com as três configurações. O destino limpo recusou o digest incorreto com o estado preservado, restaurou o backup somente leitura e completou chamadas nos dois relays.

Após reboot, as chamadas voltaram a passar. Os IDs de boot foram distintos e os hashes dos arquivos restaurados e o UUID do volume conferiram. O PostgreSQL ficou com três tentativas Standard e três W2, e as consultas NG terminaram vazias.

| Evidência | SHA-256 |
| --- | --- |
| Manifesto do snapshot | `39e25f6fadcaec695d7127bcb49f35a97edb741e0bfd1dfdb2b227c423832db6` |
| Imagem de backup somente leitura | `5437edb26e55c854f8dfbc3fde23ac06bfcfb1625698e1d9dc61caddef19bf70` |
| Índice da origem, destino e reboot | `7adb9210db2780e4a6cd483f28a7a6c47db313cd50e0c6c4585bef73c18949c3` |
| Inventário das 501 identidades Debian após reboot | `00c3e452584a5235fc736d19431c8f17fba2892e30b601d7ce7dd5f920888158` |

O índice verificado está em `LuminorP7Recovery:/root/luminor-p7/v010-w2-pcma2-recovery.B5AGLz/evidence.1JCDnJ/SHA256SUMS`. O host e os três boots terminaram com código zero. O Quality First aprovou o commit `e8369612`. [Pacote e prova de troca de portas](v0.1.0-qualification-report.md#troca-de-portas-no-trio-recompilado) · [Quality First](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/52738780546)

## Reboot normal do destino restaurado em 91ac0f0b

Um destino Debian 13 no Ryzen restaurou o snapshot autenticado da candidata dual em modo somente leitura. A primeira inicialização completou uma chamada SRTP pelo Standard e outra PCMU ↔ G.729 pelo W2. As projeções do PostgreSQL passaram de uma para duas tentativas por relay. O guest foi desligado normalmente.

A segunda inicialização usou os mesmos discos, com ID de boot distinto. O UUID de observabilidade e os SHA-256 de `opensips.cfg`, `rtpengine.conf` e `rtpengine-standard.conf` conferiram. Sinalização, relays e spool iniciaram automaticamente antes das novas chamadas. As duas tentativas anteriores por relay estavam presentes antes das chamadas, e os totais terminaram em três por relay. O NG 2223 e o NG 2224 confirmaram zero sessões. Os hashes da imagem de entrada e do backup permaneceram idênticos.

Os dois guests e o host retornaram zero. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-dual-91ac0f0b-clean-reboot.Y8GLGVX5/SHA256SUMS` tem SHA-256 `e6e975fac47da37e4d9edd130467b77616907426d2dba7dbe2229d5312f27534`.

## Restauração da W2 v5 a partir do próprio ensaio

A segunda VM Debian 13 no Ryzen instalou o arquivo W2 v5 do manifesto `53499f7a` e montou em somente leitura o backup da sequência SSH e Console da primeira VM. A tentativa com digest incorreto preservou o estado verificado. Com o digest correto, os três arquivos de configuração e as dez tabelas do PostgreSQL conferiram com a captura. O SHA-256 do disco de backup permaneceu idêntico. [Captura da origem](v0.1.0-qualification-report.md#instalação-e-captura-da-w2-v5-no-ryzen)

A chamada PCMA após o restore recebeu 503 da rota primária e 200 da alternativa, entregou oito pacotes RTP em cada direção e RTCP bilateral, completou BYE com 200 e deixou zero sessões no relay. A nova chamada preservou o histórico e elevou a contagem de cinco para seis sessões, de 27 para 34 CDRs e de sete para nove tentativas de roteamento.

Os 32 pacotes distribuídos conferiram nas duas VMs. O inventário completo do destino contém 501 pacotes, e o da origem com as ferramentas de instalação por SSH contém 509. Duas gerações do SBOM CycloneDX 1.5 do destino passaram a validação de schema e produziram bytes idênticos, com 606 componentes.

| Evidência | SHA-256 |
| --- | --- |
| Índice do ensaio encadeado | `75c5930797b036149ee5a891436e7a75d6f9a1995752c1b52676ac9bc0c5aa99` |
| Índice do destino | `7b0bb91507678013ea984dde66779ade84eda8735d4c13277dc0277d65070f8e` |
| PCAP da chamada após o restore | `ef3bf95738ccf14436084809d1b9caf084350f0fca1cc530b407e9bfff90ee5a` |
| Inventário instalado do destino | `e2442916009a62ee6619f2826d162d73c16df5f3bf9c8547e3f7cca36a698ce7` |
| SBOM instalado do destino | `f3ed990f74210db07c91c551082eba4b7de601a4cf9449c5b95abeb0ec547a61` |
| `INSTALLED-SBOM.sha256` | `f6ca2d11250927ceb4f28e2804b1dc1e490fa38d3bf1a880825c394c23c0dfb5` |

As evidências ficam em `LuminorP7Recovery:/root/luminor-p7/v010-g722-v5-integrated.rTsz2r`. A cópia de entrega inclui o inventário do destino, o SBOM instalado e seu índice.

### Reboot da W2 v5 restaurada

O Ryzen repetiu a restauração do mesmo backup somente leitura em Debian 13 QEMU e desligou o destino após uma chamada PCMA com failover. A segunda inicialização usou os mesmos discos, mudou o ID de boot e preservou o UUID do ext4 de observabilidade. Antes de originar nova chamada, a prova confirmou os três arquivos de configuração, as dez tabelas e o ELF ativo do RTPengine nos dois boots. O inventário após o reboot coincidiu byte a byte com os 501 pacotes usados no SBOM instalado.

A chamada após o reboot completou SIP 503 → 200, oito pacotes RTP por direção, RTCP bilateral e BYE 200, com zero sessões no relay. A nova chamada preservou o histórico e elevou os totais de seis para sete sessões, de 34 para 41 CDRs e de nove para 11 tentativas. O hash do disco de backup conferiu ao final.

| Evidência do reboot | SHA-256 |
| --- | --- |
| Índice | `84d0ad5b37bceb2d9c058bbb8d4aacc886dcc48179a64a8e4aa39fc33b71414d` |
| PCAP da chamada | `cda47e12b63928b3c133a8d6f3a1ce51f27cbdbb8141d776e31a4781658f6f05` |
| Estado após boot e antes da chamada | `f1ca3731b9f4a6390a46c0eb02d3327cd8a31586e61950634cf2e36027c73c01` |
| Estado após a chamada | `1e5beee6392c5e4d8ed096a23d0a61c91dcf0adbbda98b073cf34ebd39dd2aea` |

As evidências ficam em `LuminorP7Recovery:/root/luminor-p7/v010-g722-v5-reboot.RUtDDe`. O ensaio cobre o volume dedicado na topologia privada do Ryzen.

## Snapshot integral da candidata 85ad1e3f

A VM de origem Debian 13 QEMU offline instalou o manifesto `85ad1e3f` no Ryzen, durante a janela exclusiva coordenada pela trava da campanha. O ensaio confirmou a ausência dos emissores opcionais durante o mascaramento do spool e sua retomada após reativá-lo. A captura incluiu a recusa por quota, o histórico de codecs, a configuração Alpha, os journals, as filas e o PostgreSQL. O manifesto de snapshot no formato 2 registrou duas sessões, sete eventos CDR, 13 mensagens SIP Ladder, duas tentativas e duas janelas RTCP, com zero conflitos e observações RTCP na captura.

O disco de backup foi preservado em `LuminorP7Recovery:/root/luminor-p7/v010-85ad1e3f-p8.b0gRjQ/capture/backup.raw`. O índice de evidências da origem conferiu.

| Evidência da origem | SHA-256 |
| --- | --- |
| Manifesto do snapshot | `1cf7b2a33f6bef778621ffa4228226d1ae2141d55568f9b282f8878dc236a69d` |
| Disco de backup | `fa407bb2e6cd597110a0efd8bd26e2daeeb095d4cbfbb60474a5dbb6d3791601` |
| Índice de evidências | `ec948f1063aa9197398dabc1fca1f3b6fe2e9e757b971a19e56b8d4f33b6d404` |

A VM de destino iniciou com uma raiz Debian 13 limpa e montou o disco de backup em somente leitura. A tentativa com digest incorreto retornou erro e os hashes da configuração, os journals e as contagens SQL conferiram antes e depois dessa recusa. Com o digest correto, os três arquivos de configuração ativos conferiram byte a byte com o snapshot. As consultas autenticadas do histórico `mf1` e `m3` e o inventário dos 501 pacotes Debian instalados foram idênticos aos da origem. A chamada PCMA após a restauração entregou oito pacotes RTP por direção e RTCP bilateral, completou BYE e drenou a sessão no RTPengine.

O SHA-256 do disco de backup conferiu antes e depois do restore. O índice conjunto tem SHA-256 `dff3dad10db941fe570fb174617495d07edd97ad8a9ffebd083d9121ff526f94`, o índice do destino tem SHA-256 `e91c4875535b593538eae8ef6c1e648693d5ad311cef43727fd65f967f4237bb` e o resultado da chamada tem SHA-256 `60a3ba49fc619c512a974ffb49bf5d10142af1dab2a05411866bdb8a80bbea80`. As duas VMs desligaram normalmente e o executor confirmou a liberação da janela. [Candidata interna e SBOM](v0.1.0-qualification-report.md#candidata-interna-com-a-validação-da-montagem)

### Restauração mTLS e endereços SIP e RTP em 85ad1e3f

Duas VMs Debian 13 QEMU offline no Ryzen instalaram o manifesto `85ad1e3f`. A origem publicou o listener SIP mTLS em `192.168.56.21:5061` e usou `192.168.56.22` para mídia. O destino iniciou com mídia em `192.168.56.23` e montou o snapshot em somente leitura. A validação recusou uma chave TLS ausente e um digest incorreto. As comparações de estado confirmaram que as duas recusas preservaram a configuração e os registros verificados.

O restore recuperou o endereço de mídia `.22`. O reboot preservou os hashes da configuração, os endereços, as rotas e o histórico verificado pelo ensaio. A chamada após o reboot usou TLS 1.3 nas duas pernas SIP, produziu registros b2 do SIP Ladder e recebeu oito pacotes RTP em cada direção. A captura comprovou os quatro fluxos de entrada e saída esperados em `.22`, com os peers de bancada `.10` e `.30`. O NG seguiu restrito a `127.0.0.1:2223`. Os endereços pertencem à rede privada da fixture.

As evidências estão em `LuminorP7Recovery:/root/luminor-p7/v010-85ad1e3f-tls-address.gvYbGT`. O disco de backup preservado conferiu pelo SHA-256.

| Evidência | SHA-256 |
| --- | --- |
| Índice conjunto | `289c6c31e52e63bb1c87746e3fd67d57a85a909c759b40d0ba1f49ff7a976e49` |
| Manifesto do snapshot | `7259e3471e9f65ba5f613c29efcb092f88b917cb0da50b4f75d2740b40fa93ce` |
| Disco de backup | `86ae91e1015979cf8a9c789d4d1cdc50810aa6b68e8eedca39e2e5fc639b54d0` |
| Inventário de rede após reboot | `60aa878b2fb8100da275e096d581d61808791c0020eb61583c348ea79820d103` |
| PCAP após reboot | `98f8cc5eb52e6be062163b5fecfec24b2aca3b34aa4d87fe579d9fb4bdd589cd` |

### Restauração mTLS e endereços SIP e RTP em fdc94b59

Duas VMs Debian 13 QEMU offline no Ryzen instalaram o manifesto `fdc94b59` na janela exclusiva. A origem publicou SIP mTLS em `192.168.56.21:5061` e mídia em `192.168.56.22`. O destino iniciou com mídia em `192.168.56.23` e montou o disco de backup somente para leitura. A validação recusou chave TLS ausente e digest incorreto. Os controles compararam arquivos e estado antes e depois das recusas.

O restore repôs o endereço de mídia `.22`. O reboot preservou a configuração, os endereços, as rotas e o histórico autenticado. As chamadas de controle após restore e reboot acrescentaram um registro ao SIP Ladder em cada etapa e preservaram os hashes das exportações dos registros anteriores. A chamada após o reboot usou TLS 1.3 nas duas pernas SIP. O PCAP registrou os quatro fluxos RTP esperados com os peers `.10` e `.30`. O NG permaneceu em `127.0.0.1:2223`.

O inventário de 501 pacotes Debian foi idêntico na origem e no destino. O ensaio verificou os três pacotes W2 na versão `0.1.0~ngid8defer22+lab.opus6.dtmf1+w2deferred2` e conferiu o mesmo ELF RTPengine ativo na origem, no destino e após reboot. A validação do snapshot usou mídia RTP. [SRTP, DTMF e SBOM da instalação](v0.1.0-qualification-report.md#conversão-dtmf-instalada-no-manifesto-fdc94b59)

As evidências estão em `LuminorP7Recovery:/root/luminor-p7/v010-fdc94b59-tls-address.n9SuSd`. O disco de backup conferiu antes e depois do restore e o índice conjunto foi revalidado.

| Evidência | SHA-256 |
| --- | --- |
| Índice conjunto | `3007c68bc70c77f967ece68da1be0bcbbabedcb9582891b5caf6e03ac6d997d1` |
| Manifesto do snapshot | `91ebd7806a643c4f68bfe71d0b19d1df762325bd23109d04c6151ecac97c752c` |
| Disco de backup | `3f605fd86f68fa7defa6f552aa0216fb16e238ec388545cf9aa2e6a542fb81d9` |
| Inventário de rede após reboot | `60aa878b2fb8100da275e096d581d61808791c0020eb61583c348ea79820d103` |
| PCAP após reboot | `67d9eed3356450b3d2f8d70c2f2a179c2738b51c3632bb65f0dd143f09b0eda1` |

## Restauração do ensaio integrado em fdc94b59

Após o ensaio de instalação por SSH, Console, publicação, rollback e continuidade administrativa, a VM de origem no Ryzen capturou o snapshot com 5 sessões, 27 eventos CDR e 7 tentativas. Uma segunda VM Debian 13 instalou o mesmo manifesto, recusou o digest incorreto sem alterar o estado inicial e restaurou três arquivos de configuração e as linhas de dez tabelas a partir do disco somente para leitura.

A prova verificou o mesmo ELF ativo do RTPengine nas duas VMs. A nova chamada PCMA concluiu failover 503 → 200, entregou oito pacotes RTP por sentido, confirmou RTCP bilateral e terminou com BYE 200 e zero sessões NG. Os totais no destino passaram a 6 sessões, 34 CDRs e 9 tentativas. [Sequência, índices e PCAP](v0.1.0-qualification-report.md#ssh-console-política-e-recuperação-em-fdc94b59)

## Restauração de fdc94b59 em bb730d8d

Uma VM Debian 13 QEMU sem interface externa no Ryzen instalou `bb730d8d` e montou somente para leitura o disco de backup do ensaio integrado de `fdc94b59`. O SHA-256 do disco permaneceu `c2cdf74424ddd3d597f550ee85a0f2e8ee50687d54319806491110c9787f721b` antes e depois. O destino recusou um digest inválido do snapshot e preservou o estado inicial. A restauração com o digest correto conferiu três arquivos de configuração byte a byte e reconciliou os registros de dez tabelas com a origem.

Após o restore, a chamada PCMA completou failover SIP 503 → 200, entregou oito pacotes RTP por sentido, confirmou RTCP bilateral e fechou com BYE 200 e zero sessões NG. O destino preservou o histórico anterior e passou de cinco para seis sessões, de 27 para 34 eventos CDR e de sete para nove tentativas.

O inventário de 501 pacotes do destino coincidiu byte a byte com o da VM restaurada em `fdc94b59`. Os 32 pacotes distribuídos constam no inventário. Duas gerações do SBOM instalado de `bb730d8d` produziram o mesmo arquivo CycloneDX 1.5 de 606 componentes e passaram a validação de schema.

| Evidência | SHA-256 |
| --- | --- |
| Índice da restauração | `69ce9600d2c4da26d5cf53b926685dae3e61346b65dd85bb90b5ebbeb1fe9d44` |
| Captura da chamada pós-restore | `ad8748bb604b979a2f0b930de18bb51a0e8b955262c449efbe726af68c164249` |
| Inventário Debian colocado no SBOM | `469001efaa60427d311a7d63d358805c8447cbd91b04859b27797c3999008919` |
| SBOM instalado | `65e3ff17b7b1f34f16f8e9024f32bad8b0e36f805814dcd5d42724a2f2250e6f` |

As evidências ficam em `LuminorP7Recovery:/root/luminor-p7/v010-fdc94b59-postgres-port-release/cross-manifest-restore.btl2dz` e o inventário consolidado em `installed-sbom` no diretório da distribuição. [Arquivo e manifesto](v0.1.0-qualification-report.md#distribuição-interna-com-diagnóstico-postgresql)

### Reboot do destino restaurado em bb730d8d

A repetição restaurou o mesmo snapshot em Debian 13 QEMU e completou a chamada de controle antes de desligar a VM. O segundo boot usou os mesmos discos. O ID de boot mudou, o UUID do ext4 de observabilidade foi preservado e as unidades ficaram prontas pelo systemd. Antes de gerar tráfego novo, a comparação confirmou os três arquivos, as linhas das dez tabelas e o ELF ativo do RTPengine. O inventário antes da segunda chamada continha seis sessões, 34 eventos CDR e nove tentativas.

A chamada PCMA após o reboot completou failover SIP 503 → 200, oito pacotes RTP por sentido, RTCP bilateral e BYE 200. O relay encerrou com zero sessões, e os totais passaram a sete sessões, 41 eventos CDR e 11 tentativas, com as linhas anteriores preservadas. A verificação final conferiu o mesmo hash do disco de backup.

O índice em `LuminorP7Recovery:/root/luminor-p7/v010-fdc94b59-postgres-port-release/cross-manifest-reboot.51UySK` tem SHA-256 `071ab176bab685bcacc8860f837c1ce7b1f680962ecc0abbe2095b1bc5526895`. O PCAP pós-reboot tem SHA-256 `6c8a10039a48a52b22de97a07155e49e27b58ce47bf78412e70af859a1168060`, e o estado antes da chamada tem SHA-256 `0d465ff82b860c383a08c6d0d9dfbb107b90f1f3f8b8f6bd6116bf0d8c6c95de`.

## Restauração das recusas por quota em 61214f6e

A origem e o destino instalaram o manifesto `61214f6e` em Debian 13 QEMU sem NIC no Ryzen. A origem publicou o perfil de conversão PCMA → Opus, registrou uma recusa por quota, reverteu a publicação e capturou o histórico `mf1` e `m3` com o PostgreSQL acessível por socket Unix. O destino usou o mesmo disco de backup, montado somente para leitura, e conferiu o hash antes e depois do restore.

A primeira prova de destino consultou o arquivo de runtime logo após o systemd iniciar o launcher. A repetição aguardou SIP 200 a `OPTIONS` e conferiu `opensips.cfg`, `rtpengine.conf` e `observability-compiler.env` com o snapshot. O spool confirmou `mf1` e `m3` no journal ativo e o runtime manteve os dois emissores habilitados. As respostas autenticadas da origem e do destino ficaram idênticas byte a byte, assim como o inventário dos 501 pacotes instalados. A chamada de controle após o restore completou PCMA com oito pacotes RTP por direção, RTCP bilateral, BYE 200 e zero sessões residuais no RTPengine.

| Evidência | SHA-256 |
| --- | --- |
| Manifesto do snapshot | `ed4002ccd3882abb3bd62a850af73cc66b734be7a4ee9110508abfeb00d03b21` |
| Disco de backup | `7b38cbe8ae4eec6964be944e73537c99079c9087c62c8e5f2ae2afee6996b6af` |
| Consultas da API na origem e no destino | `581eebc1ce01e51e58255b276191320e0468a9e4dcfb6b6cb5756b5ccb4d4a4d` |
| Controle PCMA após restore | `60a3ba49fc619c512a974ffb49bf5d10142af1dab2a05411866bdb8a80bbea80` |
| Índice do ensaio de destino | `15b350cc89cd2c24cb3e2a8bf6d432b37435eae966c06c31361b51491aa9537f` |

A origem está em `LuminorP7Recovery:/root/luminor-p7/v010-mf1-restored.XHJrLG/capture` e o destino em `LuminorP7Recovery:/root/luminor-p7/v010-mf1-restored-ready.PtBVjQ`. O disco de backup foi preservado em `LuminorP7Recovery:/root/luminor-p7/v010-mf1-backup-retained.KMNbN0`. [Candidata e SBOM](v0.1.0-qualification-report.md#candidata-com-histórico-de-recusas-por-quota)

## Restauração do histórico de codecs em 56ce1736

Dois Debian 13 QEMU sem NIC instalaram a composição `56ce1736` no Ryzen. A origem publicou as duas orientações PCMA ↔ Opus, reverteu o perfil e capturou a configuração e o histórico com o PostgreSQL acessível por socket Unix. O disco preservado foi montado somente para leitura no destino.

O restaurador de `f128f0c4` passou o preflight com o coletor parado. Após a recuperação, `opensips.cfg`, `rtpengine.conf` e `observability-compiler.env` conferiram com o backup. O coletor retomou a leitura e confirmou a capacidade `m3` no journal restaurado. As respostas autenticadas para as duas chamadas e o inventário dos 501 pacotes instalados ficaram idênticos entre origem e destino. Os workflows [52404028240](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/52404028240) e [52404028255](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/52404028255) passaram na correção.

| Artefato | SHA-256 |
| --- | --- |
| Manifesto do snapshot | `68692a104faeabc75c909910b8cfa56c84197e5575c8695e409b99607e8ecda5` |
| Disco do backup | `6c5cb2591e000047b4cb54f1a5cd5daf409b0e8e3e957baea6f51f0137e73f81` |
| Histórico da API na origem e no destino | `421e9c259c001c16f8a3694485683efa76350b8356f5fe5d221edb5a3a8b8bbe` |
| Índice do ensaio no destino | `af1475efff06e1bb9c6df19df23cdd2786ad4dd67cb83594030cab98fe9d8a51` |

A origem está em `LuminorP7Recovery:/root/luminor-p7/v010-m3-installed.cHUYa6` e o destino em `LuminorP7Recovery:/root/luminor-p7/v010-m3-installed.Q0MV8M`. [Arquivo reproduzido e auditoria dos codecs](v0.1.0-qualification-report.md#composição-de-bancada-com-histórico-de-codecs)

## Restauração e reboot da candidata 59cfe137

O Ryzen instalou a candidata `59cfe137` em dois Debian 13 QEMU. A origem concluiu a sequência SSH, Console, política de rotas, rollback e continuidade administrativa. Também validou a consulta de mídia e a exportação na API instalada antes da captura coordenada. O destino instalou o mesmo manifesto a partir do arquivo com recuperação e montou o disco de backup somente para leitura.

O teste recusou o digest incorreto antes de alterar o destino. Com o digest correto, os hashes dos três arquivos de configuração e das dez tabelas comparadas conferiram com o estado da origem. Após a primeira chamada e o reboot, o identificador de boot mudou e os hashes do estado retido permaneceram iguais.

Após a restauração e após o reboot, as chamadas PCMA completaram failover SIP 503 → 200, oito pacotes RTP por direção, RTCP bilateral e BYE 200. Os dois PCAPs terminaram sem descartes pelo kernel e o RTPengine voltou a zero sessões. As contagens de sessões, CDRs e tentativas passaram de 5, 27 e 7 para 6, 34 e 9 após a primeira chamada e para 7, 41 e 11 após a segunda.

| Evidência | SHA-256 |
| --- | --- |
| Índice da origem | `1b2b83169179ee195d6214089148629eb953f6818b700953ef87804153738880` |
| Índice do disco de backup | `2a5b961524d2371c46e87066d74f92e0f0ca2e27ea9c93bbb6c4a4f6e6da8102` |
| Índice do destino | `9cef3c64fcf6722e3525b842624e90fb01e7f3698d7f00ec43fd6cba2bb613db` |
| Índice das evidências do destino | `5e19d4df4046c26d8a94bf768ae06bc11f530bb4d8a27e6307eecfbc47520fde` |
| PCAP após a restauração | `cd45f4b3ffb840144650e38b9f4c44eb59d83602453cebe4f3077d047bbca665` |
| PCAP após o reboot | `f29ae4006b7c7593d388496ea3ff39ecdba16d578aa973c77e503cc4c6554735` |

As evidências da origem estão em `LuminorP7Recovery:/root/luminor-p7/v010-r3-ssh-policy-integration.crT11H` e as do destino em `LuminorP7Recovery:/root/luminor-p7/v010-cli-tls-integrated-restore.p4OuWZ`. [Composição e teste da API instalada](v0.1.0-qualification-report.md#candidata-com-verificação-das-observações-de-mídia)

## Restauração e reboot da candidata 0a160595

O Ryzen instalou `0a160595` em dois Debian 13 QEMU. Na origem, a CLI verificou 40 arquivos do bundle. O mesmo boot passou a consulta de chamadas no Console via SSH, a publicação e o rollback da rota, a continuidade durante a parada administrativa e a captura coordenada. O destino iniciou sem NIC e com o disco de backup somente para leitura.

A primeira tentativa de restauração parou antes da importação porque o arquivo de distribuição omitia `restore-unified-clean-debian.sh`, usado pelo restaurador Python para a transação PostgreSQL. A repetição usou o mesmo snapshot verificado e o arquivo corrigido de `6e04f656`. O destino recusou o digest errado e preservou o estado inicial. Com o digest correto, os hashes de três arquivos de configuração e de todas as linhas das dez tabelas comparadas coincidiram com o snapshot. O segundo boot teve outro identificador e manteve a configuração e o estado gravados após a primeira chamada.

Após a restauração e após o reboot, duas chamadas PCMA completaram failover 503 → 200, oito pacotes RTP por direção, RTCP bilateral e BYE 200. O RTPengine terminou cada chamada com zero sessões e o tcpdump registrou zero descartes pelo kernel nas duas capturas. O PostgreSQL passou de 5 sessões, 27 CDRs e 7 tentativas restauradas para 6, 34 e 9 após a primeira chamada e para 7, 41 e 11 após a segunda.

Os índices foram conferidos em `LuminorP7Recovery:/root/luminor-p7/v010-r3-ssh-policy-integration.Bv918n` e `LuminorP7Recovery:/root/luminor-p7/v010-cli-tls-integrated-restore.oSPKrm`.

| Evidência | SHA-256 |
| --- | --- |
| Índice da origem | `48ed2c5d17a8c2e4ba7f25f3a1fe3cd9583ca7ec18931547ebfb31eadf611615` |
| Manifesto do snapshot | `8beb1be58dc03ed1d5a4b6f0bc2b5c7daa4d41b3a8a6589c63d1314622b83a51` |
| Índice do destino | `38163a8abe4bd47e0cf58d980067e36b9be841d032e2bff4baf40e7a534b9c29` |
| Índice das evidências do destino | `30c7cd943303192b8a38c896afc5e78a5d21a00cb762696802de0b9ebe6bcace` |
| PCAP após a restauração | `a238d625ad4e4358a8ab5da3be4ec89b6ca852807e0f7668b53e34caee5d949b` |
| PCAP após o reboot | `a1cb8e2a4ba9e7d403ab15b6be9584fef23ab60266c22c9511b6984a64fb1ee8` |

[Pacote corrigido, controles e inventários](v0.1.0-qualification-report.md#distribuição-com-cli-tls-e-utilitários-de-recuperação)

## Restore do ensaio integrado em ecb3679a

O Ryzen executou em um mesmo boot da origem a instalação por SSH, consulta pelo Console, publicação e rollback, parada administrativa e retomada das chamadas. Depois do ensaio, um serviço local isolou a rede do guest de origem, parou as engines e os serviços de observabilidade e capturou a configuração e os dados. Conferiu os hashes do estado no PostgreSQL antes da parada e antes da captura. A primeira preparação da captura parou antes do boot ao procurar os utilitários no bundle. A execução aprovada usou as cópias versionadas e verificadas por SHA-256 dos utilitários `capture-unified-observability.py`, `restore-unified-observability.py` e `observability-restore-recovery.py`.

Um segundo Debian 13 limpo sem NIC instalou o mesmo manifesto `ecb3679a` e montou o disco do backup somente para leitura. O digest incorreto foi recusado e o estado anterior conferiu byte a byte com o estado após a recusa. Com o digest correto, conferiram `opensips.cfg`, `rtpengine.conf` e `observability-compiler.env`, além dos hashes de todas as linhas das dez tabelas de observabilidade comparadas. O destino recuperou cinco sessões, 27 CDRs e sete tentativas. O hash do OpenSIPS restaurado correspondeu à revisão que a origem havia recuperado pelo rollback.

O destino retomou os serviços e executou uma nova chamada PCMA com failover SIP 503 → 200, oito pacotes RTP por direção, RTCP bilateral, BYE 200 e zero sessões no RTPengine ao final. O PostgreSQL conservou todos os registros anteriores e passou a seis sessões, 34 CDRs e nove tentativas. O PCAP terminou sem descartes pelo kernel.

O manifesto do snapshot tem SHA-256 `03414732e71e4748ffe34742f21435314653e177c103337a16193e0c9b35c9ca`. O disco foi preservado com SHA-256 `ef4e7da074b2e5c130d9d4bc69d927e89b9560c1ee832abf500cae025c4b4b14`. Os índices da origem e do destino têm SHA-256 `73d3021f50a1bb8b5a5758d4d754f0e60a051b97bf93b43fee7542ac35c86f40` e `77c970d8c43663e064de48c742184aa106d157f9e3eee7ae94122023c91051ad`. Os arquivos ficam em `LuminorP7Recovery:/root/luminor-p7/v010-r3-ssh-policy-integration.XYhGzQ` e `LuminorP7Recovery:/root/luminor-p7/v010-integrated-snapshot-restore.QOCVdV`. O PCAP de destino tem SHA-256 `f1ec6a4ed82a5a03e29a07c6a724ee5752233114dd8edcf66d75b5fab8e290d2`.

## Preparar os endereços no destino

O backup reúne os arquivos de configuração publicados do OpenSIPS e do RTPengine. Provisione os endereços locais e as VLANs no Debian de destino pelo mesmo gerenciador de rede usado em produção. Confira no perfil e no arquivo de mídia os endereços de bind, as portas e os endereços anunciados que a restauração deve recuperar.

Antes de ativar os serviços, compare o inventário do destino com os binds exigidos pelo backup. Use `ip -brief address` para conferir os endereços locais. Após a restauração e um reboot, confirme o listener SIP com `ss` e valide em uma chamada de controle o endereço de mídia negociado no SDP e usado no fluxo RTP em ambas as direções. Guarde o inventário de rede e a evidência da chamada junto ao recibo da restauração. [Instalação com endereços separados](unified-debian13.md)

## Endereços SIP e mídia separados em ecb3679a

Em Debian 13 amd64 sem NIC no Ryzen, o manifesto `ecb3679a` instalou SIP em `192.168.56.20` e RTPengine em `192.168.56.22` com `--media-ip`. A API publicou o listener mTLS em `192.168.56.21:5061`. A chamada negociou TLS 1.3 nas duas pernas e oito amostras PCMA por ponta. O PCAP mostrou tráfego RTP nas duas direções entre o bind `.22` e os dois peers autorizados.

O backup registrou a configuração do listener e da interface de mídia. Em `LuminorP7Recovery:/root/luminor-p7/v010-address-restore.Tl0IJc/capture/evidence`, o manifesto tem SHA-256 `a29a4afdc17e6f072842a6bc355bd4b0083dd2664bf897b1e1490ecb7a92cd15` e o PCAP tem SHA-256 `00e9adb98d1b92d9c9c736b0caef3eac0b1e92283a616724acd43cf5a74186b9`. A primeira execução encerrou após gerar o backup porque a fixture procurou o socket NG no estado quiescente. A repetição faz essa verificação com as engines em execução no destino.

A segunda rodada confirmou a captura e restaurou o backup em um Debian novo que inicialmente usava RTPengine em `.23`. A nova chamada no listener mTLS `.21` e na mídia `.22` passou SDP, RTP e Ladder. Uma colisão entre a variável do histórico esperado e a dos fluxos RTP interrompeu a última asserção da fixture. A rodada final manteve os valores separados e completou o restore e o reboot com a mesma candidata.

| Evidência da segunda rodada | SHA-256 |
| --- | --- |
| Manifesto do backup | `a24b5559012038af7780d0fb81ff69aa60a12b63a666bc8a96bf4e76e79b1f93` |
| PCAP da chamada após restore | `c93d14650a7f841c2725ec8927c0e846af3cf5ab0194cb588db9f7d1c66e2d76` |
| Conferência dos fluxos RTP após restore | `a3fb5a40fd8dbda4314287804d192b8b60f653bbb4cec56d02682b4a4410878c` |

Os arquivos da segunda rodada estão em `LuminorP7Recovery:/root/luminor-p7/v010-address-restore.3gBsgz`.

Na rodada final, o destino recusou o digest incorreto e a pré-validação recusou a chave TLS ausente. O disco de backup ficou em somente leitura e seu SHA-256 conferiu após o restore. O endereço de mídia mudou de `.23` para `.22`. Depois do segundo boot, nove unidades estavam ativas, os quatro hashes de configuração e revisão conferiram e o PostgreSQL preservou o schema 23, as 20 mensagens TLS e o recibo do restore. Uma nova chamada confirmou SDP, RTP bilateral e Ladder no listener `.21:5061`, com mídia em `.22`. O inventário de rede antes da instalação no destino e depois do reboot teve o mesmo SHA-256 `60aa878b2fb8100da275e096d581d61808791c0020eb61583c348ea79820d103`.

O índice conjunto tem SHA-256 `a7d4ace1d490c77cee5192f82b6fcc7dafb88cf0f6fc313887e5e3ac6235f3fd`. O manifesto do backup tem SHA-256 `5f127aa7bcd66440d431fe16eef6eadca3cb9d4d44d8a983e1fd95d1f9649af8`. O PCAP pós-reboot tem SHA-256 `30848ca5874d5a12fd04479ccabda6051c4f6eb7999906b3fe8e6b3ae1161f80`. As evidências estão em `LuminorP7Recovery:/root/luminor-p7/v010-address-restore.UcyQRO`.

## Restauração e reboot do Ladder b2 em 1bc61b69

O manifesto `1bc61b6961b1046d2bbc0f20a52d3dbc02533d644887578d31826c7d295ef5f7` passou backup e restore em dois Debian 13 QEMU no Ryzen, com o Alpha `5ffe50b0`. A API publicou o listener mTLS nomeado em 192.168.56.21:5061, preservou o SIP Ladder b2 e recuperou o serviço e seu histórico no destino. As recusas de digest divergente e de chave ausente preservaram o estado observado. Após o segundo boot do destino, passaram a conferência dos quatro arquivos de configuração e revisão, as nove unidades, o acesso HTTP e a drenagem do RTPengine.

A primeira tentativa chamou uma sonda antiga que alterava o bind global sem atualizar o listener nomeado. A API recusou o rascunho com HTTP 422. A repetição usou a sonda b2 da prova anterior e completou o ciclo com o mesmo bundle. Os logs da primeira execução estão em `LuminorP7Recovery:/root/luminor-p7/v010-restore-portable.D7Qlbd/fixture-failure`.

O índice conjunto tem SHA-256 `152f7ffae37767411aef7ba809185c06c8b4c4a290febcea1d5e9735f72deaed` e foi conferido em `LuminorP7Recovery:/root/luminor-p7/v010-restore-portable.aHtouJ`. O índice de origem tem SHA-256 `59abe221e15909a3a0c985d9b4f083c1a168b2cd5ff836feaa0dbf084fff81ad` e o do destino `5c271c21cbdfebc7312b6925794863159e05cacb775dcdf384a9ccfcf646452e`.

A exportação canônica das duas capturas históricas do Ladder no destino conferiu com a origem e tem SHA-256 `0fbaac8c5d3cd45cbf13ec54841a3e733b4da886eae717bb22af1166fde7428c`.

## Restauração e reboot do Ladder b2 em 67b1d9aa

A prova repetiu o backup e o restore em duas VMs Debian 13 sem NIC no Ryzen com a revisão df591c47 e o bundle 67b1d9aa. O listener mTLS nomeado usou 192.168.56.21:5061 e o contexto b2 reproduziu o bind no runtime. O Ladder de cada chamada registrou cinco mensagens de ingresso e cinco de egresso. O restore recusou digest incorreto e chave ausente, manteve o disco de backup somente para leitura e preservou o histórico original.

Depois do reboot, nove unidades estavam ativas e o arquivo de runtime e o socket mTLS voltaram com o contexto b2. O destino preservou quatro hashes de estado, schema 23, 20 mensagens TLS, um recibo de restauração, HTTP 200 e zero sessões NG. Os inventários dos guests coincidem em 501 pacotes instalados, incluindo os 32 distribuídos.

As evidências estão em LuminorP7Recovery:/root/luminor-p7/v010-restore-b2-qualify.BljzKk. O índice conjunto tem SHA-256 157d7a4bd51357c7f595c070463093027a0899b1d50ed2cc4179bcbaa495874b, o de origem 90e861217f16ab5580184a1b5d886d0f5b7d4d77e53cfcd3d0c7dc0c3d33b8d7 e o de destino 52e1775798d590c9bbec48f52d1380d125bbd76c54411eaa00106939ba6c3d59. O PCAP do destino tem SHA-256 c64df81d8d6c715f505500e3a246c168b4d6cc9eaf2046ac81055a26097538b3.

## Backup, restauração e reboot em 8a50af4d

Duas VMs Debian 13 sem NIC no Ryzen instalaram o bundle 8a50af4d com a revisão administrativa 67ad3e7e e schema PostgreSQL 23. Na origem, o perfil mTLS W2 foi publicado e completou uma chamada antes do backup. O manifesto do backup tem SHA-256 33ed5f989f2b1fec4d5c34736c4e93e25450b9a88a8cdd08d02c2647ec03a9ff. O destino montou o backup somente para leitura, recusou digest incorreto e chave TLS ausente, e preservou o estado nas duas recusas.

A restauração válida recompôs os arquivos de configuração byte a byte, preservou dez mensagens TLS e registrou um recibo. Uma chamada mTLS no destino mostrou oito de oito amostras RTP nas verificações, zero descartes da captura e 20 mensagens no Ladder. Após reiniciar o destino, permaneceram o schema 23, as 20 mensagens, o recibo e quatro hashes de configuração. A API respondeu 200, as unidades exigidas estavam ativas e o RTPengine ficou com zero sessões. Os inventários dos dois guests coincidem com 501 pacotes, incluindo os 32 distribuídos.

As evidências estão em LuminorP7Recovery:/root/luminor-p7/v010-restore-qualify.4lqU05. O índice da origem tem SHA-256 4605ee3c000b07b947a4b04b24dd33e15137ef95b601a45e5e2c1342da40bd75 e o do destino tem SHA-256 7fa9e266cb0943090c2d8a8bba04abfdf7c357a0c4df890997436110a3bb084b. O índice conjunto tem SHA-256 2ed6285726f4acc2628045036e4a1f3e1cbfc61f6c6fab44286301dfb113daab. A prova cobre o perfil mTLS W2 e o bundle 8a50af4d. A restauração da revisão com o novo contexto b2 requer o coletor compatível.

## Restauração do listener TLS e do histórico do Ladder

Dois guests Debian 13 QEMU sem NIC instalaram o bundle de dez pacotes `629a8018` com o Alpha `76eb3a72`, schema 22 e módulos oficiais do OpenSIPS `3.6.10-1`. Cada guest recebeu sua própria PKI temporária de bancada nos mesmos caminhos absolutos. O snapshot do formato 2 incluiu a configuração Alpha, os journals, as filas e o PostgreSQL. Os arquivos da PKI ficaram fora do backup. O destino montou a imagem do backup somente para leitura e usou os helpers de captura e restauração compostas da revisão `0eb52917`.

A origem publicou o listener TLS em `.21:5061` e completou uma chamada. O manifesto registrou os sete contadores W2 `[1, 5, 10, 1, 2, 0, 2]`. No destino, `lab/verify-p8-tls-restore-guest.sh` recusou a ausência da chave na pré-validação da fixture. O helper de restore recusou o digest incorreto. Os controles compararam hashes, identidade e mtime dos arquivos de configuração e journals, contagens SQL e a ausência de recibo e estado pendente antes e depois.

O restore válido preservou byte a byte a configuração de sinalização, mídia e observabilidade, reconciliou os contadores do manifesto e registrou um recibo PostgreSQL. Com os serviços ativos, `lab/check-p8-tls-restore.py` confirmou o mesmo ID e o mesmo SHA-256 canônico da exportação Ladder da origem. Uma nova chamada no listener restaurado produziu outro trace e manteve o hash do primeiro. As duas chamadas fizeram TLS 1.3 nas duas pernas, classificaram dez mensagens completas com diagnóstico TLS cada e receberam oito amostras PCMA por ponta e RTCP bilateral. As capturas terminaram com zero descartes e as sessões NG foram drenadas.

As fases terminaram com código 0 e os hashes conferiram em `LuminorP7Recovery:/root/luminor-p7/p8-tls-restore.ScSiof/evidence`. O índice `validated-sha256.txt` tem SHA-256 `8d220accd18c3dd906152232dd8ef28be1f1933ac268d72dc09af7274c3cf241`. O manifesto do snapshot tem SHA-256 `ff792d6fbf468660b207629352c165c5e3a5633361f150c9d897cae96cda7164`. Os PCAPs de origem e destino têm SHA-256 `f3aef3b40c8317c50bccb28538cf4d4c3a3cf79379d2bb678d4aceaa34543047` e `c2dab4631ec52b6455d6615babe0e75af8db46640dd6dd5fbc613121a7a3fc47`. Passaram também 206 testes Python no Linux. A prova de interrupção do restore TLS está na seção seguinte.

## Cortes durante a restauração do perfil TLS

Três clones de um destino Debian 13 QEMU offline, com o bundle `629a8018`, usaram em somente leitura o mesmo backup da restauração TLS, de manifesto `ff792d6f`. O executor reutilizou a fixture P8 em `.worktrees/p5-sip-prototype-input/run-p8-tls-cut-base.sh` e `run-p8-tls-cut-retry.sh`. Cada corte aguardou o marcador da fase no serial e o processo QEMU saiu com 137. Cada recuperação usou outro boot ID e registrou 15 condições systemd impedindo a ativação antes de `--recover`.

| Momento do corte | Resultado após recuperar |
| --- | --- |
| Preparação | Descartou a preparação e retomou o destino vazio, com as mesmas assinaturas de configuração e journals. Nova chamada em `.20:5061`. |
| Publicação | Reverteu a publicação incompleta e retomou os hashes, inodes e contagens do destino vazio. Nova chamada em `.20:5061`. |
| Commit | Preservou o recibo e os sete contadores SQL do backup `[1, 5, 10, 1, 2, 0, 2]`. A exportação do trace restaurado manteve o ID e o SHA-256 canônico antes e depois da nova chamada em `.21:5061`. |

Cada clone repetiu `--recover`, recebeu `No pending observability restore` e manteve o estado. As três chamadas negociaram TLS 1.3 nas duas pernas e tiveram PCMA, RTCP, oito amostras verificadas por ponta, zero descartes da captura e zero sessões NG ao final. A fixture reprovisionou o alias `.21` de loopback no reboot antes de ativar as unidades. As primeiras rodadas confirmaram a recuperação, mas pararam na chamada de controle por um argumento extra nos casos anteriores ao commit e pela ausência desse alias no pós-commit. As três repetições terminaram com código 0.

Os índices de preparação e publicação em `LuminorP7Recovery:/root/luminor-p7/p8-tls-cuts.Yq2j1A/retry.FOmD5F/evidence` e de pós-commit em `LuminorP7Recovery:/root/luminor-p7/p8-tls-cuts.Yq2j1A/retry.yrIhgY/evidence` passaram a verificação por SHA-256. Seus `validated-sha256.txt` têm SHA-256 `f67736c4c4f5be33621b9e8706c7651c9ab852dc9bd5a6115b8245775f342bcd` e `976308af38d49e3f632c02d1a1d81750adccf3955fb8e45ba8a19dcedc1d0e42`. A base e o backup também foram conferidos após os cortes. Passaram 206 testes Python no Linux na revisão da fixture P8.

## Três cortes de restore no manifesto ec6c1daa

`unshare --mount --propagation private bash qualification/cuts/run.sh` instalou um destino-base Debian 13 amd64 QEMU, sem NIC, com discos ext4 separados e o perfil Standard/r2 com a1. Cada caso usou um clone novo desse destino e o mesmo backup somente leitura da prova nominal. O runner conferiu os helpers do pacote contra a revisão `3d69e0d9` e interrompeu o processo QEMU apenas após o marcador da fase em `restore-unified-observability.py --pause-after`. Os três processos saíram com 137. Cada clone retornou com um novo boot ID e os 15 guardas systemd bloquearam a ativação durante a recuperação.

| Corte | Recuperação observada |
| --- | --- |
| Preparação | Descartou a preparação interrompida. PostgreSQL, configuração e journals coincidiram com o destino vazio. Zero recusas de admissão. |
| Publicação | Encontrou alteração publicada, reverteu o restore incompleto e voltou ao mesmo estado inicial. Zero recusas de admissão. |
| Commit | Preservou a configuração e os journals byte a byte e confirmou as permissões. O SQL conferiu os sete contadores do manifesto, `[2, 10, 20, 2, 4, 0, 4]`, e as duas linhas de admissão originais byte a byte. |

Cada caso repetiu `--recover`, recebeu `No pending observability restore` e manteve o estado. As filas e os arquivos frios estavam vazios no snapshot a1 e permaneceram vazios após recuperar o commit. A prova de cortes com arquivos frios, filas W2 pendentes e marca de captura parcial consta no manifesto `7275913d`. Após os três cortes, os hashes do destino-base e do backup conferiram. `bash qualification/cuts/verify-results.sh` voltou a validar a evidência e retornou `EC6C_P8_CUT_EVIDENCE=PASS`.

| Evidência em `p8-cuts/` | SHA-256 |
| --- | --- |
| `SHA256SUMS` | `cb8a6fd5dce8f985bc8689a18cbd899ec1de8d40b5e544efb62cc32e12723870` |
| `harness.sha256` | `fa9fd2822942d701de5f235a66a9d53e2386139dc6a553558f5a07ce5915200a` |
| `base/evidence.sha256` | `2e239a85998b29159ae1dbac3c77f09508e9018418dfc24b8362e74a564fc782` |
| `cases/preparation/evidence.sha256` | `c6fade565745601085b3a7beebe8b31047b112968932a5f7ace4dfd55f49330d` |
| `cases/publication/evidence.sha256` | `06ce8aee85f847c9662bcd1d921afe8ba0000af052731ddb24a971929cfba45d` |
| `cases/commit/evidence.sha256` | `134f571df019c493079b1456ad6743419a5c95c46ffd2bcf4e4c43c62b5726b9` |
| `cases/commit/evidence/admissions-after.tsv` | `129fba3ca08231ad690daab5938c19b500b3a69040251ae55c5d0e810116921d` |

Os resultados ficam em `LuminorP7Recovery:/root/luminor-p7/candidate-active-console-3d69e0d9-v2/p8-cuts`. Os runners ficam em `E:/Luminor-SBC-console-3d69e0d9/qualification/cuts`.

## Continuidade após rollback no manifesto 213a9e3e

A extensão da prova SSH parte do mesmo Debian 13 limpo, com a revisão 2 restaurada pelo rollback. O ensaio usa um guest QEMU para a instalação e a captura e reserva outro guest limpo para a restauração. O manifesto da distribuição é `213a9e3e3714de674b0c56dc1637092c1cf241ae48fecc767627c9090efa4a2a`. [Sequência anterior à parada](v0.1.0-debian13-validation.md#roteamento-telemetria-ao-vivo-e-rollback-em-213a9e3e).

A primeira execução interrompeu o controle inicial de transcodificação com 184 de 200 pacotes numa direção, abaixo do mínimo de 190. A segunda execução passou o controle, a HMR e o rollback. Ela parou API, Node Agent e PostgreSQL com uma chamada PCMA/G.729 estabelecida e verificou os mesmos identificadores de execução do OpenSIPS, RTPengine e spool. O re-INVITE retornou 200, os relatórios RTCP de ambas as pernas passaram após a reescrita esperada e o BYE encerrou a chamada. Os seis arquivos de mídia têm 120 pacotes cada. Os tons de 880 e 440 Hz passaram em 12 de 12 janelas por direção antes da parada, 11 de 12 durante a parada e 11 de 12 após o re-INVITE.

O simulador abortou ao abrir a segunda chamada com `EADDRINUSE`. O primeiro interlocutor ainda detinha seus sockets SIP. A correção no harness fecha esses sockets após a confirmação do BYE e antes de criar o segundo interlocutor. O índice `ssh-console-recovery/diagnosis-v2/evidence.sha256` registra os dois logs, os seis arquivos RTP e a checagem dos tons. Seu SHA-256 é `5914869280401f9cbadd535aa4fe18866126bf376c77b68299ea76f1e8330802`. As evidências estão em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v4`. O índice passou em `sha256sum --strict --quiet -c`.

A terceira execução usou `unshare --net --mount --propagation private bash "$h/run.sh"`, com `h` apontando para `ssh-console-recovery/harness-v3`. Depois do rollback, ela estabeleceu outra chamada com failover 503 → 200. Durante 8,424 s de indisponibilidade observada, o re-INVITE e o BYE da chamada estabelecida retornaram 200. Uma segunda chamada completou o mesmo failover ainda durante a parada. Em cada uma das quatro janelas, os dois interlocutores receberam 120 pacotes RTP sem perda, com RTCP nas duas direções. O RTPengine terminou com zero sessões. As quatro filas observadas somaram 25 arquivos e esvaziaram após a retomada. O digest do Call-ID no journal identificou uma sessão e duas tentativas de roteamento por chamada.

A origem passou de 14 para 16 sessões. Foram registrados 82 eventos CDR, 82 marcos, 20 tentativas, 14 traces com 199 mensagens SIP, 42 janelas e 114 observações RTCP. Os controles também incluíram as tabelas de conflitos RTCP e recusas de admissão, ambas vazias nesse ensaio. O harness comparou as linhas das dez tabelas e os hashes dos três arquivos de configuração antes e após a parada dos gravadores. A unidade transitória desvinculou a interface virtio dentro do guest, confirmou somente `lo` e ausência de rota padrão e executou o utilitário empacotado `capture-unified-observability.py --include-alpha`. O manifesto interno do backup tem SHA-256 `fc8b7eca1ff0822da5aaf85acf52310f21139c533169de5e631c15c911c56129`. A imagem ext4 tem SHA-256 `6800f5977e68b3a26a060ad8803d65e698bb25f53886f8238e0d1d29a0755ad3`. O índice de captura `ssh-console-recovery/evidence-v3/evidence.sha256` tem SHA-256 `6d51265b384d67319630a2de82b03fa797f773778a03f7aeeed09d611975d4b2`.

O segundo Debian 13 iniciou sem NIC e montou o backup em somente leitura. A ferramenta empacotada `restore-unified-observability.py` recusou o digest inválido e as dez tabelas permaneceram vazias. Com o digest correto, o conjunto de hashes das linhas das dez tabelas e os três arquivos de configuração conferiram com a origem. A revisão 2 foi confirmada pelo SHA-256 do `opensips.cfg` aplicado no rollback. Uma nova chamada PCMA/G.729 passou com failover 503 → 200, áudio, RTCP e BYE. O destino chegou a 17 sessões, 89 eventos CDR e 22 tentativas, com todas as linhas restauradas preservadas. O FFmpeg e o oráculo de tons aprovaram as dez amostras de 2,4 s. Cada amostra teve ao menos 11 de 12 janelas com o tom esperado de 880 ou 440 Hz.

A execução terminou com `SSH_LIVE_ROUTE_OUTAGE_AND_RESTORE=PASS`. A verificação independente com `sha256sum --strict --quiet -c` e `diff -qr` confirmou os índices, a imagem ext4 e a igualdade dos inventários da origem, do destino restaurado e dos dois estados vazios do controle negativo. O índice `ssh-console-recovery/evidence-v3/verified-recovery.sha256` tem SHA-256 `af3bc754b21c71c8421e661d177a094bd81f23b01b2dd89230e3a5b5cca659d4`. O índice do guest restaurado tem SHA-256 `aa2fb798635bf039d562983c88a64697a867000037fb61b4ee10654e1c8cde4f`. A próxima ação da P7 é confirmar ext4 dedicado no laboratório externo autorizado e repetir instalação, chamadas, reboot, replay e downgrade/retorno com o mesmo manifesto.

## Backup e restore de recusas no manifesto 213a9e3e

Dois guests limpos em QEMU Debian 13 amd64 sem NIC instalaram o manifesto `213a9e3e` com credenciais nativas do systemd e seis dispositivos ext4 distintos. O perfil base foi conferido contra a fixture P7 e recebeu o opt-in a1, quota de ingresso 2 e quota de grupo 1. Na origem, a perda do spool suspendeu as subscrições de roteamento. Após retomar o spool, o ensaio produziu duas recusas distintas, conferiu RTP bidirecional e validou replay sem alterar o cursor, o journal ou as linhas SQL.

O destino montou o backup em leitura. Um digest incorreto foi recusado com a base ainda vazia. Com o digest correto, o restore recuperou duas sessões, duas tentativas de roteamento e duas recusas. As respostas da API e as linhas SQL das recusas conferiram byte a byte com a origem. As chamadas posteriores resultaram em quatro sessões, quatro tentativas e quatro recusas. Os inventários Debian dos dois guests coincidiram, as capturas tiveram zero descartes e os testes terminaram com zero sessões NG.

A primeira execução instalou e parou antes da captura porque o runner ainda exigia `ngid8defer8`. A segunda conferiu a versão instalada do trio contra o .deb do manifesto. Os avisos de depreciação de `log_stderror`, dependência de `uac_auth` e leitura transitória do runtime antes da abertura do listener ficaram nos logs. Os controles de configuração e mídia posteriores passaram.

Execute `unshare --net --mount --propagation private bash harness-restore-v2/run-p8.sh` na bancada `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v4`. A falha inicial fica em `p8-admission` e a prova final em `p8-admission-v2`.

| Artefato | SHA-256 |
| --- | --- |
| `p8-admission-v2/SHA256SUMS` | `6596ee59c8a7acb1f798b24f1a902edf2ae331b200ca2ea2be5dc2dc48807d01` |
| `p8-admission-v2/backup-tested.raw` | `a2106ad09beef5411657ea17f9077804500be4a73d56a9fab402107bca78c0ea` |
| `p8-admission-v2/capture/evidence.sha256` | `0079af80db7c781df3a09241e66b5e4fccde6faf7f18aaef8be0778d3d78bf70` |
| `p8-admission-v2/restore/evidence.sha256` | `1f642a0c9de22fe6f8208a125fd7a022d44b018628578af01978e8d63e14f0a3` |

## Backup e restore de recusas no manifesto ec6c1daa

`unshare --mount --propagation private bash qualification/run-p8.sh` instalou `ec6c1daa` em dois guests Debian 13 amd64, sem NIC, com credenciais nativas do systemd e volumes ext4 distintos. O perfil habilitou o produtor a1 em Standard/r2, com quota de ingresso 2 e quota de grupo 1. A captura e o restore usaram os helpers empacotados. Os inventários Debian dos dois guests coincidiram byte a byte.

Na origem, o OpenSIPS manteve a porta SIP com o spool mascarado. O runtime coletado estava presente e sem as duas subscrições de roteamento. O journal confirmou a suspensão da publicação r2. Com o spool de volta, as duas subscrições estavam no journal esperado. O ensaio de quota produziu duas recusas distintas e confirmou 503 na retransmissão, RTP bilateral e readmissão após BYE. O replay misto preservou o cursor, o hash do journal e as linhas SQL.

O destino montou o backup somente leitura. O restore com digest errado foi recusado e manteve a base vazia. Com o digest correto, o destino restaurou duas sessões, duas tentativas e duas recusas. As linhas SQL, a resposta autenticada da API, o journal e a configuração do Alpha corresponderam aos dados da origem. Após a retomada, novas chamadas produziram quatro sessões, quatro tentativas e quatro recusas. Os dois capturadores reportaram zero descartes no kernel e os dois testes SIP terminaram com zero sessões RTPengine residuais. A janela da consulta da API foi de 30 minutos para incluir os boots sequenciais.

O restore registrou avisos do OpenSIPS sobre `log_stderror` e `uac_auth`. Houve também sondagens transitórias do caminho de configuração antes da geração do runtime. A configuração definitiva passou na validação e as duas subscrições foram verificadas antes de iniciar as chamadas. A prova cobre o restore de recusas de quota de grupo. Os cortes deste snapshot a1 estão na seção anterior. O manifesto `7275913d` guarda a prova de cortes com filas e arquivos frios.

| Evidência | SHA-256 |
| --- | --- |
| `p8-admission/SHA256SUMS` | `ddae847a0b0fd61a3b6e4c2496e09beb1a78c86fe57cc02510e867dfd92ee795` |
| `p8-admission/capture/evidence.sha256` | `5cd5260f601fbcfda7f0248e3ea075d4899e867a03e9c11146405d773b3633bf` |
| `p8-admission/restore/evidence.sha256` | `9da6a838e06e6f1a37f64903e3644169870c3eadcdf306d0aa383f316fa603f6` |
| `p8-admission/backup-tested.raw` | `9d4fbec798f8c50a04ea9143214fa3a8bd0a5f24ab11b93091dabd1176dad93c` |
| `p8-admission/capture/evidence/signaling-degraded.cfg` | `3a401fd07eb0e04b388e8824e183256702e242968211b7dc8ad21914f99b22c2` |

`bash qualification/verify-local-evidence.sh` verificou os manifestos P7 e P8, a preservação do backup, a igualdade entre registros e os resultados do teste SIP. Retornou `EC6C_QUALIFICATION_EVIDENCE=PASS`. Os dados ficam em `LuminorP7Recovery:/root/luminor-p7/candidate-active-console-3d69e0d9-v2`. Os runners ficam em `E:/Luminor-SBC-console-3d69e0d9/qualification`.

## Backup e restore de recusas no manifesto ca5c15c8

`bash run-p8.sh` instalou o mesmo bundle `ca5c15c8` em dois guests QEMU Debian 13 amd64 sem NIC, com systemd e ext4 separados. O perfil de teste habilitou `observability.routing_admission`, com quota de ingresso 2 e do grupo 1. O pacote de configuração declarou `X-Luminor-Routing-Admission: a1`. Os dois inventários dpkg e as listas de pacotes distribuídos coincidiram byte a byte. As credenciais nativas do systemd passaram nos dois boots.

Na origem, a sinalização abriu a porta SIP com o spool mascarado e o journal do systemd confirmou que o launcher desabilitou a publicação r2. A leitura negativa direta do arquivo de runtime encontrou o caminho ausente. Essa leitura fica sem evidência conclusiva. Após religar o spool, a prova exigiu as duas subscrições ativas. Duas transações receberam SIP 503, inclusive na retransmissão, com RTP bilateral e readmissão após BYE. Após remover o cursor e reiniciar o spool, o cursor, o hash do journal e a consulta SQL das duas recusas coincidiram. O capturador empacotado salvou o Alpha e a observabilidade.

O segundo guest montou o backup somente leitura. O restaurador empacotado recusou um digest incorreto e manteve a base vazia. Com o digest correto, restaurou duas sessões, duas tentativas e duas recusas. A configuração do Alpha, o journal de roteamento e as linhas SQL foram conferidos byte a byte. Após retomar o spool, a API retornou exatamente as duas recusas originais. Novas chamadas deixaram quatro sessões, quatro tentativas e quatro recusas no SQL, com os registros anteriores preservados e quatro recusas na API. As duas capturas de tráfego registraram zero descartes no kernel e os dois testes SIP observaram zero sessões RTPengine residuais após a retenção padrão. Os avisos do OpenSIPS sobre `log_stderror` e `uac_auth` ficaram no log do restore. A configuração foi aceita e as chamadas do cenário de quota completaram.

| Evidência em `p8-admission/` | SHA-256 |
| --- | --- |
| `SHA256SUMS` | `2ab1791f0106db28d6399fd689d078562abd564cb741ea36e2f40191c4bf2800` |
| `backup-tested.raw` | `ca45702acfed375b0044029db26c4461479803071af2391a33357dbec2b1fbad` |
| `capture/evidence/manifest.json` | `9a8deea32e53480fcb8df78dc54a65423e07b7466f47b0049b90702aa5755303` |
| `capture/evidence.sha256` | `76b3745f80d77530af431983e4de0c0a6e20e80a448a1930f0f6c8bda2b0e9fc` |
| `restore/evidence.sha256` | `69b31243d5c2832b7073f17c5c5ab84b0afdeacd8d758629594ced6945277322` |
| `capture/evidence/quota.pcap` | `ba6d9ce9cf649a97f065c6b815a82d7aadd36c61f1ac4559e1914c9b1b6781ed` |
| `restore/evidence/quota.pcap` | `f28b8ef94229c585dfe20b8b6d5807d11563edd3ace93e6f135fe3a083144678` |

`bash verify-local-evidence.sh` verificou os manifestos, o backup e as comparações entre os dois guests. As evidências ficam em `LuminorP7Recovery:/root/luminor-p7/candidate-admission-e3d4fd36-v2`. Os runners ficam em `.worktrees/p7-defer7-offline-recovery/release-admission-e3d4fd36`. A prova cobre quota de grupo. O cenário integral e a campanha de carga e estabilidade continuam pendentes.

## Backup e restore com a marca do SIP Ladder no manifesto 7275913d

`run-candidate-p8.sh` aguardou os dois boots da P7, validou os hashes da evidência e abriu o arquivo de distribuição daquele ensaio. Os dois guests Debian 13 em QEMU 10.0.13 instalaram o mesmo manifesto, com seis sistemas ext4 e rede restrita ao loopback. O host conferiu que o perfil e o arquivo de mídia eram idênticos aos da P7. Os scripts estão em `.worktrees/p7-defer7-offline-recovery/release-capture-gap-5bd5a8c5`.

Na origem, o oráculo verificou a marca `capture_gap=true` e `partial=true` em um trace existente após uma atualização autorizada pelo papel do coletor. O backup formato 2 guardou as sete contagens `[2, 14, 26, 4, 4, 0, 8]`, 17 itens de fila e o arquivo frio com recibo. O segundo guest montou o backup somente para leitura, rejeitou o hash incorreto e restaurou o snapshot correto. A marca do mesmo trace estava presente antes de iniciar o replay. O replay reconciliou três sessões e a quarta chamada passou com RTP e RTCP em ambos os sentidos. O destino terminou com quatro sessões, 28 CDRs, oito tentativas, emissores RTCP conferidos e filas drenadas.

O backup original manteve o hash. Os inventários Debian dos dois guests foram iguais por nome, versão e arquitetura, incluindo os sete pacotes entregues. A prova mantém o restore em guests descartáveis. O mesmo backup foi usado nas provas de corte descritas abaixo.

| Artefato em `/root/luminor-p7/candidate-capture-gap-5bd5a8c5-v2/p8-proof` | SHA-256 |
| --- | --- |
| `capture/evidence/manifest.json` | `58fee56d45647335b0c6cf25f4759c41a8c36ac1cfb0eb1cdbf0a95289d99501` |
| `capture/evidence.sha256` | `6d6fd69d7967d328da68eebf468d5f92e337c18d44c8de2dc462fa2acbf8ef3d` |
| `backup-tested.raw` | `8660e2f417d36b38076910ca636e32be62e73e3dfc938f9023a70b2af9e74b37` |
| `restore/evidence.sha256` | `6982ad235e6332f31d926fca0250fc002a3c0f7007136adad498adf77ffe2528` |
| `restore/evidence/destination-4/call.pcap` | `e8227ad7b71742ff8c4b133e4bbba48a40f7417679fdaab9cca07b3963fb8975` |

## Recuperação após três cortes no manifesto 7275913d

No WSL `LuminorP7Debian13`, o comando `unshare --mount --propagation private bash cuts/run.sh` instalou o manifesto `7275913d` em um baseline Debian 13 limpo. O executor conferiu byte a byte os cinco auxiliares de recuperação do pacote com a revisão `5bd5a8c5`. Os três casos usaram clones ext4 independentes do mesmo baseline e o backup P8 somente para leitura. Os scripts ficam em `.worktrees/p7-defer7-offline-recovery/release-capture-gap-5bd5a8c5/cuts`.

O host encerrou o QEMU com SIGKILL imediatamente após o marcador de cada fase. As três saídas foram 137. Cada retomada usou os mesmos discos do caso, registrou um novo ID de boot e confirmou 15 guardas systemd. Na preparação, a recuperação descartou os temporários. Na publicação, reverteu as mudanças. Os dois casos voltaram ao baseline com sete contagens SQL zeradas e filas vazias. Após o commit, o restore preservou as contagens `[2, 14, 26, 4, 4, 0, 8]`, os 17 itens pendentes, o arquivo frio com recibo e a marca do mesmo trace SIP. Uma segunda recuperação confirmou ausência de operação pendente em cada caso. Os discos de referência e o backup conservaram os hashes.

O executor e `bash cuts/verify-results.sh` saíram com código zero. A segunda verificação conferiu o manifesto de evidências, os IDs de boot, os estados SQL e das filas e o marcador `P8_CAPTURE_GAP_AFTER_COMMITTED_CUT=PASS`. A prova simula perda abrupta do guest com o host WSL em execução e os clones em tmpfs.

| Artefato em `/root/luminor-p7/candidate-capture-gap-5bd5a8c5-v2/p8-cuts` | SHA-256 |
| --- | --- |
| `SHA256SUMS` | `d3358e05704db2e361229c1239f908d61af239427229327621014cd10e9b9c6d` |
| `harness.sha256` | `fdc7a9927f6eb33f219f1f18c33c983f4582555a52ef2d792303f71c940e544d` |
| `runner.log` | `4a846220d67bcef53609be77da86b3f4248c05a062401d295dbf3352939c6e1d` |
| `base/serial.log` | `e5704e373b79770b582e07357831a5ebff620a5ff8413fff5be7349c3e25d199` |
| `cases/commit/evidence/gap.txt` | `0d594aaacee37d2c9dec76b0cc05e72136795d3d18a6b209dc01bbb6267750fc` |

## Backup W2/r2 com o Alpha empacotado em 6e5b0e17

A captura usou o mesmo manifesto `210732ab` aprovado nos [dois boots da P7](unified-debian13.md#repetição-dos-dois-boots-no-alpha-com-paridade-w2) e na [publicação e rollback](../architecture/routing-manager-v2.md#publicação-e-rollback-no-alpha-empacotado). Em `LuminorP7Debian13`, o comando `unshare --mount --propagation private bash p8-host-verified-wsl.sh capture p8-parity-6e5b0e17` instalou o Alpha em um guest Debian 13 limpo, QEMU 10.0.13 sem NIC, com kernel `6.12.122+deb13-amd64` e seis sistemas de arquivos ext4 distintos. O executável fica em `.worktrees/p7-defer7-offline-recovery/p8-parity-harness-6e5b0e17`. A montagem temporária da árvore de construção economiza espaço em disco. As imagens e as evidências ficam em `/root/luminor-p7/p8-parity-6e5b0e17` no WSL.

A origem reconciliou as duas primeiras chamadas, arquivou o journal frio W2 com recibo e fez a terceira chamada com PostgreSQL e admissão RTCP parados. O formato 2 registrou as sete contagens `[2, 14, 26, 4, 4, 0, 8]` e 17 itens nas quatro filas (sete CDR, quatro de roteamento, quatro de captura RTCP e dois de janela RTCP). O arquivo frio tem 535 bytes e SHA-256 `07d3595bcaa722a96f7fe1043834cb279fb90242a522fee9c16a16a2db8c2a23`. O log e o serial registraram conclusão explícita e código zero. A checagem `sha256sum --check --strict --quiet evidence.sha256` conferiu as evidências extraídas do disco desligado.

| Evidência da captura | SHA-256 |
| --- | --- |
| `evidence/manifest.json` | `11a1b00d30da52cba0f234b7e112d083eac54a055377bf9ee8591d148a6330bf` |
| `disks/backup.raw` | `7aaa237bc29d5a6e1044b1518759fb9f3d278df7fda54d5c756d1ff38fa528d1` |
| `evidence.sha256` | `6319d4a7cb12953cf0426cebb2c794942a6a7c11e9eebafeb7b0b6caab87bc27` |
| `serial.log` | `ac453147b10c1a5894da048fa3e653e018ca19c8477c201fe33f629c48b75d52` |

O preflight confirmou a montagem temporária isolada. O controle das guardas do guest em `/tmp/luminor-p8-completion.fUiUZa` confirmou códigos 1 para EOF prematuro, 143 para SIGTERM e 0 após conclusão. Em Debian, `/usr/bin/python3 -B -m unittest discover -s lab -p 'test_*.py'` passou 122 testes. O log `/root/luminor-p7/p8-parity-regressions.O8ryRk/unittest.log` tem SHA-256 `d37401286916b8b33ea9114b203803da6c5c1bfc33bf9141c68ac2e53f0ace18`.

A restauração executou `unshare --mount --propagation private bash p8-host-verified-wsl.sh restore p8-parity-6e5b0e17` em outro guest limpo. O backup foi anexado somente para leitura e montado com `ro,noload`. O launcher recusou a diretiva de codec incompatível com W2 diferido. O restore recusou o hash incorreto, preservou o inventário vazio e aplicou o snapshot com o hash correto. Os arquivos, permissões e as sete contagens SQL conferiram. O replay recuperou três sessões, 21 CDRs, seis tentativas e os emissores RTCP históricos. A quarta chamada completou com RTP e RTCP bidirecionais. A reconciliação final confirmou quatro sessões, 28 CDRs, oito tentativas e drenagem das filas W2. O backup manteve o mesmo SHA-256, e os dois executores e o supervisor saíram com zero. As guardas conferiram os marcadores de conclusão após o desligamento.

| Evidência da restauração | SHA-256 |
| --- | --- |
| `evidence.sha256` | `87a657de6d58d23a6f8f8cb879abe41b26cc4b33eae609c70081716d736776db` |
| `serial.log` | `17331d992efdf120cc3febde3ac29083ecd1d0d88bbbf03a108d393fb9b3c7a3` |
| `evidence/restore.log` | `2c343cb86d82db267c0078f86eb411b9c6ba140e63932c64551a7d129ba1ba93` |
| `evidence/destination-4/call.pcap` | `c71c26a6d7fcd707d2edc36b0820c919764c15394a1c0e14fe18d3bb7462c2de` |

A prova cobre captura e recuperação em VMs descartáveis. A recuperação após cortes no mesmo snapshot e manifesto está registrada na seção seguinte.

### Preparação das provas de corte do manifesto 210732ab

O laboratório Windows tinha 2,2 GiB disponíveis na unidade D. O executor fez a instalação limpa e armazenou a raiz de referência e os clones graváveis em tmpfs de 11 GiB, dentro de um namespace de montagem privado do WSL. Uma escrita direta de teste retornou `TMPFS_DIRECT_IO=PASS` antes do QEMU com `cache=none`. O backup original e os arquivos de entrada permaneceram somente leitura. A simulação corta o processo QEMU do guest descartável. O host WSL permanece ativo durante o corte, com as evidências persistidas fora do tmpfs.

Na tentativa `/root/luminor-p7/p8-cut-parity-6e5b0e17`, o baseline não encontrou `/mnt/proof-archive/cdr`. As três VMs encerraram com status 1 no guest antes do marcador de corte, com desligamento normal do QEMU. A nova fixture cria os diretórios vazios `cdr`, `routing` e `rtcp-window` antes do inventário inicial. O `runner.log` da tentativa original tem SHA-256 `fec085dea8235c66cef27a26c8533621df11a5252b4d6a08e33e90cb5e25d986`.

O comando corrigido foi `unshare --mount --propagation private bash run-power-cut-parity-v2.sh` na distribuição `LuminorP7Debian13`. O executor fica em `.worktrees/p7-defer7-offline-recovery/p8-parity-harness-6e5b0e17`. O baseline usou o Alpha instalado do manifesto `210732ab` e confirmou o commit `6e5b0e17`. As três execuções usaram cópias independentes desse destino vazio e o disco de backup verificado `7aaa237bc29d5a6e1044b1518759fb9f3d278df7fda54d5c756d1ff38fa528d1`.

Os QEMU saíram com 137 após os marcadores esperados. Os boots de recuperação tiveram IDs distintos e 15 unidades systemd com `ConditionResult=no` em cada caso. A recuperação da preparação descartou o temporário parcial. O caso de publicação restaurou o baseline com os mesmos inodes, hashes e permissões. As sete contagens SQL e as filas ficaram vazias nesses dois casos. Após o commit, a recuperação preservou as contagens `[2, 14, 26, 4, 4, 0, 8]`, os 17 itens das filas, os journals e o arquivo frio com recibo, todos comparados com o snapshot. Uma segunda execução de `--recover` confirmou ausência de operação pendente nos três casos. Os discos de origem e o backup mantiveram os hashes.

O manifesto de evidências em `/root/luminor-p7/p8-cut-parity-6e5b0e17-v2` passou `sha256sum --check --strict --quiet SHA256SUMS`. O alvo temporário permaneceu ocupado durante a tentativa de desmontagem explícita por causa da montagem filha. A saída do namespace liberou os discos em RAM. A conferência posterior confirmou os dois pontos vazios e nenhum QEMU ativo.

| Artefato | SHA-256 |
| --- | --- |
| `SHA256SUMS` | `c0f0f872af36f16b480067030b7f12c479b6943308fe82bbb6f7c3f48642fd5c` |
| `harness.sha256` | `f8d2b6a98169b89995a4ee76270f6dae2129cf085156691568d4c31700ece517` |
| `runner.log` | `477e0237694262ae8ab4c2f1832a86c3cbd5592e268c9837011995093080ad3a` |

## Captura e restauração com W2 diferido e Routing Trace r2

A inspeção do bundle `0.1.0~ngid8defer4+w2deferred1` identificou duas recusas na captura composta. A manutenção instalada rejeitava `LUMINOR_RTCP_W2_DEFERRED=1` no contrato do compilador. O capturador aceitava apenas as quatro chaves do emissor W2 comum. A restauração também podia validar a configuração SIP com o renderizador W2 comum, pois o launcher recebia o journal e a identidade NG, mas herdava o seletor diferido do shell.

O contrato admite o seletor apenas com valor `1` e journal W2 provisionado. A captura confere o mesmo seletor nos dois arquivos privados antes de verificar o capture ID e a identidade do emissor. O restore passa o journal e os seletores W2 e NG ao `--check` do OpenSIPS antes de publicar os arquivos ou aplicar o SQL. O manifesto de backup mantém o formato 2. Os perfis Standard e W2 comum mantêm os seletores anteriores.

O pacote de configuração foi reconstruído no modo `--w2-deferred-pair` de `installer/packages/build-config-deb.sh`, que verifica os dois pacotes aprovados e seus manifestos. A versão Debian dos três pacotes foi avançada para preservar os pins do par. Os arquivos instaláveis dos módulos OpenSIPS e do RTPengine foram comparados com os do bundle anterior por diff recursivo e SHA-256. O Alpha, o spool e o coletor Ladder foram reaproveitados. A revisão independente aprovou os três perfis por inspeção. Em Debian sem rede, `python3 -B -m unittest discover -s lab -p 'test_*.py'` executou 121 testes, todos aprovados.

O controle offline extraiu os `.deb` de configuração de `defer4` e `0.1.0~ngid8defer5+restore1+w2deferred1` e entregou o mesmo arquivo privado ao leitor de manutenção de cada pacote. A versão anterior retornou `invalid provisioned observability contract`. A primeira revisão aceitou o nó, o journal e a seleção diferida. O log `p8fix2/parser-control/result.log` tem SHA-256 `e10dcc5fd0e26fa9d7890644248411bd406aee351fc9cf1d5dacd8e38b4f05a0`. O QEMU do controle avançou até uma chamada PCMA e reconciliou sete CDRs, duas tentativas e os emissores RTCP. A rotação parou antes de executar o parser do CLI, pois o checkout Windows havia fornecido um shebang com CRLF e o kernel passou `-I\\r` ao Python. A segunda revisão normaliza a cópia do CLI no staging, preservando o modo isolado de Python.

As provas locais usam QEMU Debian 13 amd64 sem placa de rede, kernel `6.12.122+deb13-amd64`, systemd nativo, PostgreSQL 17 e discos ext4 distintos para sistema, entrada, evidência, journal, arquivo frio e backup. Os guests usam o nó `fixture-node`, capture ID `271`, perfil r2, identidade NG v1 e retenção terminal padrão do RTPengine. O artefato `0.1.0~ngid8defer5+restore2+w2deferred1` fica em `luminor-p8-w2-defer4:/p8fix3/bundle`. O SHA-256 do manifesto raiz é `ed5c117765865699a7ad442424494fc3e33a5f5e9d27599a89c1dacf2332dce6`. Os resultados ficam nos diretórios de cada execução no mesmo volume. As capturas de rede e os discos com credenciais de teste ficam fora do Git.

Após extrair o `.deb` de configuração revisado, a execução direta de `usr/lib/luminor/sbc/journal-maintenance --help` retornou status 0, com saída em `p8fix3/journal-maintenance-help.log`. As cópias exatas dos scripts de VM ficam em `p8fix3/harness`, com manifesto SHA-256 `1a7e6aac34b0da3409eeeee5f0e8a4eb010ab8fd66ed18866dd445567b0576c8`. Cada script passou `bash -n`. O executor monta o repositório em `/src`, as evidências da P7 em `/previous`, a raiz Debian imutável em `/old` e o volume de trabalho em `/proof`. Com `P8_BUNDLE=/proof/p8fix3/bundle`, a sequência é `bash /harness/p8-host.sh capture reviewed-crlf` e `bash /harness/p8-host.sh restore reviewed-crlf`. Cada execução exige um nome de diretório novo. O restore usa o digest produzido pela captura e verifica o SHA-256 do disco de backup antes e depois do boot.

A origem `reviewed-crlf/capture` usou cópias dos discos desligados do ensaio de instalação anterior. Aplicou os três `.deb` pareados da segunda revisão e completou três chamadas PCMA de failover. O journal W2 foi rotacionado após a primeira. Depois da segunda, o predecessor foi arquivado com recibo. O arquivo tem 535 bytes e SHA-256 `85a882fd930c58ba5bf2e5299fb44385c11bb28108ada0cb401cbe9a12fe7e8d`. A terceira chamada ocorreu com PostgreSQL e admissão RTCP parados para produzir uma fila de falha controlada. A captura com todos os escritores parados terminou com `P8_W2_CAPTURE=PASS`.

O snapshot tem oito observações RTCP no SQL, quatro registros de janela, zero conflitos, duas sessões, 14 marcos CDR, 26 mensagens Ladder e quatro tentativas r2. Contém também sete arquivos CDR, quatro de routing e fatos de mídia, dois de janela RTCP e quatro de captura RTCP ainda pendentes. O SHA-256 de `manifest.json` é `6d058099f48aaa0e1e589a4df88c86310bacad1ab8eaa1e1dae500f3855e39f3`. O SHA-256 do disco ext4 `reviewed-crlf/capture/disks/backup.raw` é `25fc9d63bb09eb80877c7866edc8802b27e11a7983f7c0d5666bf7117fe435fa`. A CI Quality First passou nos dois workflows de `e054d91a`. [Execução 835](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/51884237012) · [Execução 836](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/51884237455).

O primeiro destino `reviewed-crlf/restore` concluiu a instalação limpa e o controle do launcher. O verificador então parou antes de chamar o restore. Após a parada dos escritores, a conexão ao socket local do PostgreSQL foi recusada por ausência do socket. O host reconferiu o hash do disco de backup. O executor revisado inicia explicitamente o PostgreSQL depois de parar os escritores e antes do primeiro inventário do destino. A repetição usa cópias dos discos desligados do destino limpo.

Em `reviewed-pg/restore`, o launcher instalado aprovou a configuração pareada e recusou `codec_deferred_reoffers=0` explícito no artefato, mesmo com `0` no ambiente do chamador. O restore também recusou um digest incorreto e preservou o inventário vazio. A restauração com o digest correto conferiu bytes, permissões e proprietários dos journals, arquivos frios e filas. As sete contagens do banco corresponderam ao manifesto. Após ligar os serviços, o replay reconciliou três sessões, 21 CDRs e seis tentativas r2, admitiu os dois emissores RTCP da chamada pendente e drenou as filas W2. O disco de backup manteve o SHA-256. O segundo start rápido atingiu `start-limit-hit` do PostgreSQL e impediu a chamada de continuidade nessa execução. Os logs `negative.log`, `launcher-control.log`, `restored.json`, `replay-db` e `systemd.log` ficam no diretório de evidências do destino. A revisão do executor está em `p8fix3/harness-restore`, com manifesto SHA-256 `931fa40fdd9690cceb058ee903b391a86fe1ffd31c054740b7ed042a4ff36603`.

Em `reviewed-replay/restore`, um novo boot de cópias dos discos restaurados comparou as projeções CDR, m1 e r2 e os hashes dos payloads com o replay anterior. Os três históricos conferiram sem duplicação. O arquivo frio e o recibo permaneceram byte a byte iguais ao backup. A quarta chamada passou com 503 na primária, 200 na alternativa e no BYE, RTP PCMA e RTCP nos dois sentidos e zero sessões NG depois da retenção. Foram reconciliadas quatro sessões, 28 CDRs, 28 marcos e oito tentativas r2. O Ladder registrou o fluxo da nova chamada, o banco recebeu os dois emissores RTCP da tentativa vencedora e as filas drenaram. O host registrou `P8_W2_RESTORE=PASS`, desligamento normal e o mesmo SHA-256 do disco de backup.

Para reproduzir o último boot, use os scripts de `p8fix3/harness-replay`, manifesto SHA-256 `66fc170fb6e8e339d348351b6ec5c5792fa8458709d8d2fe6d9703b6d822a78a`. Configure `P8_SOURCE_CAPTURE` com `/proof/reviewed-crlf/capture`, `P8_REUSE_INSTALL` com `/proof/reviewed-pg/restore`, `P8_BUNDLE` com `/proof/p8fix3/bundle` e execute `bash /harness/p8-host.sh restore reviewed-replay` com um nome de saída novo. O caso cobre a recuperação funcional local. A validação externa da P7, o QG7 e o cenário integral com soak de 72 horas seguem pendentes.

### Cortes abruptos no mesmo backup W2/r2

O executor em `luminor-p8-w2-defer4:/p8fix3/power-cut-harness-v3` monta o repositório em `/src`, os scripts em `/harness` e o volume das provas em `/proof`. O comando `bash /harness/power-cut-host.sh` cria saídas em `p8fix3/power-cuts-3`. Para repetir, use um diretório de saída novo. O SHA-256 do manifesto do executor é `153e524bb942daa1c536a07d07a80756e7f2104e3818b2ce6676b687cc00ea13`. A origem de cada caso é uma cópia independente do destino instalado e vazio de `reviewed-crlf/restore`. O backup original é o mesmo da prova funcional, com manifesto `6d058099f48aaa0e1e589a4df88c86310bacad1ab8eaa1e1dae500f3855e39f3` e disco somente leitura. O kernel Debian `6.12.122+deb13-amd64` rodou em QEMU sem NIC com 2 vCPUs, 1 GiB e `cache=none`.

Em `power-cuts-1`, o detector aguardava a linha inteira do marcador de corte e não reconheceu o prefixo do prompt serial. Em `power-cuts-2`, a captura RTCP ainda estava fora do estado quiescente em dois boots de preparação e publicação, e o restore recusou a entrada. A fase pós-commit passou nessa rodada. O executor seguinte reconhece o marcador pelo sufixo e estabiliza os serviços de boot antes de parar os produtores e consumidores em ordem. Cada corte confirmado encerra somente seu QEMU com SIGKILL e exige saída 137. O reboot usa os mesmos discos e compara o estado antes e depois pelo oráculo W2 do repositório.

No QEMU 10.0.13, os três cortes retornaram 137. Cada reboot teve ID distinto e confirmou `ConditionResult=no` em 15 unidades. Na preparação, a recuperação descartou a escrita parcial. Na publicação, recuperou o inventário original com as mesmas permissões, inodes e hashes. Nos dois casos, as sete contagens permaneceram em zero. Após o commit, a recuperação preservou as contagens `[2, 14, 26, 4, 4, 0, 8]`, os três journals, o arquivo frio e seu recibo e os 17 itens nas quatro filas. A segunda chamada de `--recover` deixou o inventário intacto e confirmou ausência de transação pendente nos três casos. Os hashes do backup original e dos três discos usados como origem dos clones permaneceram iguais. Os testes de corte terminaram antes da drenagem, comprovada na prova funcional do mesmo bundle descrita acima.

| Fase | SHA-256 do serial do corte | SHA-256 do serial do reboot |
| --- | --- | --- |
| Preparação | `d6d1333803ac05b067e72e36fd10867316e599cd26563ec483f3a30023431b71` | `06cb2ef00119704432300223f1c701476fb8c0e41a2ddfb9388d15f5d7ce5a01` |
| Publicação | `930f20c5f3e4a0dfa74f90e2ebe05602b41137989ff42031946702ba193fbb52` | `f3aba3e0ca6450806f90cb72742d4e22461454a164dbcec8ef30b7eca3e679d1` |
| Pós-commit | `664b3e075b3d3fd6844165ad33352506352485cc33ef7b388638130fcefdee4b` | `7002fe4e1d823b4d289a1db09a504d2679d7f1912dee5d9ce441f27aca12c415` |

### Backup no bundle com recibos da branch vencedora

O bundle `0.1.0~ngid8defer7+w2deferred1`, manifesto raiz `3e0f0b91b9af7df5372ab31efbdcfffbf7f66f40add4b4e03c44474c4a7086b2`, foi instalado por atualização dos três pacotes pareados em uma cópia do destino vazio. A origem terminou com `P8_W2_CAPTURE=PASS` após as chamadas PCMA, rotação, arquivamento com recibo e parada dos escritores. O snapshot de formato 2 usa o nó `fixture-node` e o capture ID 271. Suas sete contagens SQL são `[2, 14, 26, 4, 4, 0, 8]`. Há 17 itens nas quatro filas e um arquivo frio W2 de 535 bytes com SHA-256 `ae305c42680cdbabafcc67f116f7c303227e8a779bd3c43abe543161f07b14fd`.

As evidências ficam em `luminor-p8-w2-defer4:/w2branch-final/p8/capture`. O SHA-256 do manifesto de backup é `345e514e4188282b4fa288477343eee5036f94f578767161537811b706727c67`. O do disco ext4 é `e786cbffd92bb5e67f8109f59b3ade0ab6dd1ffb44c31184c7981b28fb1bb948`. A CI do commit da correção passou nas duas referências. [Execução 843](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/51889941628) · [Execução 844](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/51889941913).

No destino `w2branch-final/p8/restore`, os três pacotes pareados foram verificados após atualização da instalação vazia. O launcher rejeitou a diretiva de codec que conflita com o W2 diferido e o restore recusou um digest incorreto. A restauração válida conferiu os arquivos, permissões e sete contagens SQL. O replay convergiu a três sessões, 21 CDRs e seis tentativas. A quarta chamada completou com áudio bidirecional e os dois emissores RTCP correlacionados. A reconciliação terminou com quatro sessões, 28 CDRs, oito tentativas r2 e filas vazias. O disco de backup ficou somente leitura, com o mesmo SHA-256 antes e depois.

Os SHA-256 dos seriais de captura e restauração são `cb97f205f7229f706c6df067246d6b38d92a2d45bec86765fff409cb096593f0` e `f0a985c71e828f5bc6ba01cdad95812f3503c30873f2d515014fcf5cc1103c22`. O SHA-256 do PCAP da quarta chamada é `3eae884c1aeaee0d300e1a9b4f9c3bb701da92ef5d3941bf8de9cf5567d7dc44`. Os scripts em `w2branch-final/p8-harness` passaram `bash -n` e têm manifesto SHA-256 `6f38e03a87f39d31bd36d5a67b4f76770930c8656075ec260e8456de258c706b`.

Os três cortes usaram cópias independentes do destino vazio com os três pacotes defer7 instalados e o mesmo backup somente leitura. Todos encerraram o QEMU com 137. Em cada reboot, 15 unidades ficaram condicionadas à recuperação. A preparação descartou o temporário, a publicação reverteu os inodes e bytes originais e o pós-commit preservou as sete contagens SQL, os journals, o arquivo frio com recibo e os 17 itens nas filas. A execução repetida de `--recover` não encontrou pendência. O host verificou os hashes dos discos originais e do backup após a série. Evidências em `w2branch-final/power-cuts`.

| Fase | SHA-256 do serial do corte | SHA-256 do serial do reboot |
| --- | --- | --- |
| Preparação | `03129110f734aa0f3bfa94c92244470d0a75b735a1a038bb0123422c42940b11` | `533afbd124c3b200ae4e8f224bb752180115f3307fefce1ee2a2699577d82306` |
| Publicação | `6d280a9017521a800a0d4ddace62ee1c3ae020abaaa27ee4ebf5b8ae67c8de0b` | `4a3b39b282cd9e1c6ff32f264eb38d70a1a4b12119dbfad82bc472be84d0ecee` |
| Pós-commit | `a6264df47e41469f3cb09a9d01d01dbee07824237c4fbe2414ea18447c5d45bc` | `baaa3eb76def38d521d9d670d3932181f60dba702776a6d336c8cc06eea3ae87` |

Em 14/12/2026, dois guests distintos em `systemd-nspawn` na Hostinger serviram de origem e destino. O destino foi provisionado do zero com Debian 13.8 amd64 e recebeu os pacotes verificados da [instalação integrada](integrated-clean-debian13.md), com Linux e systemd no guest e somente loopback durante a validação. O bundle Alpha era `21c3645eb3c42979590cebc9cc2af0f6281e948d`. [Geração do backup](../../lab/backup-integrated-clean-debian.sh) · [Restauração e chamada](../../lab/verify-integrated-clean-debian.sh) · [Prova no navegador](../../lab/verify-integrated-clean-console.cjs)

## Prova da configuração recuperada

Na origem, a rota de teste do tronco `pbx` para `operator_a` foi alterada de `7000` para `7042`, compilada e carregada no OpenSIPS. O backup reuniu um `pg_dump` em formato custom do PostgreSQL 17, a configuração ativa das engines, o perfil de origem e as credenciais Alpha do guest descartável. O destino recebeu esse conjunto em montagem somente leitura, com verificação de SHA-256. As credenciais e o conteúdo bruto dos artefatos ficam no laboratório.

O `pg_restore` rodou em transação única e recuperou o histórico de uma chamada, cinco marcos CDR e dez mensagens SIP antes do novo tráfego. Os arquivos `opensips.cfg` e `rtpengine.conf` instalados no destino coincidiram byte a byte com o backup. O controle negativo recebeu SIP `404` para o antigo `7000`. A chamada para `7042` completou pelo perfil restaurado.

| Artefato privado | SHA-256 |
| --- | --- |
| `backup.dump` | `9ff991c71ad73f5da0defb7bbc04317678cac547a7a7346b0cc225ee7bb77a8d` |
| `opensips.cfg` | `86d6b1d34b831adf4a498a16e78618a0e07f3c0f5fbc1f118ada5c0b2a6ac924` |
| `rtpengine.conf` | `f6d742ba46b73c8208fb786240d0df8eb67795f4383da762e40f12f0a9919e63` |
| `profile.json` | `f4c639acf60a60921f549fdb0445920b21e89049d3083e67b29a72f7827eb1d9` |

## Áudio, CDR e SIP Ladder

A nova chamada PCMA entregou 200 pacotes RTP por perna, sem lacunas nem duplicatas. Cada ponta recebeu quatro segundos de áudio com o tom esperado em 20 de 20 janelas. A consulta NG confirmou zero sessões depois do BYE. A captura excluiu o HEP e tem SHA-256 `f3487b34655485b2a448d699a8660e88067982ca53db3a2eda6f77a3b329b5e2`.

A nova sessão acrescentou cinco marcos CDR e dez mensagens SIP atribuídas, cinco por perna. No Chrome, a credencial restaurada autenticou no console do destino. O verificador abriu a captura da nova chamada pelo prefixo do identificador observado no PostgreSQL, confirmou dez linhas SIP e três desfechos CDR visíveis e encerrou a sessão. A captura de tela privada tem SHA-256 `2852d41ed1176f7ccee34bfe9ff481e3edb503b6421eb957a1854c619c19d3be`.

Os dois guests e a ponte de console foram encerrados ao final. Os contêineres do ensaio de 72 horas permaneceram ativos e conservaram seus horários de início. A recuperação funcional foi verificada nessa topologia isolada. O ensaio integral da v0.1.0 mantém seus próprios critérios.

## Replay dos journals em novos inodes

Em 15/12/2026, a regressão `TestPostgresRestoreReplaysCopiedJournalsAndBacklog` cobriu os journals CDR e Routing Trace com predecessor selado, sucessor ativo e as duas filas duráveis. O cenário usa três chamadas sintéticas por stream. A primeira estava projetada no PostgreSQL, a segunda estava na fila e no predecessor, e a terceira só existia no sucessor. O teste executou `pg_dump` e `pg_restore` de dados no schema descartável e copiou para arquivos novos os journals e a entrada pendente das duas filas.

Cada spool recusou o cursor copiado do inode de origem e preservou seus bytes e a fila. Com um checkpoint novo, ambos consumiram os dois segmentos, entregaram três registros por stream e terminaram no EOF do novo arquivo ativo. O PostgreSQL manteve três identidades CDR com payloads exatos e três tentativas de roteamento com os fatos esperados. A repetição deixou as filas vazias.

A prova usou Debian 13.7 amd64 em contêiner sem rede, Go 1.26.12 com Race Detector e PostgreSQL 17.12 por socket Unix. A suíte registrou 61 testes principais aprovados. Dois controles reservados ao root passaram em invocação separada. O terceiro skip foi o subprocesso auxiliar de EVI, exercitado pelo teste do socket. `go vet ./internal/cdrspool` passou. A revisão independente conferiu o isolamento do cliente libpq, a leitura do snapshot a partir da origem e a preservação do cursor rejeitado.

Para repetir, use um PostgreSQL descartável de nome `luminor-cdr-proof`, na porta lógica 5432, com `listen_addresses=''`, `fsync=on` e socket em diretório privado. Execute com o usuário de teste que pode gravar no cluster, na raiz do repositório.

```sh
LUMINOR_LAB_CDR_PG_SOCKET=/caminho/do/socket \
    go test -race ./internal/cdrspool -run '^TestPostgresRestoreReplaysCopiedJournalsAndBacklog$' -count=1 -v
```

Evidências locais em `.worktrees/p8-journal-restore-evidence/`. SHA-256 de `cdrspool-race.log` `ecbe1fe1a1ed67fde0e990160a9f48ddf8bc8a822753d9b692db2121942ef973` e de `cdrspool-root.log` `8035e8d3a09eea1f89a1563f38fb12d850cc1bd626f33e632ac0664c449abb21`.

A prova cobre recuperação de dados e replay com arquivos completos. A captura consistente do banco, journals, filas e arquivos frios em uma única operação ainda precisa de validação com as unidades empacotadas. Rotações pendentes e autorizações de recuperação dependem das identidades dos arquivos de origem. A retomada desses estados em outro volume exige um contrato próprio.

## Validação de integridade antes da restauração

O restore de laboratório exige os oito artefatos gerados pelo backup e uma entrada SHA-256 por artefato, antes de parar os serviços ou tocar no PostgreSQL de destino. Em Debian 13.7 offline, o preflight aceitou o backup completo e recusou sete variações, incluindo a ausência da chave TOTP juntamente com sua linha no manifesto. A matriz também verifica omissão só no manifesto, duplicata, corrupção, symlink, hardlink e entrada extra. Passaram as 98 regressões Python do laboratório e a revisão independente. O resultado valida inventário e integridade. A validade lógica do dump e a recuperação dos arquivos frios permanecem no ensaio de dois guests.

O preflight pode ser executado separadamente com `bash lab/restore-unified-clean-debian.sh --verify-backup DIRETÓRIO`. O log da prova em `.worktrees/p8-journal-restore-evidence/backup-preflight.log` tem SHA-256 `3a88b377af6994c72b28da56fd4df72ed0e4a3ea1749c8fd4f5e6d6de32f3051`.

Em QEMU sem NIC com systemd PID 1, o fixture aceitou o conjunto completo e recusou o conjunto sem o arquivo e a linha TOTP, embora a antiga verificação por SHA-256 isolada tenha aceitado o segundo. A primeira partida falhou ao montar 9p, indisponível no kernel local. A repetição usou dois discos virtio ext4 montados somente para leitura. No diretório de evidências, o log da repetição tem SHA-256 `0d115cb0326e84049413fcf57308e2388f715d8b7555d7cdadc5b130c0d60c0d` e o da primeira partida `e04fe2c17af45f91975aa8e3512881528c7897fd789c8a0cd858cde46bdb741c`. O executor local é `run-preflight-qemu.sh`.

## Transação do restore PostgreSQL

O restore do guest valida o inventário, a revisão do bundle e o formato das contagens e decodifica o dump antes de parar os serviços. O PostgreSQL aplica os objetos e dados do dump e confere as contagens na mesma transação. O banco de destino preserva o nome, OID e ACL de conexão. Após o commit, os instaladores da mesma release reaplicam as permissões de schema e tabelas.

A prova rodou em Debian 13.7 sem rede, com PostgreSQL 17.12 por socket Unix e as 16 migrações da release. Um dump truncado foi recusado na preparação. Uma divergência nas contagens e um erro SQL tardio reverteram os DDLs e os dados. A linha original, a ausência de tentativas de rota, a versão do schema, o OID e a ACL conferiram após cada falha. O restore válido recuperou uma sessão, um marco CDR, uma mensagem Ladder e o fato de Routing Trace esperado. Passaram as 98 regressões Python e a revisão independente.

Para repetir no contêiner Debian sem NIC com PostgreSQL 17 e um binário Goose compilado, execute `bash lab/verify-unified-postgres-transaction.sh /caminho/absoluto/goose`. A evidência `.worktrees/p8-journal-restore-evidence/restore-postgres-transaction.log` tem SHA-256 `1c4fe0688b82903395ad05d253df41ab9953630b530c6b57e749e6da9eda42ec`.

A transação cobre os objetos presentes no dump da mesma release. A retomada dos serviços após falha, os arquivos frios e a recuperação coordenada dos journals permanecem na prova com os guests empacotados.

## Recuperação do REGISTER gerenciado

O snapshot completo com `--include-alpha` inclui `alpha/registrant.json` e `alpha/registrant-bindings.json` quando a sinalização usa REGISTER gerenciado. Ambos ficam em modo 0600 e seus hashes entram no manifesto. O primeiro contém credenciais de troncos. Preserve o snapshot em armazenamento privado e o SHA-256 autenticado do manifesto em separado.

No Debian 13 limpo e isolado, monte o volume dedicado do snapshot em somente leitura. Verifique os arquivos antes de provisionar a base local. Substitua `SHA256_MANIFESTO` pelo hash conferido na origem.

```bash
sudo python3 -IB recovery/restore-unified-observability.py \
  --verify-registrant-input /mnt/backup/snapshot SHA256_MANIFESTO
```

Na instalação unificada do destino, acrescente `--registrant-config /mnt/backup/snapshot/alpha/registrant.json` e `--registrant-expected-bindings /mnt/backup/snapshot/alpha/registrant-bindings.json`. Use um perfil SIP cujos troncos registrados tenham os endpoints salvos. O instalador compara o contrato antes de habilitar a sinalização. Na restauração completa, o helper compara os registros e os endpoints da base já provisionada com o snapshot antes de aplicar a configuração e os dados de observabilidade. Após o reboot, confira o REGISTER autenticado e a renovação no registrador do laboratório.

Na composição `d9bc58c9`, a VM Debian 13 de origem renovou o REGISTER em 59,26 s e gerou o snapshot de formato 3. O manifesto tem 13 arquivos e SHA-256 `ca0da64863296148724ffdee6e5ed78d43c1314ac025fb51f0a7d0c5d7105c5f`. A leitura da imagem ext4 confirmada pelo hash verificou os dois arquivos do REGISTER como regulares, pertencentes a `root:root` e em modo 0600. O registro da origem está em `LuminorP7Recovery:/root/luminor-p7/v010-registrant-snapshot-7htadq90/evidence.o9C3KL/source`. O resultado de restauração e reboot do destino tem prova própria.

O primeiro destino instalou a composição a partir dos arquivos salvos e parou na checagem B2B NG do launcher antes de aplicar o snapshot. A primeira checagem de capacidade consumiu a entrada padrão e a segunda recebeu o fim do fluxo. No teste com o mesmo launcher empacotado e o artefato da origem, `/dev/stdin` retornou 69. A passagem de um descritor reabrível retornou zero. A repetição usa a mesma imagem autenticada da origem e o arquivo de recuperação `f553575e81bcd0698d2abae69b113d3d384a13e22b7cec407b28c99abf81ab52`.

A repetição restaurou o snapshot `ca0da648` em Debian 13 limpo. A verificação recusou um digest incorreto e o instalador recusou um perfil com endpoint divergente antes de ativar o REGISTER. Com o snapshot correto, a inscrição autenticada renovou em 59,25 s no destino restaurado e em 59,27 s após o reboot. Nos dois boots o usuário da sinalização leu uma inscrição por socket Unix e recebeu apenas privilégio de leitura. A imagem permaneceu somente leitura e seu SHA-256 conferiu antes e depois, `f49f03d2cf56410ee6521863e186a7840eff88d5a62c7c1970a98f2f14a374e9`. Host, destino e reboot retornaram zero. O índice `LuminorP7Recovery:/root/luminor-p7/v010-registrant-restore-r2-mfoiiwyl/evidence.DYl80d/SHA256SUMS` conferiu com SHA-256 `d8d162b55b0499f195e5ab24674c2507b7978dfa42296196ecffc1f7a530aa54`.

A cópia interna em `D:/Projetos/Luminor_SBC/.worktrees/v010-release-registrant-restore-f553575e` contém o arquivo corrigido, o SBOM do bundle `d9bc58c9`, os avisos de licença e a procedência dos schemas. Os cinco arquivos conferiram com o índice SHA-256 `630b2e2d90a2883f557ca18fd219263de6c5493eb33643e6740f475f02cd7fc2`. Use esse arquivo para a recuperação do bundle `d9bc58c9`.

O empacotador de configuração agora instala os quatro utilitários em `/usr/lib/luminor/sbc/recovery/`. A extração de um pacote Debian de ensaio conferiu os quatro arquivos, seus hashes, a propriedade `root:root`, o modo 0644 e os pontos de entrada de captura e restauração. O índice `LuminorP7Recovery:/root/luminor-p7/v010-recovery-cli-package-eih9ebjc/SHA256SUMS` tem SHA-256 `dedb90733c3ee8d4d41f765ee1e1d7f5f39e25cb06dcfccb17e421833083b978`.

### Executar pela CLI de recuperação

No Debian 13 QEMU isolado, use a CLI instalada com o pacote de configuração que traz os executores. Prepare os volumes dedicados e pare os serviços conforme o procedimento de captura ou restauração. Na origem, escolha um diretório de saída novo. No destino, monte o snapshot autenticado em somente leitura e provisione o REGISTER antes de aplicar o backup.

```bash
sudo luminorctl backup --archive-root /mnt/arquivos --output /mnt/backup/snapshot --include-alpha
sudo luminorctl restore --apply --backup-dir /mnt/backup/snapshot \
  --manifest-sha256 SHA256_MANIFESTO --archive-root /mnt/arquivos
```

Use `luminorctl restore --recover` no mesmo destino, com os serviços parados, caso uma restauração interrompida tenha deixado o marcador de recuperação. O modo `restore --check` conserva a conferência do antigo manifesto de backup integrado. Os modos de execução mantêm os controles dos utilitários de recuperação de VM.

### Prova da CLI instalada no Ryzen

Duas VMs Debian 13 amd64 sem NIC usaram o arquivo de distribuição com SHA-256 `6539e0b6a0ec78b268b7015191e68827bb2f55851db5c518afe22acba37f48db`. Na origem, a CLI terminou o backup com código zero e o snapshot conservou a inscrição e os endpoints. O SHA-256 do manifesto do snapshot é `3d17a72107722c56fca50ae21769133d6a86c460d4ac2c3dd14afe13a49c379c`.

O destino recusou o digest incorreto e o perfil de instalação com endpoint divergente. Após uma interrupção controlada na preparação, `restore --recover` removeu o marcador pendente e `restore --apply` aplicou o snapshot. Os dois executores instalados retornaram zero. O REGISTER autenticado renovou em 49,29 s após a restauração e em 59,21 s após o reboot. O host e os três boots retornaram zero.

A imagem de backup ficou somente leitura no destino e conferiu antes e depois com SHA-256 `cc0a5983d8383af07de788b06233692c7edb0989e04297800bd33159cc37eed9`. O índice `LuminorP7Recovery:/root/luminor-p7/v010-recovery-cli-e2e-fj71p8z7/evidence.04pZiQ/SHA256SUMS` conferiu com SHA-256 `4328c63945f756ff578736deb519d24187cef01961af89c9b49324a3294f2904`.

## Captura coordenada da observabilidade

O helper de laboratório `lab/capture-unified-observability.py` captura o dump, os dois journals ativos, as filas duráveis e os arquivos frios em um guest Debian offline com systemd. Pare sinalização, spool, SIP Trace, Management API e Node Agent. Mantenha o PostgreSQL por socket Unix. Forneça o mount dos arquivos frios e um caminho novo em outro mount dedicado, também separado do journal. O helper adquire os locks de deploy, writer e dos dois spools antes de copiar. Os cursores de origem ficam no backup como evidência de inode e offset.

O dump e as quatro contagens usam o mesmo snapshot PostgreSQL. A captura sincroniza os arquivos e o manifesto SHA-256 antes de publicar o diretório por renomeação sem sobrescrita. Uma falha anterior à renomeação não publica o diretório. Se a sincronização do pai falhar depois da renomeação, confira o manifesto e a durabilidade do backup no volume antes de usar o resultado. Rotações, recuperações ativas e expirações incompletas devem ser resolvidas na origem. Recibos legados sem payload e sem conflito são preservados.

Em 15/12/2026, o roteiro `lab/verify-unified-observability-capture.sh` passou em QEMU sem NIC, Debian 13.7, PostgreSQL 17.12, 16 migrações e volumes ext4 distintos. O pacote de configuração foi `0.1.1~p7sweepqg7`. O spool real gravou uma pendência por stream. O manifesto conferiu 13 arquivos, incluindo um dump com uma sessão, dois journals, duas filas pendentes, dois cursores de origem e os arquivos frios dos dois streams. Foram recusados os quatro locks ocupados, um marcador de rotação, uma autorização ativa de recuperação, um link inesperado no arquivo frio e uma falha de consulta durante a captura. Cada recusa deixou o destino final ausente. Os hashes das fontes conferiram ao final. Passaram as 98 regressões Python e a revisão independente.

O runner e os logs ficam em `.worktrees/p8-observability-capture/20261215-154621/`. SHA-256 de `vm/run/manifest.json` `135303280bc1123a7f8e8ec274b7ae0bee95bb54fe335da9bd745572ca46df53` e de `vm/run/source-before.sha256` `fbadaf6f9e31feb7a1e4e8028837739ec4ed4dddc1b4587dc83a300b5604e838`. As duas primeiras partidas pararam na preparação da fixture, primeiro por um perfil ausente do volume de pacotes e depois pelo provisionamento de diretórios e permissões do PostgreSQL. O resultado aprovado é da fixture corrigida.

O restore do segundo guest está documentado na seção seguinte.

## Restore da observabilidade em um segundo guest

O helper `lab/restore-unified-observability.py` exige um snapshot em volume dedicado somente para leitura, o SHA-256 do manifesto obtido na origem, e os journals, as filas, os arquivos frios e o PostgreSQL de destino vazios. Ele confere o nó, o inventário e os hashes antes de publicar arquivos. A operação usa os mesmos locks da captura e conserva os inodes iniciais dos journals enquanto a transação PostgreSQL está pendente. Os cursores históricos ficam na mídia de backup.

Depois de iniciar as unidades, confirme a prontidão da sinalização antes de inspecionar o arquivo efetivo ou consultar os dados restaurados. Quando o perfil contém o listener de prontidão, confira uma resposta SIP 200 a `OPTIONS` em `127.0.0.1:15060`. Em perfis Standard com `m3` ou `mf1`, confirme também que o spool reconheceu o formato no journal ativo e que a emissão correspondente está habilitada no runtime. Depois, consulte o histórico pela API e faça uma chamada de controle.

O ensaio em QEMU sem NIC usou a captura ext4 de SHA-256 `1b14fdf800e01c4b94aac8d755f89e4639fc774eb7fde05bbba14774d7f7188a`, Debian 13.7, PostgreSQL 17.12 e o pacote de configuração `0.1.1~p7sweepqg7`. O guest recusou hash e nó divergentes. Uma dependência SQL criada no destino forçou erro depois da publicação dos arquivos. A transação abortou, os journals retornaram aos mesmos inodes vazios e o spool continuou parado. A primeira partida descobriu um erro ao abrir o dump no subprocesso com um descritor do Python. A execução aprovada passou o dump aberto pela entrada padrão.

Após a restauração válida, os arquivos frios conferiram byte a byte e os grants foram aplicados com o spool ainda parado. A conta do spool confirmou acesso via peer no socket Unix. O serviço consumiu as duas filas, gravou os dois cursores nos novos inodes e preservou duas sessões CDR e uma tentativa de Routing Trace após reiniciar. Passaram a repetição da captura no guest de origem, a regressão do restore PostgreSQL de três contagens, as 98 regressões Python e a revisão independente.

O runner e os logs estão em `.worktrees/p8-observability-restore/20261215-155805/`. SHA-256 de `vm/run/sql-rollback.log` `eb58bd51e21fccfab769d371abf965d38fd8ff44bbc88b9b58eb30c8ce005e81`, de `vm/run/systemd.log` `bbb902739a216ce02264ce01e8d969e9ee2dc2e9a4b14cafa9f5af9928327e61` e de `restore-vm.serial.log` `176faa0ccb8c79f9b5855c1f888eefc23bce3659213e2023585ca53cb419ee4f`.

A verificação de rollback usa `pg_xact_status` para distinguir uma transação abortada de um commit incerto. Se o resultado for incerto, o helper preserva os arquivos e mantém as unidades paradas. A retomada depois da perda do guest inteiro requer uma prova própria. A composição com Alpha, configuração e chamada real está na seção seguinte. [Funções de estado transacional do PostgreSQL 17](https://www.postgresql.org/docs/17/functions-info.html#FUNCTIONS-PG-SNAPSHOT)

## Restore combinado do Alpha e da observabilidade com chamada

Dois guests QEMU sem NIC usaram Debian 13.7, PostgreSQL 17.12, OpenSIPS 3.6.10-1 e RTPengine 12.5.1.31-1. O bundle Alpha foi `3bf22c34efc4172df39d14dceeaa1feaef39eb56`. Os coletores da prova usaram a versão `0.1.1~p8compose`. Os serviços Alpha, CDR e Ladder receberam as credenciais por arquivos privados do fixture QEMU sob os mesmos UIDs de serviço.

A origem autenticou no Alpha, completou uma chamada 7000 e capturou a alteração de rota para 7042 junto com o banco, os journals, as filas, o contrato de observabilidade e os arquivos privados do Alpha. Ao parar o target Alpha, a preparação reativou somente o PostgreSQL para preservar o acesso por socket durante a captura. No destino, o launcher do pacote validou o perfil OpenSIPS antes da publicação. Uma view dependente forçou rollback SQL e o ensaio confirmou os hashes, modos e inodes originais dos perfis e das credenciais. O helper exige a mesma revisão Alpha no destino e usa a senha bootstrap da fixture recém-provisionada. A chave TOTP foi comparada byte a byte nessa composição.

O provisionador de telemetria agora restaura o target Alpha quando ele estava ativo antes do reinício do Node Agent. No destino validado, a API respondeu HTTP 200 com a credencial restaurada e HTTP 401 com a senha inicial do destino. O logout retornou 204 e o token revogado recebeu 401. A rota 7000 retornou SIP 404. Na rota 7042, passaram 200 pacotes PCMA por ponta sem lacunas ou duplicatas, quatro segundos de áudio com 20 de 20 janelas válidas por sentido e zero sessões NG ao final. Ficaram duas sessões comerciais, dez marcos CDR, vinte mensagens Ladder e duas tentativas de Routing Trace, com filas vazias. Passaram as 98 regressões Python e a revisão independente.

O disco sintético da origem em `.worktrees/p8-composed-alpha-proof/20261215-161812/` tem SHA-256 `77512819a2215d9b89dfa55c619455d968a39a8ee18405a7b2972f0836508fcb`. O resultado do destino fica em `.worktrees/p8-composed-alpha-proof/20261215-162646-restore/`. SHA-256 do PCAP `8f16b83eddf3d2c428d37941c4f30f857eb4d77198ae313f3050857e00bb2110` e de `vm/run/sql-rollback.log` `8bf93147039ecb63cca126352057eed9d51284e008e2e936f540eb5ee455aead`.

Os cortes antes e depois do commit foram verificados na prova seguinte.

### Repetição com o bundle ngid8

A captura composta foi repetida com o bundle da candidata `d09edc0`, manifesto `643bcbe7ed768fad4675505bdac812bcd39cb75aa5099904f6318bb706495342`. O executor reaproveitou a prova de dois guests e criou discos ext4 novos a partir da raiz Debian limpa `5a59d4d591bdbdf571d49a64470a9aba4c5c8c66780d5ca208dfbe1045a3b285`, com kernel 6.12.122 e QEMU sem NIC. A fixture usa a ponte privada de credenciais do ensaio P8. A prova com credenciais nativas continua registrada separadamente nos dois boots da P7.

A tentativa inicial parou no APT antes da captura, pois a seleção padrão encontrava `rtpengine-daemon` `12.5.1.31-1+deb13u1`, enquanto o pacote Luminor exige `12.5.1.31-1`. A repetição fixou a versão exata e usou o cache offline, mantendo o bundle idêntico. A origem autenticou no Alpha, completou a chamada pela rota 7000 e publicou o backup depois de preparar a rota 7042. O manifesto do backup tem SHA-256 `c6474925571dbe3249dbf45d0efae0282fa8b02b60cbdce6e2c72ce323c2142a`. O disco tem SHA-256 `25bac64696e07cb2470877e358596710d818ea7e61a663641a332964c6763dd9`. Evidências, incluindo os comandos executados, em `/proof/p8-ngid8-capture` e `/proof/p8-ngid8-capture-r2` do volume `luminor-p2-ng-identity-v010`.

No primeiro destino, a seleção 0 foi recusada com o par v1 instalado. O restore válido parou na validação do perfil, antes da transação SQL, porque o launcher filho não herdava o descritor do diretório fixado em `/proc/self/fd`. A correção abre a configuração no processo que possui o descritor e entrega o arquivo aberto ao launcher pela entrada padrão. O teste Python usa um descritor de diretório não herdável e um subprocesso real. Oito testes focados de backup e recuperação e a análise sintática Bash passaram. Os logs da falha foram preservados em `/proof/p8-ngid8-restore`.

A revisão independente executou o launcher real em contêiner isolado. O perfil com marcador e modo v1 passou, e a versão sem marcador foi recusada com status 69. A regressão Python completa passou com 119 testes. No segundo destino, `P8 COMPOSED ALPHA RESTORE PASS` confirmou a recusa da seleção 0, a reversão da falha SQL induzida e a manutenção do inode, do modo e do hash da seleção local NG v1. O login recuperado retornou 200, o logout 204 e a senha anterior do destino e o token revogado retornaram 401. A chamada 7042 teve quatro segundos de áudio em cada sentido, 20/20 janelas de tom por ponta e zero sessões NG finais. O PostgreSQL terminou com duas sessões, dez marcos CDR, vinte mensagens Ladder e duas tentativas de roteamento. O hash do disco somente leitura conferiu após o restore. Evidências em `/proof/p8-ngid8-restore-r2`. Serial SHA-256 `0075fea27f399fba4ddd174b6ee1239eacb6d6295cda5d29f1397cf05b44457e`, captura da chamada `d428797c1fedc76b4d98222a7dbe8d25474fcc3e013474066856564e0e9d613f` e log Python `a271f746f86b54df801b5b19212700287c191aa17ee70ef8e1e9af1a7a7c1b1d`. A prova cobre a recuperação composta Standard, com o RTPengine da fixture em prazo zero e a ponte privada de credenciais. A prova P7 separada cobre prazo padrão e credenciais nativas.

### Recuperação composta do journal de roteamento r2

A fixture usa `r1` por padrão. Para testar `r2` no bundle `d09edc0`, passe o formato também no destino. A origem e o destino são guests Debian 13 descartáveis sem NIC. Cada guest monta discos ext4 separados para journal, arquivo e backup. O destino recebe o disco de backup da origem somente leitura e usa o SHA-256 do manifesto publicado na captura.

```bash
# Na origem
bash /opt/proof/verify-unified-alpha-observability.sh /opt/proof /mnt/proof-evidence/run capture '' r2
# No destino, com o hash obtido em manifest.sha256 da origem
bash /opt/proof/verify-unified-alpha-observability.sh /opt/proof /mnt/proof-evidence/run restore "$digest" r2
```

A verificação da capacidade r2 consulta o spool ativo depois de cada chamada. A conferência do snapshot em repouso compara os bytes do journal recuperado com os do backup e compara nó, boot, chamada, número da tentativa, trunk de saída e SHA-256 do perfil com o PostgreSQL. A origem compara também o SHA-256 do perfil com o JSON exato entregue ao compilador. O escopo é o journal ativo de roteamento com `delete-delay=0` e entrega privada de credenciais na fixture.

A primeira captura completou a chamada, mas a fixture executou a verificação de capacidade após parar o spool. O comando devolveu `running CDR spool has not confirmed routing provenance r2 on this journal`. A revisão independente identificou a dependência do socket de métricas e verificou o vínculo dos campos com a identidade da tentativa. Com a checagem movida para antes da parada, a repetição retornou `P8 COMPOSED ALPHA CAPTURE PASS` e registrou uma tentativa r2. No volume Docker `luminor-p2-ng-identity-v010`, a prova está em `/proof/p8-ngid8-routing-r2-capture-reviewed`. SHA-256 do manifesto `ff872229646684ac56fda7e09ca0f22d29a2195dba8ed01bb5ec1901e837272b` e do disco `03c3ca029795249ed51de0ac1e159de26800ece888fa8b179a67e48f769c59fa`.

O destino retornou `P8 COMPOSED ALPHA RESTORE PASS`. A tentativa recuperada manteve o journal idêntico ao backup. Após a chamada 7042, as duas tentativas tinham os mesmos campos de proveniência no journal e no PostgreSQL. O Alpha voltou com o login recuperado, a recusa da senha anterior e do token revogado, e o rollback SQL induzido preservou o estado inicial. Houve quatro segundos de áudio por ponta, 20 de 20 janelas de tom em cada sentido, zero sessões NG e filas vazias. O PostgreSQL terminou com duas sessões, dez marcos CDR e vinte mensagens Ladder. O hash do disco somente leitura conferiu após o desligamento.

O destino está em `/proof/p8-ngid8-routing-r2-restore-reviewed` no mesmo volume. O SHA-256 do serial é `ebf81bbced0d4864754a8b1ada26fc6f9be50efbeb1c35f623551690195b8710`, o da captura da chamada é `de65cacdf502f563d44973b014f11386fc4463317c39bcb2e3b4af615653d665` e o do log de rollback SQL é `1043615d36772a06cc4f18fe0013983bdd1f304d4f137df431ee52da6dfa8927`. O executor de host `run.sh` ficou nos dois diretórios de evidência. A verificação `bash -n` da fixture e `python3 -B -m unittest discover -s lab -p 'test_*.py'` passaram em Debian 13 sem rede, com 119 testes Python. No host Windows, a mesma suíte depende de primitivas POSIX ausentes, como `grp` e `O_NOFOLLOW`.

O controle de compatibilidade omitiu o quinto argumento e restaurou o backup r1 anterior em outro guest. O resultado foi `P8 COMPOSED ALPHA RESTORE PASS`, com uma tentativa r1 antes da chamada 7042 e duas depois. O SHA-256 do disco r1 conferiu antes e depois do guest. Evidências em `/proof/p8-ngid8-routing-r1-control`. SHA-256 do serial `7e888db730caa98b656cc1d81370221a4a17fd1ca98b06976edc0986f464282c`.

## Retomada após queda do guest durante a publicação

O restore grava um plano privado com UUID dos volumes, inodes e hashes antes da primeira publicação. Os arquivos preparados e os diretórios são sincronizados antes do plano. O systemd mantém Alpha, sinalização, spool, SIP Ladder e retenção bloqueados enquanto o plano está presente. A transação do banco grava a testemunha do restore com commit síncrono. A retomada só decide depois de verificar a identidade do cluster e todos os pares de arquivos. A limpeza sincroniza os diretórios antes de retirar o plano.

Dois clones QEMU sem NIC usaram o mesmo backup composto, os mesmos pacotes Debian e volumes ext4 com `cache=none`. No primeiro, o runner aplicou SIGKILL ao QEMU após sincronizar a primeira troca e antes da transação. No reboot, o restore desfez a troca e preservou os hashes e inodes originais. No segundo, o SIGKILL ocorreu após o commit e antes da limpeza. A testemunha confirmou o commit e a retomada preservou os arquivos restaurados. Os oito controles de partida ficaram bloqueados nos dois reboots. Depois da confirmação do segundo corte, o Alpha voltou a HTTP 200 e o banco manteve um CDR com cinco marcos, dez mensagens Ladder e uma tentativa de Routing Trace, sem fila pendente. A repetição da retomada terminou sem alteração.

A restauração sem corte também rejeitou o erro SQL induzido e manteve a prova funcional do Alpha e da chamada 7042. Passaram os 101 testes Python, a regressão PostgreSQL de três contagens e a revisão independente. Três controles locais exercitaram limpeza parcial e recusa de um arquivo alterado.

Evidências em `.worktrees/p8-restore-power-cut/`. O corte de publicação está em `20261215-163931-publication`. SHA-256 dos logs seriais `26d016f346af410ed7d95738290172b3e939be96f98d43a7d854bf9acf12564b` e `776746288896123192d1ed2d62238794fa72e161d0d3a67fcebef4b38ac25ae9`. O corte após o commit está em `20261215-164319-commit`. SHA-256 dos logs seriais `3ddd7282f74960a5c62b9f051c7b4e393f7225427e7242d98e85bdeca7395b36` e `293dfc45e6599b0bc994694e90b3cbf0f23f3f30453d4fbc969e1787f6f1c452`. A regressão sem corte está em `20261215-164354-durable-normal`.

Os cortes desta prova começam depois da selagem do plano. A etapa anterior à selagem foi verificada no ensaio a seguir.

## Retomada durante a preparação dos arquivos

O restore registra e sincroniza o estado de preparação com os nomes reservados e os fingerprints dos destinos antes de criar os temporários. O SQL e a escrita inicial dos metadados usam arquivos anônimos em ext4. O plano selado inclui os fingerprints dos novos arquivos, é publicado atomicamente e precede o primeiro rename de destino. O leitor mantém compatibilidade com planos anteriores da versão 1 que não incluem a fase.

Se o guest cai durante a preparação, a retomada verifica todos os destinos originais, confere os volumes e descarta apenas as reservas listadas. Uma reserva incompleta pode ter os metadados iniciais ou os que a cópia já aplicou. Um arquivo ativo inesperado interrompe a retomada e preserva o estado para inspeção.

Em QEMU Debian offline com o backup composto, o runner encerrou o guest com SIGKILL depois de sincronizar um byte do primeiro temporário. No mesmo disco, após reboot, os oito controles de partida ficaram bloqueados. A recuperação verificou os arquivos originais, eliminou o temporário registrado e terminou com o banco anterior intacto. Uma segunda retomada não encontrou operação pendente. O corte após o commit foi repetido com o plano novo e voltou a entregar Alpha HTTP 200, CDR e Routing Trace sem alteração. A revisão independente e as 104 regressões Python passaram. A restauração sem corte repetiu o rollback SQL, a autenticação Alpha e a chamada 7042 em `.worktrees/p8-restore-preparation-cut/20261215-170013-durable-normal/`.

Evidências em `.worktrees/p8-restore-preparation-cut/`. O corte na preparação está em `20261215-165519-preparation` e tem logs seriais com SHA-256 `8333e5c859cc1c4d0e278f58daf9004e15ee8b1075011b1323886e967d9baab` e `77b47909a0e178a6eeaffdf987fbe7e1b6a00ac8bf6f6218cc520ae416e38ccc`. O corte repetido após o commit está em `20261215-165733-commit`, com logs `1e8638fd64f7d14632eef700ab10a142826f08c565d19cc5688e8148fa8c3386` e `9e2650f60b2d4c3bea0e14744ad05730b8223b3c5c289c4dd4f4ba7bb665ae6f`.

A comprovação cobre ext4 em guests descartáveis. O armazenamento de metadados exige suporte a `O_TMPFILE`.

### Compatibilidade do snapshot de formato 1 com RTCP W2

O formato 1 preserva CDR e Routing Trace. A preparação compartilhada pelo backup e pela restauração adquire somente os locks dos estados desses dois streams. Quando encontra o journal W2 no contrato ativo ou o arquivo `rtcp-w2.env`, a preparação recusa o formato 1 antes de abrir filas ou publicar arquivos.

Em Debian descartável com systemd e instalação legada, a preparação adquiriu os dois locks com o diretório de estado W2 ausente. Depois, uma configuração de captura W2 de teste levou à recusa antes da serialização. A primeira execução do preflight ocorreu antes da criação do arquivo de lock em `/run`; a repetição aplicou a configuração existente de `systemd-tmpfiles`. A revisão independente e 107 testes Python também passaram. Os logs `backup-python.log` e `backup-systemd-final.log` estão em `.worktrees/p7-w2-retention/`. A prova cobre a compatibilidade da preparação, e a captura e restauração integral de W2 continuam pendentes.

### Backup e restauração do RTCP W2

O formato 2 é selecionado pelo perfil W2 instalado. Ele acrescenta o journal e os arquivos frios RTCP W2, o cursor de origem, a fila de recibos W2 e a fila HEP de captura. O PostgreSQL registra sete contagens no mesmo snapshot do dump. O destino precisa ter o mesmo nó e capture ID, as migrações W2 e os próprios usuários e grupos de serviço provisionados. Os cursores de origem permanecem como evidência no backup. A restauração deixa o spool reler o journal e reaplicar os eventos de forma idempotente.

Pare mídia, sinalização, spool, captura e admissão W2, SIP Trace, API e Node Agent. Mantenha o cluster PostgreSQL ativo por socket Unix. Use montagens próprias para journals, arquivos frios e backup. No guest QEMU offline, para capturar e restaurar o formato 2, respectivamente, execute:

```bash
sudo python3 -B lab/capture-unified-observability.py /mnt/arquivos /mnt/backup/snapshot
sudo python3 -B lab/restore-unified-observability.py /mnt/backup/snapshot SHA256_MANIFESTO /mnt/arquivos
```

No destino, monte o backup somente para leitura e use volumes ext4 com UUID, com journals, filas, arquivos frios e tabelas de observabilidade vazios. O SQL preserva os privilégios do destino nos objetos do schema `luminor`, inclusive em colunas, sequências, funções, procedimentos e tipos. Uma restauração interrompida deixa `observability-restore.pending` e bloqueia as unidades. Use `sudo python3 -B lab/restore-unified-observability.py --recover` no mesmo destino quiescente. A recuperação usa o registro durável do PostgreSQL para decidir entre desfazer a publicação ou conservar os arquivos publicados. O perfil legado mantém o formato 1 e suas quatro contagens.

A prova usou dois Debian 13 descartáveis com systemd, volumes ext4 independentes, rede restrita ao loopback e PostgreSQL 17.12 por socket Unix. Os helpers Python foram chamados sob essas mesmas condições para provar a transação em contêiner. O snapshot `7d73d4978d431d1310699aa62997010dcad2e24c43242f19348eb2e2ac4dfeb6` registrou as contagens `[4, 28, 76, 8, 8, 0, 20]`, oito recibos W2 pendentes e 28 relatórios HEP enfileirados. O destino recusou o mesmo snapshot com capture ID diferente. Depois de interromper o restore na publicação, a recuperação manteve o inode original e deixou a base vazia. Depois de interromper após o commit, ela confirmou o registro durável e conservou os arquivos e as filas restaurados.

Na primeira retomada, 19 relatórios foram aceitos e nove recusados. A repetição dos mesmos bytes após a chegada dos recibos gravou a observação faltante. A correção permite reentrega de uma encarnação posterior quando a criação sucede as janelas conhecidas e há avanço de época na mesma geração. A atribuição continua exigindo os recibos correspondentes. Com o pacote `luminor-sbc-cdr-spool_0.1.0+w2snapshot_amd64.deb`, SHA-256 `94ba355f917e6daa7c26b8d7857f027a655a731d99b640e9068fe2bf467612bf`, a restauração da mesma origem recuperou 20 observações e esvaziou as duas filas. Chamadas novas repetiram failover e re-INVITE nos dois sentidos, elevaram o total para 60 e deixaram zero sessões NG. O console respondeu HTTP 200.

A preparação do volume de prova precisou de nós loop adicionais no contêiner e de ext4 para a configuração e os drop-ins, pois o overlay não ofereceu a criação atômica exigida pela recuperação. A prova PostgreSQL cobriu 20 migrações, divergência individual nas três contagens W2, reversão e privilégios locais. Passaram 108 testes Python, Go vet, Race Detector e revisão independente. Logs em `.worktrees/p7-w2-snapshot/` e `.worktrees/p7-w2-snapshot-sql/`.

### Corte de energia do restore RTCP W2

Use um Debian QEMU descartável sem NIC. Prepare um destino vazio com o perfil W2, PostgreSQL e as unidades de retenção instaladas e deixe os serviços de observabilidade parados. Anexe, em ordem, o disco do sistema, o de evidências, o de journals, o de arquivos frios e o de backup. Use `cache=none` e anexe o backup como somente leitura. O backup deve conter um arquivo frio W2 com recibo, o cursor forense W2 e entradas nas duas filas W2. Cada cenário parte da mesma imagem vazia e usa discos graváveis independentes.

Monte `/dev/vdb` em `/mnt/proof-evidence`. Mantenha os helpers de backup e restore juntos. O verificador monta os três volumes restantes. Com `fase` igual a `preparation`, `publication` ou `commit`, execute no guest:

```bash
evidencias=/mnt/proof-evidence
digest=$(cat "$evidencias/manifest.sha256")
sudo bash lab/verify-observability-restore-recovery.sh \
    "$evidencias" "$evidencias/baseline" baseline "$digest"
sudo python3 -B lab/restore-unified-observability.py \
    /mnt/proof-backup/complete "$digest" /mnt/proof-archive --pause-after "$fase"
```

Ao receber `P8 RESTORE HARD CUT` com a fase esperada no serial, encerre o processo daquela VM descartável com SIGKILL e confirme o status 137. Reinicie com os mesmos discos, monte apenas `/dev/vdb` em `/mnt/proof-evidence` e rode a verificação pós-reboot:

```bash
evidencias=/mnt/proof-evidence
digest=$(cat "$evidencias/manifest.sha256")
sudo bash lab/verify-observability-restore-recovery.sh \
    "$evidencias" "$evidencias/recovery" "$fase" "$digest"
```

A prova usou QEMU 10.0.13, Debian 13 amd64, kernel 6.12.122, 2 vCPUs e 1 GiB de RAM. O snapshot `d29a687c67e169a99a50cfe6892f692c3d08a6a484197f6fc26fb7a6fb431c42` foi capturado em Debian descartável a partir de chamadas reais de laboratório. Continha oito recibos W2 pendentes, 28 relatórios HEP e um arquivo frio de 2.111 bytes com SHA-256 `f308c4e88b4b824a62bb59d3cf366e9dfd3c94065efc97384b6f0349dba058c2`. A primeira execução identificou que a imagem de teste estava sem as duas unidades de retenção W2. As três provas foram repetidas com as unidades do repositório instaladas.

O ID de boot mudou e as 15 unidades ficaram bloqueadas pelo systemd em cada caso. O corte na preparação descartou o temporário parcial. O corte na publicação recuperou os inodes, hashes e permissões originais. As sete contagens ficaram em zero nos dois casos. Após o commit, a recuperação conservou as contagens `[6, 42, 102, 12, 12, 0, 26]`, o journal, o arquivo frio com seu recibo e ambas as filas, com bytes, UID, GID e permissões conferidos. Repetir a recuperação deixou o inventário intacto e encerrou sem operação pendente. Esta prova termina com filas de teste restauradas e serviços parados. A drenagem após restauração foi verificada na prova anterior em contêiner. A revisão independente e os 108 testes Python passaram.

Os seriais e `verified-results.log` estão no diretório local de evidências `.worktrees/p8-w2-qemu/` do worktree da P7.

| Cenário | SHA-256 do serial do corte | SHA-256 do serial da recuperação |
| --- | --- | --- |
| `preparation-r2` | `2d653bbb6e93ec753ef7fba82b46a987d47cd191edf622955d9332902fa2096e` | `25735a392fed62cbf6d4384f8195df41bcc2695f1a021d5ce2d160ce2f73a747` |
| `publication-r2` | `91a31e347d485e60fcdaf252d310e06cb71de744d912998be1d22309425b32e2` | `aaebb3b0fa0976d707ae767af758d5ba6c172e8d4f6057c043d9756f3ba0370f` |
| `commit-r2` | `250070761353aca2fabe99b67d96ac24a5fa6f3b4fa24dbba568cce74931f971` | `6b5fe1dc50c78ec42cc569a12f092c7601a57077f1c4f2cc1bca6677bb15e5e6` |

## Restauração e reboot em eae1ce39

A distribuição `eae1ce390b28283e4d9fc85c347a58e23507e9dcf8eed3e105014156fe56253b` foi instalada e restaurada em duas VMs limpas Debian 13 sem NIC no Ryzen. A origem completou chamadas Standard SRTP e W2 PCMU ↔ G.729 e capturou um snapshot formato 3 de 14 arquivos. O manifesto do backup tem SHA-256 `66c898035bdbe3f4e93dd1824bb1c27d6ad8ec4d143420460620eb629900bbf5`. O disco de backup permaneceu em leitura no destino e conferiu com SHA-256 `97375f9444fa174ce4e16d0b5dca62045b3792d5d73d18dce0f24b5d07f7c322` antes e depois dos boots.

O destino recusou um digest incorreto e preservou a configuração e o banco. Com o digest correto, recuperou as três configurações e completou as duas chamadas na primeira partida e após reboot normal. Os boots tinham identificadores distintos. As duas portas NG terminaram sem sessões e o PostgreSQL ficou com três tentativas por relay. O Health Intelligence manteve duas instâncias opcionais RC.2 fora de escopo e zero incidentes abertos de RC.2. O Doctor marcou ambas como `SKIPPED` nos dois boots. O `luminorctl` instalado conferiu com o pacote.

Na primeira tentativa a instalação passou, e a fixture parou ao conferir o identificador do Alpha anterior. A repetição usou o Alpha `a1e4d4709a38857a0d41a7ddcae5a6fb39da9712` e concluiu todas as etapas. O índice `LuminorP7Recovery:/root/luminor-p7/v010-eae1ce39-recovery.d77t5Q/evidence.5NNn7x/SHA256SUMS` conferiu com SHA-256 `b61c723b97f79b7f689c106827b6577b96614effe98093f20569eb32608c7192`.

O SBOM CycloneDX reproduzido do destino tem 606 componentes e inclui as 501 identidades Debian observadas. O SHA-256 do inventário é `c0f25b0859a8efcdfa64ca5fda903ca1f362bc5379ce0e5d49c7efb921e46518`. O SHA-256 do SBOM é `fd03a6e5cc452f837b1abe86c9128f676d0350ed28cc7bf492df7284bfe07ae4`.

## Recuperação do arquivo ccd5d126 com telefonia

Duas VMs Debian 13 amd64 sem NIC no Ryzen instalaram o arquivo de SHA-256 `da92b521e788166f074f73c482662926fc42c290ddb743be7cd0ce1a4b93635c`, com manifesto interno `ccd5d12628662ea90fbe2b355e169de27266aa5adda96a86c00bfbcb74c668a0`. A origem renovou o REGISTER e completou uma chamada PCMA no relay W2 antes de executar `luminorctl backup`. O destino conferiu o snapshot, recusou um digest inválido e um perfil com endpoint divergente, recuperou uma restauração interrompida com `restore --recover` e aplicou o snapshot com `restore --apply`. Os três comandos devolveram código zero.

O REGISTER renovou em 59,22 s na origem, 49,29 s no destino restaurado e 59,23 s após o reboot. O controle de acesso ao PostgreSQL confirmou uma inscrição e leitura sem privilégio de atualização. Passou uma chamada PCMA em cada partida, com quatro segundos de áudio bilateral, 20 de 20 janelas de tom por sentido e zero descartes nas três capturas. As tentativas W2 registradas no PostgreSQL evoluíram de zero para uma na origem, de uma para duas no destino restaurado e de duas para três após o reboot. O host e os três boots retornaram zero.

| Evidência | SHA-256 |
| --- | --- |
| Manifesto do snapshot | `5aa21bc7579e29f66a84260adc05c36119431846bc6607daac986b2c5b54ba70` |
| Imagem de backup conferida antes e depois, somente leitura no destino | `7a5c433c68aa109f66ca7897d9e884b02f6f2669033b07527b44ac026d9306ac` |
| Índice em `LuminorP7Recovery:/root/luminor-p7/v010-ccd5d126-recovery.sehSwQ/evidence.VeUERC/SHA256SUMS` | `462771bbdc6d955d043241c7175848b46a98f45114d904e2565f597d777f19db` |

[Distribuição e atualização do Alpha](unified-debian13.md#prova-da-atualização-alpha-instalada)

## Recuperação com inventário SIP no bundle 97215e6d

Duas VMs Debian 13 amd64 sem NIC no Ryzen instalaram o manifesto `97215e6d`. A origem autenticou e renovou o REGISTER, completou uma chamada PCMA W2 e gerou o backup pela CLI. O destino limpo montou o backup somente para leitura, recusou o digest incorreto e o perfil com endpoint divergente, recuperou uma restauração interrompida com `restore --recover` e aplicou o snapshot com `restore --apply`.

O REGISTER autenticou e renovou em 59,25 s na origem, 49,30 s no destino restaurado e 49,33 s após o reboot. As três chamadas PCMA W2 passaram e as contagens de registro das tentativas avançaram de 0 para 1, de 1 para 2 e de 2 para 3 no PostgreSQL.

Durante a chamada no destino e após o reboot, a consulta pelo socket Unix do Node Agent enumerou duas pernas confirmadas com a mesma chave, rota `legacy-1` e próximo salto da fixture `sip:7000@192.168.56.30:5060`. O inventário ficou vazio após cada BYE. Os três boots e o executor retornaram zero.

| Evidência | SHA-256 |
| --- | --- |
| Manifesto do snapshot | `ccf7e31113b185ef5ba679691c00ad476a649ee6e17696737d95a904924dde47` |
| Imagem de backup em armazenamento restrito | `80b1b803dff5ddd265124dc76fb880d3d9728e1c7d091434c21afcbbe664ec91` |
| Índice em `LuminorP7Recovery:/root/luminor-p7/v010-freeze-exact-recovery.R8cYpO/evidence.14BiRg/SHA256SUMS` | `1e33948af911e123301e5c7838d65a49f183e49312f2e021ef68cb2e960ca720` |

## Recuperação com inventário SIP no bundle 43a924bf

O helper de restore empacotado verifica se o commit Alpha do snapshot é igual ao commit instalado no destino. O snapshot sintético de `676f10f1` contém Alpha `a1e4d470`, e o bundle `43a924bf` instala Alpha `d6c2bf96`. O procedimento abaixo documenta a recuperação com a própria candidata. Na atualização da Hostinger, a restauração de um snapshot da instalação anterior exige a revisão Alpha correspondente. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-43a-restore-alpha-lineage.WkYS9P/SHA256SUMS` tem SHA-256 `63423c6bb6630b66bf2319bb9c94deb3929bb5acb3522ae85f0da60f8ef5418a`.

Duas VMs Debian 13 amd64 sem NIC no Ryzen instalaram `43a924bf`. A origem completou uma chamada PCMA W2, autenticou o REGISTER e criou o snapshot pela CLI com `--include-alpha`. O destino limpo montou a imagem verificada somente para leitura. Os controles recusaram o digest incorreto e o perfil com endpoint divergente. A CLI concluiu a recuperação da restauração interrompida e aplicou o snapshot. O PostgreSQL de destino partiu vazio, sem outras conexões e sem listener TCP.

O REGISTER autenticou e renovou em 49,30 s na origem, 59,26 s no destino restaurado e 59,21 s após reboot. O PostgreSQL registrou a progressão de zero a três tentativas W2. As três chamadas PCMA passaram. No destino, cada chamada teve 20 de 20 janelas de tom verificadas por direção. Os dois RTPengine em execução conferiram com o SHA-256 `6e50c0187e836bfed33e1fc6eaa7801f67af53dd319fa3c694da17cad53e32f6` em cada boot do destino.

No destino restaurado e após reboot, a consulta pelo socket Unix do Node Agent percorreu 16 páginas, encontrou duas pernas confirmadas da mesma chamada, identificou a rota `legacy-1` e o próximo salto da fixture `sip:7000@192.168.56.30:5060`. O inventário drenou após cada BYE. Os três boots e o executor retornaram zero.

| Evidência | SHA-256 |
| --- | --- |
| Manifesto do snapshot | `01215d45643bf7b928b14a380284c6380e9f0536923212875c6a7ebcddc030da` |
| Imagem de backup em armazenamento restrito | `ed98455d642062d4c375784b3819eaa7dd3173e50486be385beda45fc0bc693b` |
| Índice em `LuminorP7Recovery:/root/luminor-p7/v010-sec2-recovery-manifest.49ENVM/evidence.ZlnLT1/SHA256SUMS` | `9c2f8e47116fe8898cbcb80a7fb9e17bb6c80c812432a16fd9fc3f3849c2bd06` |

## Restauração e reboot em 676f10f1

Duas VMs Debian 13 amd64 sem NIC no Ryzen usaram o arquivo de distribuição do manifesto `676f10f11916bda58617233d8b8fb2780c8c25028fbed2a19dab2bcd06b4c63b`. A origem completou chamadas Standard SRTP e W2 PCMU ↔ G.729 e gerou um snapshot de formato 3 com 14 arquivos. O destino montou o disco de backup em modo somente leitura. O controle com digest incorreto preservou as configurações e as tentativas observadas no banco.

A restauração recuperou as configurações do OpenSIPS e dos dois relays e o histórico das duas chamadas. As novas chamadas Standard SRTP e W2 PCMU ↔ G.729 passaram na primeira partida e após reboot. O PostgreSQL evoluiu de uma para três tentativas por relay. Os dois RTPengine em execução corresponderam ao binário `sdpname1` na origem, após a restauração e após o reboot. Ambos terminaram vazios. O CLI conferiu com o arquivo distribuído. O Doctor marcou as duas instâncias opcionais RC.2 como `SKIPPED`. O Health Intelligence registrou as duas instâncias como fora de escopo e zero incidentes abertos de RC.2. O host e as três partidas retornaram código zero.

| Evidência | SHA-256 |
| --- | --- |
| Manifesto do backup | `0bb3f519c9cb8e2e19e431faed0c53356e33853f419030972e045580916caaf7` |
| Imagem de backup, conferida antes e depois | `c2870985664f3aa9a689fb1f7a017ff014f8477d2e0fe14dbf30b4f87c75f64d` |
| Índice do Ryzen em `LuminorP7Recovery:/root/luminor-p7/v010-676f10f1-recovery.JjjMEJ/evidence.nv0zAu/SHA256SUMS` | `0c49ef920292770d399e637c870992c6c91357d0e917ccba46ef7353c5406f27` |
| Inventário instalado, 501 identidades Debian | `7efabe949aa2dc783300d97f6bb8bb8010077a3335ad5b4ecac87e71d6512ec2` |
| SBOM da VM restaurada, 606 componentes | `d5737ce56abeb9a187e04849095132bcc62b4eb7e7f7e007c08604f059c3317b` |

Duas gerações do SBOM do destino passaram no schema CycloneDX 1.5 e foram idênticas. O inventário e o SBOM estão na cópia de entrega em `D:/Projetos/Luminor_SBC/.worktrees/v010-release-dual-676f10f1`, com índice `RESTORED-SBOM.sha256` de SHA-256 `0f581c59d8b8f0fb550e83b72479d1b07d473b22f567d9826745eec12aa1b9d8`.
