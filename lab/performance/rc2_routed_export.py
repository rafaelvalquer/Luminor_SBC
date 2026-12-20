"""Exporte uma série ABBA RC.2 roteada a partir de relatórios fechados."""
import argparse
import csv
from hashlib import sha256
import json
from math import ceil, isfinite
from pathlib import Path
from statistics import mean

from hold_series import digest, read_json, report_path
from rc2_report import CODECS, PRIVATE_INPUTS_SHA256, verify_ng
from rc2_runner import CHOICES, LIBRARY, ORDER
from rc2_routed_media import MIN_TONE_FRACTION
from routed_calibration import runtime_index

OUTPUTS = ("g711_saida", "g729_saida")


def row_from_report(round_dir, calls, caps, window, codec, variant, sbc, *, local=False):
    path = report_path(round_dir, calls, caps, window)
    values = measure_report(read_json(path), calls, caps, window, codec, variant, sbc, local=local)
    return {"job": path.parent.name.removeprefix("routed-"), **values, "sha256_relatorio": digest(path)}


def measure_report(report, calls, caps, window, codec, variant, sbc, *, local=False):
    other = sbc if local else ("lightsail" if sbc == "hostinger" else "hostinger")
    if (report["hosts"], report["forwarding"], report["rc2_variant"], report["rc2_codec"]) != (
        {"sbc": sbc, "generator": other}, "userspace", variant, codec
    ) or local != (report.get("topologia") == "local-bridge"):
        raise ValueError("Topologia, variante ou codec diverge da ordem da série")
    source = report["hold"]
    if local:
        sip = source["sip"]
        if ((source["calls"], source["caps_configured"], source["window_s"]) != (calls, caps, window)
                or source["uac_status"] or source["uas_status"] or sip["min_established"] != calls
                or sip["completed"] != calls or sip["window_end_ns"] - sip["window_start_ns"] != window * 10**9):
            raise ValueError("Patamar SIP local divergiu da carga reservada")
    target = source if local else report["sbc"]
    proof = report["rc2"] if local else target["rc2"]
    if (proof["variant"], proof["codec"], proof["elf_sha256"], proof["ng_port"], proof["sessions_after"]) != (
        variant, codec, LIBRARY[variant], CHOICES[variant][1], 0
    ):
        raise ValueError("Identidade do ELF ou drenagem diverge da variante")
    if local and sbc == "lightsail" and proof["cpu_affinity"] != [0]:
        raise ValueError("RTPengine local na Lightsail deve usar a vCPU 0")
    observed = (source,) if local else (source, target)
    if any(not (side["capture_complete"] and side["rtp"]["valid"]) for side in observed):
        raise ValueError("Captura ou validação RTP incompleta")
    frames = source["media_s"] * 50
    verify_ng(proof["chains"], codec, calls, frames_per_call=frames)
    src_legs, dst_legs = source["rtp"]["legs"], target["rtp"]["legs"]
    if src_legs.keys() != dst_legs.keys() or len(dst_legs) != 4:
        raise ValueError("Quatro pernas não comprovadas")
    for name, leg in dst_legs.items():
        if not local:
            incoming = src_legs[name]
            if (incoming["sequence_sha256"], incoming["audio_sha256"]) != (leg["sequence_sha256"], leg["audio_sha256"]):
                raise ValueError(f"Mídia divergiu entre os pontos de captura em {name}")
        if (leg["fluxos"], leg["pacotes"]) != (calls, calls * frames):
            raise ValueError(f"Coorte ou quantidade de quadros divergiu em {name}")
    for name in OUTPUTS:
        leg = dst_legs[name]
        total, good = leg["janelas_de_tom_total"], leg["janelas_de_tom_validas"]
        windows_per_stream = source["media_s"] * 5
        if (not total or total % windows_per_stream or total > calls * windows_per_stream
                or not ceil(total * MIN_TONE_FRACTION) <= good <= total
                or (local and total != calls * windows_per_stream)):
            raise ValueError(f"Tom decodificado ausente ou abaixo do critério em {name}")
    metrics = target["metrics"]
    if local:
        events = metrics["cgroup"]["memoria"]["delta_eventos"]
        if events is None or any(events.get(name, 0) for name in ("oom", "oom_kill", "oom_group_kill")):
            raise ValueError("Cgroup do diagnóstico local sem prova de memória íntegra")
    workers = [p for p in metrics["processos"]["processos"]
               if p["nome"] == "rtpengine" and p["observado_em_toda_a_janela"]]
    if len(workers) != 1:
        raise ValueError("Amostras do processo RTPengine não cobrem a janela")
    process = workers[0]
    cpu = process["equivalentes_de_nucleo_na_janela"]
    offered = source["sip"]["caps_observed"]
    if not isfinite(cpu) or cpu <= 0 or not isfinite(offered) or abs(offered / caps - 1) > .01:
        raise ValueError("CPU ou CAPS fora da condição de comparação")
    captures = ({"sha256_pcap_local": source["rtp"]["pcap_sha256"]} if local else {
        "sha256_pcap_sbc": target["rtp"]["pcap_sha256"], "sha256_pcap_gerador": source["rtp"]["pcap_sha256"],
    })
    return {
        "codec": codec, "engine": variant, "chamadas": calls, "caps_configurados": caps,
        "janela_s": window, "midia_s": source["media_s"], "caps_observados": offered,
        "cps_estabelecidos": source["sip"]["cps_established_observed"],
        "p99_invite_200_ms": source["sip"]["invite_200_ms"]["p99"],
        "jitter_rtp_max_ms": max(leg["max_jitter_ms"] for side in (src_legs, dst_legs) for leg in side.values()),
        "quadros_por_perna": frames * calls, "ng_sessoes_finais": 0,
        "rtpengine_cpu_nucleos_equivalentes": cpu, "rtpengine_cpu_por_chamada": cpu / calls,
        "rtpengine_rss_max_bytes": process["rss_maximo_amostrado_bytes"],
        "rtpengine_cpus": proof["cpu_affinity"],
        "sbc_frequencia_mediana_mhz": metrics["sistema"]["frequencia_mediana_mhz"],
        "sha256_elf": proof["elf_sha256"], "sha256_conf_sip": proof["perfil_sip_sha256"],
        "sha256_indice_runtime_no_executor": report.get("rc2_runtime_index_sha256"),
        **captures,
        "sha256_audio_g711": dst_legs["g711_saida"]["audio_sha256"],
        "sha256_audio_g729": dst_legs["g729_saida"]["audio_sha256"],
        **{f"{name}_{key}": dst_legs[name][key] for name in OUTPUTS
           for key in ("janelas_de_tom_validas", "janelas_de_tom_total")},
    }


def compare(rounds, runtime, calls, caps, window, codec, sbc, *, local=False):
    if len(rounds) != len(ORDER) or len(set(rounds)) != len(rounds):
        raise ValueError("Informe quatro diretórios distintos na ordem ABBA")
    rows = [row_from_report(path, calls, caps, window, codec, variant, sbc, local=local)
            for path, variant in zip(rounds, ORDER, strict=True)]
    bundle_hash = sha256(runtime_index(runtime)).hexdigest()
    allowed_indexes = (bundle_hash,) if local else (None, bundle_hash)
    if any(r["sha256_indice_runtime_no_executor"] not in allowed_indexes for r in rows):
        raise ValueError("Índice no executor diverge do índice da série")
    if len({r["job"] for r in rows}) != len(rows):
        raise ValueError("O mesmo job aparece mais de uma vez")
    for key in ("midia_s", "rtpengine_cpus", "sha256_audio_g711", "sha256_audio_g729"):
        if any(r[key] != rows[0][key] for r in rows):
            raise ValueError(f"Condição de comparação divergiu em {key}")
    stats = {}
    for variant in CHOICES:
        group = [r for r in rows if r["engine"] == variant]
        if group[0]["sha256_conf_sip"] != group[1]["sha256_conf_sip"]:
            raise ValueError(f"Configuração SIP variou em {variant}")
        stats[variant] = mean(r["rtpengine_cpu_por_chamada"] for r in group)
    return {
        "schema": 1,
        "escopo": "comparacao_exploratoria_rc2_local" if local else "comparacao_exploratoria_rc2_roteada",
        "codec": codec, "sbc": sbc, "ordem": list(ORDER), "status": "PASS_EXPLORATORIO",
        "sha256_runtime": read_json(runtime)["sha256"], "sha256_indice_runtime": digest(runtime),
        "sha256_indice_runtime_empacotado": bundle_hash,
        "runtime_vinculado_em_todos_relatorios": all(r["sha256_indice_runtime_no_executor"] == bundle_hash for r in rows),
        "sha256_pacote_rc2": PRIVATE_INPUTS_SHA256,
        "cpu_media_por_chamada": stats,
        "economia_relativa_cpu_pct": 100 * (1 - stats["optimized"] / stats["reference"]),
        "rodadas": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=Path, nargs=4, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--prefixo", type=Path, required=True)
    parser.add_argument("--sbc", choices=("hostinger", "lightsail"), default="hostinger")
    parser.add_argument("--codec", choices=tuple(CODECS), required=True)
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--calls", type=int, default=10)
    parser.add_argument("--caps", type=int, default=2)
    parser.add_argument("--window", type=int, default=60)
    args = parser.parse_args()
    try:
        runtime_index(args.runtime)
        data = compare([d.resolve(strict=True) for d in args.rounds],
                       args.runtime, args.calls, args.caps, args.window, args.codec, args.sbc, local=args.local)
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    args.prefixo.with_suffix(".json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                                                encoding="utf-8", newline="\n")
    with args.prefixo.with_suffix(".csv").open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=list(data["rodadas"][0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(data["rodadas"])


if __name__ == "__main__":
    main()
