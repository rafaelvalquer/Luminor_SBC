"""Verify installed codec usage through NG in an isolated namespace."""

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


def negotiate(version, *, disabled=(), held=False, peer="callee", new_branch=None):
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
        reply = exchange(command)
        if reply.get("result") != "ok":
            raise RuntimeError(f"NG {command['command']} rejected version {version}: {reply}")


def expect_usage(stage, values):
    expected = dict(zip(CLASSES, values))
    for fields in ({}, {"from-tag": "caller"}, {"from-tag": "unknown"}):
        response = exchange({"command": "query", "call-id": CALL, "codec-usage": 1, **fields})
        if response.get("result") != "ok" or response.get("codec-usage") != expected:
            raise RuntimeError(f"{stage}: expected {expected}, got {response.get('codec-usage')}")
        if fields.get("from-tag") == "unknown" and response["tags"]:
            raise RuntimeError("expected filtered tag statistics to be empty")
    print(json.dumps({"case": stage, "codec-usage": expected}))


def relay_ports(response, tag):
    return {stream["local port"] for media in response.get("tags", {}).get(tag, {}).get("medias", ())
            for stream in media["streams"] if "local port" in stream and "RTP" in stream["flags"]}


def main():
    if (os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino
            or len(subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()) != 1
            or subprocess.check_output(["ip", "route", "show", "default"], text=True).strip()):
        raise SystemExit("Use an isolated loopback-only network namespace")
    if request("list")["calls"]:
        raise RuntimeError("the codec usage fixture requires an empty relay")

    try:
        negotiate(1)
        query = {"command": "query", "call-id": CALL}
        if "codec-usage" in exchange(query) or "codec-usage" in exchange({**query, "codec-usage": 0}):
            raise RuntimeError("codec usage must be opt-in")
        expect_usage("bidirectional-before-rtp", (1, 1, 1, 1))
        negotiate(2, disabled=(0,))
        expect_usage("disabled-first-section", (0, 1, 0, 1))
        negotiate(3, disabled=(0,), held=True)
        expect_usage("one-way-second-section", (0, 1, 0, 0))
        negotiate(4)
        expect_usage("resumed", (1, 1, 1, 1))
        negotiate(5, peer="alternate", new_branch="usage-next-branch")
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
        negotiate(6, disabled=(0, 1), peer="alternate")
        expect_usage("g729-bridge-only", (0, 0, 0, 0))
    finally:
        if CALL in request("list")["calls"]:
            deleted = exchange({"command": "delete", "call-id": CALL, "delete delay": 0})
            if deleted.get("result") != "ok" or request("list")["calls"]:
                raise RuntimeError(f"failed to clean up codec usage session: {deleted}")


if __name__ == "__main__":
    main()
