#!/usr/bin/env python3
"""Verify the two dialog legs of the isolated setup-confirmation race fixture."""

import argparse
import csv
import json
import math
import subprocess


CALLER, SBC, ALTERNATE = (f"192.168.56.{octet}" for octet in (10, 20, 31))

FIELDS = {
    "frame": "frame.number",
    "time": "frame.time_relative",
    "epoch": "frame.time_epoch",
    "src": "ip.src",
    "dst": "ip.dst",
    "method": "sip.Method",
    "status": "sip.Status-Code",
    "cseq_method": "sip.CSeq.method",
    "cseq": "sip.CSeq.seq",
    "call": "sip.Call-ID",
    "from": "sip.from.tag",
    "to": "sip.to.tag",
    "branch": "sip.Via.branch",
}


def load_capture(path, *, sip_tcp_ports=()):
    command = ["tshark", "-n", "-r", path, "-Y", "sip", "-T", "fields", "-E", "occurrence=f"]
    for port in sip_tcp_ports:
        command.extend(("-d", f"tcp.port=={port},sip"))
    for field in FIELDS.values():
        command.extend(("-e", field))
    decoded = subprocess.run(command, capture_output=True, text=True, check=True)
    return [
        dict(zip(FIELDS, row, strict=True))
        for row in csv.reader(decoded.stdout.splitlines(), delimiter="\t")
    ]


def invite_identity(packet):
    return tuple(packet[key] for key in ("call", "from", "cseq", "branch"))


def check_canceled_ingress(invite, requests, responses, final, acks, frames, errors, *, require_to_tag=False):
    identity = invite_identity(invite)
    cancels = [p for p in requests if p["method"] == "CANCEL" and p["call"] == invite["call"]]
    cancel_oks = [
        p for p in responses
        if p["status"] == "200" and p["cseq_method"] == "CANCEL" and p["call"] == invite["call"]
    ]
    frames["cancel"] = [int(p["frame"]) for p in cancels]
    frames["cancel_200"] = [int(p["frame"]) for p in cancel_oks]
    if not cancels or not all(
            invite_identity(p) == identity and p["to"] == invite["to"]
            and p["cseq_method"] == "CANCEL" and int(p["frame"]) > int(invite["frame"])
            for p in cancels):
        errors.append("ingress: missing CANCEL of the INVITE transaction")
    if not cancel_oks or not all(
            invite_identity(p) == identity and any(int(c["frame"]) < int(p["frame"]) for c in cancels)
            for p in cancel_oks):
        errors.append("ingress: missing correlated 200 CANCEL")
    if require_to_tag and any(p["to"] != final["to"] for p in cancel_oks):
        errors.append("ingress: 200 CANCEL and 487 INVITE have different To tags")
    if not cancels or int(final["frame"]) <= frames["cancel"][0]:
        errors.append("ingress: 487 must follow CANCEL")
    if not any(invite_identity(p) == identity for p in acks):
        errors.append("ingress: missing transaction ACK for 487")
    if any(p["call"] == invite["call"] and (
            p["method"] == "BYE" or (p["status"] == "200" and p["cseq_method"] == "INVITE")
    ) for p in requests + responses):
        errors.append("ingress: unexpected 200 INVITE or BYE on canceled leg")


def check_cancel_budget(frames, packets, budget_ms, errors):
    if not frames.get("cancel"):
        return
    times = {int(p["frame"]): float(p["time"]) for p in packets if p.get("time")}
    start, stop = min(frames["cancel"]), min(frames["final"])
    if start not in times or stop not in times:
        errors.append("ingress: missing CANCEL or 487 timestamp")
        return
    delay_ms = (times[stop] - times[start]) * 1000
    frames["cancel_to_487_ms"] = round(delay_ms, 3)
    if not 0 <= delay_ms <= budget_ms:
        errors.append(f"ingress: 487 exceeded the {budget_ms:g} ms CANCEL budget")


def check_capture(packets, expect, *, cancel_budget_ms=None, require_cancel_to_tag=False, egress_peer=ALTERNATE):
    report = {}
    errors = []
    call_ids = set()
    packets = sorted(packets, key=lambda packet: int(packet["frame"]))
    for name, origin, peer in (
        ("ingress", CALLER, SBC),
        ("alternate", SBC, egress_peer),
    ):
        requests = [p for p in packets if (p["src"], p["dst"]) == (origin, peer)]
        responses = [p for p in packets if (p["src"], p["dst"]) == (peer, origin)]
        invites = [p for p in requests if p["method"] == "INVITE" and not p["to"]]
        if len({(p["call"], p["from"], p["cseq"]) for p in invites}) != 1:
            errors.append(f"{name}: expected exactly one initial INVITE identity")
            continue
        invite = invites[0]
        call_ids.add(invite["call"])
        finals = [
            p for p in responses
            if p["call"] == invite["call"] and p["from"] == invite["from"]
            and p["cseq"] == invite["cseq"] and p["cseq_method"] == "INVITE"
            and p["status"].isdigit() and int(p["status"]) >= 200
        ]
        expected_status = {"expired": "408", "canceled": "487"}.get(expect, "200") if name == "ingress" else "200"
        if {p["status"] for p in finals} != {expected_status}:
            errors.append(f"{name}: expected final {expected_status}")
            continue
        final = finals[0]
        dialog = tuple(final[key] for key in ("call", "from", "to"))
        if not all(dialog) or any(tuple(p[key] for key in ("call", "from", "to")) != dialog for p in finals):
            errors.append(f"{name}: expected one final dialog with both tags")
        acks = [
            p for p in requests if p["method"] == p["cseq_method"] == "ACK"
            and tuple(p[key] for key in ("call", "from", "to")) == dialog
            and p["cseq"] == final["cseq"] and int(p["frame"]) > int(final["frame"])
        ]
        report[name] = {"final": [int(p["frame"]) for p in finals], "ack": [int(p["frame"]) for p in acks]}
        if not acks:
            errors.append(f"{name}: missing ACK")
        if expect == "expired" and name == "ingress":
            continue
        if expect == "canceled":
            if not all(invite_identity(invite)) or any(
                invite_identity(p) != invite_identity(invite) or int(p["frame"]) <= int(invite["frame"])
                for p in finals
            ):
                errors.append(f"{name}: final does not match an earlier INVITE transaction")
            if name == "ingress":
                check_canceled_ingress(invite, requests, responses, final, acks, report[name], errors,
                                       require_to_tag=require_cancel_to_tag)
                if cancel_budget_ms is not None:
                    check_cancel_budget(report[name], packets, cancel_budget_ms, errors)
                continue
        byes = [
            p for p in requests if p["method"] == p["cseq_method"] == "BYE"
            and tuple(p[key] for key in ("call", "from", "to")) == dialog
            and int(p["cseq"]) > int(final["cseq"])
            and any(int(a["frame"]) < int(p["frame"]) for a in acks)
        ]
        bye_replies = [
            p for p in responses if p["status"] == "200" and p["cseq_method"] == "BYE"
            and tuple(p[key] for key in ("call", "from", "to")) == dialog
            and any(
                b["cseq"] == p["cseq"] and int(b["frame"]) < int(p["frame"])
                and (expect == "preserved" or (b["branch"] and b["branch"] == p["branch"]))
                for b in byes
            )
        ]
        report[name]["bye"] = [int(p["frame"]) for p in byes]
        report[name]["bye_200"] = [int(p["frame"]) for p in bye_replies]
        if len({p["cseq"] for p in byes}) != 1 or not bye_replies:
            errors.append(f"{name}: missing dialog BYE or its 200")
        if expect != "preserved" and len({invite_identity(p) for p in byes}) != 1:
            errors.append(f"{name}: expected one BYE transaction")
    if expect == "canceled" and "alternate" in report and report.get("ingress", {}).get("cancel"):
        if report["alternate"]["final"][0] >= report["ingress"]["cancel"][0]:
            errors.append("alternate: 200 INVITE must precede ingress CANCEL")
    if len(call_ids) != 2 or "" in call_ids:
        errors.append("expected independent Call-IDs on the two dialog legs")
    return {"passed": not errors, "errors": errors, "frames": report}


def check_concurrent_teardown(packets, probe, stopped_mode):
    reports = {}
    errors = []
    calls = probe.get("calls", [])
    modes = {call.get("mode") for call in calls}
    if len(calls) != 2 or modes != {"preserved", stopped_mode}:
        errors.append(f"expected one preserved and one {stopped_mode} call")
    call_ids = [call.get(leg) for call in calls for leg in ("ingress", "alternate")]
    if len(set(call_ids)) != 4 or not all(call_ids):
        errors.append("expected four distinct Call-IDs in the probe")
    survivors = probe.get("sessions_after_teardown")
    if survivors is None and stopped_mode == "expired":
        survivors = probe.get("sessions_after_expiry")
    if survivors != 1 or probe.get("sessions_remaining") != 0:
        errors.append("expected one surviving media session followed by a complete drain")
    if errors:
        return {"passed": False, "errors": errors, "frames": reports}

    for call in calls:
        mode = call["mode"]
        ids = {call["ingress"], call["alternate"]}
        result = check_capture([p for p in packets if p["call"] in ids], mode)
        reports[mode] = result["frames"]
        errors.extend(f"{mode}: {error}" for error in result["errors"])
    if not errors:
        preserved = reports["preserved"]
        stopped_alternate = reports[stopped_mode]["alternate"]
        established = max(min(leg["ack"]) for leg in preserved.values())
        if established >= min(stopped_alternate["final"]):
            errors.append(f"preserved call must be established before the {stopped_mode} dialog's 2xx")
        if min(stopped_alternate["bye_200"]) >= min(preserved["ingress"]["bye"]):
            errors.append(f"preserved call must outlive the {stopped_mode} dialog")
    return {"passed": not errors, "errors": errors, "frames": reports}


def check_initial_cancel(packets, ringing):
    requests = [p for p in packets if (p["src"], p["dst"]) == (CALLER, SBC)]
    responses = [p for p in packets if (p["src"], p["dst"]) == (SBC, CALLER)]
    invites = [p for p in requests if p["method"] == "INVITE" and not p["to"]]
    if len({invite_identity(p) for p in invites}) != 1 or not all(invite_identity(invites[0])):
        return {"passed": False, "errors": ["expected one untagged initial INVITE"], "frames": {}}
    invite = invites[0]
    finals = [p for p in responses if invite_identity(p) == invite_identity(invite)
              and p["status"].isdigit() and int(p["status"]) >= 200 and p["cseq_method"] == "INVITE"]
    if {p["status"] for p in finals} != {"487"}:
        return {"passed": False, "errors": ["expected 487 as the only final of the initial INVITE"], "frames": {}}
    if not finals[0]["to"] or {p["to"] for p in finals} != {finals[0]["to"]}:
        return {"passed": False, "errors": ["expected one To tag on the 487"], "frames": {}}
    final = finals[0]
    acks = [p for p in requests if p["method"] == p["cseq_method"] == "ACK" and p["to"] == final["to"]
            and int(p["frame"]) > int(final["frame"])]
    errors = []
    frames = {"invite_487": [int(p["frame"]) for p in finals],
              "ack": [int(p["frame"]) for p in acks if invite_identity(p) == invite_identity(invite)]}
    check_canceled_ingress(invite, requests, responses, final, acks, frames, errors, require_to_tag=True)
    early = [p for p in responses if p["status"] == "180" and p["cseq_method"] == "INVITE"
             and invite_identity(p) == invite_identity(invite)
             and frames["cancel"] and int(p["frame"]) < frames["cancel"][0]]
    frames["ringing"] = [int(p["frame"]) for p in early]
    if ringing != bool(early) or any(p["to"] != final["to"] for p in early):
        errors.append("unexpected early ringing or a different dialog To tag before CANCEL")
    return {"passed": not errors, "errors": errors, "frames": frames}


def check_suspended_reply(packets, frames, journal, expect):
    """Correlate the isolated guest's onreply markers with the SIP capture clock."""
    by_frame = {int(packet["frame"]): packet for packet in packets}
    ingress = frames["ingress"]
    tag = by_frame[min(frames["alternate"]["final"])]["to"]
    managed = {"canceled": "CANCEL", "expired": "expiry", "preserved": "preserved"}[expect]
    families = ("LAB async reply", f"P5 managed {managed}")
    bounds = {}
    matched = {}
    for entry in journal:
        message = entry.get("MESSAGE", "")
        if not isinstance(message, str):
            continue
        for action in ("suspend", "resume"):
            family = next((prefix for prefix in families
                           if message.rstrip().endswith(f"{prefix} {action} tag={tag}")), None)
            if family is None:
                continue
            if action in bounds:
                return {}, [f"journal: multiple {action} markers for the alternate dialog"]
            try:
                bounds[action] = int(entry.get("_SOURCE_REALTIME_TIMESTAMP") or entry["__REALTIME_TIMESTAMP"]) / 1000000
            except (KeyError, TypeError, ValueError):
                return {}, [f"journal: invalid timestamp for {action}"]
            matched[action] = family
    if set(bounds) != {"suspend", "resume"}:
        return {}, ["journal: missing suspension or resumption of the alternate dialog"]
    if matched["suspend"] != matched["resume"]:
        return {}, ["journal: suspension and resumption use different marker prefixes"]
    try:
        final_at = float(by_frame[min(ingress["final"])]["epoch"])
        start_at = float(by_frame[min(ingress["cancel"])]["epoch"]) if expect == "canceled" else final_at
        if expect == "preserved":
            alternate_at = float(by_frame[min(frames["alternate"]["final"])]["epoch"])
    except (KeyError, ValueError):
        return {}, ["capture: missing absolute time for the ingress transaction"]
    if expect == "preserved":
        delays = {"suspended_ms": round((bounds["resume"] - bounds["suspend"]) * 1000, 3),
                  "final_after_resume_ms": round((final_at - bounds["resume"]) * 1000, 3)}
        if not alternate_at <= bounds["suspend"] < bounds["resume"] <= final_at:
            return delays, ["ingress 200 must follow resumption of the alternate reply"]
        return delays, []
    delays = {"final_after_suspend_ms": round((final_at - bounds["suspend"]) * 1000, 3),
              "resume_after_final_ms": round((bounds["resume"] - final_at) * 1000, 3)}
    if expect == "canceled":
        delays["cancel_after_suspend_ms"] = round((start_at - bounds["suspend"]) * 1000, 3)
    if not bounds["suspend"] < start_at <= final_at < bounds["resume"]:
        return delays, ["ingress must terminate while the alternate reply is suspended"]
    return delays, []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--expect", choices=("expired", "preserved", "canceled"))
    mode.add_argument("--concurrent-expiry", metavar="PROBE_JSON")
    mode.add_argument("--concurrent-cancel", metavar="PROBE_JSON")
    mode.add_argument("--initial-cancel", choices=("plain", "ringing"))
    parser.add_argument("--cancel-budget-ms", type=float, help="maximum time from ingress CANCEL to 487 in this fixture")
    parser.add_argument("--require-cancel-to-tag", action="store_true", help="require the same ingress To tag for 200 CANCEL and 487 INVITE")
    parser.add_argument("--suspension-journal", help="journalctl JSON lines with the isolated guest's suspension markers")
    args = parser.parse_args()
    if args.cancel_budget_ms is not None and (
            args.expect != "canceled" or not math.isfinite(args.cancel_budget_ms) or args.cancel_budget_ms <= 0):
        parser.error("--cancel-budget-ms requires --expect canceled and a positive finite interval")
    if args.require_cancel_to_tag and args.expect != "canceled":
        parser.error("--require-cancel-to-tag requires --expect canceled")
    if args.suspension_journal and args.expect is None:
        parser.error("--suspension-journal requires --expect")
    packets = load_capture(args.capture)
    probe_path = args.concurrent_expiry or args.concurrent_cancel
    if args.initial_cancel:
        result = check_initial_cancel(packets, ringing=args.initial_cancel == "ringing")
    elif probe_path:
        with open(probe_path, encoding="utf-8") as source:
            stopped_mode = "canceled" if args.concurrent_cancel else "expired"
            result = check_concurrent_teardown(packets, json.load(source), stopped_mode)
    else:
        result = check_capture(packets, args.expect, cancel_budget_ms=args.cancel_budget_ms,
                               require_cancel_to_tag=args.require_cancel_to_tag)
    if args.suspension_journal and result["passed"]:
        with open(args.suspension_journal, encoding="utf-8") as source:
            timing, errors = check_suspended_reply(packets, result["frames"], map(json.loads, source), args.expect)
        result["suspension"] = timing
        result["errors"].extend(errors)
        result["passed"] = not errors
    print(json.dumps(result, indent=2))
    return int(not result["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
