"""Verifica se cada pacote RTP respeita a tupla negociada por SIP e NG em P4."""
from collections import Counter, defaultdict
import struct

from bridge_capture import rtp
from rtp_analysis import _ipv4_udp, _iter_pcap, _percentiles
from scenarios import transcode_input_timestamp


TRANSCODE_PAYLOAD_BYTES = {8: 160, 18: 20}


def sample_complete(rows, same_dialogue_pairs, delay, minimum_streams, shard_count):
    return (same_dialogue_pairs == sum(row["matched"] for row in rows)
            and len(rows) == 2 * shard_count and all(
                row["stream_delays"]["evaluated_ssrcs"] >= minimum_streams
                and not any(row[field] for field in (
                    "payload_mismatches", "time_inversions",
                    "duplicate_ingress_candidates", "duplicate_egress_candidates"))
                and not any(row[side][position] for side in ("ingress_only_positions", "egress_only_positions")
                            for position in ("inside_matched_span", "without_matched_ssrc"))
                for row in rows)
            and all(delay.get(direction, {}).get("p99") is not None and delay[direction]["p99"] <= 5
                    for direction in ("forward", "reverse")))


def transcode_metrics(sessions, ingress_packets, egress_packets, matched, window, *, inspect_tail=False):
    def inside(at):
        return window is None or window[0] <= at < window[1]

    if any(inside(at) and key not in matched for packets in (ingress_packets, egress_packets)
           for key, (_, at) in packets.items()):
        raise ValueError("a janela útil contém RTP transcodificado sem identidade correspondente")

    streams = defaultdict(list)
    delays = {"forward": [], "reverse": []}
    for key, (index, arrival) in ingress_packets.items():
        if key not in matched:
            continue
        _, sent = egress_packets[key]
        if not (inside(arrival) or inside(sent)):
            continue
        _, direction, seq, timestamp, ssrc = key
        if sent < arrival:
            raise ValueError("RTP transcodificado foi observado no egresso antes do ingresso")
        streams[index, direction].append((seq, timestamp, ssrc, arrival, sent))
        delays[direction].append((sent - arrival) * 1000)
    peers = Counter()
    stable = {index for index, session in enumerate(sessions)
              if window is None or session["answered"] <= window[0] and session["deleted"] >= window[1]}
    if not stable or any((index, direction) not in streams
                         for index in stable for direction in ("forward", "reverse")):
        raise ValueError("amostra sem pares RTP bidirecionais nos diálogos ativos durante todo o recorte")
    for (index, direction), observations in streams.items():
        for previous, current in zip(observations, observations[1:]):
            seq, timestamp, ssrc, arrival, sent = current
            if ((seq - previous[0]) % 65536 != 1 or (timestamp - previous[1]) % (1 << 32) != 160
                    or ssrc != previous[2] or arrival < previous[3] or sent < previous[4]):
                raise ValueError("continuidade de sequência, timestamp ou SSRC RTP divergente por diálogo")
        peer_side = "callee" if direction == "forward" else "caller"
        if index in stable:
            peers[sessions[index][peer_side][0]] += 1
    diagnostics = {}
    if inspect_tail:
        from transcode_tail import summarize_tail
        diagnostics["tail"] = summarize_tail(sessions, streams, stable, window)
    return {
        **diagnostics,
        "matched_dialogues_by_peer": dict(peers),
        "delay_samples_by_direction": {direction: len(values) for direction, values in delays.items()},
        "delay_p99_ms": {direction: _percentiles(values)["p99"] for direction, values in delays.items()},
    }


def verify_flow_bindings(path, sessions, *, payload_type=8, peer_payload_type=None,
                         window=None, inspect_tail=False) -> dict:
    if inspect_tail and (peer_payload_type is None or window is None):
        raise ValueError("o diagnóstico de cauda exige dois codecs e uma janela útil")
    if peer_payload_type is not None and {payload_type, peer_payload_type} != TRANSCODE_PAYLOAD_BYTES.keys():
        raise ValueError("a prova de dois codecs exige os PTs PCMA e G729")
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
    first, last = float("inf"), -float("inf")
    for at, raw, kind in _iter_pcap(path, strict_records=True):
        if window is not None and not window[0] - 0.25 <= at < window[1] + 0.25:
            continue
        datagram = _ipv4_udp(raw, kind)
        if not datagram:
            continue
        src, dst, sport, dport, data, _ = datagram
        if not (src in peers or dst in peers) or not rtp(data):
            continue
        if peer_payload_type is None and (len(data) < 12 or data[1] & 127 != payload_type):
            raise ValueError(f"payload type RTP diferente de {payload_type} em amostra P4")
        owners = [(index, direction, ingress)
                  for start, stop, index, direction, ingress in flows[src, sport, dst, dport] if start <= at <= stop]
        if len(owners) != 1:
            raise ValueError(f"RTP fora das tuplas SDP ou da vigência do diálogo: {src}:{sport} → {dst}:{dport}")
        index, direction, ingress = owners[0]
        if peer_payload_type is not None:
            caller_leg = (direction == "forward") == ingress
            expected_type = payload_type if caller_leg else peer_payload_type
            if (len(data) != 12 + TRANSCODE_PAYLOAD_BYTES[expected_type] or data[0] != 0x80
                    or data[1] & 127 != expected_type):
                raise ValueError(f"RTP sem PT {expected_type} e tamanho esperado na perna negociada")
        session = sessions[index]
        seq, timestamp, ssrc = struct.unpack_from("!HII", data, 2)
        if peer_payload_type is not None:
            timestamp = transcode_input_timestamp(timestamp, forward=direction == "forward", ingress=ingress)
        packet_id = (session["caller"][0], direction, seq, timestamp, ssrc)
        current = ingress_packets if ingress else egress_packets
        if packet_id in current:
            raise ValueError("identidade RTP repetida no mesmo lado do shard")
        current[packet_id] = index, at
        first, last = min(first, at), max(last, at)
        counts[session["ng_port"]] += 1
    if not counts:
        raise ValueError("amostra P4 não contém RTP associado ao plano de mídia")
    matched = ingress_packets.keys() & egress_packets.keys()
    if any(ingress_packets[key][0] != egress_packets[key][0] for key in matched):
        raise ValueError("pacote RTP observado em diálogos diferentes no ingresso e no egresso")
    metrics = {}
    if window is not None:
        if not first <= window[0] - 0.10 or not last >= window[1] + 0.10:
            raise ValueError("amostra P4 sem margem RTP observada antes e depois da janela")
    if peer_payload_type is not None:
        metrics = transcode_metrics(sessions, ingress_packets, egress_packets, matched, window,
                                    inspect_tail=inspect_tail)
    if window is not None:
        matched = {key for key in matched if window[0] <= ingress_packets[key][1] < window[1]
                   or window[0] <= egress_packets[key][1] < window[1]}
    return {"packets_by_ng_port": dict(counts), "checked_packets": counts.total(),
            "same_dialogue_pairs": len(matched), **metrics}
