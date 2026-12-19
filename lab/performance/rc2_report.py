"""Valide SIP, SDP e os quatro fluxos RTP de um ensaio RC.2 curto."""
from collections import defaultdict
from decimal import Decimal
from hashlib import file_digest, sha256
from pathlib import Path
import re
import struct
import subprocess

from hold_sip import SBC, UAC, UAS, joint_window, sip_decode_args, verify


CODECS = {"PCMA": 8, "PCMU": 0}
OUTPUT = {
    "PCMA": ("0a0150b115936a557527db96ac701e7c567fb6357626cbbc7d3d14d70d3659f5",
             "8748eb395d41f7abb420fcd0e9124046a552ddd91267bfa95734ef9401d14ebb"),
    "PCMU": ("3080e0ae9c097aaaa255f1ceb95db055aa9d02aa7f1763c96caa10e1213abe5f",
             "29c19c3f4ceef1cf6b93520e6178dbdcc5b5bcbbde65a3a083d13b2d1f447463"),
}
FRAMES = 200
PRIVATE_INPUTS_SHA256 = "913ebd60f34d67898d384ef97335b2df58b27ef58f09da22c5c38c7315b4f900"


def rows(capture, query, fields, *, sip_ports=()):
    args = ["tshark", "-n", "-r", str(capture), "-Y", query, "-T", "fields", "-E", "occurrence=f"]
    args.extend(sip_decode_args(sip_ports))
    for field in fields:
        args.extend(("-e", field))
    run = subprocess.run(args, check=True, encoding="ascii", stdout=subprocess.PIPE)
    return (row.split("\t") for row in run.stdout.splitlines())


def sdp_ports(capture, pt, calls, *, egress_pt=18, sip_filter=None):
    expected = {
        (UAC, SBC, "INVITE", ""): pt, (SBC, UAC, "", "200"): pt,
        (SBC, UAS, "INVITE", ""): egress_pt, (UAS, SBC, "", "200"): egress_pt,
    }
    return negotiated_ports(capture, expected, calls, sip_filter=sip_filter)


def negotiated_ports(capture, expected, calls, *, sip_filter=None, sip_ports=()):
    groups = defaultdict(dict)
    query = 'sdp && sip.CSeq.method == "INVITE" && (sip.Method == "INVITE" || sip.Status-Code == 200)'
    if sip_filter:
        query += f" && ({sip_filter})"
    fields = ("ip.src", "ip.dst", "sip.Method", "sip.Status-Code", "sip.Call-ID", "udp.payload")
    for src, dst, method, status, dialog, raw in rows(capture, query, fields, sip_ports=sip_ports):
        key = (src, dst, method, status)
        payload = bytes.fromhex(raw.replace(":", ""))
        body = payload.split(b"\r\n\r\n", 1)[1]
        match = re.search(rb"(?m)^m=audio (\d+) RTP/AVP (\d+(?: \d+)*)\r?$", body)
        if key not in expected or not dialog or not match or int(match[2].split()[0]) != expected[key]:
            raise ValueError(f"SDP incompatível na perna {key}")
        port = int(match[1])
        if dialog in groups[key] and groups[key][dialog] != port:
            raise ValueError("Porta SDP mudou no mesmo diálogo")
        groups[key][dialog] = port
    if set(groups) != set(expected) or any(
        len(ports) != calls or len(set(ports.values())) != calls for ports in groups.values()
    ):
        raise ValueError("SDP das duas pernas não confirmou as portas de todas as chamadas")
    directions = {(src, dst): values for (src, dst, _, _), values in groups.items()}
    allowed = {}
    for (src, dst), local in directions.items():
        peer = directions[(dst, src)]
        if local.keys() != peer.keys():
            raise ValueError("Oferta e resposta SDP não correspondem aos mesmos diálogos")
        allowed[(src, dst)] = {(local[call], peer[call]) for call in local}
    return allowed


def validate_stream(frames, size, golden):
    if len(frames) != FRAMES:
        raise ValueError(f"RTP recebeu {len(frames)} de {FRAMES} pacotes")
    by_sequence = {(seq - frames[0][1]) % 65536: (ts, payload) for _, seq, ts, _, payload in frames}
    if set(by_sequence) != set(range(FRAMES)) or len({frame[3] for frame in frames}) != 1:
        raise ValueError("RTP com sequência ou SSRC divergente")
    audio = bytearray()
    first_ts = frames[0][2]
    for offset in range(FRAMES):
        ts, payload = by_sequence[offset]
        if (ts - first_ts) % 2**32 != offset * 160 or len(payload) != size:
            raise ValueError("Cadência ou tamanho de payload RTP inválido")
        audio.extend(payload)
    if sha256(audio).hexdigest() != golden:
        raise ValueError("Payload de áudio diverge da fonte ou do controle de referência")
    jitter = maximum = 0.0
    for prev, current in zip(frames, frames[1:]):
        elapsed = (current[0] - prev[0]) / 1_000_000
        step = ((current[2] - prev[2] + 2**31) % 2**32 - 2**31) / 8
        jitter += (abs(elapsed - step) - jitter) / 16
        maximum = max(maximum, jitter)
    return maximum


def capture_report(capture, codec, calls, source_g711, source_g729):
    # A captura em loopback pode intercalar diálogos por um tick do PCAP de microssegundos.
    sip = joint_window(verify(capture, calls, 2, capture_skew_ns=1000),
                       verify(capture, calls, 2, "uas", capture_skew_ns=1000), 2)
    pt = CODECS[codec]
    outputs = OUTPUT[codec]
    specifications = {
        (UAC, SBC): (pt, 160, sha256(source_g711.read_bytes()).hexdigest(), "g711_entrada"),
        (UAS, SBC): (18, 20, sha256(source_g729.read_bytes()).hexdigest(), "g729_entrada"),
        (SBC, UAC): (pt, 160, outputs[0], "g711_saida"),
        (SBC, UAS): (18, 20, outputs[1], "g729_saida"),
    }
    ports = sdp_ports(capture, pt, calls)
    flows = defaultdict(lambda: defaultdict(list))
    query = "udp && udp.dstport >= 21000"
    fields = ("frame.time_epoch", "ip.src", "ip.dst", "udp.srcport", "udp.dstport", "udp.payload")
    for epoch, src, dst, sport, dport, raw in rows(capture, query, fields):
        pair = (src, dst)
        if pair not in specifications or not raw:
            continue
        payload = bytes.fromhex(raw.replace(":", ""))
        payload_type, size, _, _ = specifications[pair]
        if (int(sport), int(dport)) not in ports[pair] and len(payload) >= 4 and 200 <= payload[1] <= 211:
            continue  # RTCP usa a porta seguinte do par reservado.
        if len(payload) != size + 12 or payload[0] != 0x80 or payload[1] & 127 != payload_type:
            raise ValueError(f"Datagrama incompatível com o perfil RTP de {pair}")
        if (int(sport), int(dport)) not in ports[pair]:
            raise ValueError("Porta RTP de origem fora do SDP")
        sequence, timestamp, ssrc = struct.unpack_from("!HII", payload, 2)
        flows[pair][(int(sport), int(dport))].append((int(Decimal(epoch) * 1_000_000_000),
                                       sequence, timestamp, ssrc, payload[12:]))
    reports, first, last = {}, [], []
    for pair, (_, size, digest, name) in specifications.items():
        streams = flows[pair]
        if set(streams) != ports[pair]:
            raise ValueError(f"Portas RTP de destino divergentes do SDP em {pair}")
        worst = max(validate_stream(frames, size, digest) for frames in streams.values())
        reports[name] = {"fluxos": calls, "pacotes": calls * FRAMES, "jitter_max_ms": worst, "audio_sha256": digest}
        first.extend(stream[0][0] for stream in streams.values())
        last.extend(stream[-1][0] for stream in streams.values())
    overlap = (min(last) - max(first)) / 1_000_000_000
    if overlap < 1:
        raise ValueError("Menos de 1 s de sobreposição de áudio nos quatro sentidos")
    with capture.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
    return {"sip": sip, "sobreposicao_audio_s": overlap, "rtp": reports, "pcap_sha256": digest}


def verify_ng(rows, codec, calls, frames_per_call=FRAMES):
    chains = {f"{codec}/8000 -> G729/8000": 160, f"G729/8000 -> {codec}/8000": 20}
    if len(rows) != len(chains) or {r["chain"] for r in rows} != set(chains):
        raise ValueError("Cadeias NG não correspondem às conversões bidirecionais")
    for row in rows:
        packets = calls * frames_per_call
        if (row["num"], row["packets"], row["bytes"], row["samples"]) != (
            0, packets, packets * chains[row["chain"]], packets * 160
        ):
            raise ValueError(f"Contadores de transcoding divergentes: {row}")
