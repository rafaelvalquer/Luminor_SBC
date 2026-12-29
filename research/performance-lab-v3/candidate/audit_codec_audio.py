#!/usr/bin/env python3
"""Confere os tons das fixtures na mídia transcodificada capturada."""

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
from runpy import run_path
import struct
import subprocess
import sys

from run import REPO, digest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "regression-tests"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "multi-instance"))
from audit_pcma_payload import FORMATS, rtp_frame
from capacity_media import verify_flow_bindings
from media import DECODE
from rtp_analysis import _ipv4_udp, _iter_pcap
from scenarios import SBC_IP

TONE_FRACTION = run_path(str(REPO / "lab/sipp/check-pcma-tones.py"))["tone_fraction"]
WINDOW = 1600
MAX_STREAMS = 8


def longest_contiguous(packets):
    best, current = [], []
    previous = None
    for key, payload in packets:
        seq, stamp, _ = key
        if previous and ((seq - previous[0]) % 65536, (stamp - previous[1]) % (1 << 32)) != (1, 160):
            if len(current) > len(best):
                best = current
            current = []
        current.append(payload)
        previous = key
    return max(best, current, key=len)


def decode(codec, data):
    if codec in DECODE:
        return [DECODE[codec][code] for code in data]
    pcm = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "g729", "-i", "pipe:0", "-ac", "1", "-ar", "8000", "-f", "s16le", "pipe:1"],
        input=data, capture_output=True, check=True, timeout=5,
    ).stdout
    if len(pcm) != len(data) * 16:
        raise ValueError("duração do PCM decodificado diverge dos quadros G.729")
    return [sample for (sample,) in struct.iter_unpack("<h", pcm)]


def tones(samples, frequency):
    passed = 0
    windows = len(samples) // WINDOW
    for offset in range(0, windows * WINDOW, WINDOW):
        segment = samples[offset:offset + WINDOW]
        mean = sum(segment) / WINDOW
        centered = [sample - mean for sample in segment]
        energy = sum(sample * sample for sample in centered)
        passed += energy >= WINDOW * 100**2 and TONE_FRACTION(centered, frequency, energy) >= 0.8
    return windows, passed


def verified_capture(run, sample):
    metadata = sample["capture_file"]
    name = metadata["path"]
    if Path(name).name != name or sample["packet_cap_hit"] or sample["capture_log_dropped"] != "0 packets dropped by kernel":
        raise ValueError("amostra RTP incompleta")
    path = run / name
    if path.stat().st_size != metadata["bytes"] or digest(path) != metadata["sha256"]:
        raise ValueError("PCAP RTP divergente do resultado")
    return path


def audit_tones(path, peers, *, window=None):
    groups = {peer: defaultdict(list) for peer in peers}
    wrong_codec = dict.fromkeys(peers, 0)
    for at, raw, linktype in _iter_pcap(path, strict_records=True):
        if window is not None and not window[0] <= at < window[1]:
            continue
        packet = _ipv4_udp(raw, linktype)
        if packet is None:
            continue
        origin, target, src_port, dst_port, data, _ = packet
        if origin != SBC_IP or target not in peers or not 20000 <= dst_port <= 65535:
            continue
        codec, _ = peers[target]
        frame = rtp_frame(data, codec)
        if frame is None:
            if len(data) >= 12 and data[0] >> 6 == 2 and data[1] & 127 in {item[0] for item in FORMATS.values()}:
                wrong_codec[target] += 1
            continue
        key, payload = frame
        groups[target][(src_port, dst_port, key[2])].append((key, payload))

    rows = []
    for peer, (codec, frequency) in peers.items():
        eligible = [(flow, longest_contiguous(packets)) for flow, packets in sorted(groups[peer].items())]
        # Each captured G.729 stream starts a fresh decoder mid-dialog.
        # Retain its first window as a diagnostic, then score steady-state audio.
        preroll = WINDOW if codec == "G729" else 0
        minimum = (2 * WINDOW + preroll) // 160
        eligible = [(flow, frames) for flow, frames in eligible if len(frames) >= minimum]
        selected = min(MAX_STREAMS, len(eligible))
        streams = []
        for index in range(selected):
            flow, frames = eligible[index * len(eligible) // selected]
            pcm = decode(codec, b"".join(frames))
            windows, matched = tones(pcm[preroll:], frequency)
            streams.append({"flow": flow, "datagrams": len(frames), "windows": windows, "matched": matched,
                            "preroll_matched": tones(pcm[:preroll], frequency)[1] if preroll else None,
                            "pass": windows >= 2 and matched >= math.ceil(windows * 0.9)})
        rows.append({"destination": peer, "codec": codec, "frequency_hz": frequency, "seen": len(groups[peer]),
                     "eligible": len(eligible), "wrong_codec_datagrams": wrong_codec[peer], "tested": streams})
    return rows


def audit_sample(run, sample, peers):
    path = verified_capture(run, sample)
    return {"capture_sha256": sample["capture_file"]["sha256"], "directions": audit_tones(path, peers)}


def tone_peers(result):
    fixtures = result["fixtures"]
    peers = {}
    for shard in result["parameters"]["shards"]:
        for dest, source in (("uac", "uas"), ("uas", "uac")):
            peers[shard[f"{dest}_ip"]] = fixtures[dest]["codec"], fixtures[source]["frequency_hz"]
    return peers


def audit_transcoded_sample(run: Path, result: dict, sample: dict, sessions: list):
    """Verifica os dois sentidos na janela útil, com p99 pareado sem limiar novo."""
    fixtures = result["fixtures"]
    if (result["mode"] not in ("standard", "luminor")
            or (fixtures["uac"]["codec"], fixtures["uas"]["codec"]) != ("PCMA", "G729")):
        raise ValueError("a prova de áudio P4 exige UAC PCMA e UAS G729")
    if sample.get("available") is not True or sample.get("packet_cap_hit") is not False:
        raise ValueError("amostra RTP indisponível ou sem prova de limite de pacotes")
    window = tuple(sample.get("payload_window_epoch", ()))
    if (len(window) != 2 or not all(map(math.isfinite, window))
            or not sample["start_epoch"] <= window[0] < window[1] <= sample["end_epoch"]):
        raise ValueError("janela útil RTP sem guardas de captura comprovadas")
    path = verified_capture(run, sample)
    peers = tone_peers(result)
    shards = result["parameters"]["shards"]
    if not shards or len(peers) != 2 * len(shards):
        raise ValueError("peers de áudio ausentes ou compartilhados entre shards")
    minimum = math.ceil(result["parameters"]["target_calls"] * 0.9 / len(shards))
    if minimum < 1:
        raise ValueError("cobertura mínima de áudio inválida")
    bindings = verify_flow_bindings(path, sessions, payload_type=FORMATS["PCMA"][0],
                                    peer_payload_type=FORMATS["G729"][0], window=window)
    try:
        rows = audit_tones(path, peers, window=window)
    except subprocess.SubprocessError as exc:
        raise ValueError("falha ao decodificar o áudio G729 da captura") from exc
    coverage = bindings["matched_dialogues_by_peer"]
    complete = all(coverage.get(row["destination"], 0) >= minimum and row["eligible"] >= minimum
                   and not row["wrong_codec_datagrams"] and len(row["tested"]) >= min(MAX_STREAMS, minimum)
                   and all(test["pass"] for test in row["tested"]) for row in rows)
    return {
        "complete": complete, "delay_p99_ms": bindings["delay_p99_ms"],
        "capture_sha256": sample["capture_file"]["sha256"], "bindings": bindings, "directions": rows,
        "minimum_dialogues_per_peer": minimum, "g729_decoder_preroll_ms": 200,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--sample", type=int, choices=(1, 2, 3))
    args = parser.parse_args()
    result = json.loads((args.run / "result.json").read_bytes())
    if result["mode"] not in ("standard", "luminor") or result["classification"] != "PASS":
        parser.error("informe uma rodada Standard ou Luminor com captura aprovada")
    captures = result["rtp_samples"]
    if args.sample is not None:
        captures = captures[args.sample - 1:args.sample]
    if result.get("p4", {}).get("peer_codec") == "G729":
        sessions = result["p4"]["wire"]["media_sessions"]
        samples = [audit_transcoded_sample(args.run, result, sample, sessions) for sample in captures]
        complete = bool(samples) and all(sample["complete"] for sample in samples)
        print(json.dumps({"status": "PASS" if complete else "FAIL", "captures": samples}, indent=2))
        return int(not complete)
    peers = tone_peers(result)
    samples = [audit_sample(args.run, sample, peers) for sample in captures]
    if not samples:
        parser.error("rodada sem amostras RTP")
    passed = all(row["tested"] and not row["wrong_codec_datagrams"] and all(
        test["pass"] for test in row["tested"]) for sample in samples for row in sample["directions"])
    print(json.dumps({"status": "PASS_SAMPLED_STEADY_TONES" if passed else "REVISAR",
                      "g729_decoder_preroll_ms": 200,
                      "result_sha256": digest(args.run / "result.json"), "captures": samples}, indent=2))
    return int(not passed)


if __name__ == "__main__":
    raise SystemExit(main())
