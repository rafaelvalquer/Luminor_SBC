"""Compara o gate tonal RC.2 de um e dois daemons em capturas existentes."""
import argparse
from collections import defaultdict
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from unittest.mock import patch


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def replay(directory, rc2, capture_api, verify_lifecycle):
    files = ("bridge.pcap", "ng.json", "rc2-media-live.json", "rc2-runtime.json", "tcpdump.log")
    hashes = {name: digest(directory / name) for name in files}
    drops = re.findall(r"^(\d+) packets dropped by kernel$", (directory / "tcpdump.log").read_text(), re.M)
    if drops != ["0"]:
        raise ValueError("Captura sem prova de zero descartes")
    fields = ("frame.time_epoch", "ip.src", "ip.dst", "udp.srcport", "udp.dstport", "udp.payload")
    rows = subprocess.check_output(["tshark", "-n", "-r", str(directory / "bridge.pcap"), "-Y", "ip && udp",
        "-T", "fields", "-E", "occurrence=f", *(part for field in fields for part in ("-e", field))],
        text=True, stderr=subprocess.DEVNULL)
    packets = capture_api.parse_rows(rows)
    marker, = (packet for packet in packets if packet.src == packet.dst == "127.0.0.1"
               and packet.sport == packet.dport and re.fullmatch(rb"luminor-p4-capture-tail:[0-9a-f]{32}", packet.data))
    tail = capture_api.verify_capture_tail(packets, marker.sport, marker.data)
    ng = read(directory / "ng.json")
    if any(ng["drained"].values()):
        raise ValueError("Inventário NG não drenou")
    lifecycle = verify_lifecycle(packets, ng["lifecycle"], tail, transcode=True)
    evidence = read(directory / "rc2-media-live.json")
    if evidence["stimulus_version"] != rc2.STIMULUS_VERSION:
        raise ValueError("A comparação exige o mesmo estímulo tonal contínuo")
    rc2.verify_phase_plan(evidence["phases"], lifecycle, tail)
    auditor = rc2.media_auditor()
    tracks = defaultdict(list)
    fingerprints = []
    for phase, flows in rc2.verified_transport(packets, lifecycle, evidence["phases"], tail, rc2.FRAMES):
        for flow, tx, rx in flows:
            if not tx:
                continue
            lane, side = flow["lane"], flow["side"]
            codec = rc2.CODECS[side]
            for direction, datagrams, origin in (("tx_tone", tx, side), ("rx_tone", rx, 1-side)):
                frequency = rc2.FREQUENCIES[2*lane + origin]
                frames = rc2.verify_rtp_frames(auditor, datagrams, codec)
                payload_hash = sha256(b"".join(data for _, data in frames)).hexdigest()
                fingerprints.append((phase["name"], lane, side, direction, codec, frequency, payload_hash))
                tracks[lane, side, direction, codec, frequency].append(({"phase": phase["name"]}, direction, frames))

    original = rc2.verify_tone
    faults = []
    checks = 0
    for (lane, side, direction, codec, frequency), segments in tracks.items():
        phases = iter(segment[0]["phase"] for segment in segments)

        def collect_tone(*args, **kwargs):
            nonlocal checks
            checks += 1
            phase = next(phases)
            try:
                return original(*args, **kwargs)
            except ValueError as error:
                faults.append({
                    "phase": phase, "lane": lane, "side": side, "direction": direction,
                    "codec": codec, "frequency_hz": frequency, "failure": str(error),
                })
                return {"diagnostic_tonal_gate": "FAIL"}

        with patch.object(rc2, "verify_tone", collect_tone):
            rc2.decode_track(auditor, codec, frequency, segments, continuous=True)

    return {
        "hashes": hashes,
        "packets": len(packets),
        "phases": len(evidence["phases"]),
        "tone_checks": checks,
        "tones_status": "FAIL" if faults else "PASS",
        "faults": sorted(faults, key=lambda row: tuple(row.values())),
        "payload_fingerprints": sorted(fingerprints),
        "fixtures": evidence["fixtures"],
        "instances": len(read(directory / "rc2-runtime.json")),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("one_reference", type=Path)
    parser.add_argument("one_optimized", type=Path)
    parser.add_argument("two_reference", type=Path)
    parser.add_argument("two_optimized", type=Path)
    args = parser.parse_args()
    sys.path[:0] = [
        str(args.checkout / "research/performance-lab-v3/multi-instance"),
        str(args.checkout / "benchmarks/capacity-cps10/generator"),
    ]
    import bridge_rc2 as rc2
    import bridge_capture as capture_api
    from bridge_lifecycle_wire import verify_lifecycle

    inputs = {
        "1x4_reference": args.one_reference, "1x4_optimized": args.one_optimized,
        "2x2_reference": args.two_reference, "2x2_optimized": args.two_optimized,
    }
    reports = {name: replay(path, rc2, capture_api, verify_lifecycle) for name, path in inputs.items()}
    first = reports["2x2_reference"]
    same_fixtures = all(row["fixtures"] == first["fixtures"] for row in reports.values())
    same_payload = all(row["payload_fingerprints"] == first["payload_fingerprints"] for row in reports.values())
    same_faults = all(row["faults"] == first["faults"] for row in reports.values())
    summaries = {name: {key: value for key, value in row.items()
                         if key not in ("fixtures", "payload_fingerprints")} for name, row in reports.items()}
    print(json.dumps({"scope": "RC.2 diagnóstico tonal com o mesmo estímulo, 1x4 e 2x2",
                      "capacity_eligible": False, "fixture_equal": same_fixtures,
                      "all_transport_payload_sha256_equal": same_payload,
                      "failure_signature_equal": same_faults, "arms": summaries}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
