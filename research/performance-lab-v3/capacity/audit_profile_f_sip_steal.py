"""Relate archived SIP INVITE-to-200 times to the Hostinger CPU intervals."""

import argparse
from bisect import bisect_right
from collections import defaultdict
from hashlib import file_digest
import json
from pathlib import Path
from statistics import correlation, mean
import subprocess


SBC = "192.168.57.20"
CLASSES = {"192.168.57.10": "bridge", "192.168.57.11": "transcode"}
FIELDS = (
    "frame.time_epoch", "ip.src", "ip.dst", "sip.Call-ID",
    "sip.CSeq.seq", "sip.Method", "sip.Status-Code",
)
FILTER = 'sip.CSeq.method == "INVITE" && (sip.Method == "INVITE" || sip.Status-Code == 200)'


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def sip_samples(path):
    command = ["tshark", "-n", "-r", str(path), "-Y", FILTER, "-T", "fields"]
    for field in FIELDS:
        command.extend(("-e", field))
    invites = {}
    received = set()
    samples = defaultdict(list)
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True, encoding="utf-8") as tshark:
        for line in tshark.stdout:
            stamp, source, destination, call, sequence, method, _ = line.rstrip("\n").split("\t")
            if method == "INVITE" and destination == SBC and source in CLASSES:
                invites.setdefault((call, sequence, source), float(stamp))
            if not method and source == SBC and destination in CLASSES:
                key = (call, sequence, destination)
                if key not in invites:
                    raise ValueError("Resposta SIP sem INVITE capturado")
                if key not in received:
                    start = invites[key]
                    elapsed = (float(stamp) - start) * 1000
                    if elapsed < 0:
                        raise ValueError("Tempo SIP negativo")
                    samples[CLASSES[destination]].append((start, elapsed))
                    received.add(key)
        if tshark.wait():
            raise RuntimeError("tshark falhou durante a leitura do PCAP")
    if set(invites) != received:
        raise ValueError("INVITE capturado sem resposta 200")
    return samples


def intervals(path, anchor, end):
    snapshots = defaultdict(dict)
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            stamp, cpu, *ticks = line.split()
            if cpu in ("cpu0", "cpu1", "cpu2"):
                snapshots[float(stamp)][cpu] = tuple(map(int, ticks[:8]))
    stamps = sorted(snapshots)
    result = []
    for left, right in zip(stamps, stamps[1:]):
        if left < anchor or right > end:
            continue
        delta = {}
        for cpu in ("cpu0", "cpu1", "cpu2"):
            ticks = [b - a for a, b in zip(snapshots[left][cpu], snapshots[right][cpu], strict=True)]
            if min(ticks) < 0 or not sum(ticks):
                raise ValueError("Contadores /proc/stat invalidos")
            delta[cpu] = [100 * tick / sum(ticks) for tick in ticks]
        result.append({"start_epoch": left, "end_epoch": right,
                       "sbc_steal_pct": mean(delta[cpu][7] for cpu in ("cpu0", "cpu1")),
                       "postgres_iowait_pct": delta["cpu2"][4]})
    return result


def p99(values):
    sorted_values = sorted(values)
    rank = 0.99 * (len(sorted_values) - 1)
    low = int(rank)
    high = min(low + 1, len(sorted_values) - 1)
    return round(sorted_values[low] + (rank - low) * (sorted_values[high] - sorted_values[low]), 3)


def analyze(samples, windows, expected):
    starts = [window["start_epoch"] for window in windows]
    if len(windows) < 2:
        raise ValueError("Cobertura insuficiente de CPU")
    coverage = {}
    for label in CLASSES.values():
        rows = samples[label]
        full = p99([delay for _, delay in rows])
        if len(rows) != expected[label]["samples"] or abs(full - expected[label]["p99_ms"]) > 0.010:
            raise ValueError(f"Estatistica historica nao reproduzida: {label} {len(rows)} {full}")
        bins = [[] for _ in windows]
        for start, delay in rows:
            index = bisect_right(starts, start) - 1
            if index >= 0 and start < windows[index]["end_epoch"]:
                bins[index].append(delay)
        for window, values in zip(windows, bins, strict=True):
            window[label] = {"samples": len(values), "sip_p99_ms": p99(values)}
        coverage[label] = {"capture_samples": len(rows), "matched_samples": sum(map(len, bins)),
                           "capture_sip_p99_ms": full}
    steal = [window["sbc_steal_pct"] for window in windows]
    bridge = [window["bridge"]["sip_p99_ms"] for window in windows]
    transcode = [window["transcode"]["sip_p99_ms"] for window in windows]
    return {
        "coverage": coverage,
        "pearson": {
            "sbc_steal_vs_bridge_sip_p99": round(correlation(steal, bridge), 3),
            "sbc_steal_vs_transcode_sip_p99": round(correlation(steal, transcode), 3),
            "bridge_vs_transcode_sip_p99": round(correlation(bridge, transcode), 3),
        },
        "windows": windows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("pcap", "cpu_tsv", "cpu_window", "historical_audit"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    expected = json.loads(args.historical_audit.read_bytes())
    checksum = digest(args.pcap)
    if checksum != expected["capture_sha256"]:
        raise SystemExit("SHA-256 do PCAP divergente")
    bounds = json.loads(args.cpu_window.read_bytes())
    windows = intervals(args.cpu_tsv, bounds["anchor_epoch"], bounds["configured_end_epoch"])
    result = analyze(sip_samples(args.pcap), windows, expected["sip_establishment"])
    result["capture_sha256"] = checksum
    result["cpu_tsv_sha256"] = digest(args.cpu_tsv)
    result["cpu_window_sha256"] = digest(args.cpu_window)
    result["historical_audit_sha256"] = digest(args.historical_audit)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
