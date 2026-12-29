#!/usr/bin/env python3
"""Concilia a contabilidade RTP interna do P4 nos DELETEs NG."""

import argparse
from collections import Counter
from hashlib import file_digest
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "network"))
from audit_ng_rtp_counters import rtp_streams, ssrc_counters
from analyze_ng_capture import _ipv4_udp, _iter_pcap, read_ng
from scenarios import CODEC_PROFILE, MODES, P4_CODEC_BY_MODE, RTP_20MS_BYTES, transcode_input_timestamp

TRANSCODING_MODES = {"standard", "luminor"}
RTP_HEADER_BYTES = 12
RTP_PACKET_BYTES = {CODEC_PROFILE[name]["rtpmap"].encode(): RTP_HEADER_BYTES + RTP_20MS_BYTES[name]
                    for name in ("PCMA", "G729")}


def media_codecs(result):
    mode = result["mode"]
    mode_spec = result["parameters"]["mode_spec"]
    if mode in TRANSCODING_MODES:
        expected = MODES[mode]
        if any(mode_spec[key] != expected[key]
               for key in ("uac_codec", "uas_codec", "rc2_engine", "relay_policy")):
            raise ValueError("o resultado exige P4 PCMA ↔ G.729 com a variante RC.2 declarada")
        return b"PCMA/8000", b"G729/8000"
    codec = P4_CODEC_BY_MODE.get(mode)
    if (codec is None or (mode_spec["uac_codec"], mode_spec["uas_codec"]) != (codec, codec)
            or mode_spec["rc2_engine"] is not None or mode_spec["relay_policy"] != "bridge"):
        raise ValueError("o resultado exige P4 com o mesmo codec suportado nas duas pernas")
    return CODEC_PROFILE[codec]["rtpmap"].encode(), None


def evidence(directory, *, include_peer=False):
    files = {}
    for line in (directory / "manifest.sha256").read_text().splitlines():
        digest, name = line.split("  ", 1)
        if name in files:
            raise ValueError(f"entrada duplicada no manifesto: {name}")
        files[name] = digest
    for name in ("result.json", "capture.pcap"):
        with (directory / name).open("rb") as source:
            if file_digest(source, "sha256").hexdigest() != files.get(name):
                raise ValueError(f"artefato sem SHA-256 confirmado: {name}")
    result = json.loads((directory / "result.json").read_bytes())
    capture = result["capture_file"]
    codec, peer_codec = media_codecs(result)
    if (result["sip_capture_dropped"] != "0 packets dropped by kernel"
            or capture["path"] != "capture.pcap" or capture["sha256"] != files["capture.pcap"]
            or capture["bytes"] != (directory / "capture.pcap").stat().st_size):
        raise ValueError("o resultado exige uma captura íntegra de SIP/NG P4")
    wire = result["p4"]["wire"]
    sessions = {(row["ng_port"], row["deleted"]): row for row in wire["media_sessions"]}
    count = len(sessions)
    if (wire["complete"] is not True or not count or count != len(wire["media_sessions"])
            or wire["sip_legs_with_bye_200"] != 2 * count or wire["confirmed_operations"] != 3 * count
            or Counter(port for port, _ in sessions) != Counter(
                {int(port): calls for port, calls in wire["calls_by_port"].items()})):
        raise ValueError("o relatório wire não contém um ciclo provado por sessão")
    verified = sessions, {name: files[name] for name in ("capture.pcap", "result.json")}, codec
    return (*verified, peer_codec) if include_peer else verified


def transcoding_streams(reply, session, codec, peer_codec):
    by_leg = {}
    tags = reply[b"tags"].values()
    if len(tags) != 2:
        raise ValueError("contadores comparáveis exigem exatamente duas pernas RTP")
    for tag in tags:
        audio = [(media.get(b"codec"), stream) for media in tag[b"medias"] for stream in media[b"streams"]
                 if b"RTP" in stream[b"flags"]]
        if len(audio) != 1:
            raise ValueError("contadores comparáveis exigem um stream RTP por perna")
        actual_codec, stream = audio[0]
        endpoint = stream[b"endpoint"]
        candidates = [
            leg for leg, relay, expected_codec in (("caller", "answer", codec), ("callee", "offer", peer_codec))
            if actual_codec == expected_codec and stream[b"local port"] == session[relay][1]
            and (endpoint[b"address"].decode(), endpoint[b"port"]) == tuple(session[leg])
        ]
        if endpoint[b"family"] != b"IPv4" or len(candidates) != 1 or candidates[0] in by_leg:
            raise ValueError("codec, endpoint ou porta RTP do DELETE diverge da perna SIP/NG")
        by_leg[candidates[0]] = stream
    return by_leg["caller"], by_leg["callee"]


def ordered_streams(reply, session, codec, peer_codec=None):
    if peer_codec is not None:
        return transcoding_streams(reply, session, codec, peer_codec)
    streams = {stream[b"local port"]: stream for stream in rtp_streams(reply, codec=codec)}
    caller, callee = streams[session["answer"][1]], streams[session["offer"][1]]
    for stream, expected in ((caller, session["caller"]), (callee, session["callee"])):
        endpoint = stream[b"endpoint"]
        if ([endpoint[b"address"].decode(), endpoint[b"port"]] != expected
                or endpoint[b"family"] != b"IPv4"):
            raise ValueError("endpoint RTP do DELETE diverge do diálogo SIP/NG")
    return caller, callee


def counters(stream, stats_key, ssrc_key, *, duplicated_ingress=False, packet_bytes=None):
    stats = stream[stats_key]
    packets, size, errors = (stats[field] for field in (b"packets", b"bytes", b"errors"))
    if any(type(value) is not int or value < 0 for value in (packets, size, errors)):
        raise ValueError("contador RTP inválido")
    by_ssrc = ssrc_counters(stream, ssrc_key) if packets or stream.get(ssrc_key) else {}
    copies = 2 if duplicated_ingress else 1
    if (any(type(p) is not int or p <= 0 or p % copies or type(b) is not int or b <= 0
            or type(seq) is not int or not 0 <= seq < 2**16
            or type(ts) is not int or not 0 <= ts < 2**32 for p, b, seq, ts in by_ssrc.values())
            or sum(row[0] for row in by_ssrc.values()) != copies * packets
            or (packet_bytes is None and sum(row[1] for row in by_ssrc.values()) != size)):
        raise ValueError("contadores RTP de fluxo e SSRC incompletos ou divergentes")
    valid_bytes = True
    if packet_bytes is not None:
        # No ingresso RC.2, o SSRC conta o pacote no fio e uma segunda vez só o payload.
        bytes_per_frame = 2 * packet_bytes - RTP_HEADER_BYTES if duplicated_ingress else packet_bytes
        valid_bytes = size == packets * packet_bytes and all(
            byte_count == (count // copies) * bytes_per_frame for count, byte_count, _, _ in by_ssrc.values())
    return packets, errors, by_ssrc, valid_bytes


def transcoding_identity(rows, *, forward, ingress):
    copies = 2 if ingress else 1
    return {
        ssrc: (count // copies, sequence, transcode_input_timestamp(timestamp, forward=forward, ingress=ingress))
        for ssrc, (count, _, sequence, timestamp) in rows.items()
    }


def reconcile(packets, sessions, *, codec=b"PCMA/8000", peer_codec=None):
    if peer_codec is not None and (codec, peer_codec) != (b"PCMA/8000", b"G729/8000"):
        raise ValueError("a conciliação com transcodificação exige PCMA ↔ G.729")
    ports = {port for port, _ in sessions}
    pending, acknowledged = {}, {}
    seen, ids = set(), set()
    per_port = Counter()
    totals = Counter(ingress=0, egress=0, errors=0)
    differences = []
    for frame, (at, raw, kind) in enumerate(packets, 1):
        datagram = _ipv4_udp(raw, kind)
        if not datagram:
            raise ValueError(f"datagrama inválido no quadro {frame}")
        src, dst, sport, dport, data, _ = datagram
        if src != "127.0.0.1" or dst != "127.0.0.1" or (sport not in ports and dport not in ports):
            continue
        if sport in ports and dport in ports:
            raise ValueError(f"direção NG ambígua no quadro {frame}")
        cookie, message = read_ng(data)
        if dport in ports:
            if message.get(b"command") == b"delete":
                call_id = message[b"call-id"]
                if not isinstance(call_id, bytes) or not call_id:
                    raise ValueError("DELETE NG sem Call-ID")
                previous = pending.setdefault((dport, sport, cookie), (frame, call_id, data))
                if previous[2] != data:
                    raise ValueError("cookie DELETE reutilizado com conteúdo divergente")
            continue

        key = sport, dport, cookie
        if key not in pending:
            continue
        if key in acknowledged:
            if acknowledged[key] != data:
                raise ValueError("resposta repetida ao DELETE diverge da primeira")
            continue
        acknowledged[key] = data
        request, call_id, _ = pending[key]
        link = sport, at
        if message.get(b"result") != b"ok" or link not in sessions or link in seen or call_id in ids:
            raise ValueError(f"DELETE NG sem vínculo único ao diálogo P4 no quadro {frame}")
        seen.add(link)
        ids.add(call_id)
        per_port[sport] += 1
        caller, callee = ordered_streams(message, sessions[link], codec, peer_codec)
        for name, source, sink, source_codec, sink_codec in (
            ("forward", caller, callee, codec, peer_codec),
            ("reverse", callee, caller, peer_codec, codec),
        ):
            ingress, in_errors, received, in_bytes_match = counters(
                source, b"stats", b"ingress SSRCs", duplicated_ingress=peer_codec is not None,
                packet_bytes=RTP_PACKET_BYTES[source_codec] if peer_codec is not None else None)
            egress, out_errors, sent, out_bytes_match = counters(
                sink, b"stats_out", b"egress SSRCs",
                packet_bytes=RTP_PACKET_BYTES[sink_codec] if peer_codec is not None else None)
            totals.update(ingress=ingress, egress=egress, errors=in_errors + out_errors)
            if peer_codec is None:
                same_identity = received == sent
            else:
                forward = name == "forward"
                same_identity = (transcoding_identity(received, forward=forward, ingress=True)
                                 == transcoding_identity(sent, forward=forward, ingress=False))
            valid_bytes = in_bytes_match and out_bytes_match
            if not ingress or ingress != egress or not same_identity or not valid_bytes or in_errors or out_errors:
                difference = {"call_id": call_id.decode(), "ng_port": sport, "direction": name,
                              "request_frame": request, "response_frame": frame, "ingress_ssrc": received,
                              "egress_ssrc": sent, "ingress_errors": in_errors, "egress_errors": out_errors}
                if peer_codec is not None:
                    difference["ssrc_packet_seq_timestamp_match"] = same_identity
                    difference["rtp_packet_bytes_match"] = valid_bytes
                differences.append(difference)
    if seen != sessions.keys() or pending.keys() != acknowledged.keys():
        raise ValueError("nem todos os DELETEs e os diálogos P4 têm vínculo confirmado")
    return {
        "scope": "internal_rtp_accounting_only", "codec": codec.decode(),
        **({"peer_codec": peer_codec.decode()} if peer_codec is not None else {}),
        "calls": len(seen), "directions": 2 * len(seen), "calls_by_ng_port": dict(sorted(per_port.items())),
        **totals, "differences": differences,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "Confere pacotes, bytes e o último seq/timestamp por SSRC no RTPengine. "
        "Standard e Luminor exigem 172/32 bytes RTP por pacote PCMA/G.729 de 20 ms. "
        "No SSRC de ingresso, exigem contagem de pacote mais payload e, no egresso G.729, timestamp +80 ticks. "
        "O resultado não mede entrega no receptor, reordenação nem integridade de payload no fio."
    ))
    parser.add_argument("bridge", type=Path, help="diretório do result.json e da captura SIP/NG do P4")
    args = parser.parse_args()
    try:
        sessions, hashes, codec, peer_codec = evidence(args.bridge, include_peer=True)
        report = reconcile(_iter_pcap(args.bridge / "capture.pcap", strict_records=True), sessions,
                           codec=codec, peer_codec=peer_codec)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"Evidência P4 inválida: {error}\n")
    report["inputs_sha256"] = hashes
    print(json.dumps(report, indent=2))
    return int(bool(report["differences"]))


if __name__ == "__main__":
    raise SystemExit(main())
