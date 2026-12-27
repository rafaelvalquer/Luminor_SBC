#!/usr/bin/env python3
"""Concilia a contabilidade RTP interna do P4 sem transcodificação nos DELETEs NG."""

import argparse
from collections import Counter
from hashlib import file_digest
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "network"))
from audit_ng_rtp_counters import rtp_streams, ssrc_counters
from analyze_ng_capture import _ipv4_udp, _iter_pcap, read_ng


CODEC_BY_MODE = {"bridge": "PCMA", "passthrough_g711": "PCMU", "passthrough_g729": "G729"}


def evidence(directory):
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
    codec = CODEC_BY_MODE.get(result["mode"])
    mode_spec = result["parameters"]["mode_spec"]
    if (codec is None or (mode_spec["uac_codec"], mode_spec["uas_codec"]) != (codec, codec)
            or mode_spec["rc2_engine"] is not None or mode_spec["relay_policy"] != "bridge"):
        raise ValueError("o resultado exige P4 com o mesmo codec suportado nas duas pernas")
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
    return sessions, {name: files[name] for name in ("capture.pcap", "result.json")}, f"{codec}/8000".encode()


def ordered_streams(reply, session, codec):
    streams = {stream[b"local port"]: stream for stream in rtp_streams(reply, codec=codec)}
    caller, callee = streams[session["answer"][1]], streams[session["offer"][1]]
    for stream, expected in ((caller, session["caller"]), (callee, session["callee"])):
        endpoint = stream[b"endpoint"]
        if ([endpoint[b"address"].decode(), endpoint[b"port"]] != expected
                or endpoint[b"family"] != b"IPv4"):
            raise ValueError("endpoint RTP do DELETE diverge do diálogo SIP/NG")
    return caller, callee


def counters(stream, stats_key, ssrc_key):
    stats = stream[stats_key]
    packets, size, errors = (stats[field] for field in (b"packets", b"bytes", b"errors"))
    if any(type(value) is not int or value < 0 for value in (packets, size, errors)):
        raise ValueError("contador RTP inválido")
    by_ssrc = ssrc_counters(stream, ssrc_key) if packets or stream.get(ssrc_key) else {}
    if (any(type(p) is not int or p <= 0 or type(b) is not int or b <= 0
            or type(seq) is not int or not 0 <= seq < 2**16
            or type(ts) is not int or not 0 <= ts < 2**32 for p, b, seq, ts in by_ssrc.values())
            or sum(row[0] for row in by_ssrc.values()) != packets
            or sum(row[1] for row in by_ssrc.values()) != size):
        raise ValueError("contadores RTP de fluxo e SSRC incompletos ou divergentes")
    return packets, errors, by_ssrc


def reconcile(packets, sessions, *, codec=b"PCMA/8000"):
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
        caller, callee = ordered_streams(message, sessions[link], codec)
        for name, source, sink in (("forward", caller, callee), ("reverse", callee, caller)):
            ingress, in_errors, received = counters(source, b"stats", b"ingress SSRCs")
            egress, out_errors, sent = counters(sink, b"stats_out", b"egress SSRCs")
            totals.update(ingress=ingress, egress=egress, errors=in_errors + out_errors)
            if not ingress or received != sent or in_errors or out_errors:
                differences.append({"call_id": call_id.decode(), "ng_port": sport, "direction": name,
                                    "request_frame": request, "response_frame": frame, "ingress_ssrc": received,
                                    "egress_ssrc": sent, "ingress_errors": in_errors, "egress_errors": out_errors})
    if seen != sessions.keys() or pending.keys() != acknowledged.keys():
        raise ValueError("nem todos os DELETEs e os diálogos P4 têm vínculo confirmado")
    return {
        "scope": "internal_rtp_accounting_only", "codec": codec.decode(),
        "calls": len(seen), "directions": 2 * len(seen), "calls_by_ng_port": dict(sorted(per_port.items())),
        **totals, "differences": differences,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "Confere pacotes, bytes e o último seq/timestamp por SSRC no RTPengine. "
        "O resultado não mede entrega no receptor, reordenação nem integridade de payload no fio."
    ))
    parser.add_argument("bridge", type=Path, help="diretório do result.json e da captura SIP/NG do P4")
    args = parser.parse_args()
    try:
        sessions, hashes, codec = evidence(args.bridge)
        report = reconcile(_iter_pcap(args.bridge / "capture.pcap", strict_records=True), sessions, codec=codec)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"Evidência P4 inválida: {error}\n")
    report["inputs_sha256"] = hashes
    print(json.dumps(report, indent=2))
    return int(bool(report["differences"]))


if __name__ == "__main__":
    raise SystemExit(main())
