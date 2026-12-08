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


def negotiate(version, *, disabled=(), held=False, peer="callee", new_branch=None, plan=False, video=False):
    offer = {"command": "offer", "call-id": CALL, "from-tag": "caller",
             "codec": {"mask": ["PCMA", "PCMU"], "transcode": ["G729"]},
             "sdp": sdp("192.168.56.40", 24000, (8, 0, 18), version, disabled,
                        {1: "sendonly"} if held else {})}
    if version != 1 and new_branch is None:
        offer["to-tag"] = peer
    answer = {"command": "answer", "call-id": CALL, "from-tag": "caller", "to-tag": peer,
              "sdp": sdp("192.168.56.30", 24100, (18, 18, 18), version, disabled,
                         {1: "recvonly"} if held else {})}
    if new_branch is not None:
        offer["via-branch"] = answer["via-branch"] = new_branch
    for command in (offer, answer):
        if video:
            command["sdp"] += "m=video 0 RTP/AVP 31\r\na=mid:4\r\na=rtpmap:31 H261/90000\r\n"
        if plan:
            command["codec-plan"] = 1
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


def expect_usage(stage, values):
    expected = dict(zip(CLASSES, values))
    for fields in ({}, {"from-tag": "caller"}, {"from-tag": "unknown"}):
        response = exchange({"command": "query", "call-id": CALL, "codec-usage": 1, **fields})
        if response.get("result") != "ok" or response.get("codec-usage") != expected:
            raise RuntimeError(f"{stage}: expected {expected}, got {response.get('codec-usage')}")
        if fields.get("from-tag") == "unknown" and response["tags"]:
            raise RuntimeError("expected filtered tag statistics to be empty")
    print(json.dumps({"case": stage, "codec-usage": expected}))


def check_zero_address_hold(plan):
    offer = {"command": "offer", "call-id": CALL, "from-tag": "caller", "to-tag": "alternate",
             "flags": ["trust address"], "sdp": sdp("0.0.0.0", 24000, (8, 0, 18), 8, (), {})}
    if plan:
        offer["codec-plan"] = 1
    response = exchange(offer)
    if response.get("result") != "ok":
        raise RuntimeError(f"zero-address HOLD failed: {response}")
    if plan and response.get("codec-plan") != {"status": "unavailable", "scope": "request-media"}:
        raise RuntimeError(f"expected no projection for address-based HOLD: {response.get('codec-plan')}")


def check_global_dtmf_plan(plan):
    blocked = exchange({"command": "block DTMF", "call-id": CALL})
    if blocked.get("result") != "ok":
        raise RuntimeError(f"could not activate global DTMF policy: {blocked}")
    offer = {"command": "offer", "call-id": CALL, "from-tag": "new-leg",
             "sdp": sdp("192.168.56.40", 24400, (8,), 9, (), {})}
    if plan:
        offer["codec-plan"] = 1
    response = exchange(offer)
    if response.get("result") != "ok":
        raise RuntimeError(f"offer during global DTMF policy failed: {response}")
    if plan and response.get("codec-plan") != {"status": "unavailable", "scope": "request-media"}:
        raise RuntimeError(f"expected no projection under inherited DTMF policy: {response.get('codec-plan')}")


def relay_ports(response, tag):
    return {stream["local port"] for media in response.get("tags", {}).get(tag, {}).get("medias", ())
            for stream in media["streams"] if "local port" in stream and "RTP" in stream["flags"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", action="store_true", help="compare the preflight vectors with the installed routes")
    args = parser.parse_args()
    if (os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino
            or len(subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()) != 1
            or subprocess.check_output(["ip", "route", "show", "default"], text=True).strip()):
        raise SystemExit("Use an isolated loopback-only network namespace")
    if request("list")["calls"]:
        raise RuntimeError("the codec usage fixture requires an empty relay")

    try:
        negotiate(1, plan=args.plan)
        query = {"command": "query", "call-id": CALL}
        if "codec-usage" in exchange(query) or "codec-usage" in exchange({**query, "codec-usage": 0}):
            raise RuntimeError("codec usage must be opt-in")
        expect_usage("bidirectional-before-rtp", (1, 1, 1, 1))
        negotiate(2, disabled=(0,), plan=args.plan)
        expect_usage("disabled-first-section", (0, 1, 0, 1))
        negotiate(3, disabled=(0,), held=True, plan=args.plan)
        expect_usage("one-way-second-section", (0, 1, 0, 0))
        negotiate(4, plan=args.plan)
        expect_usage("resumed", (1, 1, 1, 1))
        negotiate(5, peer="alternate", new_branch="usage-next-branch", plan=args.plan)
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
        negotiate(6, disabled=(0, 1), peer="alternate", plan=args.plan)
        expect_usage("g729-bridge-only", (0, 0, 0, 0))
        negotiate(7, peer="alternate", plan=args.plan, video=True)
        expect_usage("mixed-sdp-forwarded", (1, 1, 1, 1))
        check_zero_address_hold(args.plan)
        check_global_dtmf_plan(args.plan)
    finally:
        if CALL in request("list")["calls"]:
            deleted = exchange({"command": "delete", "call-id": CALL, "delete delay": 0})
            if deleted.get("result") != "ok" or request("list")["calls"]:
                raise RuntimeError(f"failed to clean up codec usage session: {deleted}")


if __name__ == "__main__":
    main()
