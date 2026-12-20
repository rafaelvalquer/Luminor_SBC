"""Execute e retome séries ABBA RC.2 com captura de mídia durante um patamar SIP."""
import argparse
from contextlib import redirect_stdout
from hashlib import sha256
import json
from pathlib import Path
import secrets
import subprocess

from hold_plan import DEFAULT_BUDGET, SafetyBudget, hold_plan
from hold_series import ROOT, atomic_json, controller_lock, digest, local_attempt, now, read_json
from rc2_report import CODECS
from rc2_runner import ORDER
from rc2_routed_export import compare, measure_report, row_from_report
from routed_calibration import command, run, runtime_index
from routed_rc2 import read_profile


def local_budget(window):
    return SafetyBudget(capture_mib=12288) if window == 1800 else DEFAULT_BUDGET


def run_local(job, evidence, calls, caps, window, runtime, profile, *, host="hostinger"):
    budget = local_budget(window) if host == "hostinger" else DEFAULT_BUDGET
    plan = hold_plan(calls, caps, window, budget, profile="rc2-local")
    ssh, payload = command("generator", job, runtime, (calls, window), host=host,
                           caps=caps, rc2=profile, budget=budget, qualify=True, local_bridge=True,
                           local_sbc_vcpus=1 if host == "lightsail" else 2)
    output, errors = evidence / "local-stdout.log", evidence / "local-stderr.log"
    with output.open("xb") as stdout, errors.open("xb") as stderr:
        with subprocess.Popen(ssh, stdin=subprocess.PIPE, stdout=stdout, stderr=stderr) as process:
            try:
                process.stdin.write((payload + "\n").encode("ascii"))
                process.stdin.flush()
                result = process.wait(timeout=plan.runtime_s + 45)
            finally:
                process.stdin.close()
                if process.poll() is None:
                    try:
                        process.wait(timeout=12)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
    lines = output.read_text(encoding="utf-8").splitlines()
    captures = {i: json.loads(line)["hold"] for i, line in enumerate(lines) if line.startswith('{"hold":')}
    proofs = {i: json.loads(line.removeprefix("RC2 PROOF ")) for i, line in enumerate(lines)
              if line.startswith("RC2 PROOF ")}
    drained = [i for i, line in enumerate(lines) if line == "NG DRAINED"]
    closed = [i for i, line in enumerate(lines) if line == "TEARDOWN OK"]
    ordered = len(captures) == len(proofs) == len(drained) == len(closed) == 1 and (
        next(iter(captures)) < next(iter(proofs)) < drained[0] < closed[0])
    report = {
        "topologia": "local-bridge", "hosts": {"sbc": host, "generator": host},
        "forwarding": "userspace", "rc2_variant": profile.variant, "rc2_codec": profile.codec,
        "rc2_runtime_index_sha256": sha256(runtime).hexdigest(), "scope": plan.scope,
        "status": "provisorio", "quality_valid": False,
        "hold": next(iter(captures.values())) if len(captures) == 1 else None,
        "rc2": next(iter(proofs.values())) if len(proofs) == 1 else None,
        "sessions_after": 0 if len(drained) == 1 else None,
    }
    name = f"hold-{calls}-{caps}-{window}"
    atomic_json(evidence / f"{name}.provisorio.json", report)
    hold = report["hold"]
    if (result != 0 or not ordered or not report["rc2"]
            or not hold or not hold["capture_complete"] or hold["uac_status"] or hold["uas_status"]
            or not hold.get("sip") or not (hold.get("rtp") or {}).get("valid") or not hold.get("metrics")):
        details = errors.read_text(encoding="utf-8", errors="replace").splitlines()
        reason = next((line for line in reversed(details) if line.startswith(("FAIL_", "Falha"))),
                      "confira os relatórios provisórios e logs locais")
        raise RuntimeError(f"Rodada local RC.2 sem prova completa. {reason}")
    measure_report(report, calls, caps, window, profile.codec, profile.variant, host, local=True)
    report["quality_valid"] = True
    report["status"] = "preliminar"
    atomic_json(evidence / f"{name}.json", report)


def series(args):
    base = args.evidencias.resolve(strict=True)
    if not base.is_dir() or base.is_relative_to(ROOT):
        raise ValueError("Use diretório privado fora do checkout")
    local = getattr(args, "local", False)
    plan_profiles = ("rc2-local",) if local else ("rc2-routed-generator", "rc2-routed-sbc")
    budget = local_budget(args.window) if local and args.sbc == "hostinger" else DEFAULT_BUDGET
    for profile in plan_profiles:
        hold_plan(args.calls, args.caps, args.window, budget, profile=profile)
    runtime = runtime_index(args.runtime)
    profiles = {variant: read_profile(args.codec, variant, args.inputs) for variant in set(ORDER)}
    dimensions = args.calls, args.caps, args.window, args.codec
    config = {
        "chamadas": args.calls, "caps": args.caps, "janela_s": args.window, "codec": args.codec,
        "sbc": args.sbc, "sha256_indice_runtime": digest(args.runtime),
        "sha256_pacote_rc2": digest(args.inputs), "ordem": list(ORDER),
    }
    if local:
        config["topologia"] = "local-bridge"
        if budget != DEFAULT_BUDGET:
            config["captura_teto_mib"] = budget.capture_mib
    checkpoint = base / ("serie-rc2-local.json" if local else "serie-rc2-roteada.json")
    packaged_index = sha256(runtime).hexdigest()
    with controller_lock(base / ".serie-rc2.lock"):
        state = read_json(checkpoint) if checkpoint.exists() else {
            "schema": 1, "configuracao": config, "rodadas": [], "status": "EM_ANDAMENTO",
        }
        if state["schema"] != 1 or state["configuracao"] != config:
            raise ValueError("Checkpoint difere da configuração solicitada")
        entries = state["rodadas"]
        if [entry["variante"] for entry in entries] != list(ORDER[:len(entries)]):
            raise ValueError("Ordem ABBA inválida no checkpoint")
        # Uma nova verificação pode invalidar uma publicação já emitida.
        state.pop("comparacao", None)
        state["status"] = "EM_ANDAMENTO"
        atomic_json(checkpoint, state)
        for index, variant in enumerate(ORDER):
            if index < len(entries):
                entry = entries[index]
                attempt = local_attempt(base, entry)
                if entry["status"] == "PASS_EXPLORATORIO":
                    try:
                        current = row_from_report(attempt, *dimensions, variant, args.sbc, local=local)
                        if (current != entry["metricas"]
                                or current["sha256_indice_runtime_no_executor"] != packaged_index):
                            raise ValueError("A evidência de rodada concluída mudou ou perdeu o vínculo com o runtime")
                    except (OSError, KeyError, TypeError, ValueError) as error:
                        entry.update(status="INVALIDO", motivo=str(error))
                        state["status"] = "INVALIDO"
                        atomic_json(checkpoint, state)
                        raise
                    continue
                if entry["status"] != "EM_ANDAMENTO":
                    state["status"] = "INVALIDO"
                    atomic_json(checkpoint, state)
                    raise ValueError("Uma rodada foi invalidada. Preserve seus logs e use outra série para repetir o ABBA")
            else:
                job = secrets.token_hex(6)
                attempt = base / f"rodada-{index + 1:02d}-{variant}-{job}"
                evidence = attempt / f"routed-{job}"
                evidence.mkdir(parents=True, mode=0o700)
                entry = {
                    "variante": variant, "diretorio": attempt.name, "job": job,
                    "inicio_utc": now(), "status": "EM_ANDAMENTO",
                }
                entries.append(entry)
                atomic_json(checkpoint, state)
                print(f"Rodada {index + 1}/4, {variant}, job {job}", flush=True)
                try:
                    with (attempt / "executor.log").open("x", encoding="utf-8") as output, redirect_stdout(output):
                        if local:
                            run_local(job, evidence, args.calls, args.caps, args.window, runtime, profiles[variant], host=args.sbc)
                        else:
                            run(job, evidence, args.caps, runtime, (args.calls, args.window),
                                sbc_host=args.sbc, rc2=profiles[variant])
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                    entry.update(status="INVALIDO", motivo=str(error), fim_utc=now())
                    state["status"] = "INVALIDO"
                    atomic_json(checkpoint, state)
                    raise
            try:
                row = row_from_report(attempt, *dimensions, variant, args.sbc, local=local)
                if row["job"] != entry["job"] or row["sha256_indice_runtime_no_executor"] != packaged_index:
                    raise ValueError("Job ou runtime da evidência difere do checkpoint")
            except (OSError, KeyError, TypeError, ValueError) as error:
                entry.update(status="INVALIDO", motivo=str(error), fim_utc=now())
                state["status"] = "INVALIDO"
                atomic_json(checkpoint, state)
                raise
            entry.update(status="PASS_EXPLORATORIO", metricas=row, fim_utc=now())
            atomic_json(checkpoint, state)
        if digest(args.runtime) != config["sha256_indice_runtime"] or digest(args.inputs) != config["sha256_pacote_rc2"]:
            raise ValueError("Índice ou pacote privado mudou durante a série")
        attempts = [local_attempt(base, entry) for entry in entries]
        state["comparacao"] = compare(attempts, args.runtime, *dimensions, args.sbc, local=local)
        state["status"] = "PASS_EXPLORATORIO"
        atomic_json(checkpoint, state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidencias", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--sbc", choices=("hostinger", "lightsail"), default="hostinger")
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--codec", choices=tuple(CODECS), required=True)
    parser.add_argument("--calls", type=int, default=10)
    parser.add_argument("--caps", type=int, default=2)
    parser.add_argument("--window", type=int, default=60)
    try:
        series(parser.parse_args())
    except (OSError, KeyError, TypeError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
