"""Reproduz os deltas do P3.2 a partir das evidências conservadas pelo guest."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lab"))
from rtpengine_ng import summarize_session
from verify_additional_media import CHECK_FRAMES, INSTANCES, Call, relay_endpoints
from verify_hybrid_reoffer import CALL_ID, CODEC, TAGS, require_kernel, require_userspace


def verify_manifest(root):
    verified = set()
    for line in (root / "manifest.sha256").read_text(encoding="utf-8").splitlines():
        entry = re.fullmatch(r"([0-9a-f]{64})  \./(.+)", line)
        if not entry:
            raise ValueError("linha de manifesto inválida")
        digest, name = entry.groups()
        path = root / name
        if (not path.is_relative_to(root) or path.relative_to(root).as_posix() != name
                or path.resolve(strict=True) != path or not path.is_file() or name in verified):
            raise ValueError(f"entrada de manifesto inválida: {name}")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"SHA-256 divergente: {name}")
        verified.add(name)
    return verified


def audit(directory):
    root = directory.resolve(strict=True)
    verified = verify_manifest(root)

    def read(name):
        if name not in verified:
            raise ValueError(f"evidência ausente no manifesto: {name}")
        return (root / name).read_text(encoding="utf-8")

    if (read("status").strip() != "PASS" or read("guest/status").strip() != "PASS"
            or read("qemu.exit").strip() != "0"
            or "LUMINOR_KERNEL_PROOF=PASS" not in read("serial.log").splitlines()
            or read("guest/rules-before.txt") != read("guest/rules-after.txt")):
        raise ValueError("veredito do guest, console ou regras de rede divergentes")

    def evidence(name):
        return json.loads(read(f"guest/hybrid-reoffer/{name}"))

    def call(version):
        sdp = evidence(f"sdp-{version}.json")
        instance = INSTANCES[0]
        endpoints = tuple(relay_endpoints(sdp[key], CODEC, instance) for key in ("answer", "offer"))
        return Call(instance, CALL_ID, (), endpoints, ())

    generations = set()

    def snapshot(phase, session):
        table = read(f"guest/hybrid-reoffer/{phase}.table.txt")
        ng = evidence(f"{phase}.ng.json")
        if ng["tags"].keys() != set(TAGS.values()):
            raise ValueError(f"{phase}: tags NG divergentes")
        generations.add((ng["created"], ng["created_us"]))
        streams = [s for s in summarize_session(ng, CALL_ID)["streams"] if s["rtp"] is True]
        by_port = {s["local_port"]: s for s in streams}
        expected_ports = {pair[0][1] for pair in session.endpoints}
        if len(streams) != 2 or by_port.keys() != expected_ports or any(s["errors"] != 0 for s in streams):
            raise ValueError(f"{phase}: evidência RTP por perna inválida")
        return table, by_port

    first, second = call(1), call(2)
    before = require_kernel(first, snapshot("kernel-ready", first), snapshot("kernel-stable", first), CHECK_FRAMES)
    elapsed = evidence("learning-window.json")["seconds_from_reoffer_start"]
    counts = [
        evidence(f"learning-{bound}.statistics.json")["statistics"]["totalstatistics"]["relayedpackets_user"]
        for bound in ("start", "end")
    ]
    delta = counts[1] - counts[0]
    require_userspace(snapshot("learning-start", second), snapshot("learning-end", second),
                      CHECK_FRAMES, elapsed, delta)
    after = require_kernel(second, snapshot("reoffload-ready", second),
                           snapshot("reoffload-stable", second), CHECK_FRAMES)
    if len(generations) != 1:
        raise ValueError("geração NG mudou durante a reoferta")

    expected = json.loads(json.dumps({
        "status": "PASS", "call_id": CALL_ID, "codec": CODEC.name,
        "kernel_before": before, "kernel_after": after,
        "userspace_packets_total": delta, "learning_elapsed_s": elapsed,
        "remaining_sessions": 0, "remaining_kernel_flows": 0,
    }))
    result = evidence("result.json")
    if any(result[key] != value for key, value in expected.items()):
        raise ValueError("resumo P3.2 diverge da evidência conservada")
    return {
        "scope": "replay_offline_dos_contadores_p3_2",
        "files_verified": len(verified), "generation_ng": next(iter(generations)),
        "kernel_before": before, "userspace_packets_total": delta, "kernel_after": after,
        "learning_elapsed_s": elapsed,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    try:
        result = audit(args.run)
    except (OSError, ValueError, KeyError, RuntimeError, TypeError) as exc:
        parser.exit(1, f"Evidência P3.2 recusada: {exc}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
