# Orquestração do laboratório de performance

O coordenador usa os manifestos do laboratório para acompanhar a campanha. Os sete papéis e suas classes autorizadas estão em [roles.json](roles.json). Os especialistas trabalham em áreas separadas. O coordenador revisa a evidência e publica nas branches experimentais.

## Admissão e recuperação

- **A** reserva exclusivamente o benchmark oficial da máquina. A mesma lease acompanha a execução e a auditoria. A admissão exige host qualificado, rede, volume, reserva de disco e manifesto de veredito.
- **B** reserva pares SMT e RAM para pesquisa offline. O coordenador protege os núcleos configurados para SBC e SIPp. Trabalhos offline que declaram volumes exigem limites de I/O no cgroup.
- **C** exige topologia física verificada e grupo isolado com CPUs, rede e armazenamento próprios. O inventário WSL é útil para co-reservar irmãos virtuais. A correspondência com os núcleos e CCDs do Windows continua sujeita a qualificação física.
- O lançador do benchmark continua adquirindo a trava nativa. O coordenador espera a trava no replay e em pesquisas com leitura intensiva. O guard do auditor mantém a trava enquanto houver processos no cgroup da auditoria. Use no `audit_argv` o auditor interno que não adquire novamente a trava, como o replay chamado pelo lançador de auditoria nativo.
- A fila reserva um diretório de evidência novo. O executor o cria. Uma dependência terminal reprovada bloqueia os filhos. O coordenador mantém a lease durante a auditoria. A fila guarda o cgroup verificado, inclusive quando um descendente fecha os descritores herdados.
- A recuperação conserva os artefatos. Se houver uma lease herdada ou um cgroup populado, o trabalho permanece reservado. Se o dono desapareceu, a lease ficou livre e o cgroup esvaziou, a fila registra `INVALID` para revisão. Use novo ID e diretório para uma repetição legítima.

## Uso local

No Linux, a partir de `research/performance-lab-v3` no worktree, use um diretório de estado privado em armazenamento local. O caminho do cgroup v2 deve estar previamente delegado com `cpuset` e `memory`. Ative `io` também no grupo delegado para trabalhos offline que reservam disco. Os controladores se aplicam apenas aos filhos criados pelo coordenador.

O estado e os locks têm proprietário e permissões verificados. No WSL,
use o filesystem Linux para esses arquivos quando o DrvFS não preservar
as permissões. O limite agregado considera a quota do cgroup delegado
e de seus ancestrais. A execução verifica a afinidade efetiva do filho.

```sh
python3 -m orchestration.coordinator --state-dir "$STATE" --config "$CONFIG" status
python3 -m orchestration.coordinator --state-dir "$STATE" --config "$CONFIG" enqueue "$JOB"
python3 -m orchestration.coordinator --state-dir "$STATE" --config "$CONFIG" run-next
python3 -m orchestration.coordinator --state-dir "$STATE" --config "$CONFIG" recover
```

| Campo da configuração | Conteúdo |
| --- | --- |
| `machine` | ID único do host. Use o mesmo ID em todos os jobs locais. |
| `evidence_root` | Diretório absoluto existente. Os jobs usam caminhos novos abaixo dele. |
| `cgroup_parent` | Cgroup v2 delegado com controladores disponíveis. |
| `storage` | Mapa de domínio de contenção para lista de caminhos. Volumes guest e host que compartilham armazenamento pertencem ao mesmo domínio. |
| `official_cores` | Mapa de papéis SBC e gerador para listas de IDs de núcleo no inventário. |
| `offline_io_limits` | Mapa por volume das regras Linux `io.max`, com `MAJ:MIN` e taxas medidas. |
| `native_lock` | Caminho da trava histórica do laboratório, quando existente. |
| `official_lab_qualified` | Marcação do operador apoiada pelo preflight da bancada. |
| `isolations` | Envelopes classe C com `qualified`, `cpu_cores`, `network` e `storage`. |

O manifesto do job declara `id`, `agent`, `machine`, `class`, `priority`, `cpu_cores`, `cpus`, `memory_bytes`, `evidence_dir`, `network`, `storage`, `disk_bytes`, `heavy_io` e `argv`. Use `execution_cpus` para limitar o processo a um subconjunto da máscara reservada, que conserva os irmãos SMT. Use `depends_on` para os IDs que precisam aprovar antes do job. A fase inicial padrão é `RUNNING`. Use `AUDITING` para analisar uma captura existente e grave os novos resultados em outro diretório. A classe C acrescenta `isolation_group`.

Para A ou C, especifique `verdict_file` relativo ao diretório de evidência. Um benchmark oficial também declara `audit_argv` para o replay independente. O arquivo de veredito deve ser novo no início da auditoria. A saída do auditor qualificado identifica `job_id`, `status` e `sha256`, com pelo menos um artefato de auditoria validado por hash. Use somente configuração, comandos e estado privados e confiáveis. O veredito publicado continua sujeito aos critérios e à revisão do projeto.

O relatório `status` mostra processos e filas observados, reservas, consumo legível no cgroup, papéis, histórico de estados e classificações já registradas em `EXECUTION_STATE.json`. Os papéis podem existir sem um executor local ativo. A classe do trabalho no laboratório é independente da classificação de segurança do fluxo Codex.

Verifique a implantação com processos descartáveis no cgroup delegado.

```sh
python3 -m unittest orchestration.test_resources orchestration.test_queue orchestration.test_coordinator
python3 -m orchestration.smoke_cgroup "$CGROUP_PARENT"
```

## Primeira campanha

Preserve o resultado e os artefatos de G.729 c2000. A divergência SIP/NG entre os relógios requer diagnóstico de ordem de processo. Mantenha c2400 bloqueado. Em seguida, prepare a contraprova PCMA c1248 e as linhas independentes de Bridge, qualificação do gerador Hostinger e transcoding. Admitir uma segunda carga oficial no Ryzen exige primeiro o fechamento da campanha em curso.
