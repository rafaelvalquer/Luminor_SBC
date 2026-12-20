"""Operational packet capture in the private native SBC workload."""

from binascii import unhexlify
from collections import Counter
from dataclasses import dataclass
from hashlib import file_digest, sha256
import os
import re
from pathlib import Path
import signal
import subprocess
import time


FILE_MIB = 128
MAX_FILE_MIB = 1024
SIP_FILTER = "udp port 5060"
MEDIA_FILTER = "udp and (port 5060 or portrange 20000-23999)"
PROFILES = {"sip": SIP_FILTER, "sip-media": MEDIA_FILTER}
FIELDS = ("ip.src", "udp.srcport", "ip.dst", "udp.dstport", "udp.payload", "frame.time_epoch")
BYE_RESPONSE = re.compile(rb"(?mi)^CSeq:[ \t]+[0-9]+[ \t]+BYE\r?$")


@dataclass
class PacketSummary:
    packets: Counter
    kinds: Counter
    records: int = 0
    last_ns: int = 0
    late_sip: int = 0


def packet_set(path, mode, reference=None):
    deadline = "150s" if path.stat().st_size > 256 * 1024**2 else "90s"
    command = ["timeout", "--kill-after=2s", deadline, "tshark", "-n", "-r", str(path), "-Y", "udp",
               "-T", "fields", "-E", "occurrence=f"]
    command.extend(arg for name in FIELDS for arg in ("-e", name))
    sample = PacketSummary(Counter(), Counter())
    with subprocess.Popen(command, stdout=subprocess.PIPE) as child:
        try:
            for line in child.stdout:
                sample.records += 1
                packet, timestamp = line.rstrip(b"\n").rsplit(b"\t", 1)
                seconds, _, fraction = timestamp.partition(b".")
                stamp = int(seconds) * 10**9 + int(fraction.ljust(9, b"0"))
                sample.last_ns = max(sample.last_ns, stamp)
                address, source, target, destination, payload = packet.split(b"\t")
                if not address or not target:
                    raise RuntimeError("unexpected UDP packet in the IPv4 lab capture")
                first, second = int(source), int(destination)
                if 5060 in (first, second):
                    kind = "sip"
                elif mode == "sip-media" and (20000 <= first <= 23999 or 20000 <= second <= 23999):
                    kind = "media"
                else:
                    continue
                if not payload:
                    raise RuntimeError("selected packet is missing its UDP payload")
                try:
                    decoded = unhexlify(payload)
                except ValueError as error:
                    raise RuntimeError("selected packet has an invalid UDP payload") from error
                key = sha256(packet).digest()
                if reference is None:
                    sample.packets[key] += 1
                elif (remaining := reference.packets[key]) > 0:
                    if remaining == 1:
                        del reference.packets[key]
                    else:
                        reference.packets[key] = remaining - 1
                else:
                    late_dialog = decoded.startswith(b"BYE ") or (
                        decoded.startswith(b"SIP/2.0 200 ") and BYE_RESPONSE.search(decoded))
                    if kind != "sip" or stamp <= reference.last_ns or not late_dialog:
                        raise RuntimeError("extra operational packet within the comparison scope")
                    sample.late_sip += 1
                sample.kinds[kind] += 1
        except BaseException:
            child.kill()
            raise
        if child.wait(timeout=5) != 0:
            raise RuntimeError("could not read the operational capture")
    return sample


def compare_captures(operational, qualification, mode):
    reference = packet_set(qualification, mode)
    sample = packet_set(operational, mode, reference)
    if (reference.packets or sum(sample.kinds.values()) != sample.records
            or not sample.kinds["sip"] or (mode == "sip-media") != bool(sample.kinds["media"])):
        raise RuntimeError("operational capture differs from qualification capture or requested scope")
    return {"sip_packets": sample.kinds["sip"], "media_packets": sample.kinds["media"],
            "post_qualification_bye_packets": sample.late_sip, "qualification_packet_multiset_matches": True}


def capture_limit_mib(requested):
    if requested is None:
        return FILE_MIB
    if isinstance(requested, str) and re.fullmatch(r"[1-9][0-9]{2,3}", requested):
        requested = int(requested)
    if type(requested) is not int or not FILE_MIB <= requested <= MAX_FILE_MIB:
        raise ValueError(f"operational PCAP quota must be {FILE_MIB}–{MAX_FILE_MIB} MiB")
    return requested


class OperationalCapture:
    def __init__(self, directory, link, mode, *, file_mib=None):
        self.mode = mode
        self.file_limit = capture_limit_mib(file_mib) * 1024**2
        self.filter = PROFILES[mode]
        self.path = directory / "operational.pcap"
        self.log = directory / "operational-capture.log"
        self.command = ["prlimit", f"--fsize={self.file_limit}:{self.file_limit}", "--",
                        "tcpdump", "-B", "4096", "-p", "-ni", link, "-w", str(self.path), self.filter]
        self.process = None

    def __enter__(self):
        with self.log.open("xb") as stream:
            self.process = subprocess.Popen(self.command, stdout=stream, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and self.process.poll() is None:
                if "listening on" in self.log.read_text():
                    return self
                time.sleep(.05)
            raise RuntimeError("operational capture did not start")
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGINT)
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=3)
                raise

    def __exit__(self, *_exc):
        self.close()

    def stop_and_sample(self, process_cpu_ticks):
        if self.process.poll() is not None:
            raise RuntimeError("operational capture exited before the end of the workload")
        ticks = process_cpu_ticks(self.process.pid)
        status = Path(f"/proc/{self.process.pid}/status").read_text().splitlines()
        rss, = (int(line.split()[1]) * 1024 for line in status if line.startswith("VmHWM:"))
        self.close()
        log = self.log.read_text().splitlines()
        size = self.path.stat().st_size
        if self.process.returncode != 0 or "0 packets dropped by kernel" not in log or not 24 < size <= self.file_limit:
            raise RuntimeError("operational capture was lost, truncated or did not shut down cleanly")
        return {"mode": self.mode, "filter": self.filter, "file_limit_bytes": self.file_limit, "bytes": size,
                "peak_rss_bytes": rss, "cpu_ticks_before_stop": ticks, "ticks_per_second": os.sysconf("SC_CLK_TCK"),
                "packets_dropped_by_kernel": 0}

    def verify(self, qualification):
        summary = compare_captures(self.path, qualification, self.mode)
        with self.path.open("rb") as capture:
            digest = file_digest(capture, "sha256").hexdigest()
        return {"pcap_sha256": digest, **summary}
