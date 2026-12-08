"""Verify installed codec usage through NG in an isolated namespace."""

import argparse
import json
import os
import subprocess

from rtpengine_ng import exchange, request


CALL = "p2-installed-codec-usage"
CODECS = {0: "PCMU", 8: "PCMA", 18: "G729"}
CLASSES = ("pcma-to-g729", "pcmu-to-g729", "g729-to-pcma", "g729-to-pcmu")


def sdp(address, base_port, payloads, version, disabled, directions):
    lines = ["v=0", f"o=lab 1 {version} IN IP4 {address}", "s=codec usage",
             f"c=IN IP4 {address}", "t=0 0"]
    for index, payload in enumerate(payloads):
        port = 0 if index in disabled else base_port + index * 2
        lines += [f"m=audio {port} RTP/AVP {payload}", f"a=mid:{index + 1}",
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


def negotiate(version, *, disabled=(), held=False, caller="caller", peer="callee", new_branch=None,
              plan=False, call_plan=False, video=False):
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


def expect_usage(stage, values):
    expected = dict(zip(CLASSES, values))
    for fields in ({}, {"from-tag": "caller"}, {"from-tag": "unknown"}):
        response = exchange({"command": "query", "call-id": CALL, "codec-usage": 1, **fields})
        if response.get("result") != "ok" or response.get("codec-usage") != expected:
            raise RuntimeError(f"{stage}: expected {expected}, got {response.get('codec-usage')}")
        if fields.get("from-tag") == "unknown" and response["tags"]:
            raise RuntimeError("expected filtered tag statistics to be empty")
    print(json.dumps({"case": stage, "codec-usage": expected}))


def check_zero_address_hold(plan, call_plan):
    offer = {"command": "offer", "call-id": CALL, "from-tag": "caller", "to-tag": "alternate",
             "flags": ["trust address"], "sdp": sdp("0.0.0.0", 24000, (8, 0, 18), 8, (), {})}
    if plan:
        offer["codec-plan"] = 1
    if call_plan:
        offer["codec-call-plan"] = 1
    response = exchange(offer)
    if response.get("result") != "ok":
        raise RuntimeError(f"zero-address HOLD failed: {response}")
    if plan and response.get("codec-plan") != {"status": "unavailable", "scope": "request-media"}:
        raise RuntimeError(f"expected no projection for address-based HOLD: {response.get('codec-plan')}")
    if call_plan:
        check_call_projection(offer, response, unavailable=True)


def check_global_dtmf_plan(plan, call_plan):
    blocked = exchange({"command": "block DTMF", "call-id": CALL})
    if blocked.get("result") != "ok":
        raise RuntimeError(f"could not activate global DTMF policy: {blocked}")
    offer = {"command": "offer", "call-id": CALL, "from-tag": "new-leg",
             "sdp": sdp("192.168.56.40", 24400, (8,), 9, (), {})}
    if plan:
        offer["codec-plan"] = 1
    if call_plan:
        offer["codec-call-plan"] = 1
    response = exchange(offer)
    if response.get("result") != "ok":
        raise RuntimeError(f"offer during global DTMF policy failed: {response}")
    if plan and response.get("codec-plan") != {"status": "unavailable", "scope": "request-media"}:
        raise RuntimeError(f"expected no projection under inherited DTMF policy: {response.get('codec-plan')}")
    if call_plan:
        check_call_projection(offer, response, unavailable=True)


def check_disjoint_and_sender_payload():
    negotiate(1, caller="independent", peer="independent-peer", call_plan=True)
    negotiate(10, peer="replacement", new_branch="usage-replacement", call_plan=True)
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


def check_auxiliary_dependency():
    subscription = exchange({"command": "subscribe request", "call-id": CALL, "from-tag": "caller",
                             "to-tag": "monitor"})
    if subscription.get("result") != "ok" or subscription.get("to-tag") != "monitor":
        raise RuntimeError(f"could not add auxiliary media subscription: {subscription}")
    negotiate(12, caller="independent", peer="independent-peer", call_plan=True)
    offer = {"command": "offer", "call-id": CALL, "from-tag": "caller", "to-tag": "replacement",
             "codec-call-plan": 1, "codec-plan": 1,
             "sdp": sdp("192.168.56.40", 24000, (8, 0, 18), 13, (), {})}
    response = exchange(offer)
    if response.get("result") != "ok" or response.get("codec-plan", {}).get("status") != "prepared":
        raise RuntimeError(f"auxiliary subscription interrupted the offer or the section plan: {response}")
    check_call_projection(offer, response, unavailable=True)


def relay_ports(response, tag):
    return {stream["local port"] for media in response.get("tags", {}).get(tag, {}).get("medias", ())
            for stream in media["streams"] if "local port" in stream and "RTP" in stream["flags"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", action="store_true", help="compare the preflight vectors with the installed routes")
    parser.add_argument("--call-plan", action="store_true", help="verify the complete call projection after each NG message")
    args = parser.parse_args()
    if (os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino
            or len(subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()) != 1
            or subprocess.check_output(["ip", "route", "show", "default"], text=True).strip()):
        raise SystemExit("Use an isolated loopback-only network namespace")
    if request("list")["calls"]:
        raise RuntimeError("the codec usage fixture requires an empty relay")

    try:
        diagnostics = {"plan": args.plan, "call_plan": args.call_plan}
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
        check_zero_address_hold(args.plan, args.call_plan)
        if args.call_plan:
            check_disjoint_and_sender_payload()
            check_auxiliary_dependency()
        check_global_dtmf_plan(args.plan, args.call_plan)
    finally:
        if CALL in request("list")["calls"]:
            deleted = exchange({"command": "delete", "call-id": CALL, "delete delay": 0})
            if deleted.get("result") != "ok" or request("list")["calls"]:
                raise RuntimeError(f"failed to clean up codec usage session: {deleted}")


if __name__ == "__main__":
    main()
