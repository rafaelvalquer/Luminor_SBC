"""Correlate the isolated transport failure with SIP, TM, W2 and CDR evidence."""

import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path


LAB = Path(__file__).parent
W2 = run_path(str(LAB / "check-p7-w2-deferred-sip-journal.py"))
WIRE = run_path(str(LAB / "check-p7-media-call-correlation.py"))
TM = run_path(str(LAB / "check-p7-tm-destroy-observer.py"))
require = W2["require"]
CALLER, SBC, CALLEE = "192.168.56.10", "192.168.56.20", "192.168.56.30"


@dataclass(frozen=True)
class Sip:
    frame: int
    source: str
    destination: str
    method: str
    status: str
    call_id: str
    cseq: str
    branch: str
    payload: str

    @property
    def transaction(self):
        return self.call_id, self.cseq, self.branch


def sip_events(pcap):
    fields = ("frame.number", "ip.src", "ip.dst", "sip.CSeq.method",
              "sip.Status-Code", "sip.Call-ID", "sip.CSeq.seq", "sip.Via.branch", "udp.payload")
    return [Sip(int(frame), *info) for frame, *info in WIRE["fields"](
        pcap, 'sip && (sip.CSeq.method == "INVITE" || sip.CSeq.method == "ACK" || '
        'sip.CSeq.method == "CANCEL" || sip.CSeq.method == "BYE")', *fields)]


def one(events, src, dst, method, lower, upper, *, status="", call_id=None, tx=None):
    selected = [event for event in events
                if lower < event.frame < upper
                and (event.source, event.destination, event.method, event.status) == (src, dst, method, status)
                and (call_id is None or event.call_id == call_id)
                and (tx is None or event.transaction == tx)]
    identities = {event.transaction for event in selected}
    require(len(identities) == 1 and all(selected[0].transaction),
            f"expected one SIP transaction {method} {status} on {src} → {dst}")
    return selected[0]


def require_codec(codec, *messages):
    payload_type = {"PCMA": b"8", "PCMU": b"0"}[codec]
    mapping = b"a=rtpmap:" + payload_type + b" " + codec.encode("ascii") + b"/8000"
    for event in messages:
        body = bytes.fromhex(event.payload).partition(b"\r\n\r\n")[2]
        lines = body.splitlines()
        audio = [line.split() for line in lines if line.startswith(b"m=audio ")]
        require(len(audio) == 1 and audio[0][2:] == [b"RTP/AVP", payload_type] and mapping in lines,
                "captured SDP does not match the reported codec")


def sip_teardown(events, previous, exchanges, origin, peer, report):
    offer, answer, prepare, abort, delete = exchanges
    ingress = one(events, CALLER, SBC, "INVITE", previous, offer[0])
    egress = one(events, SBC, CALLEE, "INVITE", offer[2], answer[0])
    require(ingress.call_id != egress.call_id, "expected distinct SIP dialogs")
    answered_peer = one(events, CALLEE, SBC, "INVITE", egress.frame, answer[0],
                        status="200", tx=egress.transaction)
    answered_caller = one(events, SBC, CALLER, "INVITE", answer[2], prepare[0],
                          status="200", tx=ingress.transaction)
    ids = {CALLER: ingress.call_id, CALLEE: egress.call_id}

    invite = one(events, origin, SBC, "INVITE", answer[2], prepare[0], call_id=ids[origin])
    cancel = one(events, origin, SBC, "CANCEL", prepare[2], abort[0], tx=invite.transaction)
    cancel_ok = one(events, SBC, origin, "CANCEL", cancel.frame, abort[0], status="200", tx=invite.transaction)
    require(not any(invite.frame < event.frame < cancel_ok.frame
                    and (event.source, event.destination, event.method, event.status, event.call_id)
                    == (SBC, peer, "INVITE", "", ids[peer]) for event in events),
            "a remote re-INVITE escaped before the CANCEL response")
    bye = one(events, origin, SBC, "BYE", cancel_ok.frame, delete[0], call_id=ids[origin])
    one(events, SBC, origin, "BYE", bye.frame, delete[0], status="200", tx=bye.transaction)
    failed = one(events, SBC, origin, "INVITE", abort[2], delete[0], status="487", tx=invite.transaction)
    one(events, origin, SBC, "ACK", failed.frame, delete[0], tx=invite.transaction)

    outbound = one(events, SBC, peer, "INVITE", cancel_ok.frame, delete[0], call_id=ids[peer])
    require((invite.call_id, int(invite.cseq), outbound.call_id, int(outbound.cseq))
            == (report["origin_call_id"], report["origin_invite_cseq"],
                report["peer_call_id"], report["peer_invite_cseq"]),
            "the transport probe reported a different re-INVITE")
    require_codec(report["codec"], ingress, egress, answered_peer, answered_caller, invite, outbound)
    require(invite.cseq != (ingress if origin == CALLER else egress).cseq
            and outbound.cseq != (egress if peer == CALLEE else ingress).cseq,
            "the teardown used an initial transaction instead of the re-INVITE")
    remote_final = one(events, peer, SBC, "INVITE", outbound.frame, delete[0],
                       status="488", tx=outbound.transaction)
    remote_ack = one(events, SBC, peer, "ACK", remote_final.frame, delete[0], tx=outbound.transaction)
    remote_bye = one(events, SBC, peer, "BYE", remote_ack.frame, delete[0], call_id=ids[peer])
    one(events, peer, SBC, "BYE", remote_bye.frame, delete[0], status="200", tx=remote_bye.transaction)
    return sha256(ingress.call_id.encode()).hexdigest()


def endpoint_reports(directory):
    rows = [json.loads(line) for line in (directory / "endpoints.jsonl").read_text().splitlines()]
    log = (directory / "opensips.log").read_text(encoding="utf-8", errors="replace").splitlines()
    require([row["side"] for row in rows] == [0, 1]
            and rows[0]["codec"] == rows[1]["codec"] and rows[0]["codec"] in ("PCMA", "PCMU"),
            "expected one teardown in each direction for a single codec")
    for row, peer in zip(rows, (CALLEE, CALLER), strict=True):
        error = row["transport_error"]
        require("proto_udp_send: sendto(" in error and "Permission denied(13)" in error
                and error.endswith(f"[{peer}:5060]") and log.count(error) == 1,
                "missing or ambiguous Linux UDP send error for the SIP peer")
        require(row["final"] == {"CANCEL": 200, "BYE": 200, "INVITE": 487}
                and row["sessions_remaining"] == 0, "endpoint teardown or NG drain failed")
    return rows


def verify(directory):
    pcap = directory / "call.pcap"
    event_rows = endpoint_reports(directory)
    events = sip_events(pcap)
    calls = W2["group_ng_calls"](WIRE["ng_exchanges"](pcap))
    windows = W2["journal_windows"](directory / "windows.w2")
    commercial = W2["cdr_identities"](directory / "journal")
    require(len(calls) == len(windows) == len(commercial) == 2,
            "expected exactly two SIP, W2 and commercial call incarnations")

    previous = 0
    for (digest, exchanges), (origin, peer), report in zip(
            calls, ((CALLER, CALLEE), (CALLEE, CALLER)), event_rows, strict=True):
        expected = W2["records_for_phases"](exchanges, ("aborted",))
        first_answer = exchanges[1][3]["luminor_rtcp_answer"]
        initial_tags = (first_answer["from_tag"], first_answer["to_tag"])
        prepare = exchanges[2][1]
        require((prepare["from-tag"], prepare["to-tag"]) == (initial_tags if origin == CALLER else initial_tags[::-1]),
                "NG PREPARE does not follow the originating SIP leg")
        _, generation, epoch, _, created, *_ = expected[0]
        identity, rows = windows.pop((digest, generation, epoch, created), (None, None))
        require(rows == expected, "W2 OPEN, CUT, OPEN and CLOSE do not match their NG receipts")
        sip_digest = sip_teardown(events, previous, exchanges, origin, peer, report)
        require(identity is not None and commercial.pop(sip_digest, None) == identity,
                "CLOSE W2 belongs to a different commercial CDR")
        previous = exchanges[-1][2]
    require(not windows and not commercial, "unused W2 or CDR identity")
    tm = TM["verify"](pcap, directory / "opensips.log")
    return {"codec": event_rows[0]["codec"], "calls": 2, "udp_send_errors": 2,
            "opens": 4, "cuts": 2, "closes": 2, "commercial_identities": 2, **tm}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(verify(args.evidence)))
    except (AssertionError, KeyError, OSError, ValueError) as error:
        parser.exit(1, f"W2 transport lifecycle: {error}\n")
