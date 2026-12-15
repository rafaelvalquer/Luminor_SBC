"""Planeje rodadas e avalie evidências da bancada, sem executar tráfego."""
import argparse
import csv
from collections import Counter
from datetime import datetime
from hashlib import file_digest
import json
from math import floor, isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
import re
from uuid import UUID

HERE = Path(__file__).resolve().parent
DIGEST = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
IDENTITY = ("commit", "maquina", "perfil", "cpus", "engine", "eixo", "comparabilidade_sha256")
ENGINES = {"standard", "optimized", "nao-aplicavel"}
REFINEMENT_TOLERANCE = 0.05
MAX_RECORDED_LOAD = 10_000_000
PHASE = {"concorrencia": (60, 420, 1800), "caps": (60, 420, 1800), "abba": (420,)}
ZERO_CHECKS = (
    "sessoes_sip_residuais", "sessoes_ng_residuais", "portas_vazadas",
    "chamadas_duplicadas", "cdrs_duplicados", "eventos_oom",
    "chamadas_audio_unilateral", "perdas_rtp_sbc", "frames_perdidos_saturacao",
)


def read_json(path):
    with path.open(encoding="utf-8") as source:
        return json.load(source)


def digest(path):
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def integer(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


def number(value):
    return (type(value) is int and value >= 0) or (type(value) is float and isfinite(value) and value >= 0)


def plan(settings, profile, machine, axis, cpus, maximum, target=None, engine="nao-aplicavel"):
    host = settings["maquinas"][machine]
    if cpus not in host["escalas"]:
        raise ValueError("quantidade de CPUs fora da matriz da máquina")
    if not integer(maximum, 1, profile["teto"][axis]):
        raise ValueError("teto de carga fora dos limites definidos para o perfil")
    if axis == "abba":
        if not profile["comparar_rc2"] or not integer(target, 1, maximum):
            raise ValueError("ABBA exige um perfil RC.2 e carga fixa dentro do teto")
        steps = [target]
    else:
        if target is not None:
            raise ValueError("carga fixa se aplica à série ABBA")
        steps = sorted({level for level in profile["rampa"][axis] if level <= maximum} | {maximum})
    return {
        "schema": 1, "commit": settings["commit"], "maquina": machine,
        "cpus": cpus, "perfil": profile["nome"], "eixo": axis, "teto": maximum, "engine": engine,
        "degraus": steps, "janelas_s": PHASE[axis], "margem": 0.2,
        "ordem_abba": ["standard", "optimized", "optimized", "standard"] if axis == "abba" else [],
        "series_abba": 3 if axis == "abba" else 0,
        "etapas": ["smoke", "calibracao", "descoberta", "refinamento", "sustentacao", "margem"],
    }


def evidence_ok(row, base):
    evidence = row.get("evidencias")
    required = {"sip", "modo", "host", "gerador", "drenagem", "manifesto_runtime", "manifesto_rodada"}
    if row.get("tem_midia") is True:
        required |= {"rtp", "audio"}
    if row.get("engine") in {"standard", "optimized"}:
        required.add("engine")
    if not isinstance(evidence, dict) or not required <= evidence.keys():
        return False
    for item in evidence.values():
        if not isinstance(item, dict):
            return False
        name, expected = item.get("arquivo"), item.get("sha256")
        if not isinstance(name, str) or not isinstance(expected, str) or not DIGEST.fullmatch(expected):
            return False
        relative = Path(name)
        path = (base / relative).resolve()
        if relative.is_absolute() or not path.is_relative_to(base) or not path.is_file():
            return False
        if digest(path) != expected:
            return False
    try:
        manifest = read_json(base / evidence["manifesto_rodada"]["arquivo"])
        start = datetime.fromisoformat(row["inicio_utc"])
        end = datetime.fromisoformat(row["fim_utc"])
    except (KeyError, OSError, TypeError, ValueError):
        return False
    if start.utcoffset() is None or end.utcoffset() is None or end <= start:
        return False
    keys = ("id", "inicio_utc", "fim_utc", "janela_s", "carga", "fase", *IDENTITY)
    return (
        isinstance(manifest, dict)
        and all(manifest.get(key) == row.get(key) for key in keys)
        and manifest.get("sha256") == {k: v["sha256"] for k, v in evidence.items() if k != "manifesto_rodada"}
    )


def assess(row, base):
    if not isinstance(row, dict):
        return "INVALID", "registro inválido"
    if row.get("escopo") != "capacidade":
        return "PRELIMINAR", "rodada fora do escopo de capacidade"
    if not (
        isinstance(row.get("commit"), str) and COMMIT.fullmatch(row["commit"])
        and isinstance(row.get("comparabilidade_sha256"), str)
        and DIGEST.fullmatch(row["comparabilidade_sha256"])
    ):
        return "INVALID", "proveniência ou comparabilidade ausente"
    for field in ("runtime_verificado", "modo_confirmado", "gerador_externo",
                  "gerador_qualificado", "captura_integra", "rede_qualificada", "drenagem_confirmada"):
        if row.get(field) is not True:
            return "INVALID", f"controle pendente: {field}"
    labels = ("maquina", "perfil", "engine", "eixo", "fase")
    if any(not isinstance(row.get(label), str) or not row[label] for label in labels):
        return "INVALID", "identidade da rodada incompleta"
    if row["engine"] not in ENGINES or not integer(row.get("cpus"), 1, 32):
        return "INVALID", "engine ou quantidade de CPUs inválida"
    axis, phase = row["eixo"], row["fase"]
    minimum = {"descoberta": 60, "refinamento": 300, "sustentacao": 1800, "margem": 1800}.get(phase)
    if axis not in {"concorrencia", "caps"} or minimum is None:
        return "INVALID", "eixo ou etapa inválida"
    if not evidence_ok(row, base):
        return "INVALID", "evidências ausentes ou sem vínculo com a rodada"
    if not integer(row.get("janela_s"), minimum, 3600) or (
        datetime.fromisoformat(row["fim_utc"]) - datetime.fromisoformat(row["inicio_utc"])
    ).total_seconds() < row["janela_s"]:
        return "INVALID", "janela de medição insuficiente ou fora do limite"
    metrics = row.get("metricas")
    if not isinstance(metrics, dict):
        return "INVALID", "métricas ausentes"
    offered, established = metrics.get("tentativas"), metrics.get("estabelecidas")
    limit = metrics.get("p99_roteamento_ms")
    if not integer(offered, 1, 10_000_000) or not integer(established, 0, offered) or not number(limit):
        return "INVALID", "contagem SIP ou latência interna inválida"
    checks = {key: metrics.get(key) for key in ZERO_CHECKS}
    if row.get("tem_midia") is False:
        for key in ("sessoes_ng_residuais", "chamadas_audio_unilateral", "perdas_rtp_sbc"):
            checks.pop(key)
    elif row.get("tem_midia") is not True:
        return "INVALID", "escopo de mídia indefinido"
    if row.get("tem_cdr") is False:
        checks.pop("cdrs_duplicados")
    elif row.get("tem_cdr") is not True:
        return "INVALID", "escopo de CDR indefinido"
    if row.get("tem_transcoding") is False:
        checks.pop("frames_perdidos_saturacao")
    elif row.get("tem_transcoding") is not True:
        return "INVALID", "escopo de transcoding indefinido"
    if any(not integer(value, 0, 10_000_000) for value in checks.values()):
        return "INVALID", "métrica obrigatória de qualidade ausente"
    if type(metrics.get("memoria_estavel")) is not bool:
        return "INVALID", "tendência de memória indeterminada"
    observed = metrics.get("caps_oferecidos" if axis == "caps" else "sessoes_estabelecidas_min")
    load = row.get("carga")
    if not number(observed) or not integer(load, 1, MAX_RECORDED_LOAD):
        return "INVALID", "carga observada ou planejada inválida"
    failures = [key for key, count in checks.items() if count]
    if 1000 * established < 999 * offered:
        failures.append("taxa de estabelecimento")
    if limit > 5:
        failures.append("p99 de roteamento")
    if not metrics["memoria_estavel"]:
        failures.append("tendência de memória")
    if observed < load * (0.99 if axis == "caps" else 1):
        failures.append("carga não alcançada")
    if failures and row.get("origem_falha") != "sbc":
        return "INVALID", "atribuição pendente: " + ", ".join(failures)
    if failures:
        return "FAIL", ", ".join(failures)
    return "PASS", "critérios medidos atendidos"


def suggest(plan_data, rows):
    passed = {row["carga"] for row in rows if row["resultado"] == "PASS"}
    failed = {row["carga"] for row in rows if row["resultado"] == "FAIL"}
    pending = failed & passed
    if pending:
        return {"acao": "investigar_degrau_instavel", "carga": min(pending)}
    upper = min(failed, default=None)
    lower = max(passed, default=0)
    if upper is not None and lower >= upper:
        return {"acao": "investigar_resultados_nao_monotonicos"}
    if upper is None:
        remaining = [step for step in plan_data["degraus"] if step > lower]
        if remaining:
            return {"acao": "descoberta", "carga": remaining[0]}
    elif upper - lower > max(1, lower * REFINEMENT_TOLERANCE):
        return {"acao": "refinamento", "carga": (upper + lower) // 2}
    return {"acao": "validar_sustentacao" if lower else "investigar_carga_inicial", "carga": lower}


def limits(rows):
    """Resuma campanhas comparáveis com três repetições em cada janela longa."""
    groups = {}
    for row in rows:
        if row["resultado"] in {"PASS", "FAIL"}:
            identity = tuple(row[key] for key in IDENTITY)
            groups.setdefault(identity, []).append(row)
    result = []
    for identity, group in groups.items():
        passes = [row for row in group if row["resultado"] == "PASS"]
        failed_levels = {row["carga"] for row in group if row["resultado"] == "FAIL"}
        sustained = Counter(row["carga"] for row in passes if row["fase"] == "sustentacao")
        green = Counter(row["carga"] for row in passes if row["fase"] == "margem")
        first_failure = min(failed_levels, default=None)
        ceiling = max((load for load, count in sustained.items() if count >= 3
                       and (first_failure is None or load < first_failure)), default=None)
        safe = max((load for load, count in green.items() if count >= 3 and ceiling is not None
                    and load <= floor(ceiling * 0.8)), default=None)
        result.append(dict(zip(IDENTITY, identity), maximo_observado_aprovado=max(
            (row["carga"] for row in passes), default=None),
            maior_degrau_sustentado=ceiling, recomendado_validado=safe,
            primeira_falha_sbc=first_failure))
    return result


def evaluate(directory, rows, output, invalidated, plan_data=None):
    directory = directory.resolve()
    invalid = set(invalidated)
    summary, seen = [], set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            raise ValueError("cada rodada deve ter um UUID")
        run_id = row["id"]
        if str(UUID(run_id)) != run_id or run_id in seen:
            raise ValueError(f"identificador inválido ou repetido: {run_id}")
        seen.add(run_id)
        result, reason = ("INVALID", "invalidação registrada") if run_id in invalid else assess(row, directory)
        summary.append({**row, "resultado": result, "motivo": reason})
    if invalid - seen:
        raise ValueError("invalidação sem rodada correspondente")

    dynamic = Counter((key, row["evidencias"][key]["sha256"])
                      for row in summary if row["resultado"] in {"PASS", "FAIL"}
                      for key in ("sip", "gerador"))
    for row in summary:
        if row["resultado"] in {"PASS", "FAIL"} and any(
            dynamic[key, row["evidencias"][key]["sha256"]] > 1 for key in ("sip", "gerador")
        ):
            row.update(resultado="INVALID", motivo="evidência dinâmica reutilizada")

    next_step = None
    if plan_data is not None:
        keys = IDENTITY[:-1]
        if plan_data["eixo"] not in {"concorrencia", "caps"}:
            raise ValueError("a sugestão de degraus exige uma rampa de concorrência ou CAPS")
        subset = [row for row in summary if row["resultado"] in {"PASS", "FAIL"}
                  and all(row.get(key) == plan_data[key] for key in keys)
                  and row["carga"] <= plan_data["teto"]]
        if len({row["comparabilidade_sha256"] for row in subset}) > 1:
            raise ValueError("a rampa contém blocos com condições diferentes")
        next_step = suggest(plan_data, subset)

    fields = ("id", "commit", "maquina", "perfil", "engine", "fase", "eixo", "carga",
              "janela_s", "resultado", "motivo")
    if output.exists():
        raise FileExistsError(f"diretório de exportação já existe: {output}")
    with TemporaryDirectory(prefix=".luminor-export-", dir=output.parent) as temp:
        pending = Path(temp) / "export"
        pending.mkdir(mode=0o700)
        for name, data in (("resultados.json", summary), ("limites.json", limits(summary))):
            with (pending / name).open("x", encoding="utf-8") as target:
                json.dump(data, target, indent=2, ensure_ascii=False, allow_nan=False)
                target.write("\n")
        with (pending / "resultados.csv").open("x", newline="", encoding="utf-8") as target:
            writer = csv.DictWriter(target, fields, extrasaction="ignore")
            writer.writeheader()
            for row in summary:
                writer.writerow({k: "'" + v if isinstance(v, str) and v.startswith(("=", "+", "-", "@", "\t", "\r", "\n"))
                                 else v for k, v in row.items() if k in fields})
        pending.rename(output)
    return next_step


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("plan")
    command.add_argument("machine")
    command.add_argument("profile")
    command.add_argument("axis", choices=PHASE)
    command.add_argument("--cpus", type=int, required=True)
    command.add_argument("--max", type=int, required=True)
    command.add_argument("--target", type=int)
    command.add_argument("--engine", choices=sorted(ENGINES), default="nao-aplicavel")
    command = commands.add_parser("assess")
    command.add_argument("directory", type=Path, help="diretório privado dos artefatos")
    command.add_argument("output", type=Path, help="diretório de exportação novo")
    command.add_argument("--invalidate", action="append", default=[], metavar="UUID")
    command.add_argument("--plan", type=Path, help="plano da rampa para consultar o próximo degrau")
    args = parser.parse_args()
    try:
        if args.command == "plan":
            settings = read_json(HERE / "matrix.json")
            profile = {"nome": args.profile, **settings["classes"][settings["perfis"][args.profile]]}
            print(json.dumps(plan(settings, profile, args.machine, args.axis, args.cpus, args.max, args.target, args.engine),
                             indent=2, ensure_ascii=False))
        else:
            paths = sorted((args.directory / "rodadas").glob("*.json"))
            if not paths:
                raise ValueError("nenhuma rodada encontrada")
            plan_data = read_json(args.plan) if args.plan else None
            if args.plan and not isinstance(plan_data, dict):
                raise ValueError("o plano deve ser um objeto JSON")
            next_step = evaluate(args.directory, [read_json(path) for path in paths], args.output,
                                 args.invalidate, plan_data)
            if next_step is not None:
                print(json.dumps(next_step, ensure_ascii=False))
    except (KeyError, ValueError, OSError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
