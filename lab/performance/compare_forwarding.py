"""Compare o encaminhamento PCMA na Lightsail em quatro rodadas na ordem ABBA."""

import argparse
from math import isfinite
from pathlib import Path
from statistics import mean
import subprocess
import sys
from uuid import uuid4

from hold_series import (
    EXECUTOR, INTERRUPTED, INVALID, LEVELS, PASS, ROOT, RUNNING, BusyError,
    atomic_json, controller_lock, digest, executor_alive, local_attempt, now,
    read_json, report_path,
)


ORDER = ("userspace", "kernel", "kernel", "userspace")
HOSTS = {"sbc": "lightsail", "generator": "hostinger"}
SCOPE = "comparacao_exploratoria_encaminhamento"


def validate_report(attempt, config, mode):
    path = report_path(attempt, config["chamadas"], config["caps"], config["janela_s"])
    report = read_json(path)
    if report["hosts"] != HOSTS or report["forwarding"] != mode:
        raise ValueError("topologia ou modo de encaminhamento divergente")
    sbc = report["sbc"]
    if mode == "kernel" and (sbc["kernel"]["valid"] is not True or sbc["kernel_status"] != 0):
        raise ValueError("encaminhamento kernel sem evidência válida")
    cpu = sbc["metrics"]["cgroup"]["cpu"]["equivalentes_de_nucleo"]
    if type(cpu) not in (int, float) or not isfinite(cpu) or cpu < 0:
        raise ValueError("CPU do cgroup do SBC inválida")
    return {"arquivo": path.relative_to(attempt).as_posix(), "sha256": digest(path)}, cpu


def finish(entry, attempt, config, outcome):
    code = outcome.get("retorno")
    entry.update(retorno=code, fim_utc=outcome["fim_utc"], status=INVALID)
    if type(code) is not int or code != 0:
        entry["motivo"] = outcome.get("motivo", "executor encerrou sem aprovar a rodada")
        return
    try:
        evidence, cpu = validate_report(attempt, config, entry["modo"])
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as error:
        entry["motivo"] = f"relatório inválido. {error}"
        return
    entry.update(status=PASS, relatorio=evidence, cpu_cgroup_sbc_nucleos_equivalentes=cpu)


def reconcile(entry, attempt, config):
    if entry["status"] == RUNNING:
        outcome = attempt / "retorno.json"
        if outcome.is_file():
            finish(entry, attempt, config, read_json(outcome))
        else:
            pid = entry.get("pid_executor")
            if type(pid) is int and pid > 0 and executor_alive(pid):
                raise BusyError("executor da rodada anterior continua ativo")
            entry.update(status=INTERRUPTED, motivo="rodada anterior sem retorno verificável")
    if entry["status"] == PASS:
        try:
            evidence, cpu = validate_report(attempt, config, entry["modo"])
            if (evidence != entry["relatorio"]
                    or cpu != entry["cpu_cgroup_sbc_nucleos_equivalentes"]):
                raise ValueError("caminho, hash ou CPU do relatório divergiu")
        except (OSError, ValueError, KeyError, TypeError, OverflowError) as error:
            entry.update(status=INVALID, motivo=f"evidência perdeu integridade. {error}")


def execute(base, checkpoint, state, executor, runtime, index, mode):
    config = state["configuracao"]
    if digest(runtime) != config["sha256_indice_runtime"] or digest(executor) != config["sha256_executor"]:
        raise ValueError("o índice privado do runtime ou o executor mudou durante a comparação")
    attempt = base / f"rodada-{index:02d}-{mode}-{uuid4().hex}"
    attempt.mkdir(mode=0o700)
    entry = {"indice": index, "modo": mode, "diretorio": attempt.name, "inicio_utc": now(), "status": RUNNING}
    state["tentativas"].append(entry)
    atomic_json(checkpoint, state)
    command = [
        sys.executable, "-X", "utf8", "-B", "-u", str(executor), "--sbc-host", HOSTS["sbc"],
        "--forwarding", mode, "--caps", str(config["caps"]), "--hold-calls", str(config["chamadas"]),
        "--window", str(config["janela_s"]), "--evidencias", str(attempt), "--sbc-runtime", str(runtime),
    ]
    print(f"Rodada {index} em modo {mode}: {attempt.name}", flush=True)
    with (attempt / "executor.log").open("xb") as output:
        try:
            process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT)
        except OSError as error:
            outcome = {"retorno": None, "motivo": f"falha ao iniciar executor. {error}", "fim_utc": now()}
        else:
            entry["pid_executor"] = process.pid
            atomic_json(checkpoint, state)
            outcome = {"retorno": process.wait(), "fim_utc": now()}
    if digest(runtime) != config["sha256_indice_runtime"] or digest(executor) != config["sha256_executor"]:
        outcome.update(retorno=None, motivo="o índice do runtime ou o executor mudou durante a rodada")
    atomic_json(attempt / "retorno.json", outcome)
    finish(entry, attempt, config, outcome)
    return entry


def compare(entries):
    by_mode = {
        mode: mean(entry["cpu_cgroup_sbc_nucleos_equivalentes"] for entry in entries if entry["modo"] == mode)
        for mode in ("userspace", "kernel")
    }
    delta = by_mode["kernel"] - by_mode["userspace"]
    return {
        "unidade": "nucleos_equivalentes",
        "rodadas_por_modo": 2,
        "media": by_mode,
        "kernel_menos_userspace": delta,
        "delta_percentual_relativo_ao_userspace": 100 * (delta / by_mode["userspace"])
        if by_mode["userspace"] else None,
    }


def run(base, runtime, calls=10, caps=2, window=60, *, executor=EXECUTOR):
    base = base.resolve(strict=True)
    runtime = runtime.resolve(strict=True)
    if not base.is_dir() or base.is_relative_to(ROOT):
        raise ValueError("use um diretório privado existente, fora deste checkout")
    if calls not in LEVELS or caps not in (2, 4, 5, 8) or window not in (30, 60):
        raise ValueError("chamadas, CAPS ou janela fora da matriz exploratória")
    config = {
        "chamadas": calls, "caps": caps, "janela_s": window, "hosts": HOSTS, "ordem": list(ORDER),
        "sha256_indice_runtime": digest(runtime), "sha256_executor": digest(executor),
    }
    checkpoint = base / "comparacao.json"
    with controller_lock(base / ".compare-forwarding.lock"):
        if checkpoint.exists():
            state = read_json(checkpoint)
            if state["schema"] != 1 or state["escopo"] != SCOPE or state["configuracao"] != config:
                raise ValueError("parâmetros, índice do runtime ou executor divergem do checkpoint existente")
        else:
            state = {"schema": 1, "escopo": SCOPE, "configuracao": config, "tentativas": [], "status": RUNNING}
            atomic_json(checkpoint, state)
        entries = state["tentativas"]
        planned = list(enumerate(ORDER, 1))
        if len(entries) > len(planned) or any(
            (entry["indice"], entry["modo"]) != round_config for entry, round_config in zip(entries, planned)
        ):
            raise ValueError("índice ou modo de rodada diverge da ordem ABBA")
        for index, mode in planned:
            if index <= len(entries):
                entry = entries[index - 1]
                reconcile(entry, local_attempt(base, entry), config)
            else:
                entry = execute(base, checkpoint, state, executor, runtime, index, mode)
            if entry["status"] != PASS:
                state.pop("cpu_cgroup_sbc", None)
                state["status"] = entry["status"]
                atomic_json(checkpoint, state)
                print(f"Comparação parada na rodada {index} com estado {entry['status']}", flush=True)
                return 1
            atomic_json(checkpoint, state)
        state.update(status=PASS, cpu_cgroup_sbc=compare(entries))
        atomic_json(checkpoint, state)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidencias", type=Path, required=True)
    parser.add_argument("--sbc-runtime", type=Path, required=True)
    parser.add_argument("--calls", type=int, choices=LEVELS, default=10)
    parser.add_argument("--caps", type=int, choices=(2, 4, 5, 8), default=2)
    parser.add_argument("--window", type=int, choices=(30, 60), default=60)
    args = parser.parse_args()
    try:
        return run(args.evidencias, args.sbc_runtime, args.calls, args.caps, args.window)
    except BusyError as error:
        parser.exit(75, f"{error}\n")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
