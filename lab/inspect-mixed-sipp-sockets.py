"""Find SIPp socket calls associated with missing RTP in a mixed lab trace."""

import argparse
from decimal import Decimal
import json
from pathlib import Path
import re


ENDPOINT_LEGS = {
    "192.168.57.10": ("bridge", "uac"),
    "192.168.57.30": ("bridge", "uas"),
    "192.168.57.11": ("transcode", "uac"),
    "192.168.57.31": ("transcode", "uas"),
}
TRACE = re.compile(r"^(\d+\.\d+)\s+(socket|bind|getsockname|connect|close|shutdown)\((.*)\)\s+=\s+(.+)$")
SOCKADDR = re.compile(r'sin_port=htons\((\d+)\), sin_addr=inet_addr\("([^"]+)"\)')
FD_INODE = re.compile(r"\d+<UDP:\[(\d+)\]>")


def socket_trace(paths, gap):
    endpoint = gap["endpoint"]
    port = gap["port"]
    annotation = re.compile(rf"<UDP:\[{re.escape(endpoint)}:{port}(?:\]|->)")
    # Binding precedes the SDP datagram; allow for scheduler delay before it
    # reaches the capture. Only one call advertises the endpoint/port pair.
    begin = Decimal(gap["sdp_epoch"]) - 5
    end = Decimal(gap.get("bye-200_epoch", gap["sdp_epoch"])) + 1
    rows = []
    inodes = set()
    for path in paths:
        with path.open() as stream:
            for line_no, line in enumerate(stream, start=1):
                match = TRACE.match(line)
                if not match:
                    continue
                epoch, operation, args, result = match.groups()
                if not begin <= Decimal(epoch) <= end:
                    continue
                sockaddr = SOCKADDR.search(args)
                inode = FD_INODE.search(args)
                matches_bind = operation == "bind" and sockaddr and (sockaddr[2], int(sockaddr[1])) == (endpoint, port)
                if matches_bind and inode:
                    inodes.add(inode[1])
                rows.append((epoch, operation, args, result, path.name, line_no, matches_bind))

    events = []
    for epoch, operation, args, result, name, line_no, matches_bind in sorted(rows):
        created = FD_INODE.match(result) if operation == "socket" else None
        if not (matches_bind or annotation.search(args) or (created and created[1] in inodes)):
            continue
        events.append({"epoch": epoch, "syscall": operation, "args": args, "result": result,
                       "trace": name, "line": line_no})
    return events


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gaps", type=Path)
    parser.add_argument("generator", type=Path)
    args = parser.parse_args()
    report = json.loads(args.gaps.read_text())

    def correlate(flows):
        result = []
        for flow in flows:
            scenario, leg = ENDPOINT_LEGS[flow["endpoint"]]
            paths = sorted((args.generator / scenario).glob(f"socket-trace-{leg}.*"))
            result.append({**flow, "scenario": scenario, "leg": leg,
                           "trace_files": len(paths), "socket_events": socket_trace(paths, flow)})
        return result

    missing = [gap for gap in report["zero_direction_flows"] if gap["sent_rtp"] == 0]
    print(json.dumps({"pcap_sha256": report["pcap_sha256"], "missing_generator_tx": correlate(missing),
                      "sample_complete_flows": correlate(report["sample_complete_flows"])}, indent=2))


if __name__ == "__main__":
    main()
