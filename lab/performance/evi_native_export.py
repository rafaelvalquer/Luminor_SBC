"""Exporte uma comparação ABBA de modos EVI do benchmark misto nativo."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import runpy
from statistics import mean
import sys


NATIVE_INSPECTOR = Path(__file__).resolve().parents[1] / "inspect-routing-benchmark-native.py"
sys.path.insert(0, str(NATIVE_INSPECTOR.parent))
ORDER = ("individual", "batch", "batch", "individual")
DOCUMENTED_COUNTERS = ("postgres_wal_bytes", "cdr_journal_bytes", "routing_journal_bytes")
OBSERVABILITY = ("cdr_format", "observability_profile", "media_observations", "measure_media_writer", "link")


def digest(data):
    return sha256(data).hexdigest()


def read_configuration(case, report):
    state = case / "state"
    profile = (state / "trunks.json").read_bytes()
    config = (state / "opensips.cfg").read_bytes()
    if digest(profile) != report["profile_sha256"] or digest(config) != report["opensips_config_sha256"]:
        raise ValueError(f"Configuração ou perfil divergiu dos hashes em {case.name}")
    # Os sockets e journals usam o estado privado de cada bloco.
    normalized = config.replace(str(state).encode(), b"<estado-do-bloco>")
    return digest(normalized), report["profile_sha256"]


def read_blob(root, block):
    case = root / f"{block['block']}-{block['evi']}"
    blob = (case / "result.json").read_bytes()
    details = json.loads(blob)
    return case, blob, details


def summarize(root):
    root = root.resolve(strict=True)
    summary = runpy.run_path(str(NATIVE_INSPECTOR))["summarize"](root)
    blocks = summary["blocks"]
    if tuple(block["evi"] for block in blocks) != ORDER:
        raise ValueError("São necessários quatro blocos válidos na ordem ABBA")
    configurations = set()
    profiles = set()
    for block in blocks:
        case, blob, details = read_blob(root, block)
        configurations.add(read_configuration(case, details))
        profiles.add(tuple(details.get(key) for key in OBSERVABILITY))
        capture_log = (case / "generator/capture.log").read_text()
        if "0 packets dropped by kernel" not in capture_log.splitlines():
            raise ValueError(f"Captura sem prova de zero descartes em {case.name}")
        block.update({counter: details[counter] for counter in DOCUMENTED_COUNTERS})
        block["sha256_relatorio_original"] = digest(blob)
        block["descartes_captura_kernel"] = 0
        block["ng_sessoes_finais"] = details["media_sessions_remaining"]
    if len(configurations) != 1 or len(profiles) != 1:
        raise ValueError("Condições do plano de dados diferiram entre blocos")
    common_config, common_profile = configurations.pop()
    settings = dict(zip(OBSERVABILITY, profiles.pop(), strict=True))
    metrics = ("cpu_usage_usec", "peak_memory_bytes", "evi_backpressure_reports", *DOCUMENTED_COUNTERS)
    totals = {}
    for mode in ("individual", "batch"):
        matching = [block for block in blocks if block["evi"] == mode]
        totals[mode] = {key: mean(block[key] for block in matching) for key in metrics}
        totals[mode]["relatos_contrapressao_evi"] = sum(block["evi_backpressure_reports"] for block in matching)
    return {
        "schema": 1, "escopo": "comparação da publicação EVI em tráfego misto nativo local",
        "status": "PASS_EXPLORATORIO", "perfil": settings, "perfil_sha256": common_profile,
        "opensips_sha256_config_normalizada": common_config,
        "host_snapshot_sha256": digest((root / "host.before").read_bytes()),
        "medias_por_modo": totals, **summary,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidencias", type=Path)
    args = parser.parse_args()
    print(json.dumps(summarize(args.evidencias), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

