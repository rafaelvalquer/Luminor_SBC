"""Check both SIP legs in the SBC capture from one P0 call."""

import argparse
import csv
import subprocess
from ipaddress import IPv4Address


FIELDS = ("ip.src", "ip.dst", "sip.Call-ID", "sip.CSeq.seq", "sip.CSeq.method", "sip.Status-Code")


def read_signaling(capture):
    command = ["tshark", "-n", "-r", capture, "-Y", "sip && ip", "-T", "fields"]
    for field in FIELDS:
        command.extend(("-e", field))
    command.extend(("-E", "occurrence=f", "-E", "quote=d"))
    output = subprocess.check_output(command, text=True, encoding="utf-8")
    return list(csv.reader(output.splitlines(), delimiter="\t"))


def check_leg(rows, caller, callee):
    messages = [
        (src == caller, call_id, seq, method, status)
        for src, dst, call_id, seq, method, status in rows
        if call_id and ((src, dst) == (caller, callee) or (src, dst) == (callee, caller))
    ]
    invites = {(call_id, seq) for forward, call_id, seq, method, status in messages
               if forward and seq and method == "INVITE" and not status}
    if len(invites) != 1:
        raise ValueError(f"{caller} → {callee}: expected one initial INVITE, got {len(invites)}")
    (call_id, invite_seq), = invites
    required = [(True, call_id, invite_seq, "INVITE", ""),
                (False, call_id, invite_seq, "INVITE", "200"),
                (True, call_id, invite_seq, "ACK", "")]
    cursor = 0
    for step in required:
        try:
            cursor = messages.index(step, cursor) + 1
        except ValueError:
            raise ValueError(f"{caller} → {callee}: missing {step[4] or 'request'} {step[3]}") from None
    for index, (forward, leg_id, seq, method, status) in enumerate(messages[cursor:], start=cursor):
        if leg_id == call_id and seq and method == "BYE" and not status:
            if (not forward, call_id, seq, "BYE", "200") in messages[index + 1:]:
                return call_id
    raise ValueError(f"{caller} → {callee}: missing BYE and matching 200")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture")
    parser.add_argument("--uac", type=IPv4Address, default="192.168.56.10")
    parser.add_argument("--sbc", type=IPv4Address, default="192.168.56.20")
    parser.add_argument("--uas", type=IPv4Address, default="192.168.56.30")
    args = parser.parse_args()
    if len({args.uac, args.sbc, args.uas}) != 3:
        parser.error("use three distinct IPv4 addresses")
    try:
        rows = read_signaling(args.capture)
        inbound = check_leg(rows, str(args.uac), str(args.sbc))
        outbound = check_leg(rows, str(args.sbc), str(args.uas))
        if inbound == outbound:
            raise ValueError("expected distinct SIP Call-IDs")
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        print(f"FAIL: {exc}")
        return 1
    print(f"PASS: UAC ↔ SBC Call-ID={inbound}, SBC ↔ UAS Call-ID={outbound}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
