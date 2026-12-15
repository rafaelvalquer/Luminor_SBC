"""Exporte evidência resumida de uma sequência RC.2 com teardown confirmado."""
import argparse
import csv
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
from statistics import mean

from rc2_report import CODECS, OUTPUT, verify_ng
from hold_plan import hold_plan
from rc2_runner import LIBRARY, ORDER


def load(checkpoint, manifest):
    raw = checkpoint.read_bytes()
    digest = sha256(raw).hexdigest()
    if manifest.read_text(encoding="ascii").split() != [digest, "rodadas/comparacao.json"]:
        raise ValueError("O hash não corresponde ao checkpoint fechado pelo executor")
    return json.loads(raw), digest


def summarize(report, digest):
    calls, caps = report["chamadas"], report["caps"]
    hold_plan(calls, caps, 30)
    if (report["status"], report["midia_s"], report["ordem"]) != ("PASS_EXPLORATORIO", 4, list(ORDER)) or report["series"] not in (1, 3):
        raise ValueError("Checkpoint fora da matriz RC.2 ou incompleto")
    planned = [(series, codec, index, variant) for series in range(1, report["series"] + 1)
               for codec in CODECS for index, variant in enumerate(ORDER, 1)]
    measured = report["rodadas"]
    if [(r["serie"], r["codec"], r["ordem"], r["engine"]) for r in measured] != planned:
        raise ValueError("Ordem ou repetição divergente no checkpoint RC.2")
    rows = []
    for r in measured:
        codec, engine = r["codec"], r["engine"]
        if (r["status"], r["sip"]["completed"], r["ng_sessoes_finais"], r["elf_sha256"]) != (
            "PASS_EXPLORATORIO", calls, 0, LIBRARY[engine]
        ) or r["sobreposicao_audio_s"] < 1:
            raise ValueError("Uma rodada não comprova coorte, mídia, ELF e drenagem")
        verify_ng(r["ng"], codec, calls)
        if (r["rtp"]["g711_saida"]["audio_sha256"], r["rtp"]["g729_saida"]["audio_sha256"]) != OUTPUT[codec]:
            raise ValueError("Os hashes de saída divergem da referência")
        cpu = r["cpu"]["cpu_s_por_chamada"]
        if not isfinite(cpu) or cpu <= 0:
            raise ValueError("Amostra de CPU inválida")
        rows.append({
            "serie": r["serie"], "ordem": r["ordem"], "codec": codec, "engine": engine,
            "status": r["status"], "chamadas": calls, "caps_configurados": caps,
            "caps_observados": r["sip"]["caps_observed"],
            "sobreposicao_audio_s": r["sobreposicao_audio_s"],
            "p99_invite_200_ms": r["sip"]["invite_200_ms"]["p99"],
            "jitter_rtp_max_ms": max(leg["jitter_max_ms"] for leg in r["rtp"].values()),
            "pacotes_transcodificados_por_direcao": r["ng"][0]["packets"],
            "amostras_transcodificadas_por_direcao": r["ng"][0]["samples"],
            "zero_sessoes_residuais": True,
            "rtpengine_rss_pico_bytes": r.get("rtpengine_rss_pico_bytes"),
            "rtpengine_threads": r.get("rtpengine_threads"),
            "rtpengine_cpu_s_por_chamada": cpu, "cpu_janela_s": r["cpu"]["janela_s"],
            "cpu_resolucao_s": r["cpu"]["resolucao_s"],
            "sha256_pcap": r["pcap_sha256"], "sha256_config_sip": r["perfil_sip_sha256"],
            "sha256_elf": r["elf_sha256"],
            "sha256_audio_g711": OUTPUT[codec][0], "sha256_audio_g729": OUTPUT[codec][1],
        })
    comparison = {}
    for codec in CODECS:
        grouped = {
            v: [r["rtpengine_cpu_s_por_chamada"] for r in rows if r["codec"] == codec and r["engine"] == v]
            for v in LIBRARY
        }
        averages = {v: mean(values) for v, values in grouped.items()}
        comparison[codec] = {
            "cpu_media_s_por_chamada": averages,
            "cpu_intervalo_s_por_chamada": {v: [min(vals), max(vals)] for v, vals in grouped.items()},
            "economia_relativa_cpu_pct": 100 * (1 - averages["optimized"] / averages["reference"]),
        }
    return {
        "schema": 1, "escopo": report["escopo"], "sbc_gerador": "hostinger",
        "cpu": "AMD EPYC 9355P", "vcpus_guest": 4, "kernel": "6.12.118+deb13-amd64",
        "opensips": "3.6.10-1", "rtpengine": "12.5.1.31-1", "versao_engine": "1.0.0-rc.2",
        "core": report["core"], "inicio_utc": report["iniciado_em_utc"],
        "sha256_checkpoint": digest, "sha256_runtime": report["runtime_sha256"],
        "cpus_sbc": report["cpus_sbc"], "cpus_gerador": report["cpus_gerador"], "midia_s": report["midia_s"],
        "series_por_codec": report["series"], "ordem": report["ordem"], "comparacao": comparison,
        "rodadas": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("manifesto", type=Path)
    parser.add_argument("prefixo", type=Path)
    args = parser.parse_args()
    data = summarize(*load(args.checkpoint, args.manifesto))
    args.prefixo.with_suffix(".json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                                                encoding="utf-8", newline="\n")
    with args.prefixo.with_suffix(".csv").open("w", encoding="utf-8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=data["rodadas"][0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(data["rodadas"])


if __name__ == "__main__":
    main()
