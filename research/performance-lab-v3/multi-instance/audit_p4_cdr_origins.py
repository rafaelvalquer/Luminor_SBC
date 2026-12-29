"""Concilia a identidade de origem dos CDRs com as pernas SIP de ingresso."""
import argparse
from collections import defaultdict
from functools import partial
from hashlib import file_digest, sha256
import json
from pathlib import Path
import sys

from audit_delete_rtp_counters import _ipv4_udp, _iter_pcap, evidence, media_codecs
from bridge_capture import media_address
from bridge_config import SBC_IP
from p4_cdr import parse_journal_record
from scenarios import CODEC_PROFILE

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "opensips"))
from audit_sip_ng_teardown import leg, parse_sip


def audit(directory):
    sessions, hashes, _ = evidence(directory)
    result = json.loads((directory / "result.json").read_bytes())
    records = _iter_pcap(directory / "capture.pcap", strict_records=True)
    return reconcile_origins(directory, result, records, len(sessions), hashes)


def reconcile_origins(directory, result, records, verified_sessions, hashes):
    cdr = result["p4_full_services"]["final_cdr"]
    completed = result["metrics_row"]["successful_calls"]
    if cdr["status"] != "PASS" or completed != verified_sessions:
        raise ValueError("carga sem conciliação CDR, SIP e NG concluída")
    journal_path = directory / "cdr.journal"
    with journal_path.open("rb") as stream:
        journal_hash = file_digest(stream, "sha256").hexdigest()
        if journal_hash != cdr["journal"]["sha256"]:
            raise ValueError("journal CDR alterado desde a conciliação com PostgreSQL")
        stream.seek(0)
        journal_origins = {parse_journal_record(line.rstrip(b"\n"))[1]["origin"] for line in stream}

    label, peer_codec = media_codecs(result)
    media = CODEC_PROFILE[label.decode().removesuffix("/8000")]
    caller_ips = {shard["uac_ip"] for shard in result["parameters"]["shards"]} if peer_codec else set()
    sdp_parser = None if media["pt"] == 8 else partial(
        media_address, payload_type=media["pt"], rtpmap=media["rtpmap"])
    inbound = defaultdict(list)
    for frame, (at, raw, kind) in enumerate(records, 1):
        datagram = _ipv4_udp(raw, kind)
        if datagram is None:
            raise ValueError("datagrama inválido na captura SIP/NG")
        # O origin do journal é exclusivamente o Call-ID da perna de entrada.
        # A perna de saída transcodificada já é verificada no replay SIP/NG.
        if peer_codec and (datagram[1] if datagram[0] == SBC_IP else datagram[0]) not in caller_ips:
            continue
        if message := parse_sip(frame, at, datagram, sdp_parser=sdp_parser):
            inbound[message.call].append(message)
    call_origins = set()
    for messages in inbound.values():
        dialogue = leg(messages)
        if dialogue and dialogue[3] and dialogue[0].path[1][0] == SBC_IP:
            call_origins.add(sha256(dialogue[0].call.encode("ascii")).hexdigest())
    if len(call_origins) != completed or call_origins != journal_origins:
        raise ValueError(f"identidades SIP/CDR divergentes: SIP={len(call_origins)}, CDR={len(journal_origins)}")
    canonical = "\n".join(sorted(call_origins)).encode("ascii")
    return {"status": "PASS", "calls": completed, "origin_set_sha256": sha256(canonical).hexdigest(),
            "inputs_sha256": {**hashes, "cdr.journal": journal_hash}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bridge", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.bridge), indent=2))
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
