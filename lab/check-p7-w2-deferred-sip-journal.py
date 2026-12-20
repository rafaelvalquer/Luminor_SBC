"""Prove the direct deferred SIP call's W2 journal against captured NG receipts."""

import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path


def require(condition, label):
    if not condition:
        raise ValueError(label)


def expected_records(exchanges):
    observed_us = run_path(str(Path(__file__).with_name("check-p7-rtcp-window-journal.py")))["observed_us"]
    commands = ["offer", "answer", "offer", "codec abort", "offer", "answer", "offer", "answer", "delete"]
    require([request["command"] for _, request, _, _ in exchanges] == commands, "unexpected NG lifecycle")
    requests = [request for _, request, _, _ in exchanges]
    replies = [reply for _, _, _, reply in exchanges]
    require(all(reply.get("result") == "ok" and "warning" not in reply for reply in replies), "NG error or warning")
    require(all("via-branch" not in request for request in requests), "the direct call acquired a media branch")
    first = replies[1]["luminor_rtcp_answer"]
    generation = first["generation"]
    created = observed_us(first, "created_sec", "created_usec")
    tags = (first["from_tag"], first["to_tag"])
    pair = (first["from_monologue"], first["to_monologue"])
    require(tags[0] != tags[1] and pair[0] != pair[1], "the initial OPEN has no distinct media legs")
    require((requests[1]["from-tag"], requests[1]["to-tag"]) == tags, "initial NG tags differ from OPEN")
    stamp = observed_us(first, "observed_sec", "observed_usec")
    epoch = first["epoch"]
    require(created <= stamp and epoch > 0, "invalid initial OPEN")
    records = [("open", generation, epoch, 0, created, stamp, *pair)]

    for index, phase in ((2, "aborted"), (4, "committed"), (6, "committed")):
        prepare, settle = requests[index:index + 2]
        prepared, settled = replies[index:index + 2]
        require(prepare.get("codec-defer") == 1 and prepared.get("codec-phase") == "prepared"
                and settled.get("codec-phase") == phase, "unexpected deferred response phase")
        require(prepare["codec-transaction"] == settle["codec-transaction"]
                == prepared["codec-transaction"] == settled["codec-transaction"], "NG transaction changed between phases")
        oriented = (prepare["from-tag"], prepare["to-tag"])
        require(oriented in (tags, tags[::-1])
                and (settle["from-tag"], settle["to-tag"]) == oriented, "NG operation changed the dialog tags")
        cut, opened = prepared["luminor_rtcp_offer"], settled["luminor_rtcp_answer"]
        stop = observed_us(cut, "observed_sec", "observed_usec")
        restart = observed_us(opened, "observed_sec", "observed_usec")
        require(cut["generation"] == opened["generation"] == generation
                and cut["previous_epoch"] == epoch < cut["epoch"] < opened["epoch"]
                and stamp < stop < restart, "CUT and OPEN do not describe ordered epochs")
        require(observed_us(opened, "created_sec", "created_usec") == created, "NG call was recreated")
        require((opened["from_tag"], opened["to_tag"]) == oriented
                and (opened["from_monologue"], opened["to_monologue"]) == (pair if oriented == tags else pair[::-1]),
                "deferred OPEN changed the oriented media pair")
        records.append(("cut", generation, epoch, cut["epoch"], 0, stop, 0, 0))
        epoch, stamp = opened["epoch"], restart
        records.append(("open", generation, epoch, 0, created, stamp, *pair))

    close = replies[-1]
    end = observed_us(close, "luminor_rtcp_closed_sec", "luminor_rtcp_closed_usec")
    require(close["luminor_rtcp_generation"] == generation and close["luminor_rtcp_epoch"] == epoch
            and observed_us(close, "created", "created_us") == created and stamp < end,
            "DELETE did not close the active epoch")
    records.append(("close", generation, epoch, 0, created, end, 0, 0))
    return [tuple(map(str, (*record, serial))) for serial, record in enumerate(records, 1)]


def sip_call_digest(frames, lower, exchanges):
    offer_request, _, offer_reply, _ = exchanges[0]
    answer_request, _, answer_reply, _ = exchanges[1]
    prepare_request = exchanges[2][0]

    def select(start, end, source, destination, method, status, *, dialog=None):
        matches = {(call_id, cseq) for frame, src, dst, verb, code, call_id, cseq in frames
                   if start < int(frame) < end and (src, dst, verb, code) == (source, destination, method, status)
                   and (dialog is None or (call_id, cseq) == dialog)}
        require(len(matches) == 1, f"ambiguous SIP {method or status} on {source} → {destination}")
        return matches.pop()

    caller, sbc, peer = "192.168.56.10", "192.168.56.20", "192.168.56.30"
    inbound = select(lower, offer_request, caller, sbc, "INVITE", "")
    outbound = select(offer_reply, answer_request, sbc, peer, "INVITE", "")
    require(inbound[0] != outbound[0], "initial SIP legs share Call-ID")
    select(offer_reply, answer_request, peer, sbc, "", "200", dialog=outbound)
    select(answer_reply, prepare_request, sbc, caller, "", "200", dialog=inbound)
    return sha256(inbound[0].encode()).hexdigest()


def cdr_identities(cdr):
    grouped = defaultdict(list)
    for line in cdr.read_text(encoding="ascii").splitlines():
        row = line.split("|")
        require(len(row) == 12, "unexpected CDR journal format in the direct SIP fixture")
        grouped[row[3]].append(row)

    expected = {("cdr.started", "0", "0"), ("cdr.answered", "200", "0"), ("cdr.ended", "200", "0"),
                ("cdr.started", "0", "1"), ("cdr.ended", "200", "1")}
    identities = {}
    for digest, rows in grouped.items():
        keys = {tuple(row[:3]) for row in rows}
        require(len(keys) == 1 and len(rows) == len(expected)
                and len({row[6] for row in rows}) == len(expected)
                and {(row[5], row[9], row[11]) for row in rows} == expected,
                "CDR must contain one completed commercial call and one answered attempt")
        identities[digest] = keys.pop()
    require(len(set(identities.values())) == len(identities), "the CDR reused a commercial identity")
    return identities


def retried_exchanges(pcap, wire):
    """Use both sides of the isolated proxy to prove lost replies and retries."""
    packets = wire["fields"](pcap, "(udp.port == 2223 || udp.port == 2233) && udp.payload",
                             "frame.number", "udp.srcport", "udp.dstport", "udp.payload")
    by_cookie = defaultdict(lambda: defaultdict(list))
    for frame, src, dst, raw in packets:
        cookie, separator, body = bytes.fromhex(raw).partition(b" ")
        require(cookie and separator, "NG packet lacks its cookie")
        if dst == "2223":
            leg = "request"
        elif src == "2223":
            leg = "response"
        elif dst == "2233":
            leg = "backend_request"
        else:
            require(src == "2233", "unexpected port in the NG proxy trace")
            leg = "backend_response"
        by_cookie[cookie][leg].append((int(frame), body))

    missing = {}
    exchanges = []
    recovered = dropped = 0
    for legs in by_cookie.values():
        requests, upstream = legs["request"], legs["backend_request"]
        downstream, replies = legs["backend_response"], legs["response"]
        require(requests and len(requests) == len(upstream) == len(downstream),
                "incomplete NG traffic between the proxy and RTPengine")
        frame, request_bytes = requests[0]
        reply_bytes = downstream[0][1]
        for (start, client), (q, backend), (a, response) in zip(requests, upstream, downstream, strict=True):
            require(start < q < a and client == backend == request_bytes and response == reply_bytes,
                    "same-cookie NG retransmission changed payload or reply")
        request, reply = wire["decode"](request_bytes), wire["decode"](reply_bytes)
        selected = reply.get("codec-phase") in ("prepared", "committed", "aborted")
        if not replies:
            require(selected and request_bytes not in missing and len(requests) == 2,
                    "unexpected unrecovered NG cookie")
            missing[request_bytes] = frame, downstream[-1][0], reply_bytes
            dropped += len(downstream)
            continue
        require(len(replies) == 1 and len(requests) == 1 and downstream[0][0] < replies[0][0] and
                replies[0][1] == reply_bytes, "NG proxy forwarded an inconsistent reply")
        if selected:
            require(request_bytes in missing, "a deferred NG phase bypassed the requested loss")
            frame, lost_frame, lost_reply = missing.pop(request_bytes)
            require(lost_frame < requests[0][0] and lost_reply == reply_bytes,
                    "fresh-cookie NG retry changed the confirmed reply")
            recovered += 1
        exchanges.append((frame, request, replies[0][0], reply))
    require(not missing and recovered > 0, "NG receipt was never recovered under a fresh cookie")
    exchanges.sort(key=lambda exchange: exchange[0])
    return exchanges, recovered, dropped


def verify(pcap, journal, cdr, ng_retries=False):
    lab = Path(__file__).parent
    wire = run_path(str(lab / "check-p7-media-call-correlation.py"))
    sip = wire["fields"](pcap, 'sip.CSeq.method == "INVITE"', "frame.number", "ip.src", "ip.dst",
                         "sip.Method", "sip.Status-Code", "sip.Call-ID", "sip.CSeq.seq")
    commercial = cdr_identities(cdr)
    current = defaultdict(list)
    calls = []
    exchanges, recovered, dropped = (retried_exchanges(pcap, wire) if ng_retries else
                                     (wire["ng_exchanges"](pcap), 0, 0))
    for exchange in exchanges:
        request = exchange[1]
        if request["command"] in ("offer", "answer", "codec abort", "delete"):
            digest = sha256(request["call-id"].encode()).hexdigest()
            current[digest].append(exchange)
            if request["command"] == "delete":
                calls.append((digest, current.pop(digest)))
    require(not current and len(calls) in (2, 3), "expected bilateral SIP scenarios and optional CANCEL")
    if ng_retries:
        require(recovered == len(calls) * 6 and dropped == recovered * 2,
                "every PREPARE, COMMIT and ABORT must recover after two withheld replies")

    raw = journal.read_bytes()
    require(raw.endswith(b"\n") and b"\r" not in raw, "journal contains an incomplete record")
    actual = defaultdict(list)
    for line in raw.decode("ascii").splitlines():
        version, node, startup, call, attempt, digest, branch, *record = line.split("|")
        require(version == "w2" and node == "fixture-node" and attempt == "1" and branch == "-"
                and len(record) == 9, "unexpected W2 journal identity or record shape")
        actual[(node, startup, call, attempt, digest)].append(tuple(record))

    # The direct SIP fixture can reuse an NG Call-ID after DELETE. Correlate
    # incarnations by process generation, first epoch and creation timestamp.
    by_window = {}
    for (node, startup, call, _, digest), records in actual.items():
        kind, generation, epoch, _, created, *_ = records[0]
        key = (digest, generation, epoch, created)
        require(kind == "open" and key not in by_window, "journal reopened a call identity or lacks initial OPEN")
        by_window[key] = (node, startup, call), records
    require(len(by_window) == len(calls), "journal does not correlate one-to-one to captured NG calls")
    previous_close = 0
    for digest, exchanges in calls:
        expected = expected_records(exchanges)
        _, generation, epoch, _, created, *_ = expected[0]
        identity, records = by_window.pop((digest, generation, epoch, created), (None, None))
        require(records == expected,
                f"journal differs from captured NG receipts for {digest}")
        sip_digest = sip_call_digest(sip, previous_close, exchanges)
        require(commercial.pop(sip_digest, None) == identity, "W2 commercial identity differs from captured SIP and CDR")
        previous_close = exchanges[-1][2]
    require(not commercial, "CDR contains a commercial call absent from the W2 proof")
    print(json.dumps({"calls": len(calls), "windows": sum(map(len, actual.values())),
                      "cuts": len(calls) * 3, "opens": len(calls) * 4,
                      "opens_after_abort": len(calls), "closes": len(calls),
                      "commercial_identities": len(calls), "fresh_ng_cookies": recovered,
                      "withheld_ng_replies": dropped}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pcap", type=Path)
    parser.add_argument("journal", type=Path)
    parser.add_argument("cdr", type=Path)
    parser.add_argument("--ng-retries", action="store_true")
    args = parser.parse_args()
    try:
        verify(args.pcap, args.journal, args.cdr, args.ng_retries)
    except (AssertionError, KeyError, OSError, ValueError) as error:
        parser.exit(1, f"Deferred SIP W2 journal: {error}\n")
