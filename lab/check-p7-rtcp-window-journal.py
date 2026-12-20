"""Verify the OpenSIPS RTCP window journal against a correlated failover PCAP."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path


def observed_us(reply, seconds, micros):
    sec, usec = reply[seconds], reply[micros]
    if type(sec) is not int or type(usec) is not int or sec <= 0 or not 0 <= usec < 1_000_000:
        raise ValueError("invalid NG receipt timestamp")
    return sec * 1_000_000 + usec


def window_lines(version, identity, records):
    """Render the independently witnessed lifecycle in the requested format."""
    return [
        "|".join(map(str, (version, *identity, *record, *((serial,) if version == "w2" else ()))))
        for serial, record in enumerate(records, 1)
    ]


def receipts(call, exchanges, version):
    refused, answered = call["attempts"]
    if (refused["attempt"], refused["sip"], answered["attempt"], answered["sip"]) != (1, 503, 2, 200):
        raise ValueError("expected one refused primary followed by an answered attempt")
    digest = call["ng_id_sha256"]
    session = [row for row in exchanges if "call-id" in row[1]
               and sha256(row[1]["call-id"].encode()).hexdigest() == digest]
    if [request["command"] for _, request, _, _ in session] != ["offer", "delete", "offer", "answer", "query", "delete"]:
        raise ValueError("unexpected NG lifecycle in the failover capture")
    _, primary_delete, _, answer, query, final_delete = session
    _, answer_request, answer_frame, answer_reply = answer
    delete_frame, delete_request, final_frame, final_reply = final_delete
    if any(reply.get("result") != "ok" or "warning" in reply for _, _, _, reply in session):
        raise ValueError("NG exchange did not complete successfully")
    if not (primary_delete[2] == refused["ng_delete_reply_frame"] < answer_frame
            < call["ingress_answer_frame"] < query[2] == call["ng_query_reply_frame"]
            < call["ingress_bye_frame"] < delete_frame < final_frame == answered["ng_delete_reply_frame"]):
        raise ValueError("NG receipt is outside the confirmed SIP attempt")

    path = answered["rtcp_monologues"]
    opened = answer_reply["luminor_rtcp_answer"]
    branch = answered["ng_branch"]
    if (opened["via_branch"] != branch or answer_request.get("via-branch") != branch
            or delete_request.get("via-branch") is not None
            or delete_request.get("to-tag") != answer_request["to-tag"]):
        raise ValueError("NG receipt is for a different branch")
    ingress, egress = path["ids"]["from_tag"], path["ids"]["to_tag"]
    if ((opened["from_tag"], opened["to_tag"]) != ("from_tag", "to_tag")
            or (answer_request["from-tag"], answer_request["to-tag"]) != ("from_tag", "to_tag")
            or (opened["from_monologue"], opened["to_monologue"]) != (ingress, egress)
            or ingress == egress):
        raise ValueError("NG monologue pair does not match the observed direction")
    created = observed_us(opened, "created_sec", "created_usec")
    start = observed_us(opened, "observed_sec", "observed_usec")
    end = observed_us(final_reply, "luminor_rtcp_closed_sec", "luminor_rtcp_closed_usec")
    epoch, generation = opened["epoch"], opened["generation"]
    if (created != observed_us(final_reply, "created", "created_us")
            or path["created"] != [opened["created_sec"], opened["created_usec"]]
            or not created <= start < end
            or (start, end) != (path["start_us"], path["end_us"])
            or type(epoch) is not int or epoch <= 0
            or not epoch == path["epoch"] == final_reply["luminor_rtcp_epoch"]
            or not generation == path["generation"] == final_reply["luminor_rtcp_generation"]):
        raise ValueError("NG receipts do not prove a single ordered media epoch")

    identity = call["call"]
    prefix = (identity["node"], identity["generation"], identity["logical_call"],
              answered["attempt"], digest, branch)
    return window_lines(version, prefix, [
        ("open", generation, epoch, 0, created, start, ingress, egress),
        ("close", generation, epoch, 0, created, end, 0, 0),
    ])


def verify(pcap, correlated, journal, version="w1"):
    report = json.loads(correlated.read_text(encoding="utf-8"))
    if report["capture_sha256"] != sha256(pcap.read_bytes()).hexdigest():
        raise ValueError("SIP correlation does not describe this PCAP")
    calls = report["calls"]
    if report["remaining_ng_sessions"] != 0 or len(calls) != 2 or len({c["ng_id_sha256"] for c in calls}) != 2:
        raise ValueError("expected two distinct failovers and an empty final NG call list")
    wire = run_path(str(Path(__file__).with_name("check-p7-media-call-correlation.py")))
    exchanges = wire["ng_exchanges"](pcap)
    expected = [receipts(call, exchanges, version) for call in calls]
    raw = journal.read_bytes()
    if not raw.endswith(b"\n") or b"\r" in raw:
        raise ValueError("expected complete LF-terminated journal records")
    actual = raw.decode("utf-8").splitlines()
    if len(actual) != 4 or len(set(actual)) != 4 or set(actual) != {line for pair in expected for line in pair}:
        raise ValueError("journal must contain exactly one open and one close per answered attempt, with none for the refused attempts")
    if any(actual.index(opened) >= actual.index(closed) for opened, closed in expected):
        raise ValueError("journal closed an epoch before opening it")
    print("RTCP window journal: 2 confirmed opens, 2 confirmed closes, no receipts for refused attempts")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("pcap", "correlation", "journal"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--version", choices=("w1", "w2"), default="w1")
    args = parser.parse_args()
    try:
        verify(args.pcap, args.correlation, args.journal, args.version)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        parser.exit(1, f"RTCP window journal: {exc}\n")


if __name__ == "__main__":
    main()
