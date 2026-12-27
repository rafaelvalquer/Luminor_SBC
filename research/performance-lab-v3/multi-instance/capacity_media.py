"""Verifica se cada pacote RTP respeita a tupla negociada por SIP e NG em P4."""
from collections import Counter, defaultdict
import struct

from bridge_capture import rtp
from rtp_analysis import _ipv4_udp, _iter_pcap


def verify_flow_bindings(path, sessions, *, payload_type=8) -> dict:
    flows = defaultdict(list)
    peers = set()
    for index, session in enumerate(sessions):
        peers.update((session["caller"][0], session["callee"][0]))
        for start, stop, source, target, direction, ingress in (
            (session["offered"], session["closed"], session["caller"], session["answer"], "forward", True),
            (session["answered"], session["deleted"], session["offer"], session["callee"], "forward", False),
            (session["offered"], session["closed"], session["callee"], session["offer"], "reverse", True),
            (session["answered"], session["deleted"], session["answer"], session["caller"], "reverse", False),
        ):
            flows[(*source, *target)].append((start, stop, index, direction, ingress))

    counts = Counter()
    ingress_packets, egress_packets = {}, {}
    for at, raw, kind in _iter_pcap(path, strict_records=True):
        datagram = _ipv4_udp(raw, kind)
        if not datagram:
            continue
        src, dst, sport, dport, data, _ = datagram
        if not (src in peers or dst in peers) or not rtp(data):
            continue
        if len(data) < 12 or data[1] & 127 != payload_type:
            raise ValueError(f"payload type RTP diferente de {payload_type} em amostra P4")
        owners = [(index, direction, ingress)
                  for start, stop, index, direction, ingress in flows[src, sport, dst, dport] if start <= at <= stop]
        if len(owners) != 1:
            raise ValueError(f"RTP fora das tuplas SDP ou da vigência do diálogo: {src}:{sport} → {dst}:{dport}")
        index, direction, ingress = owners[0]
        session = sessions[index]
        packet_id = (session["caller"][0], direction, *struct.unpack_from("!HII", data, 2))
        current = ingress_packets if ingress else egress_packets
        if packet_id in current:
            raise ValueError("identidade RTP repetida no mesmo lado do shard")
        current[packet_id] = index
        counts[session["ng_port"]] += 1
    if not counts:
        raise ValueError("amostra P4 não contém RTP associado ao plano de mídia")
    matched = ingress_packets.keys() & egress_packets.keys()
    if any(ingress_packets[key] != egress_packets[key] for key in matched):
        raise ValueError("pacote RTP observado em diálogos diferentes no ingresso e no egresso")
    return {"packets_by_ng_port": dict(counts), "checked_packets": counts.total(),
            "same_dialogue_pairs": len(matched)}
