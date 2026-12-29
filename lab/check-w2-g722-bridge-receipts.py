"""Verify the NG wire contract of the G.722 bridge in the isolated SIP lab."""

import argparse
import json
from pathlib import Path
from runpy import run_path


def verify(evidence, blocked):
    wire = run_path(str(Path(__file__).with_name("check-p7-media-call-correlation.py")))
    assert "0 packets dropped by kernel" in (evidence / "tcpdump.log").read_text().splitlines()
    pcap = evidence / "wire.pcap"
    exchanges = wire["ng_exchanges"](pcap)
    initial, = [request for _, request, _, _ in exchanges
                if request.get("command") == "offer" and not request.get("codec-defer")
                and "codec-except-G722" in request.get("flags", ())]
    transactions = [exchange for exchange in exchanges
                    if exchange[1].get("call-id") == initial["call-id"]
                    and exchange[1].get("command") in ("offer", "answer", "delete", "codec abort")]
    call = [(request, response) for _, request, _, response in transactions]
    commands = [request["command"] for request, _ in call]
    expected = ["offer", "answer"]
    if not blocked:
        expected += ["offer", "answer", "offer", "answer", "delete"]
    assert commands == expected, commands
    assert all(response["result"] == "ok" for _, response in call)

    if blocked:
        failures = wire["fields"](pcap, f'frame.number > {transactions[1][2]} && '
                                 'sip.CSeq.method == "INVITE" && sip.Status-Code == 503', "frame.number")
        assert len(failures) == 1, failures
        return {"commands": commands, "local_503_frame": int(failures[0][0])}

    orientations = []
    generation = call[1][0]["codec-transaction"]
    for index in (2, 4):
        (prepare, prepared), (commit, committed) = call[index:index + 2]
        assert prepare["codec-defer"] == 1 and prepare["codec-project-negotiated"] == 2
        assert prepare["codec-transaction"] == commit["codec-transaction"]
        assert prepare["codec-transaction"] > generation
        generation = prepare["codec-transaction"]
        assert "codec-project-negotiated" not in commit
        assert (prepared["codec-phase"], committed["codec-phase"]) == ("prepared", "committed")
        tags = prepare["from-tag"], prepare["to-tag"]
        assert (commit["from-tag"], commit["to-tag"]) == tags
        orientations.append(tags)
        for response in (prepared, committed):
            media, = [line.split()[2:] for line in response["sdp"].splitlines() if line.startswith("m=audio ")]
            assert media == ["RTP/AVP", "9"], media
    assert orientations[0] == orientations[1][::-1] and orientations[0][0] != orientations[0][1]
    assert "codec-project-negotiated" not in call[-1][0]
    return {"commands": commands, "projection": 2, "prepared": 2, "committed": 2, "deleted": 1}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--blocked", action="store_true", help="verify the original refusal")
    args = parser.parse_args()
    print(json.dumps(verify(args.evidence, args.blocked), indent=2))
