"""Export an independently checked native ABCCBA packet capture comparison."""

import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path
from statistics import mean
import sys

LAB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LAB))
from mixed_operational_capture import PROFILES, capture_limit_mib, compare_captures


MODES = ("off", "sip", "sip-media", "sip-media", "sip", "off")


def summarize(root, native_result, *, modes=MODES):
    summaries = native_result["blocks"]
    if len(summaries) != len(modes) or any(row["evi"] != "individual" for row in summaries):
        raise ValueError("o comparativo exige o mesmo número de blocos e modos com a mesma publicação individual")
    rows = []
    signatures = set()
    capture_limits = set()
    for index, (mode, summary) in enumerate(zip(modes, summaries, strict=True), 1):
        case = root / f"{index}-individual"
        state = case / "state"
        result = json.loads((case / "result.json").read_bytes())
        data = result["operational_capture"]
        if data["mode"] != mode:
            raise ValueError(f"modo de captura divergente no bloco {index}")
        config = (state / "opensips.cfg").read_bytes()
        if sha256(config).hexdigest() != result["opensips_config_sha256"]:
            raise ValueError(f"configuração alterada depois do bloco {index}")
        signatures.add((sha256(config.replace(str(state).encode(), b"BENCHMARK_STATE")).hexdigest(),
                        result["profile_sha256"], result["cdr_format"], result["evi_batch"],
                        result["media_observations"], result.get("observability_profile")))
        path = state / "operational.pcap"
        if mode == "off":
            if path.exists() or data != {"mode": "off"}:
                raise ValueError(f"PCAP operacional indevido no controle {index}")
        else:
            limit_mib, remainder = divmod(data["file_limit_bytes"], 1024**2)
            limit = capture_limit_mib(limit_mib) * 1024**2
            capture_limits.add(limit)
            if (data["filter"] != PROFILES[mode] or remainder
                    or data["packets_dropped_by_kernel"] != 0
                    or data["bytes"] != path.stat().st_size or not 24 < data["bytes"] <= limit
                    or data["cpu_ticks_before_stop"] < 0 or data["ticks_per_second"] <= 0
                    or data["peak_rss_bytes"] <= 0):
                raise ValueError(f"métricas da captura operacional inválidas no bloco {index}")
            with path.open("rb") as capture:
                if file_digest(capture, "sha256").hexdigest() != data["pcap_sha256"]:
                    raise ValueError(f"hash divergente na captura operacional {index}")
            qualification = case / "generator/mixed.pcap"
            with qualification.open("rb") as capture:
                if file_digest(capture, "sha256").hexdigest() != summary["pcap_sha256"]:
                    raise ValueError(f"hash divergente na captura de qualificação {index}")
            comparison = compare_captures(path, qualification, mode)
            if any(data.get(key) != value for key, value in comparison.items()):
                raise ValueError(f"pacotes da captura operacional divergem da qualificação no bloco {index}")
        rows.append({"mode": mode, "capture": data, **summary})
    if len(signatures) != 1 or len(capture_limits) > 1:
        raise ValueError("a configuração do SBC ou o perfil de observabilidade variou entre blocos")
    means = {}
    for mode in dict.fromkeys(modes):
        pair = [row for row in rows if row["mode"] == mode]
        means[mode] = {
            "cpu_sbc_s": mean(row["cpu_usage_usec"] for row in pair) / 10**6,
            "peak_memory_sbc_bytes": mean(row["peak_memory_bytes"] for row in pair),
            "bytes_retidos": mean(row["capture"].get("bytes", 0) for row in pair),
            "cpu_capturador_s_antes_da_parada": mean(
                row["capture"].get("cpu_ticks_before_stop", 0) / row["capture"].get("ticks_per_second", 1)
                for row in pair),
        }
    return {"schema": 1, "status": "PASS_EXPLORATORIO", "sequencia": list(modes),
            "seconds_per_class": native_result["seconds_per_class"], "caps_by_class": native_result["caps_by_class"],
            "sha256_config_normalizada": next(iter(signatures))[0],
            "medias": means, "rodadas": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("benchmark", type=Path)
    parser.add_argument("resumo_nativo", type=Path)
    args = parser.parse_args()
    reference = json.loads(args.resumo_nativo.read_bytes())
    print(json.dumps(summarize(args.benchmark, reference), indent=2))


if __name__ == "__main__":
    main()
