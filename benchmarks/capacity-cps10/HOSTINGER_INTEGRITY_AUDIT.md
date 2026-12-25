# Auditoria de integridade — Hostinger

> Auditoria de integridade do produto antes da campanha final e a repetir no encerramento. Git e binários são verificados separadamente.

## 1. Integridade do Git

- Commit de referência (base da campanha): `55daf2c190dffe94be1d90b7129c36ad043c922e`.
- Branch: `benchmark/capacity-cps10` (sem merge na `main`).
- Comando: `git diff --name-status 55daf2c190dffe94be1d90b7129c36ad043c922e HEAD`.
- Resultado na auditoria: **3240 entradas de diff, 0 fora de `benchmarks/capacity-cps10/`**.
- `git status --short`: limpo no momento da auditoria.
- Nenhum arquivo original modificado ou removido; todas as adições são do diretório de benchmark (scripts, gerador, resultados, documentação).

## 2. Hashes dos binários efetivamente usados (Hostinger)

| Componente | Caminho | SHA-256 |
| --- | --- | --- |
| OpenSIPS | `/tmp/luminor-25375d0-runtime/bin/opensips` | `29f2d909bf0d4443dd74f71d53913f2881d7866cae97d4376575114327534087` |
| RTPengine | `/tmp/luminor-25375d0-runtime/bin/rtpengine` | `702e6f7fd98f1827bcea8fa7256316cd95bd05b7c9be1dbebc9282506a0356f8` |
| SIPp 3.7.9 | `/tmp/luminor-cps10-gen/sipp` | `d903da291250c18eaad8ae3f06bc2783797c00af65c5a7f8024aa70264ff58a8` |
| RC.2 Standard/reference | `/root/luminor-rc2/reference/lib/libbcg729.so.0` | `d710246a5350d00055d171c01b7446c2151b074d24f85cb87d0082fa3de08d8d` |
| RC.2 Luminor/optimized | `/root/luminor-rc2/optimized/lib/libbcg729.so.0` | `0e681d9805e787a8976a9b655225dad75c410800b07ee747fdb1ef0e9db4b33b` |
| Codec G.729 do runtime | `/tmp/luminor-25375d0-runtime/lib/libbcg729.so.0` | `3c8586e46fc25e4cfb5a7d4ad76c0861e45116e8960c8541005dda8c29810c2d` |

Módulos custom do runtime (9): `b2b_entities`, `b2b_logic`, `maxfwd`, `rtpengine`, `rtp_relay`, `signaling`, `sipmsgops`, `sl`, `tm` em `/tmp/luminor-25375d0-runtime/modules`.

Os hashes coincidem com os documentados na campanha. A integridade do Git não garante a dos binários instalados: por isso os hashes acima são medidos a cada auditoria.

## 3. Configuração de CPU confirmada

- Hostinger: 4 vCPUs AMD EPYC 9355P, sem SMT (`0-3`).
- SBC: vCPUs `0,1`; gerador: vCPUs `2,3` (UAC `2`, UAS `3`).
- Para a campanha de 4 vCPUs dedicadas ao SBC seria necessário gerador externo; cenário não validado (ver `HOSTINGER_FINAL_REPORT.md`).
