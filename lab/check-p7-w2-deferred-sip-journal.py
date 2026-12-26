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


def expected_records(exchanges, reliable=False):
    phases = ("committed",) if reliable else ("aborted", "committed", "committed")
    return records_for_phases(exchanges, phases)


def records_for_phases(exchanges, phases, *, branch=None):
    observed_us = run_path(str(Path(__file__).with_name("check-p7-rtcp-window-journal.py")))["observed_us"]
    commands = ["offer", "answer"]
    for phase in phases:
        commands.extend(("offer", "codec abort" if phase == "aborted" else "answer"))
    commands.append("delete")
    require([request["command"] for _, request, _, _ in exchanges] == commands, "unexpected NG lifecycle")
    requests = [request for _, request, _, _ in exchanges]
    replies = [reply for _, _, _, reply in exchanges]
    require(all(reply.get("result") == "ok" and "warning" not in reply for reply in replies), "NG error or warning")
    require([request.get("via-branch") for request in requests] ==
            [branch, branch, *([None] * (len(requests) - 2))], "unexpected branch selection in NG lifecycle")
    first = replies[1]["luminor_rtcp_answer"]
    require(first.get("via_branch") == branch, "initial OPEN names a different branch")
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

    for index, phase in zip(range(2, len(commands) - 1, 2), phases, strict=True):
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
        require(prepare.get("codec-rtcp-branch") == cut.get("via_branch") == opened.get("via_branch") == branch,
                "deferred receipts name a different branch")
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


def sip_call_digest(frames, lower, exchanges, reliable=False, *, peer="192.168.56.30"):
    offer_request, _, offer_reply, _ = exchanges[0]
    answer_request, _, answer_reply, _ = exchanges[1]
    prepare_request = exchanges[2][0]

    def select(start, end, source, destination, method, status, *, dialog=None):
        matches = {(call_id, cseq) for frame, src, dst, verb, code, call_id, cseq in frames
                   if start < int(frame) < end and (src, dst, verb, code) == (source, destination, method, status)
                   and (dialog is None or (call_id, cseq) == dialog)}
        require(len(matches) == 1, f"ambiguous SIP {method or status} on {source} → {destination}")
        return matches.pop()

    caller, sbc = "192.168.56.10", "192.168.56.20"
    inbound = select(lower, offer_request, caller, sbc, "INVITE", "")
    outbound = select(offer_reply, answer_request, sbc, peer, "INVITE", "")
    require(inbound[0] != outbound[0], "initial SIP legs share Call-ID")
    select(offer_reply, answer_request, peer, sbc, "", "200", dialog=outbound)
    select(answer_reply, prepare_request, sbc, caller, "", "200", dialog=inbound)

    if reliable:
        _, _, prepared_reply, _ = exchanges[2]
        commit_request, _, commit_reply, _ = exchanges[3]
        delete_request = exchanges[-1][0]
        early_in = [(int(frame), src, call_id, cseq) for frame, src, dst, verb, code, call_id, cseq in frames
                    if prepared_reply < int(frame) < commit_request and (dst, verb, code) == (sbc, "", "183")]
        require(len(early_in) == 1 and early_in[0][1] in (caller, peer),
                "W2 COMMIT did not follow a reliable 183 from the re-INVITE peer")
        frame, source, call_id, cseq = early_in[0]
        destination = peer if source == caller else caller
        dialogs = {caller: inbound[0], peer: outbound[0]}
        reinvite_in = select(answer_reply, prepare_request, destination, sbc, "INVITE", "")
        reinvite_out = select(prepared_reply, frame, sbc, source, "INVITE", "")
        require(reinvite_in[0] == dialogs[destination] and reinvite_out == (dialogs[source], cseq)
                and call_id == reinvite_out[0], "183 did not answer the captured re-INVITE")
        select(commit_reply, delete_request, sbc, destination, "", "183", dialog=reinvite_in)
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


def group_ng_calls(exchanges):
    current = defaultdict(list)
    calls = []
    for exchange in exchanges:
        request = exchange[1]
        if request["command"] in ("offer", "answer", "codec abort", "delete"):
            digest = sha256(request["call-id"].encode()).hexdigest()
            current[digest].append(exchange)
            if request["command"] == "delete":
                calls.append((digest, current.pop(digest)))
    require(not current, "NG call lacks DELETE")
    return calls


def journal_windows(journal):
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
    return by_window


def verify(pcap, journal, cdr, ng_retries=False, reliable=False):
    lab = Path(__file__).parent
    wire = run_path(str(lab / "check-p7-media-call-correlation.py"))
    sip = wire["fields"](pcap, 'sip.CSeq.method == "INVITE"', "frame.number", "ip.src", "ip.dst",
                         "sip.Method", "sip.Status-Code", "sip.Call-ID", "sip.CSeq.seq")
    commercial = cdr_identities(cdr)
    exchanges, recovered, dropped = (retried_exchanges(pcap, wire) if ng_retries else
                                     (wire["ng_exchanges"](pcap), 0, 0))
    calls = group_ng_calls(exchanges)
    require(len(calls) in ((2,) if reliable else (2, 3)),
            "expected bilateral SIP scenarios and optional CANCEL")
    if ng_retries:
        require(recovered == len(calls) * 6 and dropped == recovered * 2,
                "every PREPARE, COMMIT and ABORT must recover after two withheld replies")
    by_window = journal_windows(journal)
    require(len(by_window) == len(calls), "journal does not correlate one-to-one to captured NG calls")
    previous_close = 0
    totals = defaultdict(int)
    for digest, exchanges in calls:
        expected = expected_records(exchanges, reliable)
        _, generation, epoch, _, created, *_ = expected[0]
        identity, records = by_window.pop((digest, generation, epoch, created), (None, None))
        require(records == expected,
                f"journal differs from captured NG receipts for {digest}")
        sip_digest = sip_call_digest(sip, previous_close, exchanges, reliable)
        require(commercial.pop(sip_digest, None) == identity, "W2 commercial identity differs from captured SIP and CDR")
        for record in expected:
            totals[record[0]] += 1
        previous_close = exchanges[-1][2]
    require(not commercial, "CDR contains a commercial call absent from the W2 proof")
    print(json.dumps({"calls": len(calls), "windows": sum(totals.values()),
                      "cuts": totals["cut"], "opens": totals["open"],
                      "opens_after_abort": 0 if reliable else len(calls), "closes": totals["close"],
                      "commercial_identities": len(calls), "fresh_ng_cookies": recovered,
                      "withheld_ng_replies": dropped}))


def verify_failover(pcap, journal, cdr):
    wire = run_path(str(Path(__file__).with_name("check-p7-media-call-correlation.py")))
    exchanges = sorted(wire["ng_exchanges"](pcap))
    commands = {"offer", "answer", "codec abort", "delete"}
    lifecycle = [exchange for exchange in exchanges if exchange[1]["command"] in commands]
    require(len({request["call-id"] for _, request, _, _ in lifecycle}) == 1, "NG identity changed")
    require([row[1]["command"] for row in lifecycle[:2]] == ["offer", "delete"] and
            lifecycle[1][3].get("result") == "ok" and lifecycle[1][1].get("delete-delay") == 0,
            "primary attempt did not retire before the alternate")
    winner = lifecycle[2:]
    expected = records_for_phases(winner, ("aborted", "committed"), branch="br2")
    digest = sha256(winner[0][1]["call-id"].encode()).hexdigest()
    sip = wire["fields"](pcap, 'sip.CSeq.method == "INVITE"', "frame.number", "ip.src", "ip.dst",
                         "sip.Method", "sip.Status-Code", "sip.Call-ID", "sip.CSeq.seq")
    caller = sip_call_digest(sip, 0, winner, peer="192.168.56.31")
    rows = [line.split("|") for line in cdr.read_text(encoding="ascii").splitlines()]
    identity = tuple(rows[0][:3])
    require(len(rows) == 7 and all(len(row) == 12 and tuple(row[:3]) == identity and row[3] == caller
                                   for row in rows), "unexpected commercial call identity")
    require({(row[5], row[9], row[11]) for row in rows if row[11] != "0"} ==
            {("cdr.started", "0", "1"), ("cdr.ended", "503", "1"),
             ("cdr.started", "0", "2"), ("cdr.ended", "200", "2")}, "attempt outcomes differ")
    prefix = ("w2", *identity, "2", digest, "br2")
    require(journal.read_text(encoding="ascii").splitlines() ==
            ["|".join((*prefix, *record)) for record in expected],
            "journal does not match the winning attempt's CUT, OPEN and CLOSE receipts")
    print(json.dumps({"branch": "br2", "attempt": 2, "cuts": 2, "opens": 3, "closes": 1}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pcap", type=Path)
    parser.add_argument("journal", type=Path)
    parser.add_argument("cdr", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--ng-retries", action="store_true")
    mode.add_argument("--reliable", action="store_true")
    mode.add_argument("--failover-branch", action="store_true")
    args = parser.parse_args()
    try:
        if args.failover_branch:
            verify_failover(args.pcap, args.journal, args.cdr)
        else:
            verify(args.pcap, args.journal, args.cdr, args.ng_retries, args.reliable)
    except (AssertionError, KeyError, OSError, ValueError) as error:
        parser.exit(1, f"Deferred SIP W2 journal: {error}\n")
