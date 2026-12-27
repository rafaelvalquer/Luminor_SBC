# Reprodução do Perfil F na Hostinger

O executor usa o alias `luminor-hostinger-vps`, a revisão `2899e98d` e o runtime conferido pelo resultado histórico de 32 CAPS. A suíte nativa mantém OpenSIPS/B2BUA, RTPengine, PostgreSQL, CDR, SIP Ladder, Prometheus, Management API, CLI, Console e Health ativos durante a carga. As chamadas e a mídia permanecem nos dois namespaces privados ligados por veth. O Console local usa um túnel para o socket Unix privado do ensaio. A senha efêmera segue em pipes internos da execução.

Use caminhos dos binários de laboratório já autorizados. Confirme os hashes e a disponibilidade dos insumos com `--check-only`. Esta opção consulta o host e não gera chamadas. O SIPp deve estar sob `path/sipp` em seu diretório de runtime. A fonte G.729 sintetizada tem SHA-256 `72a2726e6d5cab97ee5c9450d8a6db31a965b0c80279dcbafad97b7f0c632a19`.

| Parâmetro | Insumo usado na rodada |
| --- | --- |
| `--suite` | `/var/tmp/luminor-p8-capture.6pLLLfUp` |
| `--pg` | `/var/tmp/luminor-p7-pg-bin.ONdk5d53/runtime` |
| `--generator` | `/var/tmp/luminor-p7-sipp377.RvuCFBmY` |
| `--tone` | `/var/tmp/luminor-p7-source.kcu4DXWM/uas.g729` |
| `--collector` | `/var/tmp/luminor-p7-ladder.aTKYzCBw/luminor-sip-trace-collector` |
| `--console-check` | `lab/performance/check-console-operations.cjs` no checkout local em `2899e98d` |
| `--node-path` | `node_modules` local que contém Playwright |
| `--chrome` | Executável local do Chrome |

```powershell
$runner = 'research/performance-lab-v3/full-sbc/replay_hostinger_profile_f.py'
python -B $runner --pg $pg --generator $sippRoot --tone $tone --collector $collector `
    --console-check $historicalConsoleCheck --node-path $playwrightModules --chrome $chrome --check-only
```

Sem `--check-only`, o padrão é a qualificação de 10 s a 1 CAPS por classe. Para repetir a referência medida, acrescente `--seconds 300 --bridge-caps 16 --transcode-caps 16`. Para executar uma variante de laboratório com os mesmos binários, acrescente `--candidate-suite $candidateRoot --candidate-manifest-sha256 $manifestHash`. O executor confere a árvore selada da variante inteira. O runtime continua vindo da suíte histórica conferida.

No degrau de 34 CAPS, use `--seconds 300 --bridge-caps 17 --transcode-caps 17`. O limite de captura operacional nesse degrau é 896 MiB, conforme a rodada de referência de 34 CAPS, que reteve cerca de 851 MB. A janela de 32 CAPS conserva 768 MiB.

Para cruzar Standard RC.2 e Luminor RC.2, mantenha a suíte instrumentada `reference` nos dois braços e use `--codec reference` ou `--codec optimized`. O executor confere o SHA-256 da biblioteca já presente no laboratório, cria uma vista privada por links e verifica o mapeamento do daemon no início e no fim. `--codec historical` seleciona a biblioteca do Perfil F histórico. Registre a confirmação de áudio antes de iniciar carga.

O executor imprime o caminho da rodada nova em `/var/tmp`. Os logs de erro do runner, o resultado por bloco e as capturas ficam no host autorizado. O processo exige a verificação do navegador durante a janela. Em erro, use o código de saída e o relatório remoto para classificar a rodada.

Após o encerramento do executor, execute o verificador histórico de latência no mesmo host, indicando o diretório `1-individual` como `$case`. A aprovação do executor cobre os gates SIP, RTP e operacionais. Para a comparação de carga, confira também p99 interno de até 5 ms para Bridge, transcoding e total.

```sh
verifier=/var/tmp/luminor-p8-capture.CEfYNPAf/lab/performance/route-6efce758ffd765eb30758c6a0d43be838b1da9e643d36123779c6d04a8c83e0d.py
printf '%s  %s\n' 6efce758ffd765eb30758c6a0d43be838b1da9e643d36123779c6d04a8c83e0d "$verifier" | sha256sum --strict -c -
PATH="$generator/path:$PATH" python3 -B "$verifier" "$case"
```

O verificador confere os hashes dos PCAPs e correlaciona INVITEs de ingresso e egresso com as ofertas NG. Ele informa p50, p95, p99 e cobertura por classe. Preserve o JSON da auditoria com o SHA-256 do `result.json`, o manifesto da variante e os snapshots da bancada. Forneça o mesmo orçamento de CPUs e instrumentação aos dois braços.

Para medir INVITE→200 e a mídia amostral de uma janela de cinco minutos, execute o auditor local com o SHA-256 de `generator/mixed.pcap`. Ele recebe do host somente campos dos cabeçalhos. O atraso RTP é pareado no Bridge. O jitter por fluxo, a perda, a duplicação e a reordenação são medidos em três recortes para ambos os modos.

```powershell
python -B research/performance-lab-v3/full-sbc/audit_profile_f_capture.py $case $captureSha256 --calls-per-class 4800
```
