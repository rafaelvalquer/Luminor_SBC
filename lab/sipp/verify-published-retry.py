#!/usr/bin/env python3
"""Verify two failed SIP retries and PCMA from a published Routing V2 revision."""
import argparse
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import time


UAC = "192.168.56.10"
SBC = "192.168.56.20"
EGRESS = ("192.168.56.30", "192.168.56.31", "192.168.56.32")
SCENARIOS = Path(__file__).resolve().parent
SIP_FIELDS = (
    "ip.src", "ip.dst", "sip.Method", "sip.Status-Code", "sip.Call-ID", "sip.CSeq.seq",
    "sip.r-uri", "sip.from.user", "sip.from.tag", "sip.to.tag", "sip.Via.branch", "sip.CSeq.method",
)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def output(*args):
    return subprocess.check_output(args, text=True, timeout=15)


def start_rejection(out, address):
    work = out / address
    work.mkdir()
    with (work / "sipp.log").open("w") as log:
        return subprocess.Popen([
            "sipp", "-sf", str(SCENARIOS / "p5-failover-primary.xml"), "-i", address, "-p", "5060",
            "-m", "1", "-l", "1", "-trace_msg", "-timeout", "25s", "-timeout_error",
        ], cwd=work, stdout=log, stderr=subprocess.STDOUT)


def stop_rejection(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def verify_signaling(capture, out, expected):
    rows = output("tshark", "-r", capture, "-Y", "sip && ip", "-T", "fields", "-E", "occurrence=f",
                  *(arg for field in SIP_FIELDS for arg in ("-e", field)))
    (out / "sip.tsv").write_text("\t".join(SIP_FIELDS) + "\n" + rows)
    packets = [tuple(row) for row in csv.reader(rows.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE)]
    invite_rows = [(index, row) for index, row in enumerate(packets)
                   if row[0] == SBC and row[2] == "INVITE"]
    first_invites = list(dict.fromkeys((row[1], row[6], row[7], row[4], row[5])
                                      for _, row in invite_rows))
    actual = [(peer, uri, caller) for peer, uri, caller, _, _ in first_invites]
    require(actual == expected, f"simulator and outbound INVITEs disagree: {actual!r} != {expected!r}")

    incoming = {row[4] for row in packets if row[:3] == (UAC, SBC, "INVITE")}
    identifiers = incoming | {call_id for _, _, _, call_id, _ in first_invites}
    require(len(incoming) == 1 and len(identifiers) == 4 and "" not in identifiers,
            f"invalid per-leg Call-IDs: {identifiers}")

    for attempt, (peer, _, _, call_id, seq) in enumerate(first_invites):
        request_index, invite = next((index, row) for index, row in invite_rows if row[4] == call_id)
        code = "200" if peer == EGRESS[-1] else "503"
        replies = [(index, row) for index, row in enumerate(packets)
                   if row[:6] == (peer, SBC, "", code, call_id, seq) and row[-1] == "INVITE"]
        require(bool(replies), f"{peer}: missing {code} response")
        reply_index, reply = replies[0]
        require(reply_index > request_index and reply[8] == invite[8] and bool(reply[9]),
                f"{peer}: invalid final response tags or order")
        acks = [row for row in packets[reply_index + 1:]
                if row[:6] == (SBC, peer, "ACK", "", call_id, seq) and row[8:10] == reply[8:10]]
        require(bool(acks), f"{peer}: missing ACK with matching CSeq and tags")
        if code == "503":
            next_id = first_invites[attempt + 1][3]
            require(reply_index < next(index for index, row in invite_rows if row[4] == next_id)
                    and bool(invite[10]) and acks[0][10] == reply[10] == invite[10],
                    f"{peer}: invalid 503 transaction or retry order")
    peers = " || ".join(f"ip.addr == {peer}" for peer in EGRESS)
    condition = f"udp && ip.addr == {UAC} && ({peers})"
    require(not output("tshark", "-r", capture, "-Y", condition, "-T", "fields", "-e", "frame.number"),
            "direct UDP traffic between endpoints bypassed the SBC")


def verify_call(out, dialed, expected):
    netns = Path("/proc/self/ns/net").stat().st_ino
    require(netns != Path("/proc/1/ns/net").stat().st_ino, "run in an isolated network namespace")
    links = json.loads(output("ip", "-j", "link", "show"))
    require(len(links) == 1 and links[0]["ifname"] == "lo"
            and not output("ip", "route", "show", "default") and not output("ip", "-6", "route", "show", "default"),
            "expected a namespace with loopback only and no default route")
    out.mkdir(mode=0o700)
    processes = []
    try:
        for address in EGRESS[:-1]:
            processes.append(start_rejection(out, address))
        sockets = {f"{peer}:5060" for peer in EGRESS[:-1]}
        for _ in range(40):
            require(all(process.poll() is None for process in processes), "a 503 responder failed to start")
            if sockets.issubset(output("ss", "-Hlun").split()):
                break
            time.sleep(.05)
        else:
            raise RuntimeError("503 responders did not bind their UDP listeners")
        env = {key: value for key, value in os.environ.items() if not key.startswith("LUMINOR_LAB_")}
        with (out / "call.log").open("w") as log:
            subprocess.run(["bash", str(SCENARIOS / "verify-published-call.sh"), str(out / "call"),
                            SBC, dialed, EGRESS[-1]], env=env, stdout=log, stderr=subprocess.STDOUT,
                           check=True, timeout=80)
        for process in processes:
            require(process.wait(timeout=5) == 0, "a 503 responder did not complete its SIP transaction")
    finally:
        for process in processes:
            stop_rejection(process)
    verify_signaling(out / "call" / "call.pcap", out, expected)
    counts = (out / "call.log").read_text()
    for direction in ("uac", "uas"):
        require(f"received-{direction}.wav: 200 packets, 0 duplicates, 0 missing samples" in counts,
                f"{direction}: expected exactly 200 consecutive PCMA packets")
    sessions = output(sys.executable, SCENARIOS.parent / "rtpengine_ng.py", "list")
    (out / "sessions-after.json").write_text(sessions)
    require(json.loads(sessions)["calls"] == [], "RTPengine retained sessions after BYE")
    print("PASS: three matching INVITEs, 503/503/200, 200 PCMA packets per endpoint and zero NG sessions")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("dialed_number")
    parser.add_argument("decision", type=Path)
    args = parser.parse_args()
    attempts = json.loads(args.decision.read_text())["attempts"]
    require(len(attempts) == len(EGRESS), "the simulator must predict three attempts")
    expected = [(peer, row["uri"], row["a"]) for peer, row in zip(EGRESS, attempts)]
    require(all(uri.endswith(f"@{peer}:5060") for peer, uri, _ in expected),
            "simulated attempts must target the three isolated peers in order")
    require(len({caller for _, _, caller in expected}) == len(EGRESS)
            and len({uri.split("@", 1)[0] for _, uri, _ in expected}) == len(EGRESS),
            "the proof requires a distinct simulated A and B on each attempt")
    verify_call(args.output.resolve(), args.dialed_number, expected)


if __name__ == "__main__":
    main()
