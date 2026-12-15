"""Execute degraus exploratórios de concorrência PCMA em sequência e com retomada."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import file_digest
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from uuid import uuid4

from hold_plan import CALLS as LEVELS, CAPS, WINDOWS, hold_plan, hold_scope


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EXECUTOR = HERE / "routed_calibration.py"
PASS = "PASS_EXPLORATORIO"
INVALID = "INVALIDO"
RUNNING = "EM_ANDAMENTO"
INTERRUPTED = "INTERROMPIDO"


class BusyError(ValueError):
    """Outro controlador ou executor local ainda está ativo."""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_json(path):
    with path.open(encoding="utf-8") as source:
        return json.load(source)


def digest(path):
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def atomic_json(path, value):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=f".{path.name}.", delete=False) as target:
        temporary = Path(target.name)
        try:
            json.dump(value, target, indent=2, ensure_ascii=False, allow_nan=False)
            target.write("\n")
            target.flush()
            os.fsync(target.fileno())
        except BaseException:
            target.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def controller_lock(path):
    # O arquivo fica no lugar. Removê-lo permitiria adquirir outro inode.
    with path.open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise BusyError("a série já tem um controlador ou seu lock está indisponível") from error
        # O fechamento libera o lock mesmo em saída antecipada.
        yield


def executor_alive(pid):
    if os.name == "nt":
        # os.kill(pid, 0) não é uma consulta de existência no Windows.
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return ctypes.get_last_error() != 87  # ERROR_INVALID_PARAMETER: PID ausente
        try:
            return kernel.WaitForSingleObject(handle, 0) != 0  # WAIT_OBJECT_0: encerrado
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def local_attempt(base, entry):
    name = entry["diretorio"]
    path = base / name
    if Path(name).name != name or path.resolve().parent != base:
        raise ValueError("diretório de tentativa fora da série")
    return path


def report_path(attempt, expected_calls, caps, window):
    candidates = sorted(attempt.glob(f"routed-*/hold-{expected_calls}-{caps}-{window}.json"))
    if len(candidates) != 1 or not candidates[0].resolve().is_relative_to(attempt):
        raise ValueError("relatório final do degrau ausente, ambíguo ou fora da tentativa")
    report = read_json(candidates[0])
    hold = report["hold"]
    sip = hold["sip"]
    if not (report["scope"] == hold_scope(window) and report["status"] == "preliminar"
            and report["quality_valid"] is True and report["sessions_after"] == 0
            and hold["calls"] == expected_calls and hold["caps_configured"] == caps
            and hold["window_s"] == window and sip["min_established"] == expected_calls
            and sip["window_end_ns"] - sip["window_start_ns"] == window * 1_000_000_000):
        raise ValueError("relatório final sem prova do patamar reservado")
    return candidates[0]


def finalize(entry, attempt, config, outcome):
    entry["status"] = INVALID
    if not isinstance(outcome, dict) or not isinstance(outcome.get("fim_utc"), str):
        entry["motivo"] = "registro de retorno inválido"
        return
    rc = outcome.get("retorno")
    if type(rc) is not int and rc is not None:
        entry["motivo"] = "código de retorno inválido"
        return
    entry.update(retorno=rc, fim_utc=outcome["fim_utc"])
    if rc != 0:
        entry["motivo"] = outcome.get("motivo", "executor saiu sem aprovar o degrau exploratório")
        return
    try:
        report = report_path(attempt, entry["chamadas"], config["caps"], config["janela_s"])
        evidence = {"arquivo": report.relative_to(attempt).as_posix(), "sha256": digest(report)}
    except (OSError, ValueError, KeyError, TypeError) as error:
        entry["motivo"] = str(error)
        return
    entry.update(status=PASS, relatorio=evidence)


def reconcile(entry, attempt, config, checkpoint, state):
    outcome_path = attempt / "retorno.json"
    if entry["status"] == RUNNING:
        if outcome_path.is_file():
            finalize(entry, attempt, config, read_json(outcome_path))
        else:
            pid = entry.get("pid_executor")
            if type(pid) is int and pid > 0 and executor_alive(pid):
                raise BusyError("executor da tentativa anterior continua ativo")
            entry.update(status=INTERRUPTED, motivo="a tentativa anterior não gravou um retorno verificável")
        atomic_json(checkpoint, state)
    if entry["status"] == PASS:
        evidence = entry["relatorio"]
        try:
            report = report_path(attempt, entry["chamadas"], config["caps"], config["janela_s"])
            if report.relative_to(attempt).as_posix() != evidence["arquivo"] or digest(report) != evidence["sha256"]:
                raise ValueError("hash ou caminho do relatório divergiu")
        except (OSError, ValueError, KeyError, TypeError) as error:
            entry.update(status=INVALID, motivo=f"evidência aprovada anteriormente perdeu integridade. {error}")
            atomic_json(checkpoint, state)


def execute(base, checkpoint, state, runtime, executor, calls):
    config = state["configuracao"]
    if digest(runtime) != config["sha256_indice_runtime"]:
        raise ValueError("o índice privado de runtime mudou durante a série")
    attempt = base / f"degrau-{calls:03d}-{uuid4().hex}"
    attempt.mkdir(mode=0o700)
    entry = {"chamadas": calls, "diretorio": attempt.name, "inicio_utc": now(), "status": RUNNING,
             "sha256_executor": digest(executor)}
    state["tentativas"].append(entry)
    atomic_json(checkpoint, state)
    command = [
        sys.executable, "-X", "utf8", "-B", "-u", str(executor), "--caps", str(config["caps"]), "--hold-calls", str(calls),
        "--window", str(config["janela_s"]), "--evidencias", str(attempt), "--sbc-runtime", str(runtime),
    ]
    print(f"Degrau de {calls} chamadas em {attempt.name}", flush=True)
    with (attempt / "executor.log").open("xb") as output:
        try:
            process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT)
        except OSError as error:
            outcome = {"retorno": None, "motivo": f"falha ao iniciar executor. {error}", "fim_utc": now()}
        else:
            entry["pid_executor"] = process.pid
            atomic_json(checkpoint, state)
            outcome = {"retorno": process.wait(), "fim_utc": now()}
    atomic_json(attempt / "retorno.json", outcome)
    finalize(entry, attempt, config, outcome)
    atomic_json(checkpoint, state)
    print(f"Degrau de {calls} chamadas com resultado {entry['status']}", flush=True)
    return entry["status"]


def run(base, runtime, levels, caps, window, retry_invalid=False, *, executor=EXECUTOR):
    base = base.resolve(strict=True)
    runtime = runtime.resolve(strict=True)
    if not base.is_dir() or base.is_relative_to(ROOT):
        raise ValueError("use um diretório privado existente, fora deste checkout")
    if caps not in CAPS or window not in WINDOWS:
        raise ValueError("CAPS ou janela fora da matriz exploratória")
    if not levels or any(level not in LEVELS for level in levels) or list(levels) != sorted(set(levels)):
        raise ValueError("degraus devem ser únicos, suportados e em ordem crescente")
    for level in levels:
        hold_plan(level, caps, window)
    config = {"degraus": list(levels), "caps": caps, "janela_s": window, "sha256_indice_runtime": digest(runtime)}
    checkpoint = base / "serie.json"
    with controller_lock(base / ".hold-series.lock"):
        if checkpoint.exists():
            state = read_json(checkpoint)
            if (state["schema"] != 1 or state["escopo"] != "concorrencia_exploratoria"
                    or state["configuracao"] != config):
                raise ValueError("parâmetros ou runtime divergem do checkpoint existente")
        else:
            state = {"schema": 1, "escopo": "concorrencia_exploratoria", "configuracao": config, "tentativas": []}
            atomic_json(checkpoint, state)
        for entry in state["tentativas"]:
            if entry["status"] == RUNNING:
                reconcile(entry, local_attempt(base, entry), config, checkpoint, state)
        latest = {entry["chamadas"]: entry for entry in state["tentativas"]}
        for calls in levels:
            if calls in latest:
                entry = latest[calls]
                reconcile(entry, local_attempt(base, entry), config, checkpoint, state)
                if entry["status"] == PASS:
                    continue
                if not retry_invalid:
                    print(f"Série parada no degrau {calls} com estado {entry['status']}", flush=True)
                    return 1
            if execute(base, checkpoint, state, runtime, executor, calls) != PASS:
                return 1
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidencias", type=Path, required=True)
    parser.add_argument("--sbc-runtime", type=Path, required=True)
    parser.add_argument("--degraus", type=int, nargs="+", choices=LEVELS, default=LEVELS)
    parser.add_argument("--caps", type=int, choices=CAPS, default=4)
    parser.add_argument("--window", type=int, choices=WINDOWS, default=60)
    parser.add_argument("--reexecutar-invalido", action="store_true",
                        help="adicione uma tentativa após um degrau inválido ou interrompido")
    args = parser.parse_args()
    try:
        return run(args.evidencias, args.sbc_runtime, args.degraus, args.caps, args.window,
                   args.reexecutar_invalido)
    except BusyError as error:
        parser.exit(75, f"{error}\n")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
