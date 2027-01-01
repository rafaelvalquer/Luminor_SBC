"""Reexecuta os gates de voz antes e depois da reoferta e testa uma troca de conteúdo."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    sys.path[:0] = [str(args.checkout / "research/performance-lab-v3/multi-instance"),
                    str(args.checkout / "benchmarks/capacity-cps10/generator")]
    from bridge_capture import parse_rows
    from bridge_rc2 import verify_speech_reoffer

    subprocess.run(["sha256sum", "--check", "--strict", "--status", "reports.sha256"],
                   cwd=args.archive, check=True)
    fixture = args.archive / "fixture"
    fields = ("frame.time_epoch", "ip.src", "ip.dst", "udp.srcport", "udp.dstport", "udp.payload")
    summary = {}
    for name in ("1x4-reference", "1x4-optimized", "2x2-reference", "2x2-optimized"):
        directory = args.archive / name
        result_path = directory / "result.json"
        result = read(result_path)
        pcap = directory / "bridge.pcap"
        evidence_path = directory / "rc2-media-live.json"
        if (result["status"] != "PASS" or result["teardown"] != "namespace_empty"
                or any(digest(path) != result["hashes"][str(path)] for path in (pcap, evidence_path))):
            raise ValueError(f"Arquivo ou veredito divergente em {name}")
        datagrams = subprocess.check_output(["tshark", "-n", "-r", str(pcap), "-Y", "ip && udp",
            "-T", "fields", "-E", "occurrence=f", *(item for field in fields for item in ("-e", field))],
            text=True, stderr=subprocess.DEVNULL)
        packets = parse_rows(datagrams)
        evidence = read(evidence_path)
        def verify(source):
            return verify_speech_reoffer(packets, result["calls"], evidence, result["capture_tail_at"], source)
        replay = verify(fixture)
        if replay != result["rc2"]["media"]["speech_verification"] or replay["status"] != "PASS":
            raise ValueError(f"Replay pós-reoferta divergente em {name}")
        phases = [{"name": phase["name"], "directions": len(phase["flows"]),
                   "packets": sum(row["rtp_packets"] for row in phase["flows"])} for phase in replay["phases"]]
        if any(phase["directions"] != 8 or phase["packets"] != 3552 for phase in phases):
            raise ValueError(f"Cobertura de RTP incompleta em {name}")
        summary[name] = {"result_sha256": digest(result_path), "pcap_sha256": digest(pcap), "phases": phases}

    with TemporaryDirectory() as temp:
        swapped = Path(temp) / "fixture"
        shutil.copytree(fixture, swapped)
        manifest = swapped / "speech-matrix.json"
        data = read(manifest)
        a, b = (data["tracks"][i]["rx_phases"] for i in (0, 2))
        a[1], b[1] = b[1], a[1]
        manifest.write_text(json.dumps(data), encoding="utf8")
        result = verify(swapped)
        failed = [[(flow["lane"], flow["codec"]) for flow in phase["flows"]
                   if not flow["rx_matches_continuous_reference"]] for phase in result["phases"]]
        if result["status"] != "FAIL" or failed[0] or set(failed[1]) != {(0, "PCMA"), (1, "PCMA")}:
            raise ValueError("O replay não rejeitou a troca esperada na fase pós-reoferta")
    print(json.dumps({
        "status": "PASS_FUNCTIONAL_SPEECH_ISOLATION_AFTER_REOFFER",
        "capacity_eligible": False, "tonal_gate_evaluated": False,
        "fixture_sha256": digest(fixture / "speech-matrix.json"),
        "run_manifest_sha256": digest(args.archive / "reports.sha256"),
        "negative_control": "expected_audio_swapped_between_two_calls_only_after_reoffer_rejected",
        "arms": summary,
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
