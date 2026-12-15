# Resultados preliminares

As provas locais utilizaram os scripts P0/P7 extraídos de `9ce3c1744d85bc00feae68e2681fae94373be468`. Os binários de cada host já existiam. A ligação integral desses binários com o commit permanece sem manifesto completo. Nas provas locais o gerador compartilhou a máquina do SBC.

| Máquina | Prova | Chamadas | RTP, áudio e drenagem | Outros contadores |
| --- | --- | ---: | --- | --- |
| Lightsail | Uma chamada PCMA/UDP, Bridge Userspace, em loopback de namespace | 1 | 200 pacotes em cada direção, sem duplicatas nem lacunas, 20/20 janelas por tom e zero sessões NG finais | Cgroup transitório com 9,427 s, 1,903 CPU-s e pico de 124 M reportado pelo systemd |
| Hostinger | 10 s a 2 CAPS por classe, SBC, endpoints e PostgreSQL separados por namespace ou cgroup | 40 | 20 Bridge e 20 PCMA ↔ G.729, 2.000 pacotes por direção e classe, zero duplicatas, tons amostrados 10/10 e zero sessões NG finais | 14 sessões NG no pico amostrado, 200 marcos CDR, 40 sessões, 40 tentativas, CPU 1,160247 CPU-s e pico 85.389.312 bytes do cgroup do SBC |

Na Hostinger o p99 INVITE → 200 OK foi 16,504 ms no PCMA e 16,274 ms no PCMA ↔ G.729. A oferta medida foi de 2,0 CAPS por classe. O p99 interno de roteamento permanece sem medição nessa prova. O primeiro arranque parou na resolução do script pela unidade transitória. Uma segunda etapa identificou o subdiretório correto do runtime PostgreSQL. A execução com ambos os caminhos corrigidos concluiu com código zero nas duas pontas, sem descarte no capturador.

Na Lightsail, a chamada passou em OpenSIPS 3.6.10, RTPengine 12.5.1.31 e SIPp 3.7.3. O coletor pós-teste encerrou com código 123 ao procurar o arquivo `proto_udp.so` no diretório de módulos da distribuição. A análise funcional, o estado NG 0 → 1 → 0 e a comparação da rede e do Alpha já tinham passado. A identidade dessa declaração fica pendente no manifesto. A confirmação posterior encontrou a unidade transitória removida e a trava disponível.

Na calibração roteada `758c1660`, a Lightsail gerou as chamadas e a Hostinger executou o SBC em namespaces com WireGuard e sem rota padrão. A chamada inicial e o bloco de 4 CAPS por 60 s completaram. O bloco teve 240 chamadas, uma retransmissão no UAC e zero falhas SIPp. Em ambos os PCAPs, cada um dos quatro sentidos teve 240 fluxos de 100 pacotes PCMA, sem duplicatas nem lacunas de sequência e com tom amostral conferido em 10/10 janelas. A captura do SBC teve zero descarte, a lista NG pós-carga retornou zero e as duas travas foram liberadas. O RTPengine utilizado nesta prova tem hash diferente daquele da calibração mista.

A versão integrada repetiu o teste em `4844eaffb10b` a 2 CAPS durante 60 s. Foram 120 chamadas completas por ponta, zero falhas ou retransmissões, 12.000 quadros PCMA nos quatro sentidos e zero sessões NG residuais. O analisador conferiu sequência e igualdade do conteúdo por fluxo com os tons de referência. As duas unidades confirmaram remoção das interfaces temporárias e igualdade dos snapshots. Duas tentativas anteriores do executor foram invalidadas na limpeza. As reservas e os recursos descartáveis foram conferidos após cada correção.

O novo executor Linux também repetiu o smoke da Lightsail no diretório privado `smoke.uxndYsYB`. O código de saída foi zero, a unidade foi coletada e os hashes do estado do host conferiram antes e depois. O resumo `smoke.json` tem SHA-256 `3b3a994fd6af02965e406645cb0fe0e02932f5e4f684799e9fc2d0a7a45e9e5d`.

O Ryzen está reservado pelo soak de 72 horas. Nenhuma carga desta bancada foi iniciada nele.

## Evidências privadas

| Máquina | Artefato | SHA-256 |
| --- | --- | --- |
| Hostinger | Resumo analisado | `ddf476ab594b96c76680c9476e15f2ee25b4af097397e8a7d170fd220ce0e6b6` |
| Hostinger | PCAP | `e8de7beeb95e0891a00a8759b406ccd8841d2a1267a7265b9d24ce2eda4e5279` |
| Hostinger | Resultados SBC | `bfec609de509c231e7c32ec52baf9a72c38b5d2a087fc27af8a72072cbf8406b` |
| Hostinger | Resultados do gerador e áudio | `4d01aff53e35607de3b02e91cbf75f61b0e009f3cba875e880d6a3dc1ce894e0` |
| Lightsail | PCAP | `bafcc1d56ba081e4ac8b872bb7520e4c72f17ef56cb1d568e3144d2f1220b929` |
| Lightsail | Tons | `9d85663783413a9a35b54af15055adff80446f5470d2371e0488a7627608f7fe` |
| Hostinger, piloto roteado | PCAP no SBC | `a1a2897fe951f76787a59de7e64a837a4efb82a14871e2ac5099a278aeb7a9d5` |
| Lightsail, piloto roteado | PCAP no gerador | `87ff7b3f74fd3b398dc498b246b57bd06b03e9d154b80de42eef2e887bd2cd53` |
| Hostinger, 2 CAPS | PCAP no SBC | `39532b8d5b47a8a381f6f5cb344eaadfd22972575b809d2a2d4bc61f4047cb28` |
| Hostinger, 2 CAPS | Resumo RTP e áudio | `186fae2d18b8519c4cce34cc4287e9e95cc4425481cedc3712783d15f67c7e11` |
| Lightsail, 2 CAPS | PCAP no gerador | `938baaf3cd46a63c9894353e0d346880fc770a50d08b5cbb99432f1476d3b913` |
| Lightsail, 2 CAPS | Resumo RTP e áudio | `85f9ba4daf99000d6c90ccd676c90e9ea9e798d1678b4a97e5e12e528ee0de0d` |
| Hostinger, piloto roteado | Resumo RTP e áudio | `e1bed727f0521dbb1094fae25b981508523cbf4d968cb45025a59d6238eecfbb` |
| Lightsail, piloto roteado | Resumo RTP e áudio | `fdd8a2bc1a7243028867800a3a1a45b78b39639e7064b9868bb78fabeed329c7` |
| Lightsail | NG pós-BYE | `6ca855a97cb88f5944aca10d214a1d73d64d42c1b783701f7481f1d5ce18f593` |

A Hostinger preservou a rodada privada `luminor-p7-native.P5FGp4Z7` em `/var/tmp`. A Lightsail preservou `performance.3u8w3x0Y` em `~/luminor-lab`. Os inventários de runtime e hashes públicos estão em [JSON](evidence/pilotos.json), com métricas principais em [CSV](evidence/pilotos.csv). Os PCAPs permanecem nesses ambientes. As capturas roteadas ficaram em `/tmp/luminor-routed-758c1660` e `/tmp/luminor-routed-4844eaffb10b` nos dois hosts.
