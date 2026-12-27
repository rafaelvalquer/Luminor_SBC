"""Compare native HEP3 with independent loopback SIP packets entirely in memory."""
from collections import Counter
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import select
import socket
import struct
import subprocess
import sys
import time

from sip_ladder_correlation import canonical_identity

def profile(repo, path, scenario):
    template = repo / "engines/opensips/templates/p1-trunks.example.json"
    data = json.loads(template.read_text())
    if scenario in ("bye-481", "reinvite"):
        path.write_text(json.dumps(data))
        return
    data["route_groups"] = {"operators": {
        "strategy": "least_cost", "currency": "BRL",
        "members": [{"trunk": name, "priority": n, "cost_micros_per_minute": n * 10}
                    for n, name in enumerate(("operator_a", "operator_b"), 1)],
        "failover": {"retries": 1, "responses": [503]},
    }}
    data["routes"][0] = {"inbound": "pbx", "number": "7000", "route_group": "operators"}
    path.write_text(json.dumps(data))


def sip_key(payload, source, destination, sport, dport):
    head, sep, _ = payload.partition(b"\r\n\r\n")
    assert sep
    first, *lines = head.split(b"\r\n")
    headers = {}
    for line in lines:
        name, sep, value = line.partition(b":")
        if sep:
            headers.setdefault(name.lower(), value.strip())
    cseq, method = headers[b"cseq"].decode("ascii").split()
    status = int(first.split()[1]) if first.startswith(b"SIP/2.0 ") else 0
    def tag(name):
        match = re.search(rb";\s*tag=([^;\s>]+)", headers[name], re.I)
        return match[1] if match else b""
    # Anonymize identities before retaining metadata, including diagnostic output.
    dialog = tuple(hashlib.sha256(x).hexdigest() for x in
                   (headers[b"call-id"], tag(b"from"), tag(b"to")))
    return (socket.inet_ntoa(source), socket.inet_ntoa(destination), sport, dport,
            method, status, int(cseq), *dialog)


def wire_message(frame):
    if frame[12:14] != b"\x08\x00" or frame[23] != 17:
        return None
    udp = 14 + (frame[14] & 15) * 4
    sport, dport, length = struct.unpack_from("!HHH", frame, udp)
    if sport == dport == 5060:
        return "sip", sip_key(frame[udp + 8:udp + length], frame[26:30], frame[30:34], sport, dport)
    if dport == 9060:
        assert sport == 9061 and frame[26:34] == socket.inet_aton("127.0.0.1") * 2
        return "hep", frame[udp + 8:udp + length]
    return None


def hep_event(frame):
    assert frame[:4] == b"HEP3" and int.from_bytes(frame[4:6], "big") == len(frame)
    chunks = {}
    offset = 6
    while offset < len(frame):
        vendor, kind, length = struct.unpack_from("!HHH", frame, offset)
        assert length >= 6 and offset + length <= len(frame)
        if vendor == 0:
            chunks[kind] = frame[offset + 6:offset + length]
        offset += length
    assert chunks[2] == b"\x11" and chunks[11] == b"\x01"
    ts = int.from_bytes(chunks[9], "big") + int.from_bytes(chunks[10], "big") / 1e6
    assert abs(ts - time.time()) < 5
    ident = canonical_identity(chunks[17], len(frame))
    assert ident.startswith("fixture-node:"), "missing logical correlation"
    return ident, sip_key(chunks[15], chunks[3], chunks[4],
                          int.from_bytes(chunks[7], "big"), int.from_bytes(chunks[8], "big"))


def reject_retransmitted_offer(repo):
    fixture = runpy.run_path(str(repo / "lab/check-p2-deferred-reinvite-sip.py"))
    with ExitStack() as stack:
        call = fixture["Call"](stack)
        call.setup()
        receiver, sender = call.legs
        seq, branch = sender.send_request("INVITE", body=sender.sdp("sendonly"))
        first = fixture["forwarded_invite"](sender, receiver, call_id=receiver.call_id)
        repeated = fixture["expect"](receiver.sip, "INVITE", cseq=first.fields["cseq"], call_id=receiver.call_id)
        assert repeated.fields["via"] == first.fields["via"] and repeated.body == first.body
        receiver.send_reply(repeated, "488 Not Acceptable Here")
        fixture["expect"](sender.sip, "SIP/2.0", cseq=f"{seq} INVITE", status=488, call_id=sender.call_id)
        sender.send_request("ACK", branch=branch, cseq=seq)
        fixture["expect"](receiver.sip, "ACK", cseq=repeated.fields["cseq"].replace("INVITE", "ACK"),
                          call_id=receiver.call_id)
        call.sample("rollback")
        assert call.received["rollback"] == [fixture["WIDTH"]] * 2
        call.finish()


def capture(repo, journal, scenario):
    command = [sys.executable, str(repo / "lab/check-cdr-evi-failure.py"),
               "bye-481" if scenario == "bye-481" else "failover"]
    if scenario == "reinvite":
        command = [sys.executable, __file__, "drive", str(repo), str(journal), scenario]
    if scenario == "absent":
        subprocess.run(command, check=True, timeout=15)
        rows = [line.split("|") for line in journal.read_text().splitlines()]
        assert len(rows) == 7 and {int(r[-1]) for r in rows} == {0, 1, 2}
        print(json.dumps({"scenario": scenario, "cdr": 7, "hep_listener": False}))
        return
    with ExitStack() as stack:
        wire = stack.enter_context(socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0800)))
        wire.bind(("lo", 0))
        passive = scenario == "disabled" or os.environ.get("LUMINOR_LADDER_PASSIVE") == "1"
        hep = None
        if not passive:
            hep = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            hep.bind(("127.0.0.1", 9060))
        wire_counts = Counter()
        hep_counts = Counter()
        correlations = set()
        ingress_by_correlation = {}
        invite_sent = invite_answer = 0.0
        with subprocess.Popen(command) as call:
            try:
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    ready, _, _ = select.select((wire,) if passive else (wire, hep), (), (), .25)
                    if call.poll() is not None and not ready:
                        break
                    hep_frame = None
                    if wire in ready:
                        frame, address = wire.recvfrom(65535)
                        if address[2] != socket.PACKET_OUTGOING:
                            event = wire_message(frame)
                            if event and event[0] == "sip":
                                wire_counts[event[1]] += 1
                                key = event[1]
                                if not invite_sent and key[:2] == ("192.168.56.10", "192.168.56.20") and key[4:6] == ("INVITE", 0):
                                    invite_sent = time.monotonic()
                                if not invite_answer and key[:2] == ("192.168.56.20", "192.168.56.10") and key[4:6] == ("INVITE", 200):
                                    invite_answer = time.monotonic()
                            elif passive and event and event[0] == "hep":
                                hep_frame = event[1]
                    if hep in ready:
                        hep_frame, source = hep.recvfrom(65535)
                        assert source == ("127.0.0.1", 9061)
                    if hep_frame is not None:
                        correlation, key = hep_event(hep_frame)
                        correlations.add(correlation)
                        if key[0] == "192.168.56.10" and key[4:6] == ("INVITE", 0):
                            assert ingress_by_correlation.setdefault(correlation, key[7]) == key[7]
                        hep_counts[key] += 1
                assert call.poll() == 0, "failover SIP did not finish"
            finally:
                if call.poll() is None:
                    call.kill()
        setup_ms = round((invite_answer - invite_sent) * 1000, 2) if invite_answer and invite_sent else None
        rows = [line.split("|") for line in journal.read_text().splitlines()]
        if scenario == "disabled":
            assert len(rows) == 7 and not correlations and not hep_counts and setup_ms is not None
            print(json.dumps({"scenario": scenario, "cdr": len(rows), "wire": wire_counts.total(),
                              "hep": 0, "setup_ms": setup_ms}), flush=True)
            return
        calls = 2 if scenario == "bye-481" else 1
        assert len(correlations) == calls, "incorrect native trace correlation count"
        expected_cdr = {"bye-481": 10, "failover": 7, "reinvite": 5}[scenario]
        assert len(rows) == expected_cdr and {":".join(r[:3]) for r in rows} == correlations
        assert all(ingress_by_correlation[":".join(row[:3])] == row[3] for row in rows)
        assert {int(r[-1]) for r in rows} == ({0, 1, 2} if scenario == "failover" else {0, 1})
        dialogs = {key[7] for key in wire_counts if key[4:6] == ("INVITE", 0)}
        assert len(dialogs) == {"bye-481": 4, "failover": 3, "reinvite": 2}[scenario]
        if scenario == "reinvite":
            assert any(k[4:6] == ("INVITE", 0) and n > 1 for k, n in wire_counts.items())
        # TM emits auto-100 for an incoming INVITE before B2B registers its trace callback.
        # Limit the exception to one observed 100 per matching original INVITE transaction.
        original = {(k[0], k[1], k[6], k[7], k[8]) for k in wire_counts
                    if k[1] == "192.168.56.20" and k[4:6] == ("INVITE", 0)}
        automatic = Counter()
        for key in wire_counts - hep_counts:
            identity = (key[1], key[0], key[6], key[7], key[8])
            if key[4:6] == ("INVITE", 100) and identity in original:
                original.remove(identity)
                automatic[key] = 1
        def differences(left, right):
            return [(*k[:7], n) for k, n in (left - right).items()]
        missing = differences(wire_counts, hep_counts + automatic)
        extra = differences(hep_counts, wire_counts)
        print(json.dumps({"scenario": scenario, "dialogs": len(dialogs), "cdr": len(rows),
                          "wire": wire_counts.total(), "hep": hep_counts.total(), "setup_ms": setup_ms,
                          "unobserved_auto_100": automatic.total(),
                          "missing": missing, "extra": extra}), flush=True)
        assert not missing and not extra, "HEP coverage diverges from the wire"


if __name__ == "__main__":
    action, repo, path, scenario = sys.argv[1:]
    if action == "drive":
        reject_retransmitted_offer(Path(repo))
    else:
        {"profile": profile, "capture": capture}[action](Path(repo), Path(path), scenario)
