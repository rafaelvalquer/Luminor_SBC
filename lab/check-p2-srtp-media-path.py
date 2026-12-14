"""Audit sanitized NG observations before and after a lab SDES re-INVITE."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path


def audit(directory, profile, mode, forwarding, port_policy):
    launch_log = (directory / "engines/rtpengine.log").read_text()
    assert f"RTPengine {mode}:" in launch_log
    if mode == "AUTO" and forwarding == "USERSPACE":
        assert "userspace fallback:" in launch_log
    if forwarding == "KERNEL":
        assert "requesting kernel table" in launch_log
    assert not json.loads((directory / "sessions-after.json").read_text())["calls"]
    assert not (directory / "call/direct-media.txt").read_text().strip()
    assert "0 packets dropped by kernel" in (directory / "call/tcpdump.log").read_text().splitlines()

    report = {}
    for peer, plain_profile in (("uac", "sdes-egress"), ("uas", "sdes-ingress")):
        protocol = "RTP/AVP" if profile == plain_profile else "RTP/SAVP"
        pair = [json.loads((directory / "media-path" / f"{peer}-{phase}.json").read_text())
                for phase in ("before", "after")]
        for stream in pair:
            assert stream["protocol"] == protocol and stream["rtp"], (peer, stream)
            assert stream["packets"] >= 200, (peer, stream)
            if forwarding == "USERSPACE":
                assert stream["forwarding"] == "USERSPACE", (peer, stream)
                assert not stream["kernelized"] and not stream["last_kernel_packet"], (peer, stream)
            else:
                assert stream["forwarding"] in ("KERNEL", "MIXED"), (peer, stream)
                assert stream["kernelized"] and stream["last_kernel_packet"] > 0, (peer, stream)
        ports_changed = pair[0]["endpoint_port"] != pair[1]["endpoint_port"]
        if port_policy != "ignore":
            assert ports_changed == (port_policy == "changed"), (peer, pair)
        report[peer] = pair
    with (directory / "call/call.pcap").open("rb") as capture:
        digest = file_digest(capture, "sha256").hexdigest()
    return {"profile": profile, "mode": mode, "expected_forwarding": forwarding,
            "pcap_sha256": digest, "legs": report}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("profile", choices=("sdes-both", "sdes-ingress", "sdes-egress"))
    parser.add_argument("mode", choices=("USERSPACE", "AUTO", "KERNEL"))
    parser.add_argument("forwarding", choices=("USERSPACE", "KERNEL"))
    parser.add_argument("port_policy", choices=("ignore", "changed", "stable"))
    args = parser.parse_args()
    print(json.dumps(audit(args.directory, args.profile, args.mode, args.forwarding, args.port_policy), indent=2))
