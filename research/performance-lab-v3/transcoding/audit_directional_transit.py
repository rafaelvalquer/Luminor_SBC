"""Reconcile the eight archived directional RTP cohorts and measure SBC transit."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [
    str(ROOT / "benchmarks/capacity-cps10/generator"),
    str(Path(__file__).resolve().parents[1] / "regression-tests"),
]
from audit_pcma_payload import rtp_frame
from rtp_analysis import _ipv4_udp, _iter_pcap, _percentiles


UAC, SBC, UAS = "192.168.56.10", "192.168.56.20", "192.168.56.30"


def percentile_summary(values):
    return {key: round(value, 6) for key, value in _percentiles(values).items()
            if key in ("p50", "p95", "p99", "max")}


def audit_arm(folder, published):
    codec, direction, variant = (published[key] for key in ("codec", "direction", "variant"))
    pilot_bytes = (folder / "piloto.json").read_bytes()
    pilot = json.loads(pilot_bytes)
    capture = folder / "call.pcap"
    capture_digest = sha256(capture.read_bytes()).hexdigest()
    if (capture_digest != pilot["pcap_sha256"] or capture_digest != published["pcap_sha256"]
            or pilot["elf_sha256"] != published["library_sha256"]
            or (pilot["codec"], pilot["sentido_g729"], pilot["engine"]) != (codec, direction, variant)
            or pilot["status"] != "PASS_EXPLORATORIO" or pilot["ng_sessoes_finais"] != 0
            or "0 packets dropped by kernel" not in (folder / "tcpdump.log").read_text().splitlines()):
        raise ValueError(f"Manifesto ou captura incompatível: {folder.name}")

    encoder = direction == "encoder"
    source_ip, target_ip = (UAC, UAS) if encoder else (UAS, UAC)
    source_codec, target_codec = (codec, "G729") if encoder else ("G729", codec)
    source_leg, target_leg = ("uac", "uas") if encoder else ("uas", "uac")
    tuples = {}
    expected = {}
    for side, stream_codec in enumerate((source_codec, target_codec)):
        flow_key = f'{"g729" if stream_codec == "G729" else "g711"}_{"saida" if side else "entrada"}'
        for row in pilot["rtp"][flow_key]:
            dialog = pilot["dialogos_ng"][row["ng_call"]]
            port_pair = ((dialog[f"relay_{target_leg}"], dialog[f"porta_{target_leg}"]) if side
                         else (dialog[f"porta_{source_leg}"], dialog[f"relay_{source_leg}"]))
            key = ((SBC, target_ip, *port_pair) if side else (source_ip, SBC, *port_pair))
            track = (dialog["porta_uac"], side)
            if key in tuples or track in expected or list(port_pair) != row["portas"] or row["pacotes"] != 200:
                raise ValueError("Mapa de fluxos RTP diverge do diálogo NG")
            tuples[key] = (track, stream_codec)
            expected[track] = row["audio_sha256"]

    flows = {track: [] for track in expected}
    for epoch, packet, link_type in _iter_pcap(capture, strict_records=True):
        udp = _ipv4_udp(packet, link_type)
        if udp is None or udp[:4] not in tuples:
            continue
        track, stream_codec = tuples[udp[:4]]
        parsed = rtp_frame(udp[4], stream_codec)
        if parsed is None:
            if len(udp[4]) >= 2 and udp[4][0] >> 6 == 2 and udp[4][1] & 127 in (0, 8, 18):
                raise ValueError("Codec RTP incompatível com o fluxo")
            continue
        (seq, timestamp, ssrc), payload = parsed
        flows[track].append((epoch, seq, timestamp, ssrc, payload))

    if len(flows) != 20 or len(pilot["dialogos_ng"]) != 10 or pilot["chamadas"] != 10:
        raise ValueError("A coorte deve conter 10 diálogos e duas trilhas por diálogo")
    for track, packets in flows.items():
        if (len(packets) != 200
                or sha256(b"".join(packet[4] for packet in packets)).hexdigest() != expected[track]
                or any((b[1]-a[1]) % 65536 != 1 or (b[2]-a[2]) % (1 << 32) != 160
                       or a[3] != b[3] or b[0] < a[0] for a, b in zip(packets, packets[1:]))):
            raise ValueError("Trilha truncada ou divergente do payload original")

    delays = []
    plateau_delays = []
    plateau_start = pilot["sip"]["window_start_ns"] / 1_000_000_000
    plateau_end = pilot["sip"]["window_end_ns"] / 1_000_000_000
    if abs(plateau_end - plateau_start - 2) > 0.000001:
        raise ValueError("Janela SIP arquivada deve cobrir dois segundos")
    timestamp_offsets = set()
    for port, side in sorted(flows):
        if side != 0:
            continue
        outbound = flows[port, 1]
        pairs = list(zip(flows[port, 0], outbound, strict=True))
        shifts = {((out[1]-inc[1]) % 65536, (out[2]-inc[2]) % (1 << 32)) for inc, out in pairs}
        if len(shifts) != 1 or any(out[0] < inc[0] for inc, out in pairs):
            raise ValueError("Pareamento sem deslocamento RTP fixo ou sem causalidade")
        timestamp_offsets.add(next(iter(shifts))[1])
        for inc, out in pairs:
            delay_ms = (out[0] - inc[0]) * 1000
            delays.append(delay_ms)
            if plateau_start <= inc[0] < plateau_end:
                plateau_delays.append(delay_ms)
    if not plateau_delays:
        raise ValueError("Janela SIP sem pares RTP")
    return {
        "pcap_sha256": capture_digest,
        "pilot_sha256": sha256(pilot_bytes).hexdigest(),
        "library_sha256": pilot["elf_sha256"],
        "output_payload_fingerprints": [expected[track] for track in sorted(expected) if track[1] == 1],
        "dialogs": 10,
        "paired_rtp_packets": len(delays),
        "rtp_timestamp_offsets_ticks": sorted(timestamp_offsets),
        "rtp_transit_ms": percentile_summary(delays),
        "rtp_sip_plateau_packets": len(plateau_delays),
        "rtp_sip_plateau_transit_ms": percentile_summary(plateau_delays),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohorts", type=Path)
    parser.add_argument("published_csv", type=Path)
    args = parser.parse_args()
    with args.published_csv.open(encoding="utf-8", newline="") as source:
        rows = {(r["codec"], r["direction"], r["variant"]): r for r in csv.DictReader(source)}
    report = {}
    for codec in ("PCMA", "PCMU"):
        for direction in ("encoder", "decoder"):
            profile = f"{codec}-{direction}"
            variants = {
                variant: audit_arm(args.cohorts / f"{profile}-{variant}-c10", rows[codec, direction, variant])
                for variant in ("reference", "optimized")
            }
            equal = (variants["reference"]["output_payload_fingerprints"]
                     == variants["optimized"]["output_payload_fingerprints"])
            report[profile] = {"equal_decoded_or_encoded_payloads": equal, **variants}
    print(json.dumps({
        "scope": "offline_ryzen_rc2_directional_sip_rtp_cohorts",
        "capacity_eligible": False,
        "window_per_call_s": 4,
        "paired_rtp_packets": sum(arm["paired_rtp_packets"] for case in report.values()
                                  for arm in (case["reference"], case["optimized"])),
        "profiles": report,
    }, indent=2))


if __name__ == "__main__":
    main()
