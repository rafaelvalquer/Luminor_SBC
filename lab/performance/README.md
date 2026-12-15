# Luminor SBC Performance Lab

Esta bancada mede o produto existente. O checkout de referência do Core é `9ce3c1744d85bc00feae68e2681fae94373be468`. A proveniência de cada runtime é verificada separadamente. Use um diretório de evidências privado fora do Git.

- [Plano](PERFORMANCE_LAB_PLAN.md), [estado](PERFORMANCE_PROJECT_STATUS.md) e [matriz](BENCHMARK_TEST_MATRIX.md)
- [Inventário](HARDWARE_INVENTORY.md) e [metodologia](BENCHMARK_METHODOLOGY.md)
- [Resultados](PERFORMANCE_RESULTS.md), [capacidade](CAPACITY_REPORT.md) e [limites operacionais](OPERATIONAL_LIMITS.md)
- [Comparação das engines](ENGINE_COMPARISON.md) e [custo da observabilidade](OBSERVABILITY_OVERHEAD.md)

## Planejar e analisar

A partir da raiz do repositório, com Python 3.11 ou superior:

```bash
python3 lab/performance/campaign.py plan hostinger bridge-userspace concorrencia --cpus 4 --max 4000
python3 lab/performance/campaign.py plan lightsail transcoding-rc2 abba --cpus 2 --max 100 --target 50
python3 lab/performance/campaign.py assess /caminho/privado/campanha /caminho/privado/exportacao
python3 -m unittest discover -s lab/performance -v
```

`plan` gera a sequência de degraus, os tempos de medição e o teto. Se a execução for interrompida, preserve o plano e os JSON de cada tentativa em `rodadas/`. `assess --plan ARQUIVO` reavalia as evidências desde o início e sugere o próximo degrau. `--invalidate UUID` exclui a rodada da análise sem editar a evidência. Preserve a lista de invalidações com a exportação. Cada tentativa tem UUID próprio. A exportação gera JSON, CSV e um resumo de limites com três repetições independentes para as janelas longas.

O planejador trabalha offline. O executor de carga existente na Hostinger atende apenas a matriz mista descrita abaixo. A implantação de uma rampa externa certificada para os demais modos permanece pendente.

## Prova funcional Linux

Com o runtime instalado, uma raiz de evidências privada com modo 0700 e a máquina disponível, execute:

```bash
bash lab/performance/smoke.sh lightsail "$EVIDENCIAS" "$MODULOS_OPENSIPS" "$HOME/luminor-lab/aws-suite.lock"
```

Para esse passo remoto, transfira apenas o checkout revisado e execute o comando via alias SSH. O namespace usa somente loopback. A unidade transitória mantém a trava e limita duração, tarefas, memória e tamanho por arquivo. Leia `exit-status` e `smoke.json` no diretório informado, com `sudo -n` quando o SSH usa uma conta sem privilégios. O mesmo caminho se aplica a Linux com pacotes instalados nas outras máquinas, usando a trava da reserva correspondente.

## Calibração PCMA entre Hostinger e Lightsail

O executor usa os aliases SSH existentes e dois peers WireGuard com rotas `/32`. A Hostinger é o SBC e escuta o encapsulamento UDP na porta 51820. A Lightsail executa os endpoints SIPp sob a trava da fila. Ambos os processos são limitados por unidades transitórias. Use uma área de evidências privada fora da worktree.

```bash
python3 lab/performance/routed_calibration.py --caps 4 --evidencias "$EVIDENCIAS"
```

O perfil padrão de calibração usa o runtime já preparado em `/tmp/luminor-25375d0-runtime` na Hostinger e o `wg` extraído em `/tmp/luminor-routed-74656c36/tools/usr/bin/wg` nos dois hosts. Os executáveis e a configuração são conferidos por SHA-256. Se esses artefatos tiverem sido removidos, prepare a mesma versão em uma área privada. Essa calibração admite 2, 4 ou 8 CAPS por 60 segundos e uma chamada inicial. Ela guarda capturas privadas nos hosts e só publica o resumo final depois da drenagem e da limpeza confirmada. Para testar o par preparado a partir do Core fixado, passe `--sbc-runtime INDICE.json`. O índice privado contém `diretorio` e `sha256` para `bin/opensips`, `bin/rtpengine` e `opensips-example.cfg`. Preserve também o manifesto de módulos e os hashes dos pacotes.

## Calibração mista Hostinger

A suíte existente usa o lock `/run/luminor-p7-native.lock`. Os parâmetros abaixo apontam para o PostgreSQL e para as engines já extraídas. O gerador e o SBC ficam em namespaces separados do mesmo host. Reserve CPUs 0–3 e valide o manifesto dos runtimes e o SHA-256 da fixture antes da partida.

```bash
LUMINOR_MIXED_CPS=2 bash lab/run-routing-benchmark-native.sh \
  "$POSTGRES_EXTRAIDO/runtime" "$ENGINES" "$GERADOR" "$TOM_G729" "$EVIDENCIAS" 10 individual
PATH="$GERADOR/path:$PATH" python3 lab/inspect-routing-benchmark-native.py "$RODADA"
```

Os adaptadores de entrada da análise ainda precisam integrar a instrumentação de cada modo e topologia. Use os resultados funcionais publicados em `evidence/` para conferir o formato resumido e a rastreabilidade das primeiras provas.
