"""Measure established RTP while an accepted NG offer awaits a final answer."""

import argparse
import json
import os
import secrets
import socket
import struct
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from functools import partial
from queue import Queue
from threading import Barrier

from rtpengine_ng import exchange, request


CALL = "pending-direction-continuity"
TAGS = ("caller", "callee")
ENDPOINTS = (("192.168.56.40", 24000), ("192.168.56.30", 24100))
RELAY = "192.168.56.20"
FRAMES = 144
G711 = {8: ("PCMA", b"\xd5" * 160), 0: ("PCMU", b"\xff" * 160)}


def signal(command, generation, *, side=0, direction="sendrecv", initial=False, call=CALL, payload_type=8):
    address, port = ENDPOINTS[side ^ (command == "answer")]
    codec, _ = G711[payload_type]
    fields = {
        "command": command, "call-id": call, "from-tag": TAGS[side], "codec-transaction": generation,
        "codec-final": int(command == "answer"),
        "replace": ["origin", "session-connection"],
        "sdp": "\r\n".join(("v=0", f"o=test 7 {generation} IN IP4 {address}", "s=pending direction",
                            f"c=IN IP4 {address}", "t=0 0", f"m=audio {port} RTP/AVP {payload_type}",
                            f"a=rtpmap:{payload_type} {codec}/8000", f"a={direction}", "")),
    }
    if not initial:
        fields["to-tag"] = TAGS[1 - side]
    return fields


def rtp_ports(call=CALL):
    reply = exchange({"command": "query", "call-id": call, "codec-reservation": 1})
    return tuple(next(stream["local port"] for stream in reply["tags"][tag]["medias"][0]["streams"]
                      if "RTP" in stream["flags"]) for tag in TAGS), reply["codec-reservation"]


def replay_after_dropping_reply(fields, expected="ok"):
    cookie = secrets.token_hex(12).encode("ascii")
    wire = cookie + b" " + json.dumps(fields, separators=(",", ":")).encode("ascii")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as control:
        control.settimeout(1)
        control.connect(("127.0.0.1", 2223))
        control.send(wire)
        dropped = control.recv(65535)
        control.send(wire)
        replay = control.recv(65535)
    assert dropped == replay
    reply_cookie, separator, data = replay.partition(b" ")
    assert reply_cookie == cookie and separator
    result = json.loads(data)
    assert result["result"] == expected, result
    if expected == "ok":
        assert result["codec-transaction"] == fields["codec-transaction"], result
    return result


def pump(sockets, ports, progress, received, start=1, end=FRAMES + 1, *, payload_type=8):
    _, payload = G711[payload_type]
    for seq in range(start, end):
        for side, endpoint in enumerate(sockets):
            header = struct.pack("!BBHII", 0x80, payload_type, seq, seq * 160, 0x417000 + side)
            endpoint.sendto(header + payload, (RELAY, ports[side]))
        time.sleep(0.02)
        for side, endpoint in enumerate(sockets):
            while True:
                try:
                    packet, source = endpoint.recvfrom(2048)
                except BlockingIOError:
                    break
                _, actual_type, sequence, timestamp, ssrc = struct.unpack_from("!BBHII", packet)
                assert source == (RELAY, ports[side]), source
                assert actual_type == payload_type and timestamp == sequence * 160 and ssrc == 0x417000 + (1 - side)
                assert packet[12:] == payload and sequence not in received[side]
                received[side].add(sequence)
        if seq in (24, 48, 72, 96):
            progress.put(seq)


def check_rtcp(ports):
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in ENDPOINTS]
        for index, (endpoint, (address, port)) in enumerate(zip(sockets, ENDPOINTS, strict=True)):
            endpoint.bind((address, port + 1))
            endpoint.settimeout(1)
            report = struct.pack("!BBHI", 0x80, 201, 1, 0x481000 + index)
            endpoint.sendto(report, (RELAY, ports[index] + 1))
        for index, endpoint in enumerate(sockets):
            packet, source = endpoint.recvfrom(2048)
            assert source == (RELAY, ports[index] + 1)
            assert packet == struct.pack("!BBHI", 0x80, 201, 1, 0x481000 + (1 - index)), packet.hex()


class W2Receipts:
    """Match NG receipts to the revision and monologues published by the relay."""

    def __init__(self, answer):
        self.snapshot = self.query()
        self.observed = self.reopened(answer, 0)

    @staticmethod
    def query():
        reply = exchange({"command": "query", "call-id": CALL})
        assert reply["result"] == "ok", reply
        return (reply["luminor_rtcp_generation"], reply["luminor_rtcp_epoch"],
                (reply["created"], reply["created_us"]),
                tuple(reply["tags"][tag]["luminor_monologue_id"] for tag in TAGS))

    @staticmethod
    def timestamp(receipt):
        seconds, microseconds = receipt["observed_sec"], receipt["observed_usec"]
        assert seconds > 0 and 0 <= microseconds < 1_000_000, receipt
        return seconds, microseconds

    def advance(self, receipt):
        before = self.snapshot
        self.snapshot = self.query()
        generation, epoch, created, monologues = self.snapshot
        assert (generation, created, monologues) == (before[0], before[2], before[3]), receipt
        assert receipt["generation"] == generation and receipt["epoch"] == epoch > before[1], receipt
        observed = self.timestamp(receipt)
        assert observed >= self.observed, receipt
        self.observed = observed

    def cut(self, reply):
        receipt = reply["luminor_rtcp_offer"]
        assert receipt["previous_epoch"] == self.snapshot[1], receipt
        assert "luminor_rtcp_answer" not in reply, reply
        self.advance(receipt)

    def reopened(self, reply, side, *, advance=False):
        receipt = reply["luminor_rtcp_answer"]
        assert "luminor_rtcp_offer" not in reply, reply
        if advance:
            self.advance(receipt)
        generation, epoch, created, monologues = self.snapshot
        assert receipt["generation"] == generation and receipt["epoch"] == epoch > 0, receipt
        assert (receipt["created_sec"], receipt["created_usec"]) == created, receipt
        assert (receipt["from_tag"], receipt["to_tag"]) == (TAGS[side], TAGS[1 - side]), receipt
        assert (receipt["from_monologue"], receipt["to_monologue"]) == (
            monologues[side], monologues[1 - side]), receipt
        assert monologues[0] != monologues[1], receipt
        observed = self.timestamp(receipt)
        assert observed >= created, receipt
        return observed

    def unchanged(self):
        observed = self.query()
        assert observed == self.snapshot, (self.snapshot, observed)


def check(side, *, rtcp_w2=False, payload_type=8):
    signal_codec = partial(signal, payload_type=payload_type)
    pump_codec = partial(pump, payload_type=payload_type)
    assert request("list")["calls"] == []
    assert exchange(signal_codec("offer", 1, initial=True))["result"] == "ok"
    initial_answer = exchange(signal_codec("answer", 1))
    assert initial_answer["result"] == "ok", initial_answer
    w2 = W2Receipts(initial_answer) if rtcp_w2 else None
    ports, reservation = rtp_ports()
    check_rtcp(ports)
    received = [set(), set()]
    progress = Queue()
    with ExitStack() as stack:
        endpoints = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in ENDPOINTS]
        for endpoint, address in zip(endpoints, ENDPOINTS, strict=True):
            endpoint.bind(address)
            endpoint.setblocking(False)
        with ThreadPoolExecutor(max_workers=1) as executor:
            packets = executor.submit(pump_codec, endpoints, ports, progress, received)
            assert progress.get(timeout=2) == 24
            offer = {**signal_codec("offer", 2, side=side, direction="sendonly"), "codec-defer": 1}
            cached = replay_after_dropping_reply(offer)
            if w2:
                w2.cut(cached)
            assert exchange(offer) == cached and cached["codec-phase"] == "prepared"
            legacy_offer = {key: value for key, value in offer.items() if key != "codec-defer"}
            assert "error-reason" in exchange(legacy_offer)
            assert "error-reason" in exchange({**offer, "codec-defer": 0})
            changed = exchange({**offer, "replace": ["origin-full"]})
            assert changed.get("error-reason") == "Codec direction request differs from its pending offer", changed
            if w2:
                w2.unchanged()
            assert rtp_ports() == (ports, reservation)
            assert progress.get(timeout=2) == 48
            abort_request = {"command": "codec abort", "call-id": CALL, "from-tag": TAGS[side],
                             "to-tag": TAGS[1 - side], "codec-transaction": 2}
            wrong_tags = {**abort_request, "to-tag": "unrelated"}
            assert "error-reason" in exchange(wrong_tags)
            if w2:
                w2.unchanged()
            abort = exchange(abort_request)
            if w2:
                w2.reopened(abort, side, advance=True)
            assert exchange(abort_request) == abort
            if w2:
                w2.unchanged()
            assert (abort["result"] == "ok" and abort["codec-transaction"] == 2
                    and abort["codec-phase"] == "aborted" and "sdp" not in abort), abort
            assert rtp_ports() == (ports, reservation)
            assert progress.get(timeout=2) == 72
            next_offer = signal_codec("offer", 3, side=side, direction="sendonly")
            next_offer["codec-defer"] = 1
            extra_bandwidth = next_offer["sdp"].replace("t=0 0", "b=AS:90\r\nt=0 0")
            assert "error-reason" in exchange({**next_offer, "sdp": extra_bandwidth})
            changed_name = next_offer["sdp"].replace("s=pending direction\r\n", "s=pending direction \r\n")
            assert "error-reason" in exchange({**next_offer, "sdp": changed_name})
            invalid_origin = next_offer["sdp"].replace("o=test 7 3 ", "o=test 7 invalid ")
            assert "error-reason" in exchange({**next_offer, "sdp": invalid_origin})
            if w2:
                w2.unchanged()
            later = exchange(next_offer)
            assert (later["result"] == "ok" and later["codec-phase"] == "prepared"
                    and later["codec-transaction"] == 3), later
            if w2:
                w2.cut(later)
            assert rtp_ports() == (ports, reservation)
            origin = later["sdp"].splitlines()[1].split()
            assert int(origin[2]) == 3 and origin[-1] == RELAY, later
            assert progress.get(timeout=2) == 96
            final_request = signal_codec("answer", 3, side=side, direction="recvonly")
            invalid = exchange(signal_codec("answer", 3, side=side))
            assert invalid.get("error-reason") == "SDP answer direction does not match the deferred offer", invalid
            assert "error-reason" in exchange({**final_request, "codec-final": 0})
            assert "error-reason" in exchange({**final_request, "codec-defer": 1})
            if w2:
                w2.unchanged()
            final = replay_after_dropping_reply(final_request)
            if w2:
                w2.reopened(final, side, advance=True)
            assert exchange(final_request) == final
            changed = exchange({**final_request, "replace": ["origin-full"]})
            assert changed.get("error-reason") == "Codec direction request differs from its receipt", changed
            if w2:
                w2.unchanged()
            assert final["codec-phase"] == "committed" and final["codec-final"] == 1, final
            assert rtp_ports() == (ports, reservation)
            packets.result()

        resume = exchange({**signal_codec("offer", 4, side=side), "codec-defer": 1})
        assert resume.get("codec-phase") == "prepared", resume
        if w2:
            w2.cut(resume)
        resumed = exchange(signal_codec("answer", 4, side=side))
        assert resumed.get("codec-phase") == "committed", resumed
        if w2:
            w2.reopened(resumed, side, advance=True)
        assert rtp_ports() == (ports, reservation)
        pump_codec(endpoints, ports, progress, received, start=FRAMES + 1, end=FRAMES + 11)
        unseen_abort = {"command": "codec abort", "call-id": CALL, "from-tag": TAGS[side],
                        "to-tag": TAGS[1 - side], "codec-transaction": 5}
        rejected = exchange({**unseen_abort, "to-tag": "unrelated"})
        assert "error-reason" in rejected, rejected
        if w2:
            w2.unchanged()
        discarded = exchange(unseen_abort)
        assert discarded.get("codec-phase") == "aborted" and exchange(unseen_abort) == discarded, discarded
        delayed = exchange({**signal_codec("offer", 5, side=side, direction="sendonly"), "codec-defer": 1})
        assert "error-reason" in delayed, delayed
        if w2:
            assert not {"luminor_rtcp_offer", "luminor_rtcp_answer"}.intersection(discarded), discarded
            w2.unchanged()
        assert rtp_ports() == (ports, reservation)
        pump_codec(endpoints, ports, progress, received, start=FRAMES + 11, end=FRAMES + 21)

    check_rtcp(ports)
    pending = exchange({**signal_codec("offer", 6, side=side, direction="sendonly"), "codec-defer": 1})
    assert pending.get("codec-phase") == "prepared", pending
    if w2:
        w2.cut(pending)
    reply = exchange({"command": "delete", "call-id": CALL, "delete delay": 0})
    assert reply["result"] == "ok" and request("list")["calls"] == [], reply
    if w2:
        assert w2.timestamp({"observed_sec": reply["luminor_rtcp_closed_sec"],
                             "observed_usec": reply["luminor_rtcp_closed_usec"]}) >= w2.observed, reply
    windows = {
        "before": range(4, 24),
        "pending_abort": range(28, 48),
        "after_abort": range(52, 72),
        "pending_accept": range(76, 96),
        "after_final": range(104, 144),
        "after_resume": range(FRAMES + 1, FRAMES + 11),
        "after_abort_before_prepare": range(FRAMES + 11, FRAMES + 21),
    }
    counts = {name: [len(set(sequences) & side) for side in received] for name, sequences in windows.items()}
    assert counts == {
        "before": [20, 20],
        "pending_abort": [20, 20],
        "after_abort": [20, 20],
        "pending_accept": [20, 20],
        "after_final": [40, 0] if side else [0, 40],
        "after_resume": [10, 10],
        "after_abort_before_prepare": [10, 10],
    }, counts
    print(json.dumps({"rtp_by_window": counts, "ports": ports, "calls_remaining": 0,
                      **({"w2_cut_reopen_replay_and_epoch": True, "codec": G711[payload_type][0]} if w2 else {}),
                      "cached_offer_and_final_replies": True, "fresh_cookie_offer_abort_and_final_match": True,
                      "changed_options_rejected": True, "rtcp_preserved": True, "offerer": TAGS[side]}))


def check_w2_stale_abort():
    assert request("list")["calls"] == []
    assert exchange(signal("offer", 1, initial=True))["result"] == "ok"
    answer = exchange(signal("answer", 1))
    assert answer["result"] == "ok", answer
    w2 = W2Receipts(answer)
    pending = {**signal("offer", 2, direction="sendonly"), "codec-defer": 1}
    offer = exchange(pending)
    assert offer.get("codec-phase") == "prepared", offer
    w2.cut(offer)

    # Schedule teardown while the established call is still queryable. This
    # crosses the observation boundary through an admitted NG operation.
    scheduled = exchange({"command": "delete", "call-id": CALL, "delete delay": 30})
    assert scheduled["result"] == "ok", scheduled
    changed = w2.query()
    assert changed[1] > w2.snapshot[1] and changed[0] == w2.snapshot[0] and changed[2:] == w2.snapshot[2:], changed
    w2.snapshot = changed
    late_prepare = exchange(pending)
    assert late_prepare.get("error-reason") == "Codec defer RTCP window is no longer pending", late_prepare
    assert "luminor_rtcp_offer" not in late_prepare, late_prepare
    w2.unchanged()

    abort = {"command": "codec abort", "call-id": CALL, "from-tag": TAGS[0], "to-tag": TAGS[1],
             "codec-transaction": 2}
    discarded = replay_after_dropping_reply(abort)
    assert discarded.get("codec-phase") == "aborted" and "luminor_rtcp_answer" not in discarded, discarded
    assert exchange(abort) == discarded
    w2.unchanged()
    deleted = exchange({"command": "delete", "call-id": CALL, "delete delay": 0})
    assert deleted["result"] == "ok" and request("list")["calls"] == [], deleted
    print(json.dumps({"w2_stale_abort_preserved_epoch": changed[1], "calls_remaining": 0}))


def check_w2_branched():
    assert request("list")["calls"] == []
    branch = "br2"
    first = {**signal("offer", 1, initial=True), "via-branch": branch}
    assert exchange(first)["result"] == "ok"
    answer = exchange({**signal("answer", 1), "via-branch": branch})
    assert answer["luminor_rtcp_answer"]["via_branch"] == branch, answer
    w2 = W2Receipts(answer)
    ports, reservation = rtp_ports()
    check_rtcp(ports)

    for generation, side in ((2, 0), (3, 1)):
        base = {**signal("offer", generation, side=side), "codec-defer": 1}
        for invalid in (base, {**base, "codec-rtcp-branch": "br1"},
                        {**base, "to-tag": "unrelated", "codec-rtcp-branch": branch}):
            rejected = exchange(invalid)
            assert rejected["result"] == "error", rejected
            assert not {"luminor_rtcp_offer", "luminor_rtcp_answer"}.intersection(rejected), rejected
            w2.unchanged()
        offer = {**base, "codec-rtcp-branch": branch}
        prepared = replay_after_dropping_reply(offer)
        assert prepared["codec-phase"] == "prepared" and exchange(offer) == prepared, prepared
        assert prepared["luminor_rtcp_offer"]["via_branch"] == branch, prepared
        w2.cut(prepared)

        if side:
            terminal = {"command": "codec abort", "call-id": CALL, "codec-transaction": generation,
                        "from-tag": TAGS[side], "to-tag": TAGS[1 - side]}
            expected = "aborted"
        else:
            terminal = signal("answer", generation, side=side)
            expected = "committed"
        settled = replay_after_dropping_reply(terminal)
        assert settled["codec-phase"] == expected and exchange(terminal) == settled, settled
        assert settled["luminor_rtcp_answer"]["via_branch"] == branch, settled
        w2.reopened(settled, side, advance=True)
        assert rtp_ports() == (ports, reservation)
        check_rtcp(ports)

    deleted = exchange({"command": "delete", "call-id": CALL, "delete delay": 0})
    assert deleted["result"] == "ok" and request("list")["calls"] == [], deleted
    assert deleted["luminor_rtcp_epoch"] == w2.snapshot[1], deleted
    print(json.dumps({"w2_branch": branch, "commit_abort_replayed": True,
                      "mismatch_preserved_epoch": True, "rtcp_preserved": True, "calls_remaining": 0}))


def check_publication_rollback(stage, side, old_direction, new_direction, *, abort=False):
    call = f"p2-direction-fault-{stage}"
    inverse = {"sendrecv": "sendrecv", "sendonly": "recvonly", "recvonly": "sendonly", "inactive": "inactive"}
    assert request("list")["calls"] == []

    def prepare(generation, direction):
        fields = {**signal("offer", generation, call=call, side=side, direction=direction), "codec-defer": 1}
        result = exchange(fields)
        assert result.get("codec-phase") == "prepared", result
        return fields, result

    def final(generation, direction):
        return signal("answer", generation, call=call, side=side, direction=inverse[direction])

    def clean():
        if call in request("list")["calls"]:
            assert exchange({"command": "delete", "call-id": call, "delete delay": 0})["result"] == "ok"

    def media_window(received, sequences, direction):
        destination = {"sendrecv": (True, True), "inactive": (False, False),
                       "sendonly": (side == 1, side == 0), "recvonly": (side == 0, side == 1)}
        counts = [len(set(sequences) & endpoint) for endpoint in received]
        assert counts == [len(sequences) if enabled else 0 for enabled in destination[direction]], counts
        return counts

    received = [set(), set()]
    progress = Queue()
    with ExitStack() as stack:
        stack.callback(clean)
        for command in ("offer", "answer"):
            fields = signal(command, 1, initial=command == "offer", call=call)
            fields["replace"] = ["origin-full", "session-connection"]
            assert exchange(fields)["result"] == "ok"
        prepare(2, old_direction)
        prior_final = final(2, old_direction)
        prior_receipt = exchange(prior_final)
        assert prior_receipt.get("codec-phase") == "committed", prior_receipt
        proposal, prepared = prepare(3, new_direction)
        ports, reservation = rtp_ports(call)
        check_rtcp(ports)
        endpoints = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in ENDPOINTS]
        for endpoint, address in zip(endpoints, ENDPOINTS, strict=True):
            endpoint.bind(address)
            endpoint.setblocking(False)
        with ThreadPoolExecutor(max_workers=1) as executor:
            packets = executor.submit(pump, endpoints, ports, progress, received)
            assert progress.get(timeout=2) == 24
            final_request = final(3, new_direction)
            error = replay_after_dropping_reply(final_request, expected="error")
            assert error == {"result": "error", "error-reason": "Could not commit media direction"}, error
            assert exchange(prior_final) == prior_receipt
            assert exchange(proposal) == prepared
            assert rtp_ports(call) == (ports, reservation)
            check_rtcp(ports)
            for sequence in (48, 72, 96):
                assert progress.get(timeout=2) == sequence
            if abort:
                cancel_fields = {"command": "codec abort", "call-id": call, "from-tag": TAGS[side],
                                 "to-tag": TAGS[1 - side], "codec-transaction": 3}
                cancelled = replay_after_dropping_reply(cancel_fields)
                assert cancelled.get("codec-phase") == "aborted" and exchange(cancel_fields) == cancelled, cancelled
                assert exchange(final_request).get("error-reason"), final_request
            else:
                committed = replay_after_dropping_reply(final_request)
                assert committed.get("codec-phase") == "committed" and exchange(final_request) == committed, committed
            assert rtp_ports(call) == (ports, reservation)
            packets.result()
        check_rtcp(ports)
    assert request("list")["calls"] == []
    print(json.dumps({"stage": stage, "offerer": TAGS[side], "old_direction": old_direction,
                      "new_direction": new_direction, "rtp_across_fault": media_window(received, range(12, 88),
                                                                                     old_direction),
                      "rtp_after_settlement": media_window(received, range(104, 140),
                                                          old_direction if abort else new_direction),
                      "settlement": "abort" if abort else "retry", "rtcp_preserved": True, "remaining": 0}))


def check_publication_delete_race():
    call = "p2-direction-fault-second"
    deleted = {"command": "delete", "call-id": call, "delete delay": 0}

    def free_ports():
        stats = exchange({"command": "statistics"})["statistics"]
        return tuple(entry["ports"]["free"] for entry in stats["interfaces"])

    assert not request("list")["calls"]
    original_capacity = free_ports()
    assert original_capacity and all(original_capacity), original_capacity
    outcomes = []
    for attempt in range(16):
        side = attempt % 2
        try:
            for command in ("offer", "answer"):
                fields = signal(command, 1, initial=command == "offer", call=call)
                fields["replace"] = ["origin-full", "session-connection"]
                reply = exchange(fields)
                assert reply["result"] == "ok", reply
            ports, _ = rtp_ports(call)
            received = [set(), set()]
            with ExitStack() as stack:
                endpoints = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in ENDPOINTS]
                for endpoint, address in zip(endpoints, ENDPOINTS, strict=True):
                    endpoint.bind(address)
                    endpoint.setblocking(False)
                pump(endpoints, ports, Queue(), received, end=11)
            assert all(len(packets) == 10 for packets in received), received
            offer = {**signal("offer", 3, side=side, direction="inactive", call=call), "codec-defer": 1}
            assert exchange(offer).get("codec-phase") == "prepared"
            final = signal("answer", 3, side=side, direction="inactive", call=call)
            barrier = Barrier(2)

            def send(fields):
                barrier.wait(timeout=2)
                return exchange(fields)

            with ThreadPoolExecutor(max_workers=2) as executor:
                answer = executor.submit(send, final)
                teardown = executor.submit(send, deleted)
                reason = answer.result().get("error-reason")
                assert reason in ("Could not commit media direction", "Unknown call-id"), reason
                response = teardown.result()
                assert response["result"] == "ok", response
            outcomes.append(reason)
            assert not request("list")["calls"]
            assert exchange(final).get("error-reason") == "Unknown call-id"
        finally:
            if call in request("list")["calls"]:
                exchange(deleted)
        deadline = time.monotonic() + 3
        while free_ports() != original_capacity:
            assert time.monotonic() < deadline, "DELETE did not return all relay ports"
            time.sleep(.05)
    assert "Could not commit media direction" in outcomes, outcomes
    print(json.dumps({"attempts": len(outcomes), "outcomes": {reason: outcomes.count(reason) for reason in set(outcomes)},
                      "ports_returned": True, "remaining": 0}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--rtcp-w2", action="store_true", help="require RTCP W2 window receipts on deferred NG")
    mode.add_argument("--branched-w2", action="store_true", help="verify branch-bound W2 receipts")
    mode.add_argument("--publication-rollback", action="store_true", help="require the sink exchange fault injection")
    mode.add_argument("--publication-delete-race", action="store_true", help="race DELETE against the instrumented final")
    args = parser.parse_args()
    if (os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino
            or len(subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()) != 1
            or any(subprocess.check_output(["ip", family, "route", "show", "default"], text=True).strip()
                   for family in ("-4", "-6"))):
        raise SystemExit("Use an isolated loopback-only network namespace")
    if args.publication_delete_race:
        check_publication_delete_race()
        raise SystemExit
    if args.branched_w2:
        check_w2_branched()
        raise SystemExit
    for side in (0, 1):
        if not args.publication_rollback:
            for payload_type in G711 if args.rtcp_w2 else (8,):
                check(side, rtcp_w2=args.rtcp_w2, payload_type=payload_type)
            continue
        for stage in ("first", "second"):
            for previous, candidate in (("sendrecv", "inactive"), ("inactive", "sendrecv"), ("sendonly", "recvonly")):
                check_publication_rollback(stage, side, previous, candidate, abort=side == 1)
    if args.rtcp_w2:
        check_w2_stale_abort()
