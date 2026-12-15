"""Execute e retome séries ABBA RC.2 com SBC e gerador em hosts distintos."""
import argparse
from contextlib import redirect_stdout
from hashlib import sha256
from pathlib import Path
import secrets
import subprocess

from hold_plan import hold_plan
from hold_series import ROOT, atomic_json, controller_lock, digest, local_attempt, now, read_json
from rc2_report import CODECS
from rc2_runner import ORDER
from rc2_routed_export import compare, row_from_report
from routed_calibration import run, runtime_index
from routed_rc2 import read_profile


def series(args):
    base = args.evidencias.resolve(strict=True)
    if not base.is_dir() or base.is_relative_to(ROOT):
        raise ValueError("Use diretório privado fora do checkout")
    for role in ("generator", "sbc"):
        hold_plan(args.calls, args.caps, args.window, profile=f"rc2-routed-{role}")
    runtime = runtime_index(args.runtime)
    profiles = {variant: read_profile(args.codec, variant, args.inputs) for variant in set(ORDER)}
    dimensions = args.calls, args.caps, args.window, args.codec
    config = {
        "chamadas": args.calls, "caps": args.caps, "janela_s": args.window, "codec": args.codec,
        "sbc": args.sbc, "sha256_indice_runtime": digest(args.runtime),
        "sha256_pacote_rc2": digest(args.inputs), "ordem": list(ORDER),
    }
    checkpoint = base / "serie-rc2-roteada.json"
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
                        current = row_from_report(attempt, *dimensions, variant, args.sbc)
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
                        run(job, evidence, args.caps, runtime, (args.calls, args.window),
                            sbc_host=args.sbc, rc2=profiles[variant])
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                    entry.update(status="INVALIDO", motivo=str(error), fim_utc=now())
                    state["status"] = "INVALIDO"
                    atomic_json(checkpoint, state)
                    raise
            try:
                row = row_from_report(attempt, *dimensions, variant, args.sbc)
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
        state["comparacao"] = compare(attempts, args.runtime, *dimensions, args.sbc)
        state["status"] = "PASS_EXPLORATORIO"
        atomic_json(checkpoint, state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidencias", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--sbc", choices=("hostinger", "lightsail"), default="hostinger")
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
