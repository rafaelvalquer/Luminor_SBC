"""Verify selective admission on two UDP ingress trunks."""

import argparse
from contextlib import ExitStack
import json
import os
import select
import socket
import time

from rtpengine_ng import exchange, request
from sip_cancel import SBC, answer, cancel_pending, finish, invite, reply_fields, wire


def start_call(caller, callee, attempt, retransmit=False):
    caller.send(attempt[0])
    if retransmit:
        caller.send(attempt[0])
    pending = callee.recvfrom(8192)
    check_anchored(pending[0], attempt)
    return pending


def check_anchored(packet, attempt):
    fields = reply_fields(packet)
    if (not packet.startswith(b"INVITE ") or
            fields.get("x-luminor-inbound-call-id") != attempt[3].replace("Call-ID", "X-Luminor-Inbound-Call-ID")):
        raise RuntimeError("expected exactly one correlated INVITE on the egress trunk")
    if f"c=IN IP4 {SBC[0]}\r\n".encode() not in packet:
        raise RuntimeError("admitted INVITE bypassed media anchoring")


def end_busy(caller, callee, attempt, pending):
    packet, peer = pending
    answer(callee, packet, peer, "486 Busy Here", tag=True)
    finish(caller, attempt, 486)
    ack = callee.recv(8192)
    if not ack.startswith(b"ACK ") or reply_fields(ack)["call-id"] != reply_fields(packet)["call-id"]:
        raise RuntimeError("egress transaction did not finish with ACK")


def admitted(caller, callee, attempt, retransmit=False):
    end_busy(caller, callee, attempt, start_call(caller, callee, attempt, retransmit))


def check_global_caps(primary, secondary, callee, number, mixed):
    start = time.monotonic()
    first = invite(number, primary.getsockname()[0])
    first_pending = start_call(primary, callee, first, retransmit=True)
    first_session, = request("list")["calls"]
    if mixed:
        denied = invite(number, primary.getsockname()[0])
        primary.send(denied[0])
        finish(primary, denied, 503, "Trunk Call Rate Exceeded")
    second = invite(number, secondary.getsockname()[0])
    second_pending = start_call(secondary, callee, second)
    simultaneous = request("list")["calls"]
    if len(simultaneous) != 2 or first_session not in simultaneous:
        raise RuntimeError(f"expected two concurrent calls from distinct trunks: {simultaneous}")
    denied = invite(number, secondary.getsockname()[0])
    secondary.send(denied[0])
    finish(secondary, denied, 503, "Global Call Rate Exceeded")
    elapsed = time.monotonic() - start
    if elapsed >= .8 or set(request("list")["calls"]) != set(simultaneous):
        raise RuntimeError(f"global rate limit did not preserve the active calls in one window ({elapsed:.3f}s)")
    end_busy(secondary, callee, second, second_pending)
    end_busy(primary, callee, first, first_pending)
    if request("list")["calls"]:
        raise RuntimeError("global rate test left media sessions")
    print(json.dumps({"elapsed_s": round(elapsed, 3), "trunk_limit_enabled": mixed,
                      "admitted": 2, "rejected_call_id": denied[3].split(": ", 1)[1]}))


def check_route_group_caps(primary, secondary, callee, other_callee, number):
    start = time.monotonic()
    other_number = "7001" if number == "7000" else "7000"
    first = invite(number, primary.getsockname()[0])
    first_pending = start_call(primary, callee, first, retransmit=True)
    original, = request("list")["calls"]
    denied = invite(number, secondary.getsockname()[0])
    secondary.send(denied[0])
    finish(secondary, denied, 503, "Route Group Call Rate Exceeded")
    second = invite(other_number, secondary.getsockname()[0])
    second_pending = start_call(secondary, other_callee, second)
    active = request("list")["calls"]
    if len(active) != 2 or original not in active:
        raise RuntimeError(f"expected a concurrent session in each route group: {active}")
    for group_number in (number, other_number):
        denied = invite(group_number, secondary.getsockname()[0])
        secondary.send(denied[0])
        finish(secondary, denied, 503, "Route Group Call Rate Exceeded")
    admitted(secondary, other_callee, invite("7998", secondary.getsockname()[0]))
    denied = invite("7998", secondary.getsockname()[0])
    secondary.send(denied[0])
    finish(secondary, denied, 503, "Global Call Rate Exceeded")
    elapsed = time.monotonic() - start
    if elapsed >= .8 or set(request("list")["calls"]) != set(active):
        raise RuntimeError(f"route-group isolation did not hold within one window ({elapsed:.3f}s)")
    end_busy(secondary, other_callee, second, second_pending)
    end_busy(primary, callee, first, first_pending)
    if request("list")["calls"]:
        raise RuntimeError("route-group rate test left media sessions")
    print(json.dumps({"elapsed_s": round(elapsed, 3), "admitted_per_group": 1, "direct_admitted": True,
                      "global_rejected_after_three_admissions": True}))


def check_route_group_sessions(primary, secondary, independent, callee, other_callee, number):
    first = invite(number, primary.getsockname()[0])
    first_pending = start_call(primary, callee, first)
    original, = request("list")["calls"]
    for caller in (secondary, independent):
        denied = invite(number, caller.getsockname()[0])
        caller.send(denied[0])
        finish(caller, denied, 503, "Route Group Session Capacity Unavailable")
    other_number = "7001" if number == "7000" else "7000"
    second = invite(other_number, secondary.getsockname()[0])
    second_pending = start_call(secondary, other_callee, second)
    active = request("list")["calls"]
    if len(active) != 2 or original not in active:
        raise RuntimeError(f"route-group rejection did not preserve both ingress quotas: {active}")
    end_busy(primary, callee, first, first_pending)
    admitted(independent, callee, invite(number, independent.getsockname()[0]))
    if request("list")["calls"] != [entry for entry in active if entry != original]:
        raise RuntimeError("ending one group did not preserve the other group's session")
    end_busy(secondary, other_callee, second, second_pending)
    contenders = [(caller, invite(number, caller.getsockname()[0])) for caller in (primary, independent)]
    for caller, attempt in contenders:
        caller.send(attempt[0])
    raced = callee.recvfrom(8192)
    correlated = reply_fields(raced[0]).get("x-luminor-inbound-call-id")
    winner, = [entry for entry in contenders
               if entry[1][3].replace("Call-ID", "X-Luminor-Inbound-Call-ID") == correlated]
    loser, = [entry for entry in contenders if entry != winner]
    check_anchored(raced[0], winner[1])
    finish(*loser, 503, "Route Group Session Capacity Unavailable")
    if len(request("list")["calls"]) != 1:
        raise RuntimeError("concurrent INVITEs did not result in one route-group reservation")
    end_busy(winner[0], callee, winner[1], raced)
    if request("list")["calls"]:
        raise RuntimeError("route-group session test left media sessions")
    print(json.dumps({"route_group_rejections": 2, "admitted_across_groups": 2,
                      "route_group_readmitted_after_486": True, "parallel_admissions": 1}))


def check_direction(primary, secondary, callee, other_callee, number, independent):
    start = time.monotonic()
    first = invite(number, primary.getsockname()[0])
    first_pending = start_call(primary, callee, first, retransmit=True)
    original, = request("list")["calls"]
    reason = "Direction Session Capacity Unavailable" if independent else "Direction Call Rate Exceeded"
    if not independent:
        admitted(secondary, callee, invite(number, secondary.getsockname()[0]))
    denied = invite(number, secondary.getsockname()[0])
    secondary.send(denied[0])
    finish(secondary, denied, 503, reason)
    if independent:
        admitted(independent, callee, invite(number, independent.getsockname()[0]))
        if request("list")["calls"] != [original]:
            raise RuntimeError("another direction using the same route group disturbed the active call")
    other_number = "7001" if number == "7000" else "7000"
    other = invite(other_number, secondary.getsockname()[0])
    other_pending = start_call(secondary, other_callee, other)
    simultaneous = request("list")["calls"]
    if len(simultaneous) != 2 or original not in simultaneous:
        raise RuntimeError("direction rejection consumed a slot in another quota")
    elapsed = time.monotonic() - start
    if not independent and elapsed >= .8:
        raise RuntimeError(f"direction admission did not complete within one CAPS window ({elapsed:.3f}s)")
    end_busy(secondary, other_callee, other, other_pending)
    end_busy(primary, callee, first, first_pending)
    if independent:
        contenders = [(caller, invite(number, caller.getsockname()[0])) for caller in (primary, secondary)]
        for caller, attempt in contenders:
            caller.send(attempt[0])
        pending = callee.recvfrom(8192)
        correlated = reply_fields(pending[0]).get("x-luminor-inbound-call-id")
        winner, = [entry for entry in contenders
                   if entry[1][3].replace("Call-ID", "X-Luminor-Inbound-Call-ID") == correlated]
        loser, = [entry for entry in contenders if entry != winner]
        check_anchored(pending[0], winner[1])
        finish(*loser, 503, reason)
        if len(request("list")["calls"]) != 1:
            raise RuntimeError("competing directions did not result in exactly one admission")
        end_busy(winner[0], callee, winner[1], pending)
    if request("list")["calls"]:
        raise RuntimeError("direction test left media sessions")
    print(json.dumps({"rejection_reason": reason, "concurrent_directions": 2,
                      "same_group_other_direction_admitted": independent is not None,
                      "parallel_admissions_in_same_direction": 1 if independent else None,
                      "elapsed_s": round(elapsed, 3)}))


def check_sessions(primary, secondary, callee, number, addresses):
    first = invite(number, addresses[0])
    first_pending = start_call(primary, callee, first, retransmit=True)
    first_session, = request("list")["calls"]
    denied = invite(number, addresses[0])
    primary.send(denied[0])
    finish(primary, denied, 503, "Trunk Session Capacity Unavailable")
    second = invite(number, addresses[1])
    second_pending = start_call(secondary, callee, second)
    simultaneous = request("list")["calls"]
    if len(simultaneous) != 2 or first_session not in simultaneous:
        raise RuntimeError(f"expected both media sessions to coexist: {simultaneous}")
    end_busy(secondary, callee, second, second_pending)
    if request("list")["calls"] != [first_session]:
        raise RuntimeError("ending the second call did not preserve the original reservation")
    admitted(secondary, callee, invite(number, addresses[1]))
    end_busy(primary, callee, first, first_pending)
    admitted(primary, callee, invite(number, addresses[0]))
    if request("list")["calls"]:
        raise RuntimeError("session quota test left media sessions")
    contenders = [invite(number, addresses[0]), invite(number, addresses[0])]
    for attempt in contenders:
        primary.send(attempt[0])
    pending = callee.recvfrom(8192)
    correlated = reply_fields(pending[0]).get("x-luminor-inbound-call-id")
    winner, = [attempt for attempt in contenders
               if attempt[3].replace("Call-ID", "X-Luminor-Inbound-Call-ID") == correlated]
    loser, = [attempt for attempt in contenders if attempt is not winner]
    check_anchored(pending[0], winner)
    finish(primary, loser, 503, "Trunk Session Capacity Unavailable")
    if len(request("list")["calls"]) != 1:
        raise RuntimeError("simultaneous attempts from one trunk did not result in exactly one reservation")
    end_busy(primary, callee, winner, pending)
    if request("list")["calls"]:
        raise RuntimeError("concurrent session test left media sessions")
    print(json.dumps({"coexisting_sessions": simultaneous, "rejected_call_id": denied[3].split(": ", 1)[1],
                      "both_recovered_after_486": True, "same_trunk_parallel_admitted": 1}))


def check_timeout(caller, callee, number, caller_ip):
    start = time.monotonic()
    pending = invite(number, caller_ip)
    start_call(caller, callee, pending)
    active, = request("list")["calls"]
    denied = invite(number, caller_ip)
    caller.send(denied[0])
    finish(caller, denied, 503, "Trunk Session Capacity Unavailable")
    finish(caller, pending, 408)
    elapsed = time.monotonic() - start
    if elapsed >= 10 or request("list")["calls"]:
        raise RuntimeError("SIP timeout did not release the active media session promptly")
    print(json.dumps({"session": active, "sip_timeout_s": round(elapsed, 3), "calls_after_timeout": []}))


def check_ip_group(primary, secondary, independent, callee, number, slots):
    first = invite(number, primary.getsockname()[0])
    pending = start_call(primary, callee, first)
    occupied = request("list")["calls"]
    if len(occupied) != 1:
        raise RuntimeError(f"expected a single occupied slot: {occupied}")
    rejected = secondary if slots == 1 else primary
    reason = "IP Group Session Capacity Unavailable" if slots == 1 else "Trunk Session Capacity Unavailable"
    for _ in range(2):
        denied = invite(number, rejected.getsockname()[0])
        rejected.send(denied[0])
        finish(rejected, denied, 503, reason)
        if request("list")["calls"] != occupied:
            raise RuntimeError("quota rejection disturbed the active call")
    if slots == 2:
        second = invite(number, secondary.getsockname()[0])
        second_pending = start_call(secondary, callee, second)
    external = invite(number, independent.getsockname()[0])
    external_pending = start_call(independent, callee, external)
    active = request("list")["calls"]
    if len(active) != slots + 1 or occupied[0] not in active:
        raise RuntimeError(f"expected the independent trunk and a full group: {active}")
    end_busy(independent, callee, external, external_pending)
    if slots == 2:
        end_busy(secondary, callee, second, second_pending)
    end_busy(primary, callee, first, pending)
    if slots == 1:
        admitted(secondary, callee, invite(number, secondary.getsockname()[0]))
        contenders = [(caller, invite(number, caller.getsockname()[0])) for caller in (primary, secondary)]
        for caller, attempt in contenders:
            caller.send(attempt[0])
        raced = callee.recvfrom(8192)
        correlated = reply_fields(raced[0]).get("x-luminor-inbound-call-id")
        winner, = [(caller, attempt) for caller, attempt in contenders
                   if attempt[3].replace("Call-ID", "X-Luminor-Inbound-Call-ID") == correlated]
        loser, = [entry for entry in contenders if entry != winner]
        check_anchored(raced[0], winner[1])
        finish(*loser, 503, "IP Group Session Capacity Unavailable")
        if len(request("list")["calls"]) != 1:
            raise RuntimeError("concurrent group attempts did not result in one reservation")
        end_busy(winner[0], callee, winner[1], raced)
    if request("list")["calls"]:
        raise RuntimeError("IP Group test left media sessions after call teardown")
    print(json.dumps({"ip_group_limit": slots, "rejection_reason": reason, "independent_admitted": True,
                      "same_group_parallel_admitted": 1 if slots == 1 else None}))


def check_early_cancel(caller, number, caller_ip):
    packet, headers, uri, call_id = invite(number, caller_ip)
    packet = packet.replace(b"\r\n\r\n", b"\r\nX-Lab-Early-Cancel: 1\r\n\r\n", 1)
    caller.send(packet)
    provisional = caller.recv(8192)
    if not provisional.startswith(b"SIP/2.0 100 ") or reply_fields(provisional)["call-id"] != call_id:
        raise RuntimeError("expected 100 Trying for the pending local transaction")
    if request("list")["calls"]:
        raise RuntimeError("unexpected media session before the early CANCEL")
    caller.send(wire([f"CANCEL {uri} SIP/2.0", *headers, f"To: <{uri}>", "CSeq: 1 CANCEL"]))
    expected = {(b"200", "CSeq: 1 CANCEL"), (b"487", "CSeq: 1 INVITE")}
    for _ in range(8):
        reply = caller.recv(8192)
        fields = reply_fields(reply)
        if fields.get("call-id") != call_id:
            continue
        response = reply.split(b" ", 2)[1], fields["cseq"]
        if response not in expected:
            raise RuntimeError(f"unexpected early CANCEL response: {reply.splitlines()[0]!r}")
        expected.remove(response)
        if response[0] == b"487":
            caller.send(wire([f"ACK {uri} SIP/2.0", *headers, fields["to"], "CSeq: 1 ACK"]))
        if not expected:
            break
    if expected:
        raise RuntimeError(f"early CANCEL exchange incomplete: {expected}")
    # The harness delays this INVITE for 500 ms before invoking the B2BUA.
    time.sleep(.6)
    if request("list")["calls"]:
        raise RuntimeError("the cancelled INVITE reached the RTPengine")
    print(json.dumps({"case": "early-cancel", "sip_call_id": call_id.split(": ", 1)[1], "sessions": []}))


def check_rc2_engine_sessions(primary, secondary, optimized, alternate, standard):
    def sessions(port):
        reply = exchange({"command": "list", "limit": 10}, port=port)
        if reply.get("result") != "ok":
            raise RuntimeError(f"could not list sessions on {port}: {reply}")
        return reply["calls"]

    def reject(caller, number, category):
        denied = invite(number, caller.getsockname()[0])
        caller.send(denied[0])
        finish(caller, denied, 503, f"{category} Session Capacity Unavailable")
        return denied[3].split(": ", 1)[1]

    def attempt(caller, number):
        return invite(number, caller.getsockname()[0])

    optimized_call = attempt(primary, "7000")
    invite_a, peer_a = start_call(primary, optimized, optimized_call, retransmit=True)
    session, = sessions(22231)
    assert sessions(22230) == []
    rejected = [reject(secondary, "7000", "Luminor Optimized Engine")]

    standard_call = attempt(secondary, "7001")
    pending = start_call(secondary, standard, standard_call)
    standard_session, = sessions(22230)
    rejected.append(reject(primary, "7001", "Standard Engine"))
    assert sessions(22231) == [session]

    answer(optimized, invite_a, peer_a, "503 Service Unavailable", tag=True)
    assert optimized.recv(8192).startswith(b"ACK ")
    retried = alternate.recvfrom(8192)
    check_anchored(retried[0], optimized_call)
    assert sessions(22231) == [session]
    rejected.append(reject(secondary, "7000", "Luminor Optimized Engine"))
    assert sessions(22230) == [standard_session]
    answer(alternate, *retried, "100 Trying")
    cancelled = cancel_pending(primary, alternate, optimized_call, retried)
    assert sessions(22231) == []
    admitted(primary, optimized, attempt(primary, "7000"))
    assert sessions(22230) == [standard_session]
    end_busy(secondary, standard, standard_call, pending)
    admitted(secondary, standard, attempt(secondary, "7001"))

    contenders = [(caller, attempt(caller, "7000")) for caller in (primary, secondary)]
    for caller, candidate in contenders:
        caller.send(candidate[0])
    raced = optimized.recvfrom(8192)
    correlated = reply_fields(raced[0]).get("x-luminor-inbound-call-id")
    winner, = [entry for entry in contenders
               if entry[1][3].replace("Call-ID", "X-Luminor-Inbound-Call-ID") == correlated]
    loser, = [entry for entry in contenders if entry != winner]
    check_anchored(raced[0], winner[1])
    finish(*loser, 503, "Luminor Optimized Engine Session Capacity Unavailable")
    rejected.append(loser[1][3].split(": ", 1)[1])
    assert len(sessions(22231)) == 1
    end_busy(winner[0], optimized, winner[1], raced)
    assert sessions(22230) == sessions(22231) == []

    start = time.monotonic()
    timed_out = attempt(primary, "7001")
    timed_out_invite, _ = start_call(primary, standard, timed_out)
    timeout_session, = sessions(22230)
    rejected.append(reject(secondary, "7001", "Standard Engine"))
    finish(primary, timed_out, 408)
    elapsed = time.monotonic() - start
    assert elapsed < 10 and sessions(22230) == sessions(22231) == []
    # Consume queued retransmissions from the trunk that deliberately stayed silent.
    timed_out_fields = reply_fields(timed_out_invite)
    while select.select([standard], [], [], 0)[0]:
        fields = reply_fields(standard.recv(8192))
        assert fields["call-id"] == timed_out_fields["call-id"]
    admitted(secondary, standard, attempt(secondary, "7001"))
    assert sessions(22230) == sessions(22231) == []

    print(json.dumps({"case": "rc2-engine-sessions", "retry_session": session,
                      "cancelled_alternate_call_id": cancelled,
                      "timeout_session": timeout_session, "sip_timeout_s": round(elapsed, 3),
                      "rejected_call_ids": rejected, "readmitted_both": True,
                      "parallel_optimized_admissions": 1}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("number", choices=("7000", "7001"))
    case = parser.add_mutually_exclusive_group()
    case.add_argument("--sessions", action="store_true")
    case.add_argument("--timeout", action="store_true")
    case.add_argument("--early-cancel", action="store_true")
    case.add_argument("--ip-group-slots", type=int, choices=(1, 2))
    case.add_argument("--global-caps", choices=("1", "mixed"))
    case.add_argument("--route-group-caps", action="store_true")
    case.add_argument("--route-group-sessions", action="store_true")
    case.add_argument("--direction", choices=("caps", "sessions"))
    case.add_argument("--rc2-engine-sessions", action="store_true")
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        parser.exit(1, "run the test only in an isolated network namespace\n")
    addresses = ("192.168.56.10", "192.168.56.41", "192.168.56.30" if args.number == "7000" else "192.168.56.31")
    with ExitStack() as stack:
        sockets = []
        for address in addresses:
            endpoint = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            endpoint.bind((address, 5060))
            endpoint.settimeout(6 if args.rc2_engine_sessions else 5 if args.timeout else 2)
            sockets.append(endpoint)
        primary, secondary, callee = sockets
        primary.connect(SBC)
        secondary.connect(SBC)
        if args.rc2_engine_sessions:
            if args.number != "7000":
                parser.error("RC.2 engine session tests use 7000 and 7001")
            other_callees = []
            for address in ("192.168.56.31", "192.168.56.32"):
                endpoint = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                endpoint.bind((address, 5060))
                endpoint.settimeout(2)
                other_callees.append(endpoint)
            check_rc2_engine_sessions(primary, secondary, callee, *other_callees)
            return
        if args.ip_group_slots:
            independent = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            independent.bind(("192.168.56.43", 5060))
            independent.settimeout(2)
            independent.connect(SBC)
            check_ip_group(primary, secondary, independent, callee, args.number, args.ip_group_slots)
            return
        if args.early_cancel:
            check_early_cancel(primary, args.number, addresses[0])
            return
        if args.timeout:
            check_timeout(primary, callee, args.number, addresses[0])
            return
        if args.sessions:
            check_sessions(primary, secondary, callee, args.number, addresses)
            return
        if args.global_caps:
            check_global_caps(primary, secondary, callee, args.number, args.global_caps == "mixed")
            return
        if args.route_group_caps or args.route_group_sessions or args.direction:
            other_callee = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            other_callee.bind(("192.168.56.31" if args.number == "7000" else "192.168.56.30", 5060))
            other_callee.settimeout(2)
            independent = None
            if args.route_group_sessions or args.direction == "sessions":
                independent = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                independent.bind(("192.168.56.43", 5060))
                independent.settimeout(2)
                independent.connect(SBC)
            if args.direction:
                check_direction(primary, secondary, callee, other_callee, args.number, independent)
            elif args.route_group_sessions:
                check_route_group_sessions(primary, secondary, independent, callee, other_callee, args.number)
            else:
                check_route_group_caps(primary, secondary, callee, other_callee, args.number)
            return
        start = time.monotonic()
        admitted(primary, callee, invite(args.number, addresses[0]), retransmit=True)
        admitted(primary, callee, invite(args.number, addresses[0]))
        denied = invite(args.number, addresses[0])
        primary.send(denied[0])
        finish(primary, denied, 503, "Trunk Call Rate Exceeded")
        admitted(secondary, callee, invite(args.number, addresses[1]))
        elapsed = time.monotonic() - start
        if elapsed >= .8:
            raise RuntimeError(f"could not verify isolation within the same rate window ({elapsed:.3f}s)")
        if request("list")["calls"]:
            raise RuntimeError("rate test left media sessions after the 486 responses")
        print(json.dumps({"elapsed_s": round(elapsed, 3), "primary_admitted": 2,
                          "rejected_call_id": denied[3].split(": ", 1)[1], "secondary_admitted": 1}))


if __name__ == "__main__":
    main()
