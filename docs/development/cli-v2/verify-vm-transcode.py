"""Verify direction, counters and payloads for the VM's single mixed-codec call."""

import json
import re
import subprocess
import sys
from pathlib import Path


def fields(capture, filters, names, port=None):
    args = ["tshark", "-n", "-r", capture, "-Y", filters, "-T", "fields"]
    if port is not None:
        args += ["-d", f"udp.port=={port},rtp"]
    for name in names:
        args += ["-e", name]
    return subprocess.check_output(args, text=True).splitlines()


def check_capture(capture):
    legs = (
        ('ip.src == 192.168.56.10 && ip.dst == 192.168.56.20 && sip.Method == "INVITE"', "8", "18"),
        ('ip.src == 192.168.56.20 && ip.dst == 192.168.56.10 && sip.Status-Code == 200', "8", "18"),
        ('ip.src == 192.168.56.20 && ip.dst == 192.168.56.30 && sip.Method == "INVITE"', "18", "8"),
        ('ip.src == 192.168.56.30 && ip.dst == 192.168.56.20 && sip.Status-Code == 200', "18", "8"),
    )
    for direction, expected, forbidden in legs:
        formats = fields(capture, direction + " && sdp", ["sdp.media.format"])
        assert formats, direction
        for value in formats:
            payloads = set(re.split(r"[, ]+", value.strip()))
            assert expected in payloads and forbidden not in payloads, (direction, payloads)

    for endpoint, port, payload, size, output in (
        ("192.168.56.10", 21000, 8, 160, None),
        ("192.168.56.30", 22000, 18, 20, Path("received-uas.g729")),
    ):
        filters = (f"ip.src == 192.168.56.20 && ip.dst == {endpoint} && udp.dstport == {port}"
                   f" && rtp.p_type == {payload}")
        rows = [row.split("\t") for row in fields(capture, filters, [
            "rtp.ssrc", "rtp.seq", "rtp.timestamp", "rtp.payload"
        ], port=port)]
        assert len(rows) == 200, (endpoint, len(rows))
        first_ssrc, first_seq, first_ts, _ = rows[0]
        frames = bytearray()
        for index, (ssrc, seq, ts, raw) in enumerate(rows):
            payload_bytes = bytes.fromhex(raw.replace(":", ""))
            assert ssrc == first_ssrc and int(seq) == (int(first_seq) + index) % (2**16)
            assert int(ts) == (int(first_ts) + index * 160) % (2**32)
            assert len(payload_bytes) == size, (endpoint, index, len(payload_bytes))
            frames.extend(payload_bytes)
        if output is not None:
            output.write_bytes(frames)
    print("PASS SDP/RTP: PT8 na perna PCMA, PT18 na G.729 e 200 pacotes íntegros por destino")


def check_statistics(stage, path):
    sample = json.loads(Path(path).read_text())["media"]
    chains = sample["runtime"]["transcoding_chains"]
    if stage == "initial":
        assert chains == [] and sample["statistics"]["sessions"] == 0, sample
        return

    directions = {("PCMA/8000", "G729/8000"): 160, ("G729/8000", "PCMA/8000"): 20}
    observed = set()
    for row in chains:
        source = row["source"].removesuffix("/1") if row["source"].count("/") == 2 else row["source"]
        dest = row["destination"].removesuffix("/1") if row["destination"].count("/") == 2 else row["destination"]
        direction = (source, dest)
        assert direction in directions and direction not in observed, row
        observed.add(direction)
        packets = row["input_packets"]
        if stage == "active":
            # The engine can sample the separate atomics between packet and PCM updates.
            assert row["active_contexts"] == 1 and 0 < packets <= 200, row
            assert 0 < row["input_bytes"] <= 200 * directions[direction], row
            assert 0 < row["pcm_samples"] <= 32000, row
        else:
            assert row["active_contexts"] == 0 and packets == 200, row
            assert row["input_bytes"] == packets * directions[direction], row
            assert row["pcm_samples"] == packets * 160, row
    assert observed == set(directions), chains
    assert sample["statistics"]["sessions"] == (1 if stage == "active" else 0), sample
    print(f"PASS NG ({stage}): chains PCMA ↔ G.729 com contadores coerentes")


if __name__ == "__main__":
    mode, filename = sys.argv[1:]
    if mode == "capture":
        check_capture(filename)
    elif mode in {"initial", "active", "final"}:
        check_statistics(mode, filename)
    else:
        raise SystemExit("unknown transcode verification stage")
