"""Verify native RTCP receipts through SIP renegotiation in the isolated fixture."""

import argparse
from hashlib import sha256
import ipaddress
import json
from pathlib import Path
from runpy import run_path


def need(condition, message):
    if not condition:
        raise ValueError(message)


def data_rows(path):
    return [line.split("|") for line in path.read_text(encoding="utf-8").splitlines()]


def lane(pcap, cdr, routing, exchanges, wire, endpoints, reverse, journal_check, version):
    stamp = journal_check["observed_us"]
    caller, primary, peer = endpoints
    sbc = wire["SBC"]

    def sip(query):
        return [(int(frame), call_id) for frame, call_id in
                wire["fields"](pcap, query, "frame.number", "sip.Call-ID")]

    def invites(src, dst):
        return sip(f'sip.Method == "INVITE" && ip.src == {src} && ip.dst == {dst}')

    first, inbound_id = invites(caller, sbc)[0]
    [(original, primary_id)] = invites(sbc, primary)
    retry, outbound_id = invites(sbc, peer)[0]
    [(refused, refused_id)] = sip(f"sip.Status-Code == 503 && ip.src == {primary} && ip.dst == {sbc}")
    need(len({inbound_id, primary_id, outbound_id}) == 3 and primary_id == refused_id,
         "SIP legs or rejected destination do not match")
    peer_ok, ok_id = sip(f'sip.Status-Code == 200 && sip.CSeq.method == "INVITE" && ip.src == {peer}')[0]
    caller_ok, confirmed_id = sip(f'sip.Status-Code == 200 && sip.CSeq.method == "INVITE" && ip.dst == {caller}')[0]
    need((ok_id, confirmed_id) == (outbound_id, inbound_id), "initial SIP answer has unexpected identity")

    origin, remote = (peer, caller) if reverse else (caller, peer)
    origin_id, remote_id = (outbound_id, inbound_id) if reverse else (inbound_id, outbound_id)
    in_reinvite = [row for row in invites(origin, sbc) if row[0] > caller_ok]
    out_reinvite = [row for row in invites(sbc, remote) if row[0] > caller_ok]
    [(reinvite, re_id)], [(forwarded, forward_id)] = in_reinvite, out_reinvite
    [(peer_replied, reply_id)] = [row for row in sip(
        f'sip.Status-Code == 200 && sip.CSeq.method == "INVITE" && ip.src == {remote} && ip.dst == {sbc}')
        if row[0] > forwarded]
    [(origin_replied, settled_id)] = [row for row in sip(
        f'sip.Status-Code == 200 && sip.CSeq.method == "INVITE" && ip.src == {sbc} && ip.dst == {origin}')
        if row[0] > peer_replied]
    need((re_id, forward_id, reply_id, settled_id) == (origin_id, remote_id, remote_id, origin_id),
         "re-INVITE replaced or crossed a SIP dialog")
    [(bye, bye_id)] = sip(f'sip.Method == "BYE" && ip.src == {caller} && ip.dst == {sbc}')
    need(bye_id == inbound_id and origin_replied < bye, "missing ordered established BYE")

    digest = sha256(inbound_id.encode()).hexdigest()
    events = [row for row in cdr if row[3] == digest]
    keys = {tuple(row[:3]) for row in events}
    need(len(keys) == 1 and len(events) == 7 and len({row[6] for row in events}) == 7 and
         {(row[5], row[-1], row[9]) for row in events} == {
             ("cdr.started", "0", "0"), ("cdr.answered", "0", "200"), ("cdr.ended", "0", "200"),
             ("cdr.started", "1", "0"), ("cdr.ended", "1", "503"),
             ("cdr.started", "2", "0"), ("cdr.ended", "2", "200"),
         }, "CDR commercial attempt did not survive renegotiation")
    identity, = keys
    routes = [row for row in routing if tuple(row[1:4]) == identity]
    need(len(routes) == 2 and sorted((row[0], row[4], row[11], row[-1]) for row in routes) ==
         [("r1", "1", primary, "0"), ("r1", "2", peer, "503")], "routing attempt identity mismatch")

    ng_id, = {request["call-id"] for frame, request, reply, _ in exchanges
              if request["command"] == "offer" and first < frame < reply < original
              and f"c=IN IP4 {caller}" in request["sdp"].splitlines()}
    events = [row for row in exchanges if row[1].get("call-id") == ng_id
              and row[1]["command"] in {"offer", "answer", "delete"}]
    need([row[1]["command"] for row in events] ==
         ["offer", "delete", "offer", "answer", "offer", "answer", "delete"], "unexpected NG lifecycle")
    o1, failed, o2, a1, ro, ra, stop = events
    need(all(row[3].get("result") == "ok" and "warning" not in row[3] for row in events),
         "NG operation failed")
    need(first < o1[0] < o1[2] < original < refused < failed[0] < failed[2] < o2[0] < o2[2] < retry
         < peer_ok < a1[0] < a1[2] < caller_ok < reinvite < ro[0] < ro[2] < forwarded
         < peer_replied < ra[0] < ra[2] < origin_replied < bye < stop[0] < stop[2],
         "NG operations are outside the observed SIP transitions")
    need(f"c=IN IP4 {origin}" in ro[1]["sdp"].splitlines() and
         f"c=IN IP4 {remote}" in ra[1]["sdp"].splitlines(), "NG reoffer direction does not match SIP")

    first_open, cut, reopened = (a1[3]["luminor_rtcp_answer"], ro[3]["luminor_rtcp_offer"],
                                 ra[3]["luminor_rtcp_answer"])
    closed = stop[3]
    branch = a1[1]["via-branch"]
    need(branch == o2[1]["via-branch"] == first_open["via_branch"] == reopened["via_branch"] and
         branch != o1[1].get("via-branch") and ra[1].get("via-branch", branch) == branch and
         "via-branch" not in stop[1], "unexpected NG branch")
    tags = ("from_tag", "to_tag")
    pair = first_open["from_monologue"], first_open["to_monologue"]
    ordered_tags = tags[::-1] if reverse else tags
    for request, reply, expected_tags, expected_ids in (
        (a1[1], first_open, tags, pair),
        (ra[1], reopened, ordered_tags, pair[::-1] if reverse else pair),
    ):
        need((request["from-tag"], request["to-tag"]) == (reply["from_tag"], reply["to_tag"]) ==
             expected_tags and (reply["from_monologue"], reply["to_monologue"]) == expected_ids,
             "NG receipts did not preserve the oriented monologue IDs")
    need(pair[0] != pair[1], "monologue IDs must differ")
    generation = first_open["generation"]
    need(generation == cut["generation"] == reopened["generation"] == closed["luminor_rtcp_generation"],
         "RTPengine process changed across the re-INVITE")
    created = stamp(first_open, "created_sec", "created_usec")
    need(created == stamp(reopened, "created_sec", "created_usec") == stamp(closed, "created", "created_us"),
         "NG session was recreated during the re-INVITE")
    initial_epoch, pending, final_epoch = first_open["epoch"], cut["epoch"], reopened["epoch"]
    need(0 < initial_epoch == cut["previous_epoch"] < pending < final_epoch == closed["luminor_rtcp_epoch"],
         "NG epochs are not monotonic")
    start = stamp(first_open, "observed_sec", "observed_usec")
    end_first = stamp(cut, "observed_sec", "observed_usec")
    restart = stamp(reopened, "observed_sec", "observed_usec")
    end = stamp(closed, "luminor_rtcp_closed_sec", "luminor_rtcp_closed_usec")
    need(created <= start < end_first < restart < end, "NG receipt timestamps overlap or are not ordered")

    digest = sha256(ng_id.encode()).hexdigest()
    prefix = (*identity, 2, digest, branch)
    records = [
        ("open", generation, initial_epoch, 0, created, start, *pair),
        ("cut", generation, initial_epoch, pending, 0, end_first, 0, 0),
        ("open", generation, final_epoch, 0, created, restart, *pair),
        ("close", generation, final_epoch, 0, created, end, 0, 0),
    ]
    return {
        "digest": digest, "lines": journal_check["window_lines"](version, prefix, records),
        "generation": generation, "created": divmod(created, 1_000_000),
        "paths": {caller: pair, peer: pair[::-1]},
        "epochs": {initial_epoch: (start, end_first), pending: (end_first, restart), final_epoch: (restart, end)},
        "pending": pending,
    }


def hep_windows(pcap, wire, hep, lanes, payload_file=None):
    by_digest = {call["digest"]: call for call in lanes}
    reports = {digest: set() for digest in by_digest}
    payloads = (payload_file.read_text(encoding="ascii").splitlines() if payload_file is not None
                else [payload for (payload,) in wire["fields"](pcap, "udp.dstport == 19063", "udp.payload")])
    for payload in payloads:
        chunks = hep["chunks"](bytes.fromhex(payload))
        need(chunks[1] == b"\x02" and chunks[2] == b"\x11" and chunks[11] == b"\x05" and
             int.from_bytes(chunks[12], "big") == 271, "unexpected RTCP HEP envelope")
        call_digest = sha256(chunks[17]).hexdigest()
        call = by_digest[call_digest]
        message = json.loads(chunks[15])
        path = message["luminor_path"]
        pair = call["paths"][str(ipaddress.IPv4Address(chunks[3]))]
        need(str(ipaddress.IPv4Address(chunks[4])) == wire["SBC"] and
             (path["source_monologue"], path["destination_monologue"]) == pair and
             (path["created_sec"], path["created_usec"]) == call["created"] and
             path["generation"] == call["generation"] and path["version"] == 3,
             "HEP metadata does not match oriented test media path")
        observed = int.from_bytes(chunks[9], "big") * 1_000_000 + int.from_bytes(chunks[10], "big")
        epoch = path["epoch"]
        start, end = call["epochs"][epoch]
        need(start <= observed < end, "HEP report timestamp is outside its receipt epoch")
        reports[call_digest].add((epoch, pair[0]))
    for digest, call in by_digest.items():
        # Reports during the pending epoch are permitted on the wire, but
        # only epochs with open/close journal evidence can be attributed.
        confirmed = set(call["epochs"]) - {call["pending"]}
        expected = {(epoch, pair[0]) for epoch in confirmed for pair in call["paths"].values()}
        need(expected <= reports[digest], "missing media proof in a confirmed epoch or direction")


def verify(pcap, journal, cdr_path, routing_path, version="w1", payload_file=None):
    root = Path(__file__).parent
    wire = run_path(str(root / "check-p7-media-call-correlation.py"))
    journal_check = run_path(str(root / "check-p7-rtcp-window-journal.py"))
    hep = run_path(str(root / "check-p7-rtcp-hep.py"))
    exchanges = wire["ng_exchanges"](pcap)
    need(exchanges[-1][1]["command"] == "list" and exchanges[-1][3]["calls"] == [],
         "unexpected NG sessions after BYE")
    cdr, routing = data_rows(cdr_path), data_rows(routing_path)
    need(len(cdr) == 14 and len(routing) == 4, "unexpected CDR or routing row count")
    lanes = [
        lane(pcap, cdr, routing, exchanges, wire, addresses, bool(index), journal_check, version)
        for index, addresses in enumerate((
            (wire["CALLER"], wire["PRIMARY"], wire["ALTERNATE"]),
            ("192.168.56.11", "192.168.56.32", "192.168.56.33"),
        ))
    ]
    need(len({call["digest"] for call in lanes}) == 2, "calls do not have independent NG identities")
    raw = journal.read_bytes()
    need(raw.endswith(b"\n") and b"\r" not in raw, "journal contains partial or malformed lines")
    lines = raw.decode("utf-8").splitlines()
    expected = {line for call in lanes for line in call["lines"]}
    need(len(lines) == len(expected) == 8 and set(lines) == expected,
         "unexpected or missing window record, including refused attempts")
    for call in lanes:
        need([line for line in lines if line in call["lines"]] == call["lines"],
             "journal records were reordered")
    hep_windows(pcap, wire, hep, lanes, payload_file)
    print("RTCP re-INVITE journal: both directions, 4 opens, 2 cuts, 2 closes, no refused attempts")
    return lanes


def export_bindings(lanes, path):
    bindings = []
    for lane in lanes:
        lines = [line.split("|") for line in lane["lines"]]
        for opened, ended in zip(lines[::2], lines[1::2], strict=True):
            bindings.append({
                "session": opened[5], "boot": opened[2], "logical_call": opened[3],
                "attempt": int(opened[4]), "ng_branch": opened[6], "rtp_generation": opened[8],
                "rtp_epoch": int(opened[9]), "created_us": int(opened[11]),
                "start_us": int(opened[12]), "end_us": int(ended[12]),
                "ingress": int(opened[13]), "egress": int(opened[14]),
            })
    with path.open("x", encoding="utf-8") as output:
        print(json.dumps(bindings, indent=2, sort_keys=True), file=output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("pcap", "journal", "cdr", "routing"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--bindings", type=Path, help="export witnessed windows for the PostgreSQL replay")
    parser.add_argument("--hep-payloads", type=Path, help="authenticated HEP payloads from the Unix capture queue, one hex packet per line")
    parser.add_argument("--version", choices=("w1", "w2"), default="w1")
    args = parser.parse_args()
    try:
        lanes = verify(args.pcap, args.journal, args.cdr, args.routing, args.version, args.hep_payloads)
        if args.bindings:
            export_bindings(lanes, args.bindings)
    except (AssertionError, IndexError, KeyError, OSError, TypeError, ValueError) as exc:
        parser.exit(1, f"RTCP re-INVITE journal: {exc}\n")


if __name__ == "__main__":
    main()
