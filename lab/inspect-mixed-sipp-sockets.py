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
OPERATIONS = r"socket|bind|getsockname|connect|close|shutdown|sendto|recvfrom|sendmsg|recvmsg"
TRACE = re.compile(rf"^(\d+\.\d+)\s+({OPERATIONS})\((.*)\)\s+=\s+(.+)$")
UNFINISHED = re.compile(rf"^(\d+\.\d+)\s+({OPERATIONS})\(.*<unfinished \.\.\.>\s*$")
RESUMED = re.compile(rf"^\d+\.\d+\s+<\.\.\. ({OPERATIONS}) resumed>(.*)$")
SOCKADDR = re.compile(r'sin_port=htons\((\d+)\), sin_addr=inet_addr\("([^"]+)"\)')
FD_INODE = re.compile(r"\d+<UDP:\[(\d+)\]>")


PROBE_ERROR = re.compile(
    r"SIPP_UDP_ERROR epoch=(?P<epoch>\d+\.\d+) pid=(?P<pid>\d+) tid=(?P<tid>\d+) "
    r"op=(?P<operation>send|connect) fd=(?P<fd>-?\d+) errno=(?P<errno>\d+) "
    r"local=(?P<local>\S+) peer=(?P<peer>\S+)"
)


PROBE_LIFETIME = re.compile(
    r"SIPP_UDP_LIFETIME epoch=(?P<epoch>\d+\.\d+) end=(?P<end>\d+\.\d+) "
    r"pid=(?P<pid>\d+) tid=(?P<tid>\d+) op=(?P<operation>bind|connect|close) "
    r"fd=(?P<fd>\d+) cookie=(?P<cookie>\d+) local=(?P<local>\S+) peer=(?P<peer>\S+) "
    r"result=(?P<result>-?\d+) errno=(?P<errno>\d+)"
)


def gap_window(gap):
    # Binding precedes the SDP datagram; allow for scheduler delay before it reaches the capture.
    return Decimal(gap["sdp_epoch"]) - 5, Decimal(gap.get("bye-200_epoch", gap["sdp_epoch"])) + 1


def read_probe_events(path, gap, prefix, pattern, end):
    if not path.is_file():
        return []
    begin, _ = gap_window(gap)
    address = f'{gap["endpoint"]}:{gap["port"]}'
    events = []
    with path.open() as log:
        for line in log:
            if not line.startswith(prefix):
                continue
            match = pattern.fullmatch(line.rstrip())
            if not match:
                raise ValueError(f"invalid UDP probe event in {path}")
            event = match.groupdict()
            if event["local"] == address and begin <= Decimal(event["epoch"]) <= end:
                events.append(event)
    return sorted(events, key=lambda event: Decimal(event["epoch"]))


def probe_errors(path, gap):
    end = Decimal(gap.get("bye_epoch", gap.get("bye-200_epoch", gap["sdp_epoch"])))
    return read_probe_events(path, gap, "SIPP_UDP_ERROR ", PROBE_ERROR, end)


def probe_lifetime(path, gap):
    _, end = gap_window(gap)
    events = read_probe_events(path, gap, "SIPP_UDP_LIFETIME ", PROBE_LIFETIME, end)
    if any(Decimal(event["end"]) < Decimal(event["epoch"]) for event in events):
        raise ValueError(f"UDP lifetime event ends before it starts in {path}")
    return events


def trace_rows(path):
    pending = None
    with path.open() as stream:
        for line_no, line in enumerate(stream, start=1):
            unfinished = UNFINISHED.match(line)
            if unfinished:
                pending = line_no, unfinished[2], line.split("<unfinished ...>", 1)[0].rstrip()
                continue
            resumed = RESUMED.match(line)
            if resumed:
                if pending is None or pending[1] != resumed[1]:
                    continue
                line_no, _, prefix = pending
                pending = None
                line = prefix + resumed[2]
            match = TRACE.match(line)
            if match:
                yield line_no, *match.groups()


def socket_trace(paths, gap):
    endpoint = gap["endpoint"]
    port = gap["port"]
    annotation = re.compile(rf"<UDP:\[{re.escape(endpoint)}:{port}(?:\]|->)")
    begin, end = gap_window(gap)
    rows = []
    inodes = set()
    for path in paths:
        for line_no, epoch, operation, args, result in trace_rows(path):
            if not begin <= Decimal(epoch) <= end:
                continue
            sockaddr = SOCKADDR.search(args)
            inode = FD_INODE.search(args)
            matches_bind = operation == "bind" and sockaddr and (sockaddr[2], int(sockaddr[1])) == (endpoint, port)
            if matches_bind and inode and result == "0":
                inodes.add(inode[1])
            rows.append((epoch, operation, args, result, path.name, line_no, matches_bind))

    events = []
    for epoch, operation, args, result, name, line_no, matches_bind in sorted(rows):
        created = FD_INODE.match(result) if operation == "socket" else None
        inode = FD_INODE.match(args)
        if not (matches_bind or annotation.search(args)
                or (created and created[1] in inodes) or (inode and inode[1] in inodes)):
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
    generator_report = args.generator / "summary.json"
    if generator_report.is_file():
        reference = json.loads(generator_report.read_text())
        if reference["pcap_sha256"] != report["pcap_sha256"]:
            raise ValueError("generator summary and RTP gap analysis name different captures")

    def correlate(flows):
        result = []
        for flow in flows:
            scenario, leg = ENDPOINT_LEGS[flow["endpoint"]]
            evidence = args.generator / scenario
            paths = sorted(evidence.glob(f"socket-trace-{leg}.*"))
            log = evidence / f"{leg}.log"
            result.append({**flow, "scenario": scenario, "leg": leg,
                           "trace_files": len(paths), "socket_events": socket_trace(paths, flow),
                           "udp_probe_errors": probe_errors(log, flow), "udp_lifetime": probe_lifetime(log, flow)})
        return result

    missing = [gap for gap in report["zero_direction_flows"] if gap["sent_rtp"] == 0]
    print(json.dumps({"pcap_sha256": report["pcap_sha256"], "missing_generator_tx": correlate(missing),
                      "sample_complete_flows": correlate(report["sample_complete_flows"])}, indent=2))


if __name__ == "__main__":
    main()
