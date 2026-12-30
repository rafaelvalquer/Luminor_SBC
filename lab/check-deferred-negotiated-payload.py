"""Exercise fixed-codec SDP projection against an isolated RTPengine NG listener."""

import argparse
import json
from uuid import uuid4

from rtpengine_ng import exchange


PROJECT = "codec-project-negotiated"
ANNEXB = "a=fmtp:18 annexb=no"
PAYLOADS = {0: "PCMU/8000", 8: "PCMA/8000", 18: "G729/8000", 101: "telephone-event/8000"}


def sdp(side, payloads, version, *, extras=(), explicit_annexb=True):
    address, port = ("127.0.0.2", 30020) if side == "a" else ("127.0.0.3", 30040)
    media = " ".join(map(str, payloads))
    lines = ["v=0", f"o=- 1 {version} IN IP4 {address}", "s=-", f"c=IN IP4 {address}", "t=0 0",
             f"m=audio {port} RTP/AVP {media}"]
    lines.extend(f"a=rtpmap:{pt} {PAYLOADS[pt]}" for pt in payloads)
    if 18 in payloads and explicit_annexb:
        lines.append(ANNEXB)
    return "\r\n".join([*lines, *extras, "a=sendrecv", ""])


def check_payload(reply, phase, pt):
    assert reply["result"] == "ok" and reply.get("codec-phase") == phase, reply
    media, = [line.split()[3:] for line in reply["sdp"].splitlines() if line.startswith("m=audio ")]
    assert media == [str(pt)], reply
    for attr in ("a=rtpmap:", "a=fmtp:", "a=rtcp-fb:"):
        for line in reply["sdp"].splitlines():
            if line.startswith(attr):
                assert line[len(attr):].split()[0] in {str(pt), "*"}, line


def media_identity(reply):
    assert reply["result"] == "ok", reply
    return {
        tag: [(stream["local port"], stream.get("endpoint")) for media in entry["medias"]
              for stream in media["streams"]]
        for tag, entry in reply["tags"].items()
    }


def check_call(port, law, first, *, mixed_initial, reject_unparsed=False, explicit_annexb=True,
               session_name=None):
    call_id = f"projection-{uuid4().hex}"
    tags = ("a", "b")
    initial = {"a": [101, 18, law] if mixed_initial else [law],
               "b": [0 if law == 8 else 8, 18] if mixed_initial else [18]}
    pt = {"a": law, "b": 18}
    codecs = {side: PAYLOADS[number].split("/")[0] for side, number in pt.items()}
    extras = {"a": ["a=fmtp:101 0-16"] if mixed_initial else [], "b": []}
    if reject_unparsed:
        extras["a"].append("a=rtpmap:111")

    def body(side, payloads, version):
        return sdp(side, payloads, version, extras=extras[side], explicit_annexb=explicit_annexb)

    def ng(command, side=first, **options):
        return exchange({"command": command, "call-id": call_id, "from-tag": side,
                         "to-tag": tags[side == "a"], **options}, port=port)

    def control(command, **options):
        return exchange({"command": command, "call-id": call_id, **options}, port=port)

    def offer(body, generation, **options):
        return ng("offer", **{"codec-transaction": generation, "codec-defer": 1,
                              "replace": ["origin"], "sdp": body, **options})

    try:
        for side, command in zip(tags, ("offer", "answer"), strict=True):
            other = tags[side == "a"]
            codec = {"strip": ["full"], "except": [codecs[side]], "mask": [codecs[side]],
                     "transcode": [codecs[other]]}
            established = ng(command, "a", **{
                "codec-transaction": 1, "codec-final": int(side == "b"), "replace": ["origin-full"],
                "codec": codec, "flags": ["strict-payloads"], "sdp": body(side, initial[side], 1),
            })
            assert established["result"] == "ok" and established["strict-payloads"] == 1, established
        second = tags[first == "a"]
        mixed = [pt[first], 101] if first == "a" else [pt[first], 0 if law == 8 else 8]
        proposed = body(first, mixed, 2)
        settled = body(second, initial[second], 2)
        if session_name is not None:
            name_line = f"s={session_name}\r\n"
            proposed = proposed.replace("s=-\r\n", name_line)
            settled = settled.replace("s=-\r\n", "s=Updated answer name\r\n")
        original = control("query", **{"codec-usage": 1, "codec-reservation": 1})
        assert original["result"] == "ok" and sum(original["codec-usage"].values()) == 2, original
        sockets = media_identity(original)
        assert offer(proposed, 2)["result"] == "error"
        for invalid in ("1", 0, 2):
            assert offer(proposed, 2, **{PROJECT: invalid})["result"] == "error"
        if reject_unparsed:
            assert offer(proposed, 2, **{PROJECT: 1})["result"] == "error"
            return {"unparsed_attribute_refused": True}

        wrong_port = proposed.replace("m=audio 30020", "m=audio 30120").replace("m=audio 30040", "m=audio 30140")
        malformed = proposed.replace(f"a=rtpmap:{pt[first]} ", f"a=rtpmap:{pt[first]}junk ")
        altered_other_attribute = proposed.replace("a=sendrecv", "a=rtcp:31000\r\na=sendrecv")
        wrong_fmtp = proposed.replace("a=sendrecv", f"a=fmtp:{pt[first]} changed=1\r\na=sendrecv")
        for rejected in (wrong_port, malformed, altered_other_attribute, wrong_fmtp):
            assert offer(rejected, 2, **{PROJECT: 1})["result"] == "error", rejected
        if session_name is not None:
            rejected_names = (
                proposed.replace(name_line, "s=\r\n"),
                proposed.replace(name_line, ""),
                proposed.replace(name_line, name_line + "s=Duplicate\r\n"),
                proposed.replace(name_line, "").replace("a=sendrecv", name_line + "a=sendrecv"),
                proposed.replace(name_line, "s=Embedded\rbreak\r\n"),
                proposed.replace("o=- 1 2 IN", "o=- 2 2 IN"),
                proposed.replace("o=- 1 2 IN", "o=- 1 1 IN"),
                proposed.replace("c=IN IP4 127.0.0.", "c=IN IP4 127.0.1."),
                proposed.replace("a=sendrecv", "a=ptime:40\r\na=sendrecv"),
            )
            for rejected in rejected_names:
                assert offer(rejected, 2, **{PROJECT: 1})["result"] == "error", rejected

        prepared = offer(proposed, 2, **{PROJECT: 1})
        check_payload(prepared, "prepared", pt[second])
        assert media_identity(control("query")) == sockets
        assert offer(proposed, 2, **{PROJECT: 1}) == prepared
        if session_name is not None:
            assert name_line in prepared["sdp"]
            renamed_replay = proposed.replace(name_line, "s=Different replay name\r\n")
            assert offer(renamed_replay, 2, **{PROJECT: 1})["result"] == "error"
        assert offer(proposed, 2)["result"] == "error"
        assert ng("codec abort", **{"codec-transaction": 2})["codec-phase"] == "aborted"
        assert media_identity(control("query")) == sockets
        assert offer(proposed, 2, **{PROJECT: 1})["result"] == "error"

        check_payload(offer(proposed, 3, **{PROJECT: 1}), "prepared", pt[second])
        answer = {"codec-transaction": 3, "codec-final": 1, "replace": ["origin"], "sdp": settled}
        assert ng("answer", **answer, **{PROJECT: 1})["result"] == "error"
        committed = ng("answer", **answer)
        check_payload(committed, "committed", pt[first])
        if session_name is not None:
            assert "s=Updated answer name\r\n" in committed["sdp"]
        assert ng("answer", **answer) == committed
        current = control("query", **{"codec-usage": 1, "codec-reservation": 1})
        assert media_identity(current) == sockets
        for field in ("codec-usage", "codec-reservation"):
            assert current[field] == original[field], (field, original[field], current[field])
        return {"law": codecs["a"], "offerer": first, "mixed_initial": mixed_initial,
                "explicit_annexb": explicit_annexb,
                "offer": pt[second], "answer": pt[first], "abort": "aborted",
                "commit": "committed", "quota_unchanged": True,
                "session_name_changed": session_name is not None}
    finally:
        deleted = ng("delete", **{"delete delay": 0})
        assert deleted["result"] == "ok", deleted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--session-name-change", action="store_true",
                        help="also exercise session-name changes on patched relays")
    args = parser.parse_args()
    results = [check_call(args.port, law, side, mixed_initial=mixed, explicit_annexb=annexb)
               for law in (8, 0) for side in ("a", "b") for mixed in (False, True)
               for annexb in (True, False)]
    results.append(check_call(args.port, 8, "a", mixed_initial=True, reject_unparsed=True))
    if args.session_name_change:
        results.extend(check_call(args.port, law, side, mixed_initial=True, session_name=name)
                       for law in (8, 0) for side in ("a", "b") for name in ("Updated offer name", " "))
    remaining = exchange({"command": "list", "limit": 64}, port=args.port)
    assert remaining["result"] == "ok" and not remaining["calls"], remaining
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
