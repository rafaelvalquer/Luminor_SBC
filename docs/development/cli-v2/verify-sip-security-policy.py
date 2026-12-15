"""Confirm applied SIP ingress policy and session cleanup in the CLI review VM."""

import argparse
from contextlib import closing
from pathlib import Path
import select
import socket
import subprocess
import time

from rtpengine_ng import request
from sip_cancel import CALLER, SBC, answer, cancel_pending, finish, invite, reply_fields


SECONDARY = ("192.168.56.11", 5060)
CALLEE = ("192.168.56.30", 5060)
UNLISTED = ("127.0.0.1", 5060)
ROUTE = "7002"
CAPS_COOLDOWN = 1.2


def endpoint(address, peer=None):
    connection = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        connection.settimeout(2)
        connection.bind(address)
        if peer is not None:
            connection.connect(peer)
        return connection
    except OSError:
        connection.close()
        raise


def no_egress(callee):
    assert not select.select([callee], [], [], 0.15)[0], "unexpected egress signaling"


def start_permitted(caller, callee):
    before = set(request("list")["calls"])
    attempt = invite(ROUTE, caller.getsockname()[0])
    caller.send(attempt[0])
    outgoing, peer = callee.recvfrom(8192)
    assert outgoing.startswith(f"INVITE sip:{ROUTE}@{CALLEE[0]}".encode()), "unexpected egress request"
    fields = reply_fields(outgoing)
    assert fields.get("x-luminor-inbound-call-id") == attempt[3].replace("Call-ID", "X-Luminor-Inbound-Call-ID")
    sessions = set(request("list")["calls"])
    assert before < sessions and len(sessions - before) == 1
    session, = sessions - before
    answer(callee, outgoing, peer, "100 Trying")
    return attempt, outgoing, peer, session


def wait_for_sessions(remaining):
    # B2BUA transaction completion and RTPengine DELETE are separate observations.
    expected = set(remaining)
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        if set(request("list")["calls"]) == expected:
            return
        time.sleep(0.1)
    raise AssertionError("unexpected RTPengine sessions after the cleanup window")


def complete_permitted(caller, callee, pending, remaining=()):
    attempt, outgoing, peer, _ = pending
    cancel_pending(caller, callee, attempt, (outgoing, peer))
    wait_for_sessions(remaining)


def verify_busy_cleanup(caller, callee):
    time.sleep(CAPS_COOLDOWN)
    attempt, outgoing, peer, _ = start_permitted(caller, callee)
    answer(callee, outgoing, peer, "486 Busy Here", tag=True)
    finish(caller, attempt, 486, "Busy Here")

    original = reply_fields(outgoing)
    for _ in range(8):
        packet, source = callee.recvfrom(8192)
        if packet.startswith(b"ACK "):
            ack = reply_fields(packet)
            assert source == peer and ack["call-id"] == original["call-id"]
            assert ack["via"] == original["via"] and ack["from"] == original["from"]
            assert ack["to"] == original["to"] + ";tag=lab-callee"
            assert ack["cseq"] == original["cseq"].replace("INVITE", "ACK")
            break
    else:
        raise AssertionError("callee did not receive ACK for the 486")

    wait_for_sessions(())
    time.sleep(CAPS_COOLDOWN)
    complete_permitted(caller, callee, start_permitted(caller, callee))
    print("PASS 16 SIP ocupado: 486 e ACK correlacionados, limpeza e readmissão", flush=True)


def verify_trunk_quota(caller, callee):
    # CAPS is checked before the reservation. Keep the call pending across both rate windows.
    time.sleep(CAPS_COOLDOWN)
    original = start_permitted(caller, callee)
    time.sleep(CAPS_COOLDOWN)
    excess = invite(ROUTE, CALLER[0])
    caller.send(excess[0])
    finish(caller, excess, 503, "Trunk Session Capacity Unavailable")
    no_egress(callee)
    assert request("list")["calls"] == [original[3]]
    complete_permitted(caller, callee, original)

    time.sleep(CAPS_COOLDOWN)
    complete_permitted(caller, callee, start_permitted(caller, callee))
    print("PASS 16 SIP quota: 503 com o trunk ocupado, sessão preservada, cancelamento e readmissão", flush=True)


def main():
    if not __debug__:
        raise SystemExit("SIP security fixture requires assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trunk-quota", action="store_true")
    args = parser.parse_args()
    if args.trunk_quota:
        assert Path("/opt/luminor-cli-vm/engine-proof/usr/lib/luminor/sbc/opensips/modules/module-sha256.txt").is_file()
    assert Path("/etc/luminor-cli-vm-fixture").read_text().strip() == "luminor-cli-v2"
    assert Path("/etc/luminor-cli-vm-security-wire").is_file()
    assert subprocess.check_output(["systemd-detect-virt", "--vm"], text=True).strip() == "qemu"
    assert len(subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()) == 1
    subprocess.run(["ip", "-o", "link", "show", "dev", "lo"], check=True, stdout=subprocess.DEVNULL)
    assert not subprocess.check_output(["ip", "-4", "route", "show", "default"])
    assert not subprocess.check_output(["ip", "-6", "route", "show", "default"])

    with (
        closing(endpoint(UNLISTED, SBC)) as unlisted,
        closing(endpoint(CALLER, SBC)) as caller,
        closing(endpoint(SECONDARY, SBC)) as secondary,
        closing(endpoint(CALLEE)) as callee,
    ):
        assert request("list")["calls"] == []
        rejected = invite(ROUTE, UNLISTED[0])
        unlisted.send(rejected[0])
        finish(unlisted, rejected, 403, "Forbidden")
        no_egress(callee)
        assert request("list")["calls"] == []
        print("PASS ingress ACL: 403, nenhum INVITE no trunk esperado e nenhuma sessão NG", flush=True)

        begin = time.monotonic()
        original = start_permitted(caller, callee)
        excess = invite(ROUTE, CALLER[0])
        caller.send(excess[0])
        finish(caller, excess, 503, "Trunk Call Rate Exceeded")
        assert time.monotonic() - begin < 0.9, "rate test crossed the intended window"
        no_egress(callee)
        assert request("list")["calls"] == [original[3]]
        print("PASS limite de ingresso: 503 no excedente e sessão da primeira tentativa preservada", flush=True)
        complete_permitted(caller, callee, original)

        time.sleep(CAPS_COOLDOWN)
        complete_permitted(caller, callee, start_permitted(caller, callee))
        print("PASS 16 SIP: recusa 403, 503 do trunk, limpeza após CANCEL e readmissão", flush=True)

        time.sleep(CAPS_COOLDOWN)
        begin = time.monotonic()
        first = start_permitted(caller, callee)
        second = start_permitted(secondary, callee)
        active = {first[3], second[3]}
        assert len(active) == 2 and set(request("list")["calls"]) == active
        excess = invite(ROUTE, SECONDARY[0])
        secondary.send(excess[0])
        finish(secondary, excess, 503, "Global Call Rate Exceeded")
        assert time.monotonic() - begin < 0.9, "global rate test crossed the intended window"
        no_egress(callee)
        assert set(request("list")["calls"]) == active
        complete_permitted(secondary, callee, second, (first[3],))
        complete_permitted(caller, callee, first)

        time.sleep(CAPS_COOLDOWN)
        complete_permitted(secondary, callee, start_permitted(secondary, callee))
        print("PASS 16 SIP global: 503 após dois ingressos, sessões preservadas, limpeza e readmissão", flush=True)
        if args.trunk_quota:
            verify_trunk_quota(caller, callee)
            verify_busy_cleanup(caller, callee)


if __name__ == "__main__":
    main()
