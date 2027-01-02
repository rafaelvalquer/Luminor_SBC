"""Audit the opt-in c1720 recut against the complete RTP header capture."""

import argparse
from bisect import bisect_left
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from prepare_g729_gap_targets import target_key


MATCH_NS = 2_000_000
MARGIN_US = 200_000


def digest_json(path, expected=None):
    data = path.read_bytes()
    digest = sha256(data).hexdigest()
    if expected is not None and digest != expected:
        raise ValueError(f"hash divergente: {path.name}")
    return json.loads(data), digest


def bridge_clock(trace):
    first, last = trace["anchors"]
    centers = []
    offsets = []
    for anchor in (first, last):
        lo, hi = anchor["mono_start_ns"], anchor["mono_end_ns"]
        if not 0 <= hi - lo <= 100_000:
            raise ValueError("par de relógios sem precisão suficiente")
        centers.append((lo + hi) // 2)
        offsets.append(anchor["wall_ns"] - centers[-1])
    start, end = trace["tracing_on_ns"], trace["tracing_off_ns"]
    if (trace["clock"] != "mono" or not centers[0] <= start < end <= centers[1]
            or abs(offsets[0] - offsets[1]) > 100_000):
        raise ValueError("relógio monotônico sem cobertura ou desvio civil acima de 100 µs")
    return start, end, sum(offsets) // 2


def bind_flow(rows, source, destination, begin_us, end_us):
    matches = [row for row in rows if row["ng_port"] == 22253 and row["caller"] == source
               and row["answer"] == destination
               and round(max(row["offered"], row["answered"]) * 1_000_000) <= begin_us
               and round(min(row[k] for k in ("closed", "deleted", "first_bye", "delete_request"))
                         * 1_000_000) >= end_us]
    if len(matches) != 1:
        raise ValueError("tupla sem reserva SIP/NG unívoca e estável no recorte")
    return matches[0]


def longest_gap(times):
    return max((second - first for first, second in zip(times, times[1:])), default=None)


def flow_report(sends, ingress, egress, start_ns, end_ns, offset):
    def wall_ns(item):
        return item["AtUS"] * 1000
    def packets(items):
        times = [wall_ns(item) for item in items]
        if times != sorted(times) or len({row["SSRC"] for row in items}) > 1:
            raise ValueError("timestamps fora de ordem ou troca de SSRC")
        return times
    ing_times, eg_times = packets(ingress), packets(egress)
    if not ing_times or not eg_times:
        raise ValueError("fluxo sem comprovação de mídia na margem do recorte")
    core_start, core_end = start_ns + offset + MATCH_NS, end_ns + offset - MATCH_NS
    successful = []
    failed = 0
    for row in sends:
        at = row["enter_mono_ns"] + offset
        if row["bytes_requested"] != 32 or not start_ns <= row["enter_mono_ns"] <= row["exit_mono_ns"] <= end_ns:
            raise ValueError("envio incompatível com janela ou G.729 de 20 ms")
        if row["result"] == 32:
            successful.append(at)
        elif row["result"] < 0:
            failed += int(core_start <= at < core_end)
        else:
            raise ValueError("retorno parcial ou inesperado de sendto UDP")
    matched = set()
    missing_ingress = 0
    for sent_at in successful:
        lo = bisect_left(ing_times, sent_at - MATCH_NS)
        hi = bisect_left(ing_times, sent_at + MATCH_NS)
        if hi - lo > 1 or (hi > lo and lo in matched):
            raise ValueError("associação temporal de envio e ingresso ambígua")
        if hi == lo:
            missing_ingress += int(core_start <= sent_at < core_end)
        else:
            matched.add(lo)
    ingress_without_send = sum(core_start <= at < core_end and index not in matched
                               for index, at in enumerate(ing_times))
    # The recorder includes a margin on both sides, so a late relay packet can
    # be paired even when it egresses outside the traced SIPp send window.
    by_identity = defaultdict(list)
    for item in egress:
        by_identity[item["SSRC"], item["Sequence"]].append(wall_ns(item))
    delay = []
    no_egress = 0
    for index in sorted(matched):
        stamp = ingress[index]
        at = ing_times[index]
        if not core_start <= at < core_end:
            continue
        outputs = by_identity[stamp["SSRC"], stamp["Sequence"]]
        if len(outputs) > 1 or (outputs and outputs[0] < at):
            raise ValueError("egresso duplicado ou anterior ao ingresso correspondente")
        if outputs:
            delay.append(outputs[0] - at)
        else:
            no_egress += 1
    return {
        "tids_observed": sorted({row["tid"] for row in sends}),
        "successful_sends_in_core": sum(core_start <= at < core_end for at in successful),
        "send_errors_in_core": failed,
        "successful_sends_without_captured_ingress": missing_ingress,
        "captured_ingress_without_traced_send": ingress_without_send,
        "matched_ingress_without_egress_in_slice": no_egress,
        "max_relay_latency_ns": max(delay, default=None),
        "max_send_gap_ns": longest_gap(successful),
        "max_ingress_gap_ns": longest_gap(ing_times),
        "max_egress_gap_ns": longest_gap(eg_times),
    }


def run(root, scanner, capture_sha, work):
    result, result_sha = digest_json(root / "bridge/result.json")
    probe = result["g729_late_sipp_send"]
    if result.get("capacity_eligible") is not False or probe["status"] != "RECORDED_PENDING_REPLAY":
        raise ValueError("executor não concluiu o braço diagnóstico")
    trace, trace_sha = digest_json(root / "bridge/g729-late-sipp-send.json", probe["trace_sha256"])
    plan, _ = digest_json(root / "bridge/g729-late-sipp-plan.json", probe["plan_sha256"])
    recorder, _ = digest_json(root / "wire/recorder.json")
    if recorder["capture_complete"] is not True or recorder["tcpdump_exit_code"] != 0:
        raise ValueError("captura contínua incompleta")
    counts = (root / "wire/rtp-headers.log").read_text()
    saved = re.search(r"(?m)^(\d+) packets captured\s*$", counts)
    dropped = re.search(r"(?m)^(\d+) packets dropped by kernel\s*$", counts)
    if not saved or not dropped or int(dropped[1]):
        raise ValueError("contagem da captura ausente ou com descartes")
    losses = trace["overruns"]
    if not losses or any(value for cpu in losses.values() for value in cpu.values()):
        raise ValueError("trace de envio com perda ou sem contadores")
    start, end, offset = bridge_clock(trace)
    if (len(trace["sockets"]) != 64 or sorted(s["source"][1] for s in trace["sockets"].values()) != plan["selected_ports"]
            or not 0 <= start - plan["window_start_monotonic_ns"] <= 5_000_000):
        raise ValueError("trace não corresponde ao plano de portas e à janela")
    phase_start = round(result["window"]["start_epoch"] * 1_000_000_000)
    recut_offset = start + offset - phase_start
    if abs(recut_offset - 588_900_000_000) > 10_000_000:
        raise ValueError("relógio da captura não confirma o recorte de 589 segundos")
    first_us = (start + offset) // 1000 - MARGIN_US
    last_us = (end + offset + 999) // 1000 + MARGIN_US
    by_fd = {}
    keys = []
    for fd, socket in sorted(trace["sockets"].items(), key=lambda item: item[1]["source"][1]):
        flow = bind_flow(result["p4"]["wire"]["media_sessions"], socket["source"], socket["destination"],
                         first_us, last_us)
        by_fd[int(fd)] = len(keys)
        keys.extend((target_key(flow["caller"], flow["answer"]), target_key(flow["offer"], flow["callee"])))
    if len({tuple(key.values()) for key in keys}) != len(keys):
        raise ValueError("tuplas repetidas na coorte do diagnóstico")
    tids = set(trace["local_to_host_tid"].values())
    sent = defaultdict(list)
    for entry in trace["events"]:
        if entry["fd"] not in by_fd or entry["tid"] not in tids:
            raise ValueError("envio fora do vínculo PID e socket")
        sent[entry["fd"]].append(entry)
    with TemporaryDirectory(prefix="g729-late-audit-", dir=work) as tmp:
        control = Path(tmp) / "targets.json"
        control.write_text(json.dumps({
            "SHA256": capture_sha, "Records": int(saved[1]), "StartUS": first_us, "EndUS": last_us,
            "Timeline": True,
            "Targets": [{"Key": key, "FromUS": first_us, "ToUS": last_us} for key in keys],
        }))
        frames = json.loads(subprocess.check_output([scanner, control, root / "wire/rtp-headers.pcap.gz"]))
    if len(frames) != len(keys):
        raise ValueError("scanner não retornou todas as pernas")
    flows = [
        {"selected_port_index": index // 2,
         **flow_report(sent[fd], frames[index] or [], frames[index + 1] or [], start, end, offset)}
        for fd, index in by_fd.items()
    ]
    unmatched = sum(row["captured_ingress_without_traced_send"] for row in flows)
    return {
        "status": "DIAGNOSTIC_ONLY" if unmatched == 0 else "INDETERMINATE_SEND_TRACE_COVERAGE",
        "capacity_eligible": False, "result_sha256": result_sha, "trace_sha256": trace_sha,
        "capture_sha256": capture_sha, "records_verified": int(saved[1]),
        "recut_start_after_sustained_ns": recut_offset, "flows": flows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("scanner", type=Path)
    parser.add_argument("capture_sha")
    parser.add_argument("scratch", type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{64}", args.capture_sha) or not args.scratch.is_dir():
        parser.error("informe o SHA-256 da captura e um diretório privado existente")
    print(json.dumps(run(args.run, args.scanner, args.capture_sha, args.scratch), indent=2))


if __name__ == "__main__":
    main()
