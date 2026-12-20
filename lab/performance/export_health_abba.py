"""Verify the Health on/off comparison with matched native SIP and media evidence."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path
import runpy
from statistics import mean

from export_operational_capture import LAB, summarize as summarize_capture
from mixed_health_units import observation_time


SEQUENCE = ("off", "on", "on", "off")


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def summarize(root):
    inspect_native = runpy.run_path(str(LAB / "inspect-routing-benchmark-native.py"))["summarize"]
    native = inspect_native(root, health_abba=True)
    series = summarize_capture(root, native, modes=("sip-media",) * len(SEQUENCE))
    rollout = []
    for row, mode in zip(series["rodadas"], SEQUENCE, strict=True):
        case = root / f"{row['block']}-individual"
        result = json.loads((case / "result.json").read_bytes())
        split = result["engine_units"]
        health = result.get("health_intelligence")
        expected = {"sip": "opensips", "media": "rtpengine"}
        if mode == "on":
            expected["agent"] = "node-agent"
        units = split["units"]
        if ({name: identity["executable"] for name, identity in units.items()} != expected
                or len({unit["InvocationID"] for unit in units.values()}) != len(expected)
                or len({unit["pid"] for unit in units.values()}) != len(expected)
                or (case / "health-teardown.ok").read_text().strip() != split["slice"]
                or result["cgroup"] != "/" + split["slice"]):
            raise ValueError(f"unidades e teardown divergentes no bloco {row['block']}")
        storage = case / "state/health-agent"
        health_bytes = 0
        if health:
            if health["units"] != units or health["slice"] != split["slice"] or not health["active_samples"]:
                raise ValueError("prova Health ausente para as unidades ativas")
            paths = [storage / "state" / name for name in ("health-checkpoint.json", "health-operations.json")]
            checkpoint = json.loads(paths[0].read_bytes())
            if observation_time(checkpoint["observed_at"]) < observation_time(health["active_samples"][-1]["observed_at"]):
                raise ValueError("checkpoint Health anterior à amostra ativa")
            health["checkpoint_sha256"] = {path.name: digest(path) for path in paths}
            health_bytes = sum(path.stat().st_size for path in paths)
        elif storage.exists():
            raise ValueError("armazenamento Health criado no controle")
        q = result["operational_queries"]
        if (not q["active_samples"] or not any(sample["sessions_cli"] > 0 for sample in q["active_samples"])
                or q["after"]["sessions_cli"] or q["unauthenticated_status"] != 401 or q["revoked_status"] != 401
                or "browser" in q):
            raise ValueError(f"consultas de API e CLI inválidas no bloco {row['block']}")
        ladder = result["sip_ladder"]
        if ladder["traces"] != row["calls_by_class"]["bridge"] or ladder["messages"] != 10 * ladder["traces"]:
            raise ValueError("volume de SIP Ladder divergente")
        numeric = ("cpu_usage_usec", "peak_memory_bytes", "evi_backpressure_reports", "cpu_throttled_usec")
        persisted = ("postgres_wal_bytes", "cdr_journal_bytes", "routing_journal_bytes")
        rollout.append({**row, "mode": mode, "health": health, "engine_units": split,
                        "health_checkpoint_bytes": health_bytes, "api_cli_samples": len(q["active_samples"]),
                        **{key: result[key] for key in (*numeric, *persisted)}})
    series["rodadas"] = rollout
    series["sequencia"] = list(SEQUENCE)
    fields = ("cpu_usage_usec", "peak_memory_bytes", "postgres_wal_bytes",
              "cdr_journal_bytes", "routing_journal_bytes", "health_checkpoint_bytes", "api_cli_samples")
    series["medias"] = {mode: {key: mean(row[key] for row in rollout if row["mode"] == mode)
                              for key in fields} for mode in dict.fromkeys(SEQUENCE)}
    return series


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("benchmark", type=Path)
    args = cli.parse_args()
    print(json.dumps(summarize(args.benchmark), indent=2))
