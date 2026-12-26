#!/usr/bin/env python3
"""Concilia o RTP PCMA do Bridge com as amostras finitas de cada origem."""

import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from audit_veth_bridge import capture, read_json
from audit_virtio_bridge import ng_dialogues
from audit_virtio_delete_drain import audit_captures
from media import FRAME_SAMPLES_PCM, prepare_fixtures
from virtio_bridge_host import DRAIN_PROFILES, recorded_load


ORIGINS = {"forward": "uac", "reverse": "uas"}


def source_inventory(directory, source_hashes, seconds):
    expected_bytes = round(seconds * 50) * FRAME_SAMPLES_PCM
    if expected_bytes <= 0:
        raise ValueError("duração insuficiente para inventário PCMA")
    frames = {}
    artifacts = {}
    for label, role in ORIGINS.items():
        filename = f"{role}.alaw"
        path = directory / filename
        if path.stat().st_size != expected_bytes:
            raise ValueError(f"fixture PCMA divergente para {role}")
        data = path.read_bytes()
        digest = sha256(data).hexdigest()
        if len(data) != expected_bytes or digest != source_hashes[filename]:
            raise ValueError(f"fixture PCMA divergente para {role}")
        frames[label] = tuple(data[offset:offset + FRAME_SAMPLES_PCM]
                              for offset in range(0, len(data), FRAME_SAMPLES_PCM))
        artifacts[label] = {"origin": role, "bytes": len(data), "sha256": digest}
    return frames, artifacts


def read_veth_sources(root):
    bridge = root / "bridge"
    result = read_json(bridge / "result.json")
    schedule = result["schedule"]
    calls = schedule["total_calls"]
    mode = result["parameters"]["mode_spec"]
    if (result["mode"] != "bridge" or schedule["rtp_quiet_ms"] <= 0
            or (mode["uac_codec"], mode["uas_codec"]) != ("PCMA", "PCMA")):
        raise ValueError("controle veth sem perfil Bridge PCMA finito com drenagem")
    if type(calls) is not int or calls <= 0:
        raise ValueError("plano Bridge veth sem contagem positiva de diálogos")
    hashes = {f"{role}.alaw": result["fixtures"][role]["sha256"] for role in ORIGINS.values()}
    return bridge, hashes, calls, schedule["call_duration_s"], result["hashes_inputs"]["rtpengine"]


def audit(root, layout):
    if layout == "veth":
        directory, hashes, calls, seconds, engine_hash = read_veth_sources(root)
        frames, artifacts = source_inventory(directory, hashes, seconds)
        side = "sbc"
    else:
        profile, load = recorded_load(root)
        if profile not in DRAIN_PROFILES:
            raise ValueError("controle VirtIO sem perfil PCMA finito com drenagem")
        calls, seconds = load.expected_calls, load.call_seconds
        hashes = read_json(root / "bridge-inputs.json")["sha256"]
        engine_hash = hashes["rtpengine"]
        with TemporaryDirectory(prefix="luminor-pcma-origin-") as temporary:
            directory = Path(temporary)
            prepare_fixtures(directory, "PCMA", "PCMA", seconds)
            frames, artifacts = source_inventory(directory, hashes, seconds)
        side = "host"
    ng, _, ng_count = capture(root, "ng")
    wire, _, captured = capture(root, side)
    cycles = ng_dialogues(ng, expected_records=ng_count)
    report = audit_captures(wire, captured, cycles, calls, seconds, source_frames=frames)
    report.update(layout=layout, rtpengine_sha256=engine_hash, fixtures=artifacts,
                  fixture_provenance="archived" if layout == "veth" else "regenerated_and_hash_verified")
    report["pcap_sha256"] = {}
    for path in (wire, ng):
        with path.open("rb") as stream:
            report["pcap_sha256"][path.name] = file_digest(stream, "sha256").hexdigest()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("layout", choices=("veth", "virtio"))
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    try:
        report = audit(args.evidence, args.layout)
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(report["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
