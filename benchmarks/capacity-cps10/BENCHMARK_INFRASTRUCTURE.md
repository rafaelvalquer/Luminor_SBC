# Infraestrutura da Campanha

## 1. Inventário das máquinas

### 1.1 Ryzen 9 5950X (host local)

- CPU: AMD Ryzen 9 5950X, 16 núcleos físicos, 32 threads lógicos, frequência base 3,4 GHz (SMT em pares `0-1`, `2-3`, …, `30-31`).
- SO host: Windows 11; Docker Desktop com engine Linux 28.4.0; container vê 32 CPUs e 24 GiB de RAM.
- Kernel do container: Linux (Docker Desktop). `ulimit`/descritores padrão do container; `/proc` completo disponível.
- Imagem de teste: `luminor-sbc-lab:candidate-20261129` (`sha256:691f8c48405afe1ea21f376076c4c16dac46af77627b1b91dc7af54ae1e5fedf`), contendo OpenSIPS 3.6.10, RTPengine 12.5.1.31, SIPp 3.7.3, tcpdump e Python 3.12.
- Volume read-only `luminor-ngfix-assets:/assets`:
  - `/assets/bin/opensips` — SHA-256 `29f2d909bf0d4443dd74f71d53913f2881d7866cae97d4376575114327534087`
  - `/assets/bin/rtpengine` — SHA-256 `702e6f7fd98f1827bcea8fa7256316cd95bd05b7c9be1dbebc9282506a0356f8`
  - `/assets/lib/libbcg729.so.0` — SHA-256 `3c8586e46fc25e4cfb5a7d4ad76c0861e45116e8960c8541005dda8c29810c2d`
  - 9 módulos custom em `/assets/modules`: `b2b_entities`, `b2b_logic`, `maxfwd`, `rtp_relay`, `rtpengine`, `signaling`, `sipmsgops`, `sl`, `tm`.
- SiPp `/usr/bin/sipp` na imagem — SHA-256 `172f9e32572897911d335bb5e2d926291bd7d91230f100245a6d26f64c215a0d` (v3.7.3-TLS-SCTP-PCAP-SHA256).
- Bibliotecas privadas RC.2 (não versionadas no Git, fornecidas somente em tempo de execução; recuperadas em 2026-12-22 do artefato interno e verificadas contra o manifesto oficial):
  - Standard/reference: `d710246a5350d00055d171c01b7446c2151b074d24f85cb87d0082fa3de08d8d`
  - Optimized: `0e681d9805e787a8976a9b655225dad75c410800b07ee747fdb1ef0e9db4b33b`
- Alocação da campanha: SBC nas CPUs `16,18,20,22`; gerador em `24,26,28,30`; UAC `24`, UAS `26`.
- Risco de contaminação: existem containers locais ativos de outros projetos (ex.: `luminor-console-demo`, `ivr_flowguard-app-1` em restart, stack Supabase, `gmaps-scraper`). O baseline é coletado antes das rodadas e afinidade/cpuset é imposta; interferência será registrada.

### 1.2 Hostinger (`luminor-hostinger-vps`)

- Debian 13, kernel `6.12.118+deb13-amd64`.
- 4 vCPUs AMD EPYC 9355P (siblings individuais `0`, `1`, `2`, `3`), 16 GB RAM, sem swap, disco raiz 197G com ~30G livres.
- Sem Docker, sem pacotes Luminor/OpenSIPS/RTPengine instalados; serviços base, QEMU guest agent e SSH ativos.
- Runtime extraído em `/tmp/luminor-25375d0-runtime`: `bin/{opensips,rtpengine}` (OpenSIPS 3.6.10), `lib/` (incluindo `libbcg729.so.0` `3c8586e4...`), 9 módulos custom, `opensips-example.cfg`, `SHA256SUMS`. Runtimes antigos em `/var/tmp/luminor-candidate-9ce3c17.*` existentes, a verificar antes de uso.
- Não há `sipp` nem bibliotecas `libgsl.so.28`, `libgslcblas.so.0`, `libwolfssl.so.42`, `libsctp.so.1`; será empacotado SIPp 3.7.3 + bibliotecas a partir do container Debian 13 e validado em namespace isolado.
- `ulimit -n` 1024/524288 (soft/hard); ferramentas disponíveis: `taskset`, `prlimit`, `tcpdump`, `ss`, `ip`, `python3`. Internet disponível.
- Nenhum listener SIP/RTP/API ativo no inventário inicial.

### 1.3 AWS Lightsail (`luminor-sbc-lab`)

- Debian 13, kernel `6.12.116+deb13-cloud-amd64`.
- 2 vCPUs Intel Xeon Platinum 8259CL, 939 MiB RAM, sem swap, disco 40G com ~2,9G livres após a reinstalação.
- Reinstalação limpa executada em 2026-12-21 sobre a instalação `lab18.1`, com backup completo preservado fora da instância e SSH/DNS mantidos. Runtime, bundle SIPp 3.7.3 e código da campanha em `/var/tmp/luminor-cps10` (`src/` para código, `runs/` para saídas); execução em namespace isolado via `sudo -n unshare -n`.
- Resíduos após o purge: slice `system-luminor\x2dsbc\x2dmedia\x2drc2.slice` e unidades mascaradas (`opensips.service`, `rtpengine*.service`, `system-postgresql.slice`); diretórios e tarballs antigos em `/var/tmp` preservados por segurança.
- Endereço interno de laboratório `172.26.18.109`; acesso exclusivamente por alias SSH `luminor-sbc-lab`.
- Créditos/throttling AWS sem telemetria (`AccessDeniedException` em `GetInstance`/`GetInstanceMetricData`).
- Smoke Bridge c20 PASS em namespace isolado (CAPS 10, RTP sem perda, steal 0%); campanha completa pendente.

## 2. Topologia isolada de teste

```
lo (sem rota padrão):
  192.168.56.10/32  UAC SIPp :5060, RTP 21000..21000+2C+200
  192.168.56.20/32  OpenSIPS :5060, RTPengine NG 127.0.0.1:2223|22230|22231, RTP 12000..
  192.168.56.30/32  UAS SIPp :5060, RTP após faixa do UAC..
  127.0.0.1         NG / controle local (não capturado no PCAP SIP)
```

Com sharding (necessário acima do teto de descritores do SIPp), cada shard usa um par próprio de IPs `192.168.56.{100+i}` (UAC) e `192.168.56.{150+i}` (UAS) — o shard 0 usa `.10`/`.30` —, número chamado `7000+i` e trunks `pbx_i`/`operator_i`. O SBC permanece em `192.168.56.20`.

- Bridge/pass-through: perfil `voz` com `caller=rtp`, `callee=rtp`, sem flags de codec; `$rtp_relay = "replace-origin replace-session-connection"`.
- RC.2 Standard/Optimized: `transcoding_engine=standard|luminor_optimized`, `--rc2-affinity` (set 43→22230 Standard, 44→22231 Optimized), `mpath="/assets/modules/"`, `$rtp_relay = "... codec-mask-PCMA codec-transcode-G729"`, `LD_PRELOAD` da biblioteca privada no RTPengine.

## 3. Componentes de software da campanha

`benchmarks/capacity-cps10/generator/`:
- `scenarios.py`: modos, codecs, geração dos cenários SIPp UAC/UAS.
- `media.py`: geração determinística de fixtures G.711 e G.729 com metadados/hashes.
- `experiment.py`: executor completo de uma rodada (SBC, gerador, capturas, amostragem, análise, classificação, manifesto).
- `system_sampler.py`: amostragem Linux via `/proc` e NG.
- `sip_analysis.py`: análise de PCAP SIP (UDP/5060).
- `rtp_analysis.py`: análise da amostra RTP (fluxos, perda, jitter, atraso de encaminhamento).
- `ng.py`: cliente NG mínimo.

`benchmarks/capacity-cps10/scripts/`:
- `local_experiment.sh`: entrada no container local para `experiment.py` (configura `lo` e runtime `/assets`).
- `local_qualify.sh`: qualificação funcional local dos 5 modos.
- `summarize.py`: consolidação em `results/summary.csv`, `summary.json`, `groups.csv`.

## 4. Comandos de referência

Qualificação local completa (executada em container isolado):

```bash
docker run --rm --network none --cap-add NET_ADMIN \
  -v /caminho/Luminor_SBC:/repo \
  -v luminor-ngfix-assets:/assets:ro \
  -v /caminho/rc2-inputs:/rc2:ro \
  --entrypoint /bin/bash luminor-sbc-lab:candidate-20261129 \
  /repo/benchmarks/capacity-cps10/scripts/local_qualify.sh
```

Rodada individual (exemplo bridge, 250 chamadas, janela 300 s):

```bash
docker run --rm --network none --cap-add NET_ADMIN \
  -v /caminho/Luminor_SBC:/repo -v luminor-ngfix-assets:/assets:ro \
  --entrypoint /bin/bash luminor-sbc-lab:candidate-20261129 \
  /repo/benchmarks/capacity-cps10/scripts/local_experiment.sh \
  --machine ryzen --mode bridge --calls 250 --caps 10 --window 300 --settle 3 \
  --sbc-cpus 16,18,20,22 --gen-cpus 0,2,4,6,8,10,12,14,24,26,28,30 \
  --uac-cpus 0,2,4,6,8,10 --uas-cpus 12,14,24,26,28,30 \
  --out /repo/benchmarks/capacity-cps10/results/ryzen/bridge/c250/w300-r1
```

## 5. Segurança e preservação

- Sem segredos, chaves ou credenciais no repositório; somente hashes e metadados públicos.
- Nenhuma alteração de SSH, firewall, interfaces, rotas ou discos dos hosts.
- Container/namespace de carga sem rota padrão; endereços restritos ao loopback.
- Reinstalação Lightsail somente com backup completo e autorização explícita (autorização registrada e reinstalação concluída em 2026-12-21; backup preservado fora da instância).
