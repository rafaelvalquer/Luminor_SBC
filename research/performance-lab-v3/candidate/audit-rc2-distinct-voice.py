"""Verifica o isolamento de conteúdo da matriz de voz RC.2 em capturas arquivadas."""
import copy
from hashlib import file_digest
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


checkout, root = map(Path, sys.argv[1:])
sys.path[:0] = [str(checkout / "research/performance-lab-v3/multi-instance"),
                str(checkout / "benchmarks/capacity-cps10/generator")]
from bridge_capture import parse_rows
from bridge_rc2 import speech_tracks, verify_speech

fixture = root / "fixture"
ledger = root / "reports.sha256"
subprocess.run(["sha256sum", "--check", "--strict", "--status", ledger.name], cwd=root, check=True)
fields = ("frame.time_epoch", "ip.src", "ip.dst", "udp.srcport", "udp.dstport", "udp.payload")
reports = {}
for arm in ("1x4", "2x2"):
    for variant in ("reference", "optimized"):
        d = root / f"{arm}-{variant}"
        raw = read(d / "result.json")
        capture = d / "bridge.pcap"
        if raw["hashes"][str(capture)] != digest(capture) or raw["status"] != "PASS" or raw["teardown"] != "namespace_empty":
            raise ValueError("Captura fora do manifesto de execução")
        datagrams = subprocess.check_output(["tshark", "-n", "-r", str(capture), "-Y", "ip && udp",
            "-T", "fields", "-E", "occurrence=f", *(part for field in fields for part in ("-e",field))],
            text=True, stderr=subprocess.DEVNULL)
        packets = parse_rows(datagrams)
        evidence = read(d / "rc2-media-live.json")
        observed = verify_speech(packets, raw["calls"], evidence, raw["capture_tail_at"], fixture)
        if observed != raw["rc2"]["media"]["speech_verification"] or not observed["payload_isolation_evaluated"]:
            raise ValueError(f"Evidência de isolamento divergente: {d.name}")
        rows = observed["phases"][0]["flows"]
        if len(rows) != 8:
            raise ValueError("Matriz não cobre todas as duas pernas das quatro chamadas")
        reports[d.name] = {
            "result_sha256": digest(d / "result.json"), "pcap_sha256": digest(capture),
            "verified_directions": len(rows), "egress_packets": sum(row["rx_voice"]["rtp_packets"] for row in rows),
            "per_lane_output_sha256": {f'{row["lane"]}/{row["codec"]}': row["rx_voice"]["payload_sha256"] for row in rows},
        }

with TemporaryDirectory() as temporary:
    changed = Path(temporary)
    manifest_path = changed / "speech-matrix.json"
    matrix = read(fixture / manifest_path.name)
    duplicate = copy.deepcopy(matrix)
    duplicate["tracks"][2]["rx_sha256"] = duplicate["tracks"][0]["rx_sha256"]
    manifest_path.write_text(json.dumps(duplicate))
    try:
        speech_tracks(changed)
    except ValueError as error:
        if "repete conteúdo" not in str(error):
            raise
    else:
        raise AssertionError("Duplicação de identidade de conteúdo foi aceita")
    first, second = matrix["tracks"][0], matrix["tracks"][2]
    first["rx_sha256"], second["rx_sha256"] = second["rx_sha256"], first["rx_sha256"]
    manifest_path.write_text(json.dumps(matrix))
    try:
        verify_speech(packets, raw["calls"], evidence, raw["capture_tail_at"], changed)
    except ValueError as error:
        if "egresso RC.2 não corresponde" not in str(error):
            raise
    else:
        raise AssertionError("A troca de áudio entre diálogos foi aceita")

print(json.dumps({
    "scope": "RC.2 1×4 e 2×2, voz sintética diferente em cada chamada",
    "status": "PASS_FUNCTIONAL_CONTENT_ISOLATION",
    "capacity_eligible": False,
    "tonal_gate_evaluated": False,
    "subjective_fidelity_evaluated": False,
    "voice_matrix_sha256": digest(fixture / "speech-matrix.json"),
    "run_manifest_sha256": digest(ledger),
    "arms": reports,
    "negative_controls": {"duplicate_expected_digest": "rejected", "swapped_lane_expected_output": "rejected"},
}, ensure_ascii=False, indent=2))
