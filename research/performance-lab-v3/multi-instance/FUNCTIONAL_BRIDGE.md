# Prova funcional Bridge P4

A prova abre duas chamadas PCMA simultâneas pelo OpenSIPS 3.6 B2BUA. Os braços usam quatro CPUs lógicas do SBC, quatro workers RTPengine no total e 200 portas RTP/RTCP. O OpenSIPS mantém as mesmas quatro CPUs em ambos os braços.

| Braço | NG local | Pares RTP/RTCP por faixa | Trunks |
| --- | --- | --- | --- |
| 1×4 | Set 43 em `127.0.0.1:22230` | 100 em `30000–30199` | `pbx_0` e `pbx_1` no set 43 |
| 2×2 | Sets 43 e 44 em `127.0.0.1:22230–22231` | 50 em `30000–30099` e 50 em `30100–30199` | `pbx_0` no set 43 e `pbx_1` no set 44 |

Execute em Linux descartável com as permissões locais para `unshare --net --pid --mount-proc`, configuração de loopback e captura, além de `ip`, `taskset`, `tcpdump`, `tshark`, Python, SIPp 3.7.3 e o bundle existente da campanha `capacity-cps10` com `bin`, `modules` e `lib`. Escolha CPUs disponíveis. Os grupos de SBC e gerador precisam ser disjuntos. Cada saída precisa apontar para diretório novo. Execute os dois braços em sequência.

```bash
proof=research/performance-lab-v3/multi-instance
python3 -B "$proof/run_bridge.py" --arm 1x4 --cpus 0,2,4,6 --gen-cpus 8,10 \
  --runtime /lab/runtime --sipp /lab/sipp/bin/sipp --out /lab/evidence/p4-1x4
python3 -B "$proof/run_bridge.py" --arm 2x2 --cpus 0,2,4,6 --gen-cpus 8,10 \
  --runtime /lab/runtime --sipp /lab/sipp/bin/sipp --out /lab/evidence/p4-2x2
```

Use `--sipp-lib-dir` se o binário SIPp exigir bibliotecas adicionais do bundle. O executor utiliza somente aliases /32 em `lo` dentro de uma netns nova, exige ausência de rota padrão IPv4/IPv6 e usa `--table=-1` nos dois braços. Os módulos OpenSIPS são testados com `opensips -C` antes da partida. A configuração Bridge compilada seleciona o set pelo trunk de ingresso já reconhecido pela ACL e pela rota. O overlay suporta o perfil Bridge direto da fixture, com uma única chamada de engage no script e sem rotas alternativas.

O verificador correlaciona as duas pernas SIP com a identidade interna NG pelo endereço e porta efetivos do SDP. Exige um ciclo `offer → answer → delete` no daemon esperado, com resposta `ok` para cada cookie antes do próximo comando. Retransmissões com o mesmo cookie precisam preservar mensagens e respostas. A captura inclui todo UDP IPv4 em `lo` e permite verificar os dois trechos de cada direção RTP. A prova exige ao menos 10 pacotes PCMA pareados de 160 bytes por direção em uma janela ativa comum às duas chamadas. Depois do primeiro BYE, a chamada sobrevivente deve passar ao menos mais 10 por direção antes do seu `delete`. O gate exige pareamento integral dos pacotes elegíveis, ausência de duplicatas, SSRC estável e progressão de sequência em 1 e timestamp em 160. A cadência tem tolerância média de 10% (ou 80 ms na janela curta), lacuna máxima de 80 ms e margens de 500 ms no início e 300 ms no fim. A captura reprova UDP direto entre os peers, RTP cruzado, RTP fora da tupla SDP e egresso posterior ao `delete`. Qualquer exit code diferente de zero do SIPp, inclusive 253, reprova a rodada.

Dois controles emitem INVITEs válidos. Um tenta um destino fora da rota autorizada e deve receber 404. O outro usa um endereço fora da ACL com destino válido e deve receber 403. O R-URI deve corresponder ao destino configurado para o controle. As respostas finais precisam corresponder ao Call-ID e CSeq, e qualquer final contraditória reprova a rodada. Os controles exigem ausência de INVITE de egresso, operações de sessão NG e sessões em ambos os daemons. Por fim, as listas NG devem estar vazias com os daemons ativos. O tcpdump usa modo imediato. Após 350 ms de observação depois da drenagem, o executor envia um marcador UDP local, espera sua gravação antes de parar o tcpdump e valida o datagrama na captura final. O executor grava `result.json` depois de concluir os callbacks de término e confirmar que a netns de processos está vazia. Os artefatos incluem mídia e endereços sintéticos, configuração antes e depois do overlay, processos e grupos no PID namespace, estatísticas por daemon, `teardown.json` e hashes dos binários e da captura.

A classificação de `result.json` é funcional. Execute a comparação de desempenho em bancada separada. O ensaio cobre Bridge direto com BYE e mídia PCMA. Os cenários de retry, CANCEL, renegociação, RTCP, NAT, DTMF e CDR precisam dos gates próprios. O guest QEMU P3 usa dois vCPUs por padrão e exige uma variante com o runtime SIP e CPUs suficientes para executar o launcher.

Para renderizar e testar offline, sem iniciar processos de rede:

```bash
python3 -B "$proof/bridge_config.py" --arm 2x2 --cpus 0,2,4,6 --out /tmp/p4-render
python3 -B -m unittest discover -s "$proof" -v
```

## Perda de um daemon no P4 2×2

Use o runtime e a [imagem selada](../candidate/README.md#bancada-dedicada-para-capacidade) da candidata. Execute em um contêiner descartável sem rede, com `NET_ADMIN` e `SYS_ADMIN` para criar e configurar a netns privada, diretórios de fontes e runtime montados somente para leitura e uma saída gravável. Mantenha a trava `luminor-benchmark-ryzen-lock` compartilhada com as outras campanhas Docker. Selecione CPUs disjuntas para SBC e pontas.

```bash
/usr/bin/flock -n /lock/lock python3 -B \
  /repo/research/performance-lab-v3/multi-instance/run_bridge.py \
  --arm 2x2 --daemon-failure --cpus 16,18,20,22 --gen-cpus 24,26 \
  --runtime /runtime --out /evidence/proof
```

O modo abre quatro trunks na configuração e usa dois para os diálogos inicialmente ativos. Os trunks restantes usam endereços distintos para a recusa e a admissão após a falha. O executor interrompe somente o filho que criou para o set 43. A prova comprova o comportamento de um daemon por set e preserva o resultado e a captura no diretório de evidência. [Resultado](../results/P4-BRIDGE-DUAL.md#perda-de-um-daemon-no-perfil-22)

### Encerramento SIP com inventário MI

Ao comando de falha, acrescente `--daemon-failure-mi-module /mi_datagram.so` e monte o módulo do OpenSIPS 3.6.10 para leitura nesse caminho. A prova usou o módulo `goal-25375d0-bye-reviewed-1/modules/mi_datagram.so` e seu hash está no resultado. Valide a compatibilidade pelo `opensips -C` da própria fixture. Ela cria um socket UNIX privado em `/tmp`, com modo 0600, e registra o inventário e o BYE em `sip-cleanup.json`.

### DTMF RFC 4733 nos dois sets

Use o mesmo contêiner isolado, runtime e trava com outro diretório de saída. Troque `--daemon-failure` por `--rfc4733` e dispense o módulo MI. Dois diálogos Bridge PCMA negociam PT101 para os eventos. O replay mantém o gate de PCMA dos outros modos e verifica separadamente a sequência de áudio e eventos desta fixture.

### NAT IPv4 e RTP simétrico nos dois sets

Em um Debian descartável, use o runtime selado, SIPp 3.7.9 em `PATH` e `ip`, `nft`, `nsenter`, `unshare`, `ffmpeg`, `tcpdump` e `tshark`. `LUMINOR_LAB_NFT` pode apontar para o nftables arquivado com suas dependências. Execute os sets em sequência. O canário usa as CPUs lógicas 16,18,20,22 para o SBC.

```bash
export LUMINOR_LAB_NAT_P4_RUNTIME=/lab/runtime-selado
for set in 43 44; do
    LUMINOR_LAB_NAT_P4_SET="$set" \
        bash lab/run-p2-nat-isolated.sh "/lab/evidence/nat-set-$set" rtp
done
```

O roteador privado traduz SIP para a origem autorizada, RTP da porta 21000 para a porta 41000 e RTCP da porta 21001 para a porta 41001. O PBX continua anunciando `10.61.0.2` no SDP. A topologia carrega os dois daemons com duas threads e faixas disjuntas. Em cada execução, o trunk real seleciona um set e o inventário identifica a chamada somente na porta NG esperada. Durante o diálogo, o canário envia um relatório RTCP Receiver Report por direção. Verifica os bytes recebidos e as portas do relay no set que detém a sessão. A captura confirma áudio PCMA de 440 e 880 Hz, 200 pacotes por direção, o RTP de retorno no endereço e porta externos, dois diálogos B2BUA e resposta 403 na porta SIP não autorizada. Após o BYE, ambas as portas NG devem responder com inventário vazio. A prova cobre o NAT UDP em userspace no plano SIP e de mídia da candidata 2×2.
