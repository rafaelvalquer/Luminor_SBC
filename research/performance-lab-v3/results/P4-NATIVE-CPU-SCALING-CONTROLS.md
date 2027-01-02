# P4 — Controles de escala do SBC completo no Ryzen

O executor experimental do Perfil F aceita três braços de uma instância RTPengine com seleção por trunk. O orçamento variável abrange OpenSIPS, RTPengine, API e writer de CDR. O PostgreSQL e o navegador continuam em CPUs auxiliares fixas. Registre o custo desses serviços à parte para interpretar a eficiência do conjunto.

| Braço | CPUs lógicas WSL do orçamento variável | Pollers esperados |
| --- | --- | --- |
| 1×1 | 16 | 1 |
| 1×2 | 16, 18 | 2 |
| 1×4 | 16, 18, 20, 22 | 4 |

Os três braços mantêm quatro shards SIPp nas CPUs 24, 26, 28 e 30, a captura na CPU 14, o PostgreSQL na CPU 4 e o navegador na CPU 6. Cada rodada cria um banco de trabalho equivalente e uma única fixture de CDR. A reserva de portas é de 25%. Em uma mesma carga, faixas de portas, destino NG, trunks e alvos por daemon são iguais.

## Reprodução

Use o [patch](../candidate/p4-native-scaling-controls.patch) sobre a revisão de runtime `20f258e134af41146debfe5f9f2414cec8f9d287`. A revisão local resultante é `b3e55b267b349e90013119b5a16dd6616acaa5cd`. O SHA-256 do patch é `18c9348c6cee9037877af3d46cb7e48befd71dd69d15c08cb1c2b780a1915f81`.

```sh
git apply --check "$PATCH"
git apply "$PATCH"
LUMINOR_NATIVE_SCALING_ARM=1x1 \
LUMINOR_NATIVE_SHARD_COUNT=4 \
LUMINOR_NATIVE_REVISION="$(git rev-parse HEAD)" \
LUMINOR_NATIVE_EXTERNAL_OBSERVATIONS="$HOST_OBSERVER_TSV" \
bash research/performance-lab-v3/candidate/run-full-sbc-native.sh \
  "$ROOTFS" "$RUNTIME" "$SERVICES" "$CONSOLE" "$SIPP" "$EVIDENCE" \
  "$MODE" "$CALLS" "$WINDOW" 1 10
```

Use o rootfs, o runtime, os serviços administrativos, o Console e o SIPp já selados para o Perfil F. Escolha `bridge`, `passthrough_g711` ou `passthrough_g729`, com chamadas divisíveis por quatro. Preserve o SHA-256 do patch quando usar uma árvore aplicada sem commit. Use um novo diretório de evidência por rodada, no mesmo pai do rootfs, e o observador Windows do Perfil F. Repita com `1x2` e `1x4` depois do canário funcional de cada braço. Confirme a afinidade aplicada, os pollers, os hashes dos binários carregados, a margem do gerador e os gates SIP, RTP e CDR. Na comparação de eficiência, use o maior PASS sustentado e comparável de cada braço e calcule `C(N) / (N × C(1))`. Registre a sobrecarga auxiliar fixa e a topologia física ou SMT antes de interpretar o resultado.

## Estado da validação

Passaram 21 testes de layout e reconciliação de CDR no Python do Windows. A nova regressão confirma a igualdade do plano de 1.000 chamadas nos três braços após desconsiderar unicamente a afinidade prevista, e a rejeição de duas instâncias em uma CPU. Passaram a análise sintática dos três scripts no Bash do Git, a análise AST do executor Python e o teste de aplicação inversa do patch. A primeira tentativa no WSL retornou timeout `0x8007274c`. A repetição na distribuição de laboratório em execução passou os mesmos 21 testes e a sintaxe Linux.

Em namespaces privados de montagem, PID e rede, a fixture real provisionou os braços em sequência com PostgreSQL 17.12 (Debian 17.12-0+deb13u1). O rootfs e o código foram montados somente para leitura. O banco e o socket de cada braço usaram tmpfs. A consulta ao catálogo confirmou um único banco P4 com o sufixo esperado. A função de CDR autenticou no socket, leu a tabela de eventos e recebeu um snapshot com o token correto e zero sessões, eventos e marcos. O encerramento confirmou o desaparecimento do socket antes de prosseguir ao próximo braço. A primeira prova parou após verificar 1×1 porque o verificador de encerramento sinalizava um shell intermediário. A repetição sinalizou o executor da fixture e passou os três braços.

A identidade física dos núcleos, a capacidade e a eficiência medida seguem pendentes. A extensão do mesmo Perfil F para 8, 16 e 32 CPUs permanece em aberto. As rodadas históricas de oito CPUs usam outras condições e ficam registradas separadamente.

## Topologia observada e limite da bancada

O Windows reportou Ryzen 9 5950X com 16 núcleos e 32 CPUs lógicas. O WSL2 apresentou 32 vCPUs em 16 pares SMT. As funções auxiliares usam 11 pares do guest. Permanecem livres os pares 0–1, 16–17, 18–19, 20–21 e 22–23. As quatro CPUs do braço 1×4 usam pares distintos e sem sobreposição com o gerador, os serviços e a instrumentação. A leitura do guest não prova a colocação de cada vCPU nos núcleos físicos do Windows.

O [verificador](../candidate/check-p4-native-scaling-topology.py) reproduz a coleta. Execute a partir de um shell WSL com a afinidade normal da bancada, antes de aplicar o cpuset do SBC. O ensaio offline também confirmou que o verificador recusa sobreposição SMT e CPU ausente. Com a distribuição atual, oito núcleos distintos no guest exigem liberar pelo menos três pares auxiliares. Um gerador externo qualificado permitiria avaliar essa redistribuição. Para usar todos os 16 núcleos físicos ou 32 threads com isolamento equivalente, a bancada precisa de recursos adicionais para funções auxiliares, ou de uma campanha separada que contabilize o compartilhamento. [Inventário e preflight Bridge](ryzen-p4-scaling-topology.json)

## Partida isolada do RTPengine

A partida passou duas vezes para os três braços no WSL2, em namespace privado com loopback e com o mesmo binário usado no runtime de referência. O verificador chama as funções do executor de capacidade para gerar argv, ler a topologia e verificar o NG. Cada processo respondeu ao ping na porta privativa, tinha socket próprio, mantinha o inventário vazio e foi encerrado antes da partida seguinte.

| Braço | Pollers aplicados | Threads totais | CPUs das threads | Sessões NG |
| --- | --- | --- | --- | --- |
| 1×1 | 1 | 12 | 16 | 0 |
| 1×2 | 2 | 16 | 16, 18 | 0 |
| 1×4 | 4 | 24 | 16, 18, 20, 22 | 0 |

Os três usaram a mesma faixa 32000–32019, sem io_uring. A prova cobre a partida do RTPengine e a resposta NG em loopback. [Evidência](ryzen-p4-scaling-startup.json)

```sh
unshare --mount --net --pid --fork bash "$CHECK" "$ROOTFS" "$CHECKOUT" "$RUNTIME"
```

Use como `CHECK` o [verificador de partida](../candidate/check-p4-native-scaling-startup.sh), com finais de linha LF. `CHECKOUT` é a árvore do executor com o patch aplicado, e `ROOTFS` e `RUNTIME` são os mesmos insumos selados da receita P4.

## Canários do SBC completo

Execute a mesma receita com `bridge 32 30 1 10` nos três braços. O primeiro 1×1 foi interrompido com dois PIDs concorrentes observados e captura SIP sem prontidão. Nenhuma chamada chegou a ser iniciada nesse primeiro ensaio. A repetição rodou 1×1, 1×2 e 1×4 em sequência. Cada braço registrou 33 chamadas ativas, 384 concluídas, zero falhas e 384 sessões, 1.920 eventos e 1.920 marcos no PostgreSQL.

| Braço | Pollers | SIP p99 (ms) | Maior RTP p99 direcional nos recortes (ms) | Jitter máximo nos recortes (ms) | RSS pico do SBC (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1×1 | 1 | 9,983 | 1,643 | 1,482 | 273,80 |
| 1×2 | 2 | 5,650 | 0,316 | 1,071 | 278,96 |
| 1×4 | 4 | 3,143 | 0,106 | 1,050 | 278,54 |

O executor aprovou a telemetria do Console e a drenagem. Os replays verificaram 245.762 registros e 626 direções RTP estáveis por braço, com zero ingressos sem egresso na janela e payload íntegro nos três recortes. A trilha SIP/NG monotônica conciliou as origens com o CDR. O comparador de capacidade recusou a elegibilidade por ausência do observador externo. O canário comprova operação, áudio e limpeza em cada orçamento. A capacidade e a eficiência exigem nova campanha com observação externa e patamares comparáveis. [Resultados e hashes](ryzen-p4-bridge-scaling-functional.json)

O kernel WSL `6.6.87.2-microsoft-standard-WSL2` do Ryzen não expôs `/dev/kvm` durante o preflight. A build do QEMU anuncia KVM e TCG, e a prova de instalação do pacote RC.1 usou TCG em VM sem NIC. A comparação nativa do pacote exige um caminho de execução qualificado ou outra bancada com aceleração disponível.
