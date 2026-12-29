"""Reproduz a distribuição da cauda RTP a partir dos recortes privados P4."""
import argparse
import json
from pathlib import Path

from audit_codec_audio import verified_capture, verify_flow_bindings
from run import digest
from transcode_tail import FRAME_MS, TAIL_MS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="diretório bridge da rodada")
    parser.add_argument("result_sha256", help="SHA-256 do resultado validado pelo comparador")
    args = parser.parse_args()
    result_path = args.run / "result.json"
    if digest(result_path) != args.result_sha256:
        parser.error("hash de result.json divergente")
    result = json.loads(result_path.read_bytes())
    samples = result["rtp_samples"]
    if result["classification"] != "PASS" or result["mode"] not in ("standard", "luminor") or len(samples) != 3:
        parser.error("informe uma rodada de transcoding aprovada com três recortes")
    sessions = result["p4"]["wire"]["media_sessions"]
    rows = []
    for sample in samples:
        path = verified_capture(args.run, sample)
        binding = verify_flow_bindings(path, sessions, payload_type=8, peer_payload_type=18,
                                       window=tuple(sample["payload_window_epoch"]), inspect_tail=True)
        rows.append({"pcap_sha256": sample["capture_file"]["sha256"],
                     "p99_ms": binding["delay_p99_ms"], **binding["tail"]})
    print(json.dumps({"mode": result["mode"], "result_sha256": args.result_sha256,
                      "bin_ms": FRAME_MS, "diagnostic_tail_ms": TAIL_MS, "samples": rows}, indent=2))


if __name__ == "__main__":
    main()
