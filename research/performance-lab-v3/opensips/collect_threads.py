#!/usr/bin/env python3
"""Amostra passiva de tarefas dos processos OpenSIPS de uma execução."""

import argparse
from contextlib import contextmanager
import errno
import json
import os
import re
import sys
import time

from replay_stall import Process, parse_process


SYMBOL = r"[A-Za-z_][A-Za-z0-9_.]{0,127}"
WAIT_CHANNEL = re.compile(SYMBOL)
STACK_FRAME = re.compile(
    rf"\s*(?:\[<[0-9a-fA-F]+>\]\s+)?({SYMBOL})\+0x[0-9a-fA-F]+/0x[0-9a-fA-F]+"
    r"(?:\s+\[[A-Za-z0-9_-]+\])?\s*"
)


class ProcDirectory:
    """Diretórios fixados por descritor, sem seguir symlinks."""

    def __init__(self, fd):
        self.fd = fd

    @classmethod
    @contextmanager
    def open(cls, path, *, parent=None):
        parent_fd = parent.fd if parent else None
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent_fd)
        try:
            yield cls(fd)
        finally:
            os.close(fd)

    def directory(self, name):
        return self.open(name, parent=self)

    def names(self):
        return os.listdir(self.fd)

    def text(self, name):
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=self.fd)
        with os.fdopen(fd, "rb") as file:
            return file.read(65_536).decode("utf-8", "replace")


class Rejected(ValueError):
    """Identidade do processo ou da tarefa diverge do executor."""


def unavailable(exc):
    if isinstance(exc, OSError):
        return {
            errno.EACCES: "permissao",
            errno.EPERM: "permissao",
            errno.ENOENT: "ausente",
            errno.ESRCH: "ausente",
        }.get(exc.errno, "erro_de_leitura")
    return "formato_invalido"


def parse_stat(text):
    prefix, opening, remainder = text.partition(" (")
    comm, closing, fields = remainder.rpartition(") ")
    if not opening or not closing:
        raise ValueError("delimitadores ausentes")
    fields = fields.split()
    return {
        "tid": int(prefix), "comm": comm, "cpu_user_ticks": int(fields[11]),
        "cpu_kernel_ticks": int(fields[12]), "start_ticks": int(fields[19]),
    }


def fields_from_status(text):
    return {key: value.strip() for line in text.splitlines() if ":" in line
            for key, _, value in [line.partition(":")]}


def identity(directory, tid, tgid, uid, *, start_ticks=None, require_opensips=False):
    stat = parse_stat(directory.text("stat"))
    if (stat["tid"] != tid or (start_ticks is not None and stat["start_ticks"] != start_ticks)
            or (require_opensips and stat["comm"] != "opensips")):
        raise Rejected()
    status = fields_from_status(directory.text("status"))
    if int(status["Tgid"]) != tgid or int(status["Pid"]) != tid or int(status["Uid"].split()[1]) != uid:
        raise Rejected()
    return stat, status


def optional_text(directory, name, sanitize):
    try:
        value = sanitize(directory.text(name))
    except OSError as exc:
        return {"estado": "indisponivel", "motivo": unavailable(exc)}
    return {"estado": "ok", "valor": value} if value else {"estado": "indisponivel", "motivo": "sem_dado"}


def sanitize_wchan(raw):
    value = raw.strip()
    return value if WAIT_CHANNEL.fullmatch(value) else None


def sanitize_stack(raw):
    return [match[1] for line in raw.splitlines() if (match := STACK_FRAME.fullmatch(line))]


def collect_task(tasks, tid, process, uid):
    try:
        with tasks.directory(str(tid)) as task:
            initial, status = identity(task, tid, process.pid, uid)
            data = {
                "tid": tid,
                "start_ticks": initial["start_ticks"],
                "cpu_user_ticks": initial["cpu_user_ticks"],
                "cpu_kernel_ticks": initial["cpu_kernel_ticks"],
            }
            state = status["State"][0]
            if state not in "RSDZTtXxKWPI":
                raise ValueError("estado inválido")
            cpus = status["Cpus_allowed_list"]
            if not re.fullmatch(r"[0-9,-]{1,1024}", cpus):
                raise ValueError("máscara inválida")
            data.update({
                "estado_tarefa": state,
                "cpus_permitidas": cpus,
                "trocas_voluntarias": int(status["voluntary_ctxt_switches"]),
                "trocas_involuntarias": int(status["nonvoluntary_ctxt_switches"]),
                "wchan": optional_text(task, "wchan", sanitize_wchan),
                "stack": optional_text(task, "stack", sanitize_stack),
            })
            identity(task, tid, process.pid, uid, start_ticks=initial["start_ticks"])
            return {"estado": "ok", **data}
    except Rejected:
        return {"tid": tid, "estado": "rejeitado", "motivo": "identidade_divergente"}
    except (OSError, ValueError, KeyError, IndexError) as exc:
        return {"tid": tid, "estado": "indisponivel", "motivo": unavailable(exc)}


def collect_process(proc, process, uid):
    key = {"pid": process.pid, "start_ticks_esperado": process.start_ticks}
    try:
        with proc.directory(str(process.pid)) as root:
            identity(root, process.pid, process.pid, uid, start_ticks=process.start_ticks, require_opensips=True)
            with root.directory("task") as tasks:
                tids = sorted(int(tid) for tid in tasks.names() if re.fullmatch(r"[1-9][0-9]*", tid))
                observations = [collect_task(tasks, tid, process, uid) for tid in tids]
            identity(root, process.pid, process.pid, uid, start_ticks=process.start_ticks, require_opensips=True)
    except Rejected:
        return {**key, "estado": "rejeitado", "motivo": "identidade_divergente"}
    except (OSError, ValueError, KeyError, IndexError) as exc:
        return {**key, "estado": "indisponivel", "motivo": unavailable(exc)}
    return {**key, "estado": "ok", "tarefas": observations}


def collect(proc, processes: list[Process], uid):
    started = time.monotonic_ns()
    observations = [collect_process(proc, process, uid) for process in processes]
    return {
        "schema": 1,
        "inicio_monotonico_ns": started,
        "duracao_ns": time.monotonic_ns() - started,
        "processos": observations,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--opensips", type=parse_process, action="append", required=True, metavar="PID:START_TICKS")
    args = parser.parse_args()
    if len({process.pid for process in args.opensips}) != len(args.opensips):
        parser.error("cada PID só pode aparecer uma vez")
    if sys.platform != "linux":
        parser.error("o coletor ao vivo requer Linux")
    try:
        with ProcDirectory.open("/proc") as proc:
            result = collect(proc, args.opensips, os.geteuid())
    except OSError as exc:
        print(json.dumps({"schema": 1, "estado": "indisponivel", "motivo": unavailable(exc)}))
        return 2
    print(json.dumps(result, indent=2))
    return int(any(process["estado"] != "ok" for process in result["processos"]))


if __name__ == "__main__":
    raise SystemExit(main())
