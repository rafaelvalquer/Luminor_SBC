"""Verify installed codec usage through NG in an isolated namespace."""

import argparse
import json
import os
import socket
import struct
import subprocess
import time
from contextlib import ExitStack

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


def check_rollback_rtp(sockets, state, first_sequence):
    ports = [[next(stream["local port"] for stream in media["streams"] if "RTP" in stream["flags"])
              for media in state["tags"][tag]["medias"]] for tag in ("caller", "callee")]
    source_payloads = (b"\xd5" * 160, b"\x00" * 20)
    for index in range(10):
        sequence = first_sequence + index
        for side, endpoints in enumerate(sockets):
            for section, endpoint in enumerate(endpoints):
                header = struct.pack("!BBHII", 0x80, (8, 18)[side], sequence,
                                     sequence * 160, 0x4C520000 + side * 2 + section)
                endpoint.sendto(header + source_payloads[side], ("192.168.56.20", ports[side][section]))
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
                        or packet[0] >> 6 != 2 or packet[1] & 0x7f != (8, 18)[side]:
                    raise RuntimeError(f"unexpected media after port allocation test: {source}, {packet[:12].hex()}")
                count += 1
            if count < 5:
                raise RuntimeError(f"insufficient RTP on leg {side}, section {section}: {count}")
            counts.append(count)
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", action="store_true", help="compare the preflight vectors with the installed routes")
    parser.add_argument("--call-plan", action="store_true", help="verify the complete call projection after each NG message")
    parser.add_argument("--peak-plan", action="store_true", help="verify the codec peak projection")
    scenario = parser.add_mutually_exclusive_group()
    scenario.add_argument("--section-peak", action="store_true", help="replay separate SDP section changes and the combined offer")
    scenario.add_argument("--port-rollback", action="store_true", help="check rollback with the relay range 20000–20007")
    scenario.add_argument("--partial-port-rollback", action="store_true", help="check partial rollback with relay range 20000–20009")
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
