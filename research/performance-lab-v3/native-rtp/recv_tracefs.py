"""Conta retornos de recvmmsg em uma instância tracefs privada."""

from collections import Counter
from contextlib import contextmanager
import errno
import json
from pathlib import Path
import re
import sys
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "network"))
from virtio_sched_trace import binding, calibrate, setting


def read_histogram(raw):
    values = {}
    pattern = r"^\{\s*ret:\s*(\d+|-[0-9]+)\s*\}\s*hitcount:\s*(\d+)\s*$"
    for key, count in re.findall(pattern, raw, flags=re.MULTILINE):
        ret = int(key)
        if ret >= 1 << 63:
            ret -= 1 << 64
        if ret in values or not int(count):
            raise ValueError("Chave tracefs duplicada ou vazia.")
        values[ret] = int(count)
    for label, expected in (("Hits", sum(values.values())), ("Entries", len(values)), ("Dropped", 0)):
        totals = re.findall(rf"^\s*{label}:\s*(\d+)\s*$", raw, flags=re.MULTILINE)
        if len(totals) != 1 or int(totals[0]) != expected:
            raise ValueError(f"Total tracefs incoerente em {label}.")
    return values


@contextmanager
def observe(pid, namespace, tracefs, helper, out, confirm_stop=None):
    roster = binding(pid)
    if roster["netns"] != namespace:
        raise ValueError("O daemon saiu da rede de teste.")
    mapping, pause_ns = calibrate(pid, roster, tracefs, helper, confirm_stop=confirm_stop)
    proof = {"threads": roster, "kernel_tids": mapping, "calibration_pause_ns": pause_ns}
    (out / "tracefs-binding.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
    instance = tracefs / "instances" / f"luminor_p6_{uuid4().hex[:12]}"
    instance.mkdir()
    filter_expr = " || ".join(f"common_pid == {tid}" for tid in sorted(mapping.values()))
    event = instance / "events/syscalls/sys_exit_recvmmsg"
    try:
        setting(event / "trigger", f"hist:keys=ret if {filter_expr}")
        trigger = (event / "trigger").read_text()
        (out / "tracefs-trigger.log").write_text(trigger, encoding="utf-8")
        if "[active]" not in trigger:
            raise ValueError("Histograma tracefs inativo.")
        yield event
    finally:
        instance.rmdir()


def finish(pid, event, out):
    recorded = json.loads((out / "tracefs-binding.json").read_text(encoding="utf-8"))
    if binding(pid) != recorded["threads"]:
        raise ValueError("O conjunto de threads mudou durante o histograma.")
    raw = (event / "hist").read_text()
    (out / "tracefs-histogram.log").write_text(raw, encoding="utf-8")
    return read_histogram(raw)


def compare(reference, observed):
    expected = Counter(reference["recvmmsg_positive"])
    eagain = sum(reference["recvmmsg_eagain"].values())
    if eagain:
        expected[-errno.EAGAIN] = eagain
    if observed != expected:
        raise ValueError(f"Histograma tracefs divergente de strace: {observed} != {dict(expected)}.")
