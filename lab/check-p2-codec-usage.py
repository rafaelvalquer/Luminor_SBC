"""Verify installed codec usage through NG in an isolated namespace."""

import argparse
import json
import os
import socket
import struct
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Barrier

from rtpengine_ng import exchange, request


CALL = "p2-installed-codec-usage"
CODECS = {0: "PCMU", 8: "PCMA", 18: "G729"}
CLASSES = ("pcma-to-g729", "pcmu-to-g729", "g729-to-pcma", "g729-to-pcmu")


def sdp(address, base_port, payloads, version, disabled, directions, *, first_mid=1):
    lines = ["v=0", f"o=lab 1 {version} IN IP4 {address}", "s=codec usage",
             f"c=IN IP4 {address}", "t=0 0"]
    for index, payload in enumerate(payloads):
        port = 0 if index in disabled else base_port + index * 2
        lines += [f"m=audio {port} RTP/AVP {payload}", f"a=mid:{first_mid + index}",
                  f"a=rtpmap:{payload} {CODECS[payload]}/8000", f"a={directions.get(index, 'sendrecv')}"]
        if payload == 18:
            lines.append("a=fmtp:18 annexb=no")
    return "\r\n".join(lines) + "\r\n"


def check_call_projection(command, reply, unavailable=False):
    expected = {"status": "unavailable" if unavailable else "prepared", "scope": "call"}
    if not unavailable:
        query = exchange({"command": "query", "call-id": CALL, "codec-usage": 1})
        if query.get("result") != "ok":
            raise RuntimeError(f"could not read installed routes after {command['command']}: {query}")
        expected.update(query["codec-usage"])
    if reply.get("codec-call-plan") != expected:
        raise RuntimeError(f"{command['command']} {command['from-tag']}: "
                           f"expected {expected}, got {reply.get('codec-call-plan')}")


def check_peak_projection(reply, *, unavailable=False):
    expected = {"status": "unavailable" if unavailable else "prepared", "scope": "call-apply"}
    actual = reply.get("codec-peak", {})
    if not unavailable:
        expected.update({key: actual.get(key) for key in CLASSES})
        if any(not isinstance(expected[key], int) or expected[key] < 0 for key in CLASSES):
            raise RuntimeError(f"invalid codec peak: {actual}")
    if actual != expected:
        raise RuntimeError(f"expected codec peak {expected}, got {actual}")
    return actual


def negotiate(version, *, disabled=(), held=False, caller="caller", peer="callee", new_branch=None,
              plan=False, call_plan=False, peak_plan=False, video=False):
    offer = {"command": "offer", "call-id": CALL, "from-tag": caller,
             "codec": {"mask": ["PCMA", "PCMU"], "transcode": ["G729"]},
             "sdp": sdp("192.168.56.40", 24000, (8, 0, 18), version, disabled,
                        {1: "sendonly"} if held else {})}
    if version != 1 and new_branch is None:
        offer["to-tag"] = peer
    answer = {"command": "answer", "call-id": CALL, "from-tag": caller, "to-tag": peer,
              "sdp": sdp("192.168.56.30", 24100, (18, 18, 18), version, disabled,
                         {1: "recvonly"} if held else {})}
    if new_branch is not None:
        offer["via-branch"] = answer["via-branch"] = new_branch
    for command in (offer, answer):
        if video:
            command["sdp"] += "m=video 0 RTP/AVP 31\r\na=mid:4\r\na=rtpmap:31 H261/90000\r\n"
        if plan:
            command["codec-plan"] = 1
        if call_plan:
            command["codec-call-plan"] = 1
        if peak_plan:
            command["codec-peak"] = 1
        reply = exchange(command)
        if reply.get("result") != "ok":
            raise RuntimeError(f"NG {command['command']} rejected version {version}: {reply}")
        if video and "m=video 0" not in reply["sdp"]:
            raise RuntimeError("expected the disabled video section to be preserved")
        if plan and video:
            if reply.get("codec-plan") != {"status": "unavailable", "scope": "request-media"}:
                raise RuntimeError(f"expected an unavailable plan for mixed SDP: {reply.get('codec-plan')}")
        elif plan:
            with_answer = command is answer
            expected = (int(with_answer and 0 not in disabled), int(with_answer and 1 not in disabled),
                        int(0 not in disabled), int(1 not in disabled and not held))
            expected_plan = {"status": "prepared", "scope": "request-media", **dict(zip(CLASSES, expected))}
            if reply.get("codec-plan") != expected_plan:
                raise RuntimeError(f"{command['command']} {version}: expected {expected_plan}, got {reply.get('codec-plan')}")
        elif "codec-plan" in reply:
            raise RuntimeError("codec plan must be opt-in")
        if call_plan:
            check_call_projection(command, reply, unavailable=video)
        elif "codec-call-plan" in reply:
            raise RuntimeError("call codec projection must be opt-in")
        if peak_plan:
            peak = check_peak_projection(reply, unavailable=video)
            if call_plan and not video and any(peak[key] < reply["codec-call-plan"][key] for key in CLASSES):
                raise RuntimeError(f"codec peak fell below final usage: {reply}")
        elif "codec-peak" in reply:
            raise RuntimeError("codec peak projection must be opt-in")


def expect_usage(stage, values):
    expected = dict(zip(CLASSES, values))
    for fields in ({}, {"from-tag": "caller"}, {"from-tag": "unknown"}):
        response = exchange({"command": "query", "call-id": CALL, "codec-usage": 1, **fields})
        if response.get("result") != "ok" or response.get("codec-usage") != expected:
            raise RuntimeError(f"{stage}: expected {expected}, got {response.get('codec-usage')}")
        if fields.get("from-tag") == "unknown" and response["tags"]:
            raise RuntimeError("expected filtered tag statistics to be empty")
    print(json.dumps({"case": stage, "codec-usage": expected}))


def check_zero_address_hold(plan, call_plan, peak_plan):
    offer = {"command": "offer", "call-id": CALL, "from-tag": "caller", "to-tag": "alternate",
             "flags": ["trust address"], "sdp": sdp("0.0.0.0", 24000, (8, 0, 18), 8, (), {})}
    if plan:
        offer["codec-plan"] = 1
    if call_plan:
        offer["codec-call-plan"] = 1
    if peak_plan:
        offer["codec-peak"] = 1
    response = exchange(offer)
    if response.get("result") != "ok":
        raise RuntimeError(f"zero-address HOLD failed: {response}")
    if plan and response.get("codec-plan") != {"status": "unavailable", "scope": "request-media"}:
        raise RuntimeError(f"expected no projection for address-based HOLD: {response.get('codec-plan')}")
    if call_plan:
        check_call_projection(offer, response, unavailable=True)
    if peak_plan:
        check_peak_projection(response, unavailable=True)


def check_global_dtmf_plan(plan, call_plan, peak_plan):
    blocked = exchange({"command": "block DTMF", "call-id": CALL})
    if blocked.get("result") != "ok":
        raise RuntimeError(f"could not activate global DTMF policy: {blocked}")
    offer = {"command": "offer", "call-id": CALL, "from-tag": "new-leg",
             "sdp": sdp("192.168.56.40", 24400, (8,), 9, (), {})}
    if plan:
        offer["codec-plan"] = 1
    if call_plan:
        offer["codec-call-plan"] = 1
    if peak_plan:
        offer["codec-peak"] = 1
    response = exchange(offer)
    if response.get("result") != "ok":
        raise RuntimeError(f"offer during global DTMF policy failed: {response}")
    if plan and response.get("codec-plan") != {"status": "unavailable", "scope": "request-media"}:
        raise RuntimeError(f"expected no projection under inherited DTMF policy: {response.get('codec-plan')}")
    if call_plan:
        check_call_projection(offer, response, unavailable=True)
    if peak_plan:
        check_peak_projection(response, unavailable=True)


def check_disjoint_and_sender_payload(peak_plan):
    negotiate(1, caller="independent", peer="independent-peer", call_plan=True, peak_plan=peak_plan)
    negotiate(10, peer="replacement", new_branch="usage-replacement", call_plan=True, peak_plan=peak_plan)
    expect_usage("branch-switch-preserved-disjoint", (2, 2, 2, 2))
    offer = {"command": "offer", "call-id": CALL, "from-tag": "caller", "to-tag": "replacement",
             "codec-call-plan": 1, "codec": {"mask": ["PCMA", "PCMU"], "transcode": ["G729"]},
             "sdp": sdp("192.168.56.40", 24000, (0, 0, 18), 11, (), {})}
    response = exchange(offer)
    if response.get("result") != "ok":
        raise RuntimeError(f"offer changing the sender payload failed: {response}")
    check_call_projection(offer, response)
    if response["codec-call-plan"]["pcma-to-g729"] != 1:
        raise RuntimeError("only the disjoint PCMA to G.729 route should survive removal of PT 8")


def check_auxiliary_dependency(peak_plan):
    subscription = exchange({"command": "subscribe request", "call-id": CALL, "from-tag": "caller",
                             "to-tag": "monitor"})
    if subscription.get("result") != "ok" or subscription.get("to-tag") != "monitor":
        raise RuntimeError(f"could not add auxiliary media subscription: {subscription}")
    negotiate(12, caller="independent", peer="independent-peer", call_plan=True, peak_plan=peak_plan)
    offer = {"command": "offer", "call-id": CALL, "from-tag": "caller", "to-tag": "replacement",
             "codec-call-plan": 1, "codec-plan": 1,
             "sdp": sdp("192.168.56.40", 24000, (8, 0, 18), 13, (), {})}
    if peak_plan:
        offer["codec-peak"] = 1
    response = exchange(offer)
    if response.get("result") != "ok" or response.get("codec-plan", {}).get("status") != "prepared":
        raise RuntimeError(f"auxiliary subscription interrupted the offer or the section plan: {response}")
    check_call_projection(offer, response, unavailable=True)
    if peak_plan:
        check_peak_projection(response, unavailable=True)


def check_single_section_mid_copy():
    body = sdp("192.168.56.40", 24000, (8,), 14, (), {})
    offer = {"command": "offer", "call-id": CALL, "from-tag": "independent",
             "via-branch": "one-section-without-mid", "sdp": body.replace("a=mid:1\r\n", ""),
             "codec-plan": 1, "codec-call-plan": 1, "codec-peak": 1}
    response = exchange(offer)
    if response.get("result") != "ok" or response.get("codec-plan", {}).get("status") != "prepared":
        raise RuntimeError(f"single-section offer with a copied MID lost its codec plan: {response}")
    check_call_projection(offer, response)
    check_peak_projection(response)


def check_section_peak(peak_plan):
    common = {"call-id": CALL, "from-tag": "caller", "codec-call-plan": 1}
    if peak_plan:
        common["codec-peak"] = 1
    codec = {"mask": ["PCMA"], "transcode": ["G729"]}

    def apply(command):
        reply = exchange(command)
        if reply.get("result") != "ok":
            raise RuntimeError(f"could not replay SDP section: {reply}")
        check_call_projection(command, reply)
        peak = check_peak_projection(reply) if peak_plan else None
        return {key: reply["codec-call-plan"][key] for key in CLASSES}, peak

    def replay(order):
        try:
            apply({**common, "command": "offer", "codec": codec,
                   "sdp": sdp("192.168.56.40", 24000, (18, 8), 1, (), {})})
            before, _ = apply({**common, "command": "answer", "to-tag": "callee",
                               "sdp": sdp("192.168.56.30", 24100, (18, 18), 1, (), {})})
            offer = {**common, "command": "offer", "to-tag": "callee", "codec": codec}
            if order == "split":
                prefix, _ = apply({**offer, "sdp": sdp("192.168.56.40", 24000, (8,), 2, (), {})})
                after, _ = apply({**offer, "sdp": sdp("192.168.56.40", 24002, (8,), 3, (0,), {}, first_mid=2)})
                return before, prefix, after
            combined = sdp("192.168.56.40", 24000, (8, 8), 2, (1,), {})
            if order == "release-first":
                session, activated, disabled = combined.split("m=audio ")
                combined = session + "m=audio " + disabled + "m=audio " + activated
            after, peak = apply({**offer, "sdp": combined})
            return before, after, peak
        finally:
            delete_fixture_call()

    before, prefix, after = replay("split")
    combined_before, combined_after, peak = replay("allocate-first")
    class_name = "g729-to-pcma"
    trajectory = [stage[class_name] for stage in (before, prefix, after)]
    if trajectory != [1, 2, 1] or before != combined_before or after != combined_after:
        raise RuntimeError(f"unexpected section replay: {before}, {prefix}, {after}, {combined_before}, {combined_after}")
    result = {"case": "section-peak", "class": class_name,
              "replayed-prefix": trajectory, "combined-final": combined_after[class_name]}
    if peak_plan:
        reverse_before, reverse_after, reverse_peak = replay("release-first")
        if reverse_before != before or reverse_after != after or peak[class_name] != 2 or reverse_peak[class_name] != 1:
            raise RuntimeError(f"unexpected peak by section order: {peak}, {reverse_peak}, {reverse_after}")
        result.update({"allocate-first-peak": peak[class_name], "release-first-peak": reverse_peak[class_name]})
    print(json.dumps(result))


def check_rollback_rtp(sockets, state, first_sequence, payloads=((8, 8), (18, 18))):
    ports = [[next(stream["local port"] for stream in media["streams"] if "RTP" in stream["flags"])
              for media in state["tags"][tag]["medias"][:len(endpoints)]]
             for tag, endpoints in zip(("caller", "callee"), sockets, strict=True)]
    source_payloads = {8: b"\xd5" * 160, 18: b"\x00" * 20}
    for index in range(10):
        sequence = first_sequence + index
        for side, endpoints in enumerate(sockets):
            for section, endpoint in enumerate(endpoints):
                payload = payloads[side][section]
                header = struct.pack("!BBHII", 0x80, payload, sequence,
                                     sequence * 160, 0x4C520000 + side * 2 + section)
                endpoint.sendto(header + source_payloads[payload], ("192.168.56.20", ports[side][section]))
        time.sleep(.02)
    counts = []
    for side, endpoints in enumerate(sockets):
        for section, endpoint in enumerate(endpoints):
            count = 0
            endpoint.settimeout(.15)
            while True:
                try:
                    packet, source = endpoint.recvfrom(2048)
                except TimeoutError:
                    break
                if source != ("192.168.56.20", ports[side][section]) or len(packet) < 12 \
                        or packet[0] >> 6 != 2 or packet[1] & 0x7f != payloads[side][section]:
                    raise RuntimeError(f"unexpected media after port allocation test: {source}, {packet[:12].hex()}")
                count += 1
            counts.append(count)
    if min(counts) < 5:
        raise RuntimeError(f"insufficient RTP at the original relay ports: {counts}")
    return counts


def check_port_exhaustion_rollback(*, partial=False):
    common = {"call-id": CALL, "from-tag": "caller"}
    offer = {**common, "command": "offer", "codec": {"mask": ["PCMA"], "transcode": ["G729"]},
             "sdp": sdp("192.168.56.40", 24000, (8, 8), 1, (), {})}
    answer = {**common, "command": "answer", "to-tag": "callee",
              "sdp": sdp("192.168.56.30", 24100, (18, 18), 1, (), {})}
    query = {"command": "query", "call-id": CALL, "codec-usage": 1}
    with ExitStack() as stack:
        sockets = []
        for address, base_port in (("192.168.56.40", 24000), ("192.168.56.30", 24100)):
            endpoints = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in range(2)]
            for section, endpoint in enumerate(endpoints):
                endpoint.bind((address, base_port + 2 * section))
            sockets.append(endpoints)
        stack.callback(delete_fixture_call)
        for command in (offer, answer):
            reply = exchange(command)
            if reply.get("result") != "ok":
                raise RuntimeError(f"could not establish the two-section call: {reply}")
        before = exchange(query)
        expected = dict(zip(CLASSES, (2, 0, 2, 0)))
        if before.get("result") != "ok" or before.get("codec-usage") != expected:
            raise RuntimeError(f"could not verify the established conversions: {before}")
        before_rtp = check_rollback_rtp(sockets, before, 100)
        reoffer = {**offer, "to-tag": "callee", "flags": ["no port latching"]}
        for version in (2, 3):
            reply = exchange({**reoffer, "sdp": sdp("192.168.56.40", 24400, (8, 8), version, (), {})})
            if reply.get("error-reason") != "Ran out of ports":
                raise RuntimeError(f"expected a port allocation failure: {reply}")
            active = request("list")["calls"]
            if active != [CALL]:
                raise RuntimeError(f"port exhaustion removed the established call: {active}")
            time.sleep(.3)
        after = exchange(query)
        if after.get("codec-usage") != expected or any(
                relay_ports(before, tag) != relay_ports(after, tag) for tag in ("caller", "callee")):
            raise RuntimeError("port exhaustion changed the established conversions or relay ports")
        after_rtp = check_rollback_rtp(sockets, after, 120)
        if partial:
            reply = exchange({**reoffer, "sdp": sdp("192.168.56.40", 24400, (8,), 4, (), {})})
            if reply.get("result") != "ok":
                raise RuntimeError(f"could not reuse the pair released by partial preparation: {reply}")
            admitted = exchange(query)
            if len(relay_ports(admitted, "callee") - relay_ports(before, "callee")) != 1:
                raise RuntimeError("re-admission did not install exactly one replacement RTP port")
        print(json.dumps({"case": "port-exhaustion-rollback", "codec-usage": expected,
                          "rtp-before": before_rtp, "rtp-after": after_rtp, "partial-readmission": partial}))


def delete_fixture_call():
    if CALL in request("list")["calls"]:
        deleted = exchange({"command": "delete", "call-id": CALL, "delete delay": 0})
        if deleted.get("result") != "ok" or request("list")["calls"]:
            raise RuntimeError(f"failed to clean up codec usage session: {deleted}")


def relay_ports(response, tag):
    return {stream["local port"] for media in response.get("tags", {}).get(tag, {}).get("medias", ())
            for stream in media["streams"] if "local port" in stream and "RTP" in stream["flags"]}


def check_section_growth_rollback(offerer=0):
    """A single free pair cannot anchor a new stream on both legs."""
    pressure = "p2-port-pressure"
    hosts = (("192.168.56.40", 24000), ("192.168.56.30", 24100))
    query = {"command": "query", "call-id": CALL, "codec-usage": 1, "codec-reservation": 1}

    tags = ("caller", "callee")

    def signal(command, call, generation, sections, offset=0):
        is_answer = command == "answer"
        origin = offerer if generation > 1 else 0
        side = origin ^ is_answer
        host, port = hosts[side]
        fields = {"command": command, "call-id": call, "from-tag": tags[origin],
                  "codec-transaction": generation, "codec-final": int(is_answer),
                  "sdp": sdp(host, port + offset, (8,) * sections, generation, (), {})}
        if generation > 1 or is_answer:
            fields["to-tag"] = tags[1 - origin]
        return exchange(fields)

    def complete(call, generation, sections, offset=0):
        for command in ("offer", "answer"):
            reply = signal(command, call, generation, sections, offset)
            if reply.get("result") != "ok":
                raise RuntimeError(f"Could not complete generation {generation} for {call}: {reply}")

    def delete(call):
        if call in request("list")["calls"]:
            reply = exchange({"command": "delete", "call-id": call, "delete delay": 0})
            if reply.get("result") != "ok":
                raise RuntimeError(f"Could not clean up {call}: {reply}")

    def snapshot(reply):
        ports = [[[stream.get("local port") for stream in media["streams"]]
                  for media in reply["tags"][tag]["medias"]] for tag in tags]
        return ports, reply["codec-usage"], reply["codec-reservation"]

    def wait_free_ports(expected):
        deadline = time.monotonic() + 3
        while True:
            response = exchange({"command": "statistics"})
            pools = [entry["ports"]["free"] for entry in response["statistics"]["interfaces"]
                     if entry["address"] == "192.168.56.20"]
            if pools == [expected]:
                return
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Expected {expected} free ports, got {pools}")
            time.sleep(.05)

    def check_rtcp(sockets, ports, marker):
        reports = [struct.pack("!BBHI", 0x80, 201, 1, marker + side) for side in range(2)]
        for side, endpoint in enumerate(sockets):
            endpoint.sendto(reports[side], ("192.168.56.20", ports[side]))
        for side, endpoint in enumerate(sockets):
            packet, source = endpoint.recvfrom(2048)
            if packet != reports[1 - side] or source != ("192.168.56.20", ports[side]):
                raise RuntimeError(f"Unexpected RTCP report from {source}")

    if request("list")["calls"]:
        raise RuntimeError("The port-growth test requires an empty daemon")
    with ExitStack() as stack:
        media_sockets = [[stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                          for _ in range(4)] for _ in hosts]
        for endpoints, (host, port) in zip(media_sockets, hosts, strict=True):
            for index, endpoint in enumerate(endpoints):
                endpoint.bind((host, port + index))
                endpoint.settimeout(1)
        original_rtp = [endpoints[:1] for endpoints in media_sockets]
        original_rtcp = [endpoints[1] for endpoints in media_sockets]
        # Keep cleanup active even if the pressure call fails to establish.
        stack.callback(delete, pressure)
        stack.callback(delete, CALL)
        complete(CALL, 1, 1)
        complete(pressure, 1, 1, offset=400)
        wait_free_ports(2)
        before = exchange(query)
        old_rtcp_ports = [leg[0][1] for leg in snapshot(before)[0]]
        baseline = check_rollback_rtp(original_rtp, before, 100, ((8,), (8,)))
        check_rtcp(original_rtcp, old_rtcp_ports, 0x481000)
        for _ in range(2):
            rejected = signal("offer", CALL, 2, 2)
            active = sorted(request("list")["calls"])
            print(json.dumps({"case": "section-growth-rollback", "reply": rejected, "calls": active,
                              "rtp-before": baseline, "ports-before": snapshot(before)[0]}))
            if rejected.get("error-reason") != "Ran out of ports" or active != sorted((CALL, pressure)):
                raise RuntimeError("Port exhaustion did not preserve both established calls")
            wait_free_ports(2)
        start = Barrier(2)

        def concurrent_offer(call, offset):
            start.wait(timeout=2)
            return signal("offer", call, 2, 2, offset)

        with ThreadPoolExecutor(max_workers=2) as executor:
            attempts = [executor.submit(concurrent_offer, call, offset)
                        for call, offset in ((CALL, 0), (pressure, 400))]
            replies = [attempt.result() for attempt in attempts]
        if any(reply.get("error-reason") != "Ran out of ports" for reply in replies):
            raise RuntimeError(f"Concurrent growth did not respect the shared pool: {replies}")
        if sorted(request("list")["calls"]) != sorted((CALL, pressure)):
            raise RuntimeError("Concurrent port exhaustion removed an established call")
        wait_free_ports(2)
        after = exchange(query)
        if snapshot(before) != snapshot(after):
            raise RuntimeError("Port exhaustion changed established ports, quota or usage")
        retained = check_rollback_rtp(original_rtp, after, 110, ((8,), (8,)))
        check_rtcp(original_rtcp, old_rtcp_ports, 0x481010)
        if baseline != [10, 10] or retained != baseline:
            raise RuntimeError(f"Port exhaustion interrupted media: {baseline}, {retained}")
        delete(pressure)
        wait_free_ports(6)
        offer = signal("offer", CALL, 2, 2)
        if offer.get("result") != "ok" or offer.get("codec-transaction") != 2:
            raise RuntimeError(f"Could not readmit the same generation: {offer}")
        wait_free_ports(2)
        pending = exchange(query)
        pending_ports, _, _ = snapshot(pending)
        media_lines = [line.split() for line in offer["sdp"].splitlines() if line.startswith("m=audio ")]
        if len(media_lines) != 2 or int(media_lines[1][1]) != pending_ports[1 - offerer][1][0]:
            raise RuntimeError(f"Retry offer did not advertise the reserved recipient port: {offer}")
        if check_rollback_rtp(original_rtp, pending, 120, ((8,), (8,))) != baseline:
            raise RuntimeError("The original section lost RTP while the retry was pending")
        check_rtcp(original_rtcp, old_rtcp_ports, 0x481020)
        answer = signal("answer", CALL, 2, 2)
        if (answer.get("result"), answer.get("codec-transaction"), answer.get("codec-final")) != ("ok", 2, 1):
            raise RuntimeError(f"Could not confirm the same generation: {answer}")
        wait_free_ports(2)
        grown = exchange(query)
        ports, _, _ = snapshot(grown)
        if ports != pending_ports or [leg[0] for leg in ports] != [leg[0] for leg in snapshot(before)[0]]:
            raise RuntimeError(f"Expected a new section and the original media ports: {ports}")
        grown_rtp = check_rollback_rtp([endpoints[::2] for endpoints in media_sockets],
                                      grown, 130, ((8, 8), (8, 8)))
        if grown_rtp != [10, 10, 10, 10]:
            raise RuntimeError(f"Both readmitted sections must pass RTP: {grown_rtp}")
        for section, index in enumerate((1, 3)):
            check_rtcp([endpoints[index] for endpoints in media_sockets],
                       [leg[section][1] for leg in ports], 0x481030 + index * 2)
        print(json.dumps({"case": "section-growth-readmission", "offerer": tags[offerer], "generation": 2,
                          "rtp-after": retained, "rtp-after-retry": grown_rtp, "rtcp-preserved": True,
                          "concurrent-port-rejections": 2, "pool-free-after-rejections": 2}))
    if request("list")["calls"]:
        raise RuntimeError("Port-growth fixture left sessions behind")
    wait_free_ports(10)


def check_direction_admission(*, late_rollback=False):
    call = CALL
    competing = "direction-competitor"
    independent = "direction-independent"
    class_name = "g729-to-pcma"
    query = {"command": "query", "call-id": call, "codec-usage": 1, "codec-reservation": 1}
    codec = {"mask": ["PCMA", "PCMU"], "transcode": ["G729"]}
    denied = {"result": "load limit", "message": "Codec conversion limit reached"}
    mismatch = "Codec transaction does not match the pending offer"
    generations = {"first": 1, "swap": 2, "hold": 3, "stale": 1, "other": 2}

    def send(command, body=None, *, token="first", call_id=call, caller="caller", peer="callee",
             final=False, expected="ok", flags=()):
        fields = {"command": command, "call-id": call_id, "from-tag": caller,
                  "codec-transaction": generations[token], "supports": ["load limit"]}
        if body is not None:
            fields["sdp"] = body
        if flags:
            fields["flags"] = list(flags)
        if command == "offer":
            fields["codec"] = codec
            if call_id == call and caller == "caller" and token != "first":
                fields["to-tag"] = peer
        else:
            fields["to-tag"] = peer
            if final:
                fields["codec-final"] = 1
        response = exchange(fields)
        matched = (response.get("result") == "ok" if expected == "ok"
                   else response == denied if expected == "limit"
                   else response.get("error-reason") == expected)
        if not matched:
            raise RuntimeError(f"{command} {token} {call_id}: expected {expected}, got {response}")
        if expected == "ok" and (
            response.get("codec-transaction") != generations[token] or response.get("codec-final") != int(final)
        ):
            raise RuntimeError(f"{command} {token} {call_id}: missing or mismatched codec confirmation: {response}")
        return response

    def usage(installed, reserved):
        state = exchange(query)
        if (state.get("codec-usage", {}).get(class_name), state.get("codec-reservation", {}).get(class_name)) != (
                installed, reserved):
            raise RuntimeError(f"expected {installed} installed and {reserved} retained: {state}")
        return state

    def clean():
        active = request("list")["calls"]
        for call_id in (call, competing, independent):
            if call_id in active:
                deleted = exchange({"command": "delete", "call-id": call_id, "delete delay": 0})
                if deleted.get("result") != "ok":
                    raise RuntimeError(f"failed to remove {call_id}: {deleted}")
        if request("list")["calls"]:
            raise RuntimeError("codec admission fixture left sessions behind")

    def delete(call_id, **fields):
        response = exchange({"command": "delete", "call-id": call_id, "delete delay": 0, **fields})
        if response.get("result") != "ok":
            raise RuntimeError(f"could not delete {call_id}: {response}")

    if late_rollback:
        hosts = (("192.168.56.40", 24000), ("192.168.56.30", 24100))
        with ExitStack() as stack:
            stack.callback(clean)
            sockets = [[stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))] for _ in hosts]
            for endpoints, address in zip(sockets, hosts, strict=True):
                endpoints[0].bind(address)
            send("offer", sdp(*hosts[0], (8, 8), 1, (1,), {}))
            send("answer", sdp(*hosts[1], (18, 18), 1, (1,), {}), final=True)
            before = usage(1, 1)
            payloads = ((8,), (18,))
            initial_rtp = check_rollback_rtp(sockets, before, 100, payloads)
            send("offer", sdp(*hosts[0], (8, 8), 2, (0, 1), {}),
                 token="swap", expected="Error rewriting SDP")
            after = exchange(query)
            retained_rtp = check_rollback_rtp(sockets, before, 200, payloads)
            if initial_rtp != [10, 10] or retained_rtp != initial_rtp:
                raise RuntimeError(f"unexpected RTP counts before and after rejection: {initial_rtp}, {retained_rtp}")
            if any(relay_ports(before, tag) != relay_ports(after, tag) for tag in ("caller", "callee")):
                raise RuntimeError("an offer rejected in SDP rewriting changed the relay ports")
            for entry in ("codec-usage", "codec-reservation"):
                if before[entry] != after.get(entry):
                    raise RuntimeError(f"an offer rejected in SDP rewriting changed {entry}: {after}")
            send("offer", sdp(*hosts[0], (8, 8), 2, (0, 1), {}),
                 token="swap", expected="Error rewriting SDP")
            send("answer", sdp(*hosts[1], (18, 18), 2, (1,), {}),
                 token="swap", final=True, expected=mismatch)
            send("offer", sdp(*hosts[0], (8, 8), 2, (1,), {}), token="swap")
            send("answer", sdp(*hosts[1], (18, 18), 2, (1,), {}), token="swap", final=True)
            usage(1, 1)

            send("offer", sdp(*hosts[0], (8, 8), 3, (1,), {}), token="hold")
            pending = usage(1, 1)
            answer_before_rtp = check_rollback_rtp(sockets, pending, 300, payloads)
            for _ in range(2):
                invalid = send("answer", sdp(*hosts[1], (18, 18), 3, (0, 1), {}),
                               token="hold", final=True, expected="Error rewriting SDP")
                if "sdp" in invalid or "codec-transaction" in invalid:
                    raise RuntimeError(f"Failed final answer published an SDP or confirmation: {invalid}")
            after_answer = usage(1, 1)
            for field in ("codec-usage", "codec-reservation"):
                if after_answer[field] != pending[field]:
                    raise RuntimeError(f"Failed final answer changed {field}: {after_answer}")
            for tag in ("caller", "callee"):
                before_ports, after_ports = (
                    [[stream.get("local port") for stream in media["streams"]]
                     for media in snapshot["tags"][tag]["medias"]]
                    for snapshot in (pending, after_answer)
                )
                if before_ports != after_ports:
                    raise RuntimeError(f"Failed final answer changed RTP/RTCP ports for {tag}")
            answer_after_rtp = check_rollback_rtp(sockets, pending, 310, payloads)
            if answer_before_rtp != [10, 10] or answer_after_rtp != answer_before_rtp:
                raise RuntimeError(f"Failed final answer interrupted RTP: {answer_before_rtp}, {answer_after_rtp}")
            send("answer", sdp(*hosts[1], (18, 18), 3, (1,), {}), token="hold", final=True)
            usage(1, 1)
            clean()

            send("offer", sdp(*hosts[0], (8, 18), 1, (), {}))
            send("answer", sdp(*hosts[1], (18, 18), 1, (), {}), final=True)
            before = usage(1, 1)
            omitted = send("offer", sdp(*hosts[0], (18,), 2, (0,), {}, first_mid=2), token="swap")
            if "m=audio 0 " not in omitted["sdp"]:
                raise RuntimeError(f"expected the rejected media section in the SDP: {omitted}")
            send("answer", sdp(*hosts[1], (18,), 2, (0,), {}, first_mid=2), token="swap", final=True)
            after = usage(1, 1)
            for tag in ("caller", "callee"):
                first_media = before["tags"][tag]["medias"][0]
                first_port = next(stream["local port"] for stream in first_media["streams"] if "RTP" in stream["flags"])
                if relay_ports(after, tag) != {first_port}:
                    raise RuntimeError(f"the omitted first media section lost its RTP port: {after}")
            print(json.dumps({"case": "late-rollback", "rtp-before": initial_rtp, "rtp-after": retained_rtp,
                              "final-answer-rtp-before": answer_before_rtp, "final-answer-rtp-after": answer_after_rtp,
                              "final-answer-retried-without-offer": True,
                              "readmitted-generation": True, "omitted-media-port-preserved": True}))
        return

    blocked = exchange({"command": "subscribe request", "call-id": call})
    if blocked.get("error-reason") != "Command unavailable with codec direction admission":
        raise RuntimeError(f"NG accepted a graph mutation outside admission: {blocked}")
    malformed = exchange({"command": "offer", "codec-transaction": "9223372036854775808"})
    if malformed.get("error-reason") != "Positive codec transaction generation required":
        raise RuntimeError(f"NG did not reject a non-integer generation: {malformed}")
    send("offer", sdp("192.168.56.40", 24000, (8,), 1, (), {}), flags=("recording-announcement",),
         expected="Recording announcement unavailable with codec direction admission")

    with ExitStack() as stack:
        sockets = []
        for address, base_port in (("192.168.56.40", 24000), ("192.168.56.30", 24100)):
            endpoints = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in range(2)]
            for section, endpoint in enumerate(endpoints):
                endpoint.bind((address, base_port + 2 * section))
            sockets.append(endpoints)
        stack.callback(clean)

        marked = send("offer", sdp("192.168.56.40", 24000, (18, 8), 1, (), {}), flags=("loop protect",))
        send("answer", marked["sdp"], token="stale", final=True, flags=("loop protect",),
             expected="Duplicate SDP unavailable with codec direction admission")
        send("answer", sdp("192.168.56.30", 24100, (18, 18), 1, (), {}), final=True)
        send("offer", sdp("192.168.56.40", 24000, (18, 8), 1, (), {}), expected=mismatch)
        before = usage(1, 1)
        payloads = ((18, 8), (18, 18))
        pre_rtp = check_rollback_rtp(sockets, before, 200, payloads)
        body = sdp("192.168.56.40", 24000, (8, 8), 2, (1,), {})
        send("offer", body, token="swap", expected="limit")
        after = usage(1, 1)
        if any(relay_ports(before, tag) != relay_ports(after, tag) for tag in ("caller", "callee")):
            raise RuntimeError("an offer rejected for the intermediate peak changed the relay ports")
        post_rtp = check_rollback_rtp(sockets, after, 220, payloads)
        session, enabled, disabled = body.split("m=audio ")
        send("offer", session + "m=audio " + disabled + "m=audio " + enabled, token="swap")
        send("answer", sdp("192.168.56.30", 24100, (18, 18), 2, (1,), {}), token="swap", final=True)
        usage(1, 1)

        disabled_offer = sdp("192.168.56.40", 24000, (8, 18), 3, (0,), {})
        disabled_answer = sdp("192.168.56.30", 24100, (18, 18), 3, (0,), {})
        competitor_offer = sdp("192.168.56.40", 24600, (8,), 1, (), {})
        send("offer", sdp("192.168.56.40", 24000, (8, 8), 3, (0, 1), {}),
             token="hold", expected="Error rewriting SDP")
        usage(1, 1)
        send("offer", disabled_offer, token="hold")
        usage(0, 1)
        send("offer", disabled_offer, token="other", caller="different-leg", expected=mismatch)
        send("offer", competitor_offer, call_id=competing, expected="limit")
        if request("list")["calls"] != [call]:
            raise RuntimeError("rejected new call left a residual session")
        send("answer", disabled_answer, token="hold")
        send("answer", disabled_answer, token="stale", final=True, expected=mismatch)
        invalid_final = exchange({"command": "answer", "call-id": call, "from-tag": "caller", "to-tag": "callee",
                                  "codec-transaction": generations["hold"], "codec-final": 2, "sdp": disabled_answer})
        if invalid_final.get("error-reason") != "Codec final flag must be 0 or 1":
            raise RuntimeError(f"NG did not reject an invalid final flag: {invalid_final}")
        usage(0, 1)
        send("offer", competitor_offer, call_id=competing, expected="limit")
        send("answer", disabled_answer, token="hold", final=True)
        usage(0, 0)
        send("offer", competitor_offer, call_id=competing)

        # The PCMU direction remains independent. Its reverse direction has cap zero.
        send("offer", sdp("192.168.56.40", 24800, (0,), 1, (), {}), call_id=independent)
        send("answer", sdp("192.168.56.30", 24900, (18,), 1, (), {}), call_id=independent,
             final=True, expected="limit")
        delete(competing)
        send("offer", competitor_offer, call_id=competing)
        clean()

        send("offer", competitor_offer, call_id=call)
        send("answer", sdp("192.168.56.30", 24100, (18,), 1, (), {}), final=True)
        send("offer", sdp("192.168.56.40", 24800, (18,), 1, (), {}),
             caller="other", peer="other-peer", token="other")
        send("answer", sdp("192.168.56.30", 24900, (18,), 1, (), {}),
             caller="other", peer="other-peer", token="other", final=True)
        usage(1, 1)
        delete(call, **{"from-tag": "caller", "to-tag": "callee", "flags": ["to-tag", "fatal"]})
        if request("list")["calls"] != [call]:
            raise RuntimeError("deleting one branch removed the independent dialogue")
        usage(0, 0)
        send("offer", competitor_offer, call_id=competing)
        clean()

        barrier = Barrier(2, timeout=2)

        def race(call_id):
            barrier.wait()
            return exchange({"command": "offer", "call-id": call_id, "from-tag": "caller",
                             "codec-transaction": 1, "codec": codec, "supports": ["load limit"],
                             "sdp": competitor_offer})

        with ThreadPoolExecutor(max_workers=2) as executor:
            replies = list(executor.map(race, (competing, independent)))
        if sum(reply.get("result") == "ok" for reply in replies) != 1 or replies.count(denied) != 1:
            raise RuntimeError(f"concurrent offers did not share one directional slot: {replies}")
        if len(request("list")["calls"]) != 1:
            raise RuntimeError("concurrent refusal left an extra call")
        deadline = time.monotonic() + 18
        while request("list")["calls"] and time.monotonic() < deadline:
            time.sleep(.1)
        if request("list")["calls"]:
            raise RuntimeError("the unanswered offer did not expire")
        send("offer", competitor_offer, call_id=competing)
        print(json.dumps({"case": "direction-admission", "rtp-before": pre_rtp, "rtp-after-denial": post_rtp,
                          "release-first-admitted": True, "provisional-held": True,
                          "final-readmitted": True, "independent-class": True, "delete-readmitted": True,
                          "branch-released": True, "late-error-retained": True,
                          "concurrent-winners": 1, "timeout-readmitted": True}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", action="store_true", help="compare the preflight vectors with the installed routes")
    parser.add_argument("--call-plan", action="store_true", help="verify the complete call projection after each NG message")
    parser.add_argument("--peak-plan", action="store_true", help="verify the codec peak projection")
    scenario = parser.add_mutually_exclusive_group()
    scenario.add_argument("--section-peak", action="store_true", help="replay separate SDP section changes and the combined offer")
    scenario.add_argument("--port-rollback", action="store_true", help="check rollback with the relay range 20000–20007")
    scenario.add_argument("--partial-port-rollback", action="store_true", help="check partial rollback with relay range 20000–20009")
    scenario.add_argument("--section-growth-rollback", action="store_true",
                          help="check adding a section with directional admission and ports 20000–20009")
    scenario.add_argument("--section-growth-reverse", action="store_true",
                          help="run the section growth test with the callee as the reofferer")
    scenario.add_argument("--direction-admission", action="store_true",
                          help="verify NG admission with limits 2,0,1,1 and a short offer timeout")
    scenario.add_argument("--late-rollback", action="store_true",
                          help="require active RTP to survive a rejected SDP rewrite with directional admission")
    args = parser.parse_args()
    if (os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino
            or len(subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()) != 1
            or subprocess.check_output(["ip", "route", "show", "default"], text=True).strip()):
        raise SystemExit("Use an isolated loopback-only network namespace")
    if request("list")["calls"]:
        raise RuntimeError("the codec usage fixture requires an empty relay")
    if args.section_peak:
        check_section_peak(args.peak_plan)
        return
    if args.port_rollback or args.partial_port_rollback:
        check_port_exhaustion_rollback(partial=args.partial_port_rollback)
        return
    if args.section_growth_rollback or args.section_growth_reverse:
        check_section_growth_rollback(offerer=int(args.section_growth_reverse))
        return
    if args.direction_admission or args.late_rollback:
        check_direction_admission(late_rollback=args.late_rollback)
        return

    try:
        diagnostics = {"plan": args.plan, "call_plan": args.call_plan, "peak_plan": args.peak_plan}
        negotiate(1, **diagnostics)
        query = {"command": "query", "call-id": CALL}
        if "codec-usage" in exchange(query) or "codec-usage" in exchange({**query, "codec-usage": 0}):
            raise RuntimeError("codec usage must be opt-in")
        expect_usage("bidirectional-before-rtp", (1, 1, 1, 1))
        negotiate(2, disabled=(0,), **diagnostics)
        expect_usage("disabled-first-section", (0, 1, 0, 1))
        negotiate(3, disabled=(0,), held=True, **diagnostics)
        expect_usage("one-way-second-section", (0, 1, 0, 0))
        negotiate(4, **diagnostics)
        expect_usage("resumed", (1, 1, 1, 1))
        negotiate(5, peer="alternate", new_branch="usage-next-branch", **diagnostics)
        branches = exchange(query)
        if set(branches["tags"]) != {"caller", "callee", "alternate"}:
            raise RuntimeError("expected the new and old branches to be present before deletion")
        expect_usage("branch-replaced", (1, 1, 1, 1))
        old_branch = exchange({"command": "delete", "call-id": CALL, "from-tag": "caller",
                               "to-tag": "callee", "flags": ["to-tag", "fatal"], "delete delay": 0})
        remaining = exchange(query)
        if (old_branch.get("result") != "ok" or relay_ports(remaining, "callee")
                or not relay_ports(remaining, "alternate")
                or relay_ports(remaining, "alternate") != relay_ports(branches, "alternate")):
            raise RuntimeError("deleting the old branch did not preserve the alternate dialogue")
        expect_usage("old-branch-deleted", (1, 1, 1, 1))
        negotiate(6, disabled=(0, 1), peer="alternate", **diagnostics)
        expect_usage("g729-bridge-only", (0, 0, 0, 0))
        negotiate(7, peer="alternate", video=True, **diagnostics)
        expect_usage("mixed-sdp-forwarded", (1, 1, 1, 1))
        check_zero_address_hold(args.plan, args.call_plan, args.peak_plan)
        if args.call_plan:
            check_disjoint_and_sender_payload(args.peak_plan)
            check_auxiliary_dependency(args.peak_plan)
            if args.peak_plan:
                check_single_section_mid_copy()
        check_global_dtmf_plan(args.plan, args.call_plan, args.peak_plan)
    finally:
        delete_fixture_call()


if __name__ == "__main__":
    main()
