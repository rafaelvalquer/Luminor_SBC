"""Confere o conteúdo de voz RC.2 nos quatro PCAPs do canário."""
import argparse
from collections import defaultdict
from hashlib import file_digest
import json
from pathlib import Path
import subprocess
import sys


LIBRARIES = {
    "reference": "d710246a5350d00055d171c01b7446c2151b074d24f85cb87d0082fa3de08d8d",
    "optimized": "0e681d9805e787a8976a9b655225dad75c410800b07ee747fdb1ef0e9db4b33b",
}


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("canary_checkout", type=Path)
    parser.add_argument("voice_archive", type=Path)
    parser.add_argument("encoder_reports", type=Path)
    parser.add_argument("g729_fixture", type=Path)
    parser.add_argument("reference_library", type=Path)
    parser.add_argument("optimized_library", type=Path)
    args = parser.parse_args()
    sys.path[:0] = [
        str(args.canary_checkout / "research/performance-lab-v3/multi-instance"),
        str(args.canary_checkout / "benchmarks/capacity-cps10/generator"),
    ]
    from bridge_capture import parse_rows
    from bridge_rc2 import verify_speech

    expected = {}
    for variant, library in zip(LIBRARIES, (args.reference_library, args.optimized_library), strict=True):
        if digest(library) != LIBRARIES[variant]:
            raise ValueError("Biblioteca RC.2 diferente da build do canário")
        helper = Path(__file__).with_name("audit-rc2-speech-pcma-offline.py")
        lib_hash, pcm_hash, alaw_hash = subprocess.check_output(
            [sys.executable, "-B", str(helper), str(library), str(args.g729_fixture)], text=True).split()
        enc = read(args.encoder_reports / f"{variant}.json")
        if lib_hash != LIBRARIES[variant] or enc["library_sha256"] != lib_hash or enc["g729_frames"] != 888:
            raise ValueError("Controle offline do encoder divergente")
        expected[variant] = {"PCMA": alaw_hash, "G729": enc["g729_sha256"], "native_pcm_from_g729": pcm_hash}

    if expected["reference"] != expected["optimized"]:
        raise ValueError("Controles offline Reference e Optimized divergem")
    archives = {}
    pcm = defaultdict(set)
    count = defaultdict(int)
    manifest_path = args.voice_archive / "reports.sha256"
    manifest = dict(reversed(line.split("  ", 1)) for line in manifest_path.read_text().splitlines())
    fields = ("frame.time_epoch", "ip.src", "ip.dst", "udp.srcport", "udp.dstport", "udp.payload")
    for arm in ("1x4", "2x2"):
        for variant in LIBRARIES:
            name = f"{arm}-{variant}"
            d = args.voice_archive / name
            result_path = d / "result.json"
            result = read(result_path)
            if (digest(result_path) != manifest[f"./{name}/result.json"] or result["status"] != "PASS"
                    or result["arm"] != arm or result["rc2"]["variant"] != variant
                    or result["teardown"] != "namespace_empty"):
                raise ValueError(f"Resultado ou manifesto inválido: {name}")
            for artifact in ("bridge.pcap", "rc2-media-live.json", "rc2-runtime.json"):
                path = d / artifact
                if digest(path) != result["hashes"][str(path)]:
                    raise ValueError(f"Arquivo fora do manifesto de execução: {name}/{artifact}")
            mappings = result["rc2"]["loaded_runtime"]
            if len(mappings) != int(arm[0]) or any(row["lib_sha256"] != LIBRARIES[variant] for row in mappings.values()):
                raise ValueError("Biblioteca carregada ou topologia inesperada")
            pcap = d / "bridge.pcap"
            datagrams = subprocess.check_output(
                ["tshark", "-n", "-r", str(pcap), "-Y", "ip && udp", "-T", "fields",
                 "-E", "occurrence=f", *(x for field in fields for x in ("-e", field))],
                text=True, stderr=subprocess.DEVNULL)
            replay = verify_speech(parse_rows(datagrams), result["calls"], read(d / "rc2-media-live.json"),
                                   result["capture_tail_at"])
            if replay != result["rc2"]["media"]["speech_verification"]:
                raise ValueError(f"Replay de mídia diverge da execução original: {name}")
            flows = replay["phases"][0]["flows"]
            if len(flows) != 8 or {(flow["lane"], flow["codec"]) for flow in flows} != {
                (lane, codec) for lane in range(4) for codec in ("PCMA", "G729")
            }:
                raise ValueError("Falta uma direção na validação de voz")
            for flow in flows:
                codec = flow["codec"]
                rx = flow["rx_voice"]
                if rx["payload_sha256"] != expected[variant][codec] or rx["rtp_packets"] != 444:
                    raise ValueError(f"Egresso não corresponde à conversão offline: {name}/{codec}")
                pcm[codec].add(rx["pcm_sha256"])
                count[codec] += 1
            archives[name] = {"result_sha256": digest(result_path), "capture_sha256": digest(pcap),
                              "instances": len(mappings), "library_sha256": LIBRARIES[variant]}
    if any(len(values) != 1 for values in pcm.values()) or any(n != 16 for n in count.values()):
        raise ValueError("PCM ou cobertura divergente entre os braços")
    print(json.dumps({
        "status": "PASS_CONTENT_EQUIVALENCE_ON_SYNTHETIC_VOICE",
        "capacity_eligible": False,
        "tonal_gate_evaluated": False,
        "payload_isolation_evaluated": False,
        "voice_manifest_sha256": digest(manifest_path),
        "arms": archives,
        "directions_by_egress_codec": dict(count),
        "egress_sha256_by_codec": {key: expected["reference"][key] for key in ("PCMA", "G729")},
        "decoded_pcm_sha256_by_codec": {key: next(iter(values)) for key, values in pcm.items()},
        "native_g729_decode_pcm_sha256": expected["reference"]["native_pcm_from_g729"],
        "rtp_packets_per_direction": 444,
        "notes": "A mesma fala foi usada nas quatro chamadas. Equivalência de saída não demonstra isolamento entre chamadas, qualidade subjetiva ou capacidade.",
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
