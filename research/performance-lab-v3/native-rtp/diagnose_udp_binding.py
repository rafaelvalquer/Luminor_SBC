#!/usr/bin/env python3
"""Classifica divergências da sonda UDP a partir dos artefatos locais selados."""

import argparse
from collections import Counter, defaultdict
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sys


# A auditoria estrita continua sendo feita pelo auditor original. O limite só
# controla o custo da classificação adicional de grupos com identidades repetidas.
MAX_DIAGNOSTIC_VERTICES = 64
PAIRING_FAILURE = "PCAP e buffer divergem no interior da janela útil"


def load_auditor(path):
    spec = spec_from_file_location("audit_p4_udp_stage", path)
    if spec is None or spec.loader is None:
        raise ValueError("Módulo de auditoria UDP P4 inválido.")
    sys.path.insert(0, str(path.parent))
    auditor = module_from_spec(spec)
    sys.modules[spec.name] = auditor
    spec.loader.exec_module(auditor)
    return auditor


def covers_interior(wire_inner, event_inner, edges):
    """Testa se um matching cobre todos os vértices interiores das duas pernas."""
    n, m = len(wire_inner), len(event_inner)
    # Cópias auxiliares absorvem somente observações externas sem par. Um
    # matching perfeito nesse grafo equivale a cobrir os vértices obrigatórios.
    graph = [row + ([] if inner else [m + i]) for i, (row, inner) in enumerate(zip(edges, wire_inner))]
    graph += [
        ([] if inner else [j]) + list(range(m, m + n))
        for j, inner in enumerate(event_inner)
    ]
    owner = [None] * (n + m)

    def assign(left, seen):
        for right in graph[left]:
            if right in seen:
                continue
            seen.add(right)
            if owner[right] is None or assign(owner[right], seen):
                owner[right] = left
                return True
        return False

    return all(assign(left, set()) for left in range(len(graph)))


def divergence(auditor, stage, wires, events, inside):
    wire_inner = [inside(row.realtime_ns) for row in wires]
    event_inner = [inside(row.realtime_ns) for row in events]
    if not events:
        return "identidade_somente_pcap"
    if not wires:
        return "identidade_somente_sonda"
    if sum(wire_inner) > len(events):
        return "multiplicidade_insuficiente_sonda"
    if sum(event_inner) > len(wires):
        return "multiplicidade_insuficiente_pcap"
    if len(wires) + len(events) > MAX_DIAGNOSTIC_VERTICES:
        return "multiplicidade_indeterminada"

    edge_candidates = [
        [
            j for j, event in enumerate(events)
            if (wire_inner[i] and event_inner[j])
            or abs(wire.realtime_ns - event.realtime_ns) <= auditor.EDGE_PAIR_LIMIT_NS
        ]
        for i, wire in enumerate(wires)
    ]
    if not covers_interior(wire_inner, event_inner, edge_candidates):
        return "guarda_de_borda"
    temporal_candidates = [
        [j for j in peers if auditor.compatible(stage, wires[i], events[j])]
        for i, peers in enumerate(edge_candidates)
    ]
    if not covers_interior(wire_inner, event_inner, temporal_candidates):
        return "incompatibilidade_temporal"
    # O auditor estrito exige um pareamento que preserve a ordem. Um
    # pareamento integral existe com as mesmas arestas, mas apenas sem esse requisito.
    return "ordem_relativa"


def classify_groups(auditor, wires, events, bounds):
    def inside(stamp):
        return bounds[0] + auditor.EDGE_NS <= stamp < bounds[1] - auditor.EDGE_NS

    stages = {
        stage: {"totals": Counter(), "failures": defaultdict(Counter)}
        for stage in ("recv", "send")
    }
    for key in wires.keys() | events.keys():
        stage = key[0]
        left = sorted(wires.get(key, ()), key=lambda row: (row.realtime_ns, row.record))
        right = sorted(events.get(key, ()), key=lambda row: (row.realtime_ns, row.after_ns))
        counts = {
            "groups": 1, "pcap_total": len(left), "probe_total": len(right),
            "pcap_interior": sum(inside(row.realtime_ns) for row in left),
            "probe_interior": sum(inside(row.realtime_ns) for row in right),
        }
        totals = stages[stage]["totals"]
        totals.update(counts)
        if (len(left) + 1) * (len(right) + 1) > auditor.MAX_PAIRING_CELLS:
            reason = "limite_do_auditor_estrito"
        else:
            try:
                pairs, _, _ = auditor.pair_group(stage, left, right, inside)
            except ValueError as exc:
                if str(exc) != PAIRING_FAILURE:
                    raise
                reason = divergence(auditor, stage, left, right, inside)
            else:
                totals["strict_interior_pairs"] += sum(relevant for _, _, relevant in pairs)
                continue
        stages[stage]["failures"][reason].update(counts)
    return stages


def diagnose(auditor, directory):
    result, arm, ports, peers = auditor.manifest(directory)
    pcap, capture_log, bounds = auditor.capture_manifest(directory, result)
    events_path = directory / arm["events_file"]
    events_hash = auditor.digest(events_path)
    if events_hash != arm["events_sha256"]:
        raise ValueError("SHA-256 do buffer UDP diverge do manifesto.")
    events, buffer, offsets, tids, clock = auditor.event_observations(events_path, arm, ports)
    if offsets[1] - offsets[0] > auditor.WALL_TOLERANCE_NS:
        raise ValueError("Offset entre relógios varia além do limite da sonda.")
    if not clock[0] + offsets[1] <= bounds[0] < bounds[1] <= clock[1] + offsets[0]:
        raise ValueError("O envelope da sonda não cobre a janela útil do PCAP.")
    meta_path = directory / "bridge-sched-meta.json"
    auditor.trace_bindings(json.loads(meta_path.read_bytes()), arm, bounds, tids)
    wires, records = auditor.wire_observations(pcap, capture_log, ports, peers)
    stages = classify_groups(auditor, wires, events, bounds)
    return {
        "scope": "udp_p4_binding_diagnostic",
        "capacity_eligible": False,
        "does_not_replace_strict_audit": True,
        "ng_port": arm["ng_port"],
        "pcap_records": records,
        "probe_buffer": buffer,
        "wall_clock_offset_span_ns": offsets[1] - offsets[0],
        "edge_margin_ns": auditor.EDGE_NS,
        "edge_pair_limit_ns": auditor.EDGE_PAIR_LIMIT_NS,
        "wall_tolerance_ns": auditor.WALL_TOLERANCE_NS,
        "stages": stages,
        "inputs_sha256": {
            "result.json": auditor.digest(directory / "result.json"),
            "manifest.sha256": auditor.digest(directory / "manifest.sha256"),
            pcap.name: result["rtp_samples"][0]["capture_file"]["sha256"],
            capture_log.name: auditor.digest(capture_log),
            events_path.name: events_hash,
            meta_path.name: auditor.digest(meta_path),
            "audit_p4_udp_stage.py": auditor.digest(Path(auditor.__file__)),
            "diagnose_udp_binding.py": auditor.digest(Path(__file__)),
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--auditor", type=Path, required=True,
                        help="caminho do audit_p4_udp_stage.py na revisão arquivada da rodada")
    args = parser.parse_args()
    try:
        auditor = load_auditor(args.auditor.resolve(strict=True))
        report = diagnose(auditor, args.directory)
    except (OSError, TypeError, ValueError, KeyError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
