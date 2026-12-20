"""Summarize the native mixed SIP/RTP benchmark without publishing SIP identifiers."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess

from mixed_workload_budget import MAX_CALLS_PER_CLASS, MAX_CAPS_PER_CLASS


SBC = "192.168.57.20"
INGRESS = {"192.168.57.10": "pcma", "192.168.57.11": "pcma_g729"}
CLASS_CODEC = {"bridge": "pcma", "transcode": "pcma_g729"}


def establishment(pcap, expected, media_seconds=0):
    fields = ("frame.time_relative", "ip.src", "ip.dst", "sip.Call-ID", "sip.CSeq.seq", "sip.Method", "sip.Status-Code")
    predicate = 'sip.CSeq.method == "INVITE"'
    if media_seconds:
        predicate += ' || sip.Method == "ACK" || sip.Method == "BYE"'
    command = ["tshark", "-n", "-r", str(pcap), "-Y", predicate,
               "-T", "fields", "-E", "occurrence=f"]
    command.extend(arg for field in fields for arg in ("-e", field))
    rows = subprocess.check_output(command, text=True, timeout=60)
    starts = {codec: {} for codec in INGRESS.values()}
    answers = {codec: {} for codec in INGRESS.values()}
    acknowledgments = {codec: {} for codec in INGRESS.values()}
    byes = {codec: {} for codec in INGRESS.values()}
    for row in rows.splitlines():
        timestamp, source, target, call, cseq, method, status = row.split("\t")
        if call and cseq and source in INGRESS and target == SBC and method == "INVITE":
            starts[INGRESS[source]].setdefault((call, cseq), float(timestamp))
        if media_seconds and call and source in INGRESS and target == SBC:
            if method == "ACK":
                acknowledgments[INGRESS[source]].setdefault((call, cseq), float(timestamp))
            elif method == "BYE":
                byes[INGRESS[source]].setdefault(call, float(timestamp))
        if call and cseq and source == SBC and target in INGRESS and status == "200":
            answers[INGRESS[target]].setdefault((call, cseq), float(timestamp))
    result = {}
    for codec, invites in starts.items():
        replies = answers[codec]
        expected_calls = expected[codec] if isinstance(expected, dict) else expected
        if len(invites) != expected_calls or invites.keys() != replies.keys():
            raise RuntimeError(f"{codec}: INVITE/200 pairs do not match {expected_calls} calls")
        latency = sorted((replies[call] - start) * 1000 for call, start in invites.items())
        if latency[0] < 0:
            raise RuntimeError(f"{codec}: a final response predates its INVITE")
        span = max(invites.values()) - min(invites.values())
        if span <= 0:
            raise RuntimeError(f"{codec}: could not measure the offered INVITE rate")
        result[codec] = {f"p{pct}_ms": round(latency[math.ceil(len(latency) * pct / 100) - 1], 3)
                         for pct in (50, 95, 99)}
        result[codec]["measured_cps"] = round((len(invites) - 1) / span, 3)
        if media_seconds:
            ack = acknowledgments[codec]
            bye = byes[codec]
            if ack.keys() != invites.keys() or bye.keys() != {call for call, _ in invites}:
                raise RuntimeError(f"{codec}: missing ACK or BYE interval")
            durations = [bye[call] - ack[call, cseq] for call, cseq in invites]
            if min(durations) < media_seconds or max(durations) > media_seconds + 5:
                raise RuntimeError(f"{codec}: SIP hold duration differs from the long media workload")
            result[codec].update(min_sip_hold_seconds=round(min(durations), 6),
                                 max_sip_hold_seconds=round(max(durations), 6))
    return result


def verify_class_report(report, expected, index):
    if report.get("calls_by_class") != expected or report["generator"].get("calls_by_class") != expected:
        raise RuntimeError(f"misaligned generator or SBC class totals in block {index}")
    flow = {key: {"offered": count, "answered": count, "deleted": count, "remaining": 0}
            for key, count in expected.items()}
    if report.get("ng_by_class") != flow:
        raise RuntimeError(f"unexpected NG life cycle by class in block {index}")
    if report.get("cdr_milestones_by_class") != {key: count * 5 for key, count in expected.items()}:
        raise RuntimeError(f"unexpected CDR milestone split in block {index}")


def summarize(root, *, diagnostic=False, health_abba=False):
    series_status = int((root / "exit-status").read_text().strip())
    if series_status and not diagnostic:
        raise RuntimeError("native benchmark did not exit successfully")
    if (root / "host.before").read_bytes() != (root / "host.after").read_bytes():
        raise RuntimeError("host network snapshot changed")
    results = []
    reference = None
    lines = (root / "results.tsv").read_text().splitlines()
    if health_abba and len(lines) != 4:
        raise RuntimeError("Health ABBA requires exactly four blocks")
    agent_reference = None
    for index, line in enumerate(lines, start=1):
        mode, generator_status, sbc_status = line.split("\t")
        if mode not in ("individual", "batch"):
            raise RuntimeError(f"unknown EVI mode in block {index}")
        exits = (int(generator_status), int(sbc_status))
        if any(exits) and not diagnostic:
            raise RuntimeError(f"native benchmark block {index} failed")
        case = root / f"{index}-{mode}"
        report = json.loads((case / "result.json").read_text())
        configuration = tuple(report[key] for key in ("seconds_per_class", "calls_per_second_per_class",
                                                        "affinity", "sha256", "postgres_cgroup"))
        if health_abba:
            agent_on = index in (2, 3)
            binaries = dict(report["sha256"])
            agents = {path: digest for path, digest in binaries.items() if Path(path).name == "node-agent"}
            if len(agents) != int(agent_on) or ("health_intelligence" in report) != agent_on or mode != "individual":
                raise RuntimeError(f"unexpected Health ABBA intervention in block {index}")
            if agent_on:
                if agent_reference is not None and agent_reference != agents:
                    raise RuntimeError("Node Agent binary changed between the Health treatment blocks")
                agent_reference = agents
                for path in agents:
                    del binaries[path]
            configuration = (*configuration[:3], binaries, configuration[4])
        sampler = report.get("media_session_sampler", "ng-list-limit-64")
        rates = report.get("caps_by_class")
        media_seconds = report.get("media_seconds", 0)
        if type(media_seconds) is not int or (media_seconds and not 30 <= media_seconds <= 60):
            raise RuntimeError(f"invalid media duration in block {index}")
        if media_seconds and rates is None:
            raise RuntimeError(f"long media is missing class rates in block {index}")
        configuration += (sampler, media_seconds, rates)
        if rates is not None:
            if not isinstance(rates, dict) or set(rates) != set(CLASS_CODEC) or any(
                type(rate) is not int or not 1 <= rate <= MAX_CAPS_PER_CLASS for rate in rates.values()
            ):
                raise RuntimeError(f"invalid class rates in block {index}")
            count_by_class = {key: report["seconds_per_class"] * rate for key, rate in rates.items()}
            if any(not 1 <= count <= MAX_CALLS_PER_CLASS for count in count_by_class.values()):
                raise RuntimeError(f"invalid call budget in block {index}")
            verify_class_report(report, count_by_class, index)
            if media_seconds:
                generated = report["generator"]
                if (max(rates.values()) > 4 or sum(count_by_class.values()) * media_seconds * 200 > 600000
                        or generated.get("media_seconds") != media_seconds
                        or generated.get("rtp_frames_per_call") != media_seconds * 50):
                    raise RuntimeError(f"long media evidence does not match block {index}")
                rtp_by_class = {key: {} for key in count_by_class}
                for scenario, count in count_by_class.items():
                    for leg in ("uac", "uas"):
                        details = generated[scenario][leg]
                        rtp_by_class[scenario][leg] = {"tone_sampled": details.get("tone")}
                        for direction in ("sent", "received"):
                            if (details.get(f"rtp_{direction}_packets") != count * media_seconds * 50
                                    or details.get(f"rtp_{direction}_min_seconds", 0) < media_seconds - .300001
                                    or details.get(f"rtp_{direction}_max_gap_ms", 251) > 250):
                                raise RuntimeError(f"long media RTP differs in block {index} for {scenario}/{leg}")
                            for metric in ("packets", "min_seconds", "max_gap_ms"):
                                key = f"rtp_{direction}_{metric}"
                                rtp_by_class[scenario][leg][key] = details[key]
            calls_per_class = {CLASS_CODEC[key]: count for key, count in count_by_class.items()}
            calls = sum(count_by_class.values())
        else:
            calls_per_class = report["seconds_per_class"] * report["calls_per_second_per_class"]
            calls = 2 * calls_per_class
        if reference is None:
            reference = configuration
        if configuration != reference or report["evi_batch"] != (mode == "batch"):
            raise RuntimeError("benchmark conditions differ across modes")
        if not report["postgres_cgroup"] or report["postgres_cgroup"] == report["cgroup"]:
            raise RuntimeError(f"missing PostgreSQL cgroup isolation in block {index}")
        failures = report["generator"]["failures"]
        if failures and not diagnostic:
            raise RuntimeError(f"generator validation failed in block {index}")
        if report["postgres_delta"] != [5 * calls, calls, calls, 0] or report["media_sessions_remaining"]:
            raise RuntimeError(f"unexpected CDR counts or remaining media in block {index}")
        if (root / "pg.cpus").read_text().strip() != "2" or (case / "generator.cpus").read_text().strip() != "3":
            raise RuntimeError(f"unexpected CPU placement in block {index}")
        pcap = case / "generator/mixed.pcap"
        with pcap.open("rb") as evidence:
            digest = hashlib.file_digest(evidence, "sha256").hexdigest()
        if digest != report["generator"]["pcap_sha256"]:
            raise RuntimeError(f"unexpected PCAP hash in block {index}")
        result = {key: report[key] for key in ("cpu_usage_usec", "cpu_throttled_usec", "peak_memory_bytes",
                                                "peak_sessions", "cdr_events_while_media_active",
                                                "evi_backpressure_reports")}
        if rates is not None:
            with (case / "state/ng.pcap").open("rb") as evidence:
                ng_digest = hashlib.file_digest(evidence, "sha256").hexdigest()
            if (ng_digest != report["ng_pcap_sha256"]
                    or "0 packets dropped by kernel" not in (case / "state/ng-capture.log").read_text().splitlines()):
                raise RuntimeError(f"unexpected NG capture evidence in block {index}")
            result.update({key: report[key] for key in
                           ("calls_by_class", "ng_by_class", "ng_pcap_sha256", "cdr_milestones_by_class")})
        if media_seconds:
            result["rtp_by_class"] = rtp_by_class
        if diagnostic:
            result.update(generator_exit=exits[0], sbc_exit=exits[1], generator_failures=failures)
        sip = establishment(pcap, calls_per_class, media_seconds)
        if media_seconds:
            for traffic_class, codec in CLASS_CODEC.items():
                if abs(sip[codec]["measured_cps"] / rates[traffic_class] - 1) > .1:
                    raise RuntimeError(f"offered CPS missed class target in block {index} for {traffic_class}")
        results.append({"block": index, "evi": mode, "calls": calls, "cdr": calls * 5,
                        "pcap_sha256": digest, "media_session_sampler": sampler,
                        "sip_establishment": sip, **result})
    if not results:
        raise RuntimeError("no native benchmark results")
    summary = {"seconds_per_class": reference[0], "cps_per_class": reference[1], "blocks": results}
    if reference[-2]:
        summary["media_seconds"] = reference[-2]
    if reference[-1] is not None:
        summary["caps_by_class"] = reference[-1]
    if diagnostic:
        summary["series_exit"] = series_status
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--diagnostic", action="store_true", help="include failed blocks with complete evidence")
    args = parser.parse_args()
    summary = summarize(args.evidence, diagnostic=args.diagnostic)
    print(json.dumps(summary, indent=2))
    raise SystemExit(summary.get("series_exit", 0))
