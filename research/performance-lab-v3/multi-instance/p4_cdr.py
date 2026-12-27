"""Reconcilia SIP, o journal do OpenSIPS e CDRs confirmados pelo PostgreSQL P4."""

import hashlib
import json
import os
import re
import secrets
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path


LIMIT = 256 * 1024
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def validate_cdr_credentials(credentials, arm):
    from p4_inventory import validate_management_credentials

    credentials = Path(credentials)
    validate_management_credentials(credentials, arm)
    dsn = credentials / "cdr-db-url"
    if dsn.resolve() != dsn or not dsn.is_file() or dsn.stat().st_mode & 0o077:
        raise ValueError("arquivo DSN do writer CDR inválido na fixture P4")
    suffix = re.escape(arm)
    if not re.fullmatch(rf"host=/shared/socket dbname=luminor_p4_{suffix} user=luminor_p4_cdr_{suffix} "
                        r"password=[0-9a-f]{48} sslmode=disable\s*", dsn.read_text()):
        raise ValueError("DSN do writer CDR fora da fixture PostgreSQL descartável do P4")
    return dsn


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def parse_journal_record(line):
    if line.startswith(b"@LUMINOR-CDR/2@|"):
        _, checksum, frame = line.split(b"|", 2)
        content, end = frame.rsplit(b"|", 1)
        if end != b"@END!" or checksum != digest(content).encode("ascii"):
            raise ValueError("checksum do journal CDR v2 divergente")
        format_name = "v2"
    else:
        content = line
        format_name = "v1"
    node, boot, call, origin, worker, kind, seq, sec, micros, code, _, attempt = content.decode("ascii").split("|")
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", node)
            or not re.fullmatch(r"[0-9a-f]{32}", boot)
            or any(not re.fullmatch(r"[0-9a-f]{64}", value) for value in (call, origin))
            or any(not value.isdecimal() for value in (worker, seq, sec, micros, code, attempt))
            or not 0 <= int(micros) < 1_000_000):
        raise ValueError("identidade ou contador inválido no journal CDR")
    return format_name, {"node": node, "boot": boot, "logical_call": call, "origin": origin,
                         "leg": "egress" if int(attempt) else "", "attempt": int(attempt),
                         "phase": kind, "producer_sequence": int(seq),
                         "observed_us": int(sec) * 1_000_000 + int(micros), "sip_response": int(code) or None}


def parse_journal(raw):
    if not raw or not raw.endswith(b"\n"):
        raise ValueError("journal CDR vazio ou com linha parcial")
    rows = []
    formats = set()
    for line in raw.splitlines():
        format_name, row = parse_journal_record(line)
        formats.add(format_name)
        rows.append(row)
    if len(formats) != 1:
        raise ValueError("formatos misturados no journal CDR")
    return formats.pop(), rows


def correlate_dialogs(lanes, rows):
    if len(lanes) != 4:
        raise ValueError("prova CDR espera quatro trunks P4")
    expected = {}
    for lane in lanes:
        for key, final in (("active_sip", 200), ("cancelled_sip", 487)):
            call_id = lane[key][0]
            origin = digest(call_id.encode("utf-8"))
            if origin in expected:
                raise ValueError("Call-ID de ingresso repetido entre os diálogos P4")
            expected[origin] = (call_id, final)

    by_origin = defaultdict(list)
    for row in rows:
        by_origin[row["origin"]].append(row)
    if by_origin.keys() != expected.keys():
        raise ValueError("journal CDR diverge dos Call-IDs SIP estabelecidos e cancelados")

    calls = []
    for origin, (call_id, final) in expected.items():
        events = by_origin[origin]
        logical_ids = {identity(row) for row in events}
        kinds = {row["producer_sequence"]: (row["leg"], row["attempt"], row["phase"], row["sip_response"])
                 for row in events}
        phases = {1: ("", 0, "cdr.started", None), 3: ("", 0, "cdr.ended", final),
                  4: ("egress", 1, "cdr.started", None), 5: ("egress", 1, "cdr.ended", final)}
        if final == 200:
            phases[2] = ("", 0, "cdr.answered", 200)
        if len(logical_ids) != 1 or len(events) != len(phases) or kinds != phases:
            raise ValueError(f"fases CDR inesperadas no diálogo SIP {call_id}")
        ordered = {row["producer_sequence"]: row["observed_us"] for row in events}
        if not (ordered[1] <= ordered[4] <= ordered[5] and ordered[1] <= ordered[3]
                and (2 not in ordered or ordered[1] <= ordered[2] <= ordered[3])):
            raise ValueError(f"cronologia CDR inválida no diálogo SIP {call_id}")
        calls.append({"call_id": call_id, "origin_sha256": origin, "final_sip_code": final,
                      "milestones": events})
    if len({identity(call["milestones"][0]) for call in calls}) != len(calls):
        raise ValueError("CDRs lógicos compartilhados entre Call-IDs SIP distintos")
    return calls


def identity(row):
    return row["node"], row["boot"], row["logical_call"]


def milestone_key(row):
    return (*identity(row), row["leg"], row["attempt"], row["phase"], row["producer_sequence"],
            row["observed_us"], row["sip_response"])


def event_id(node, boot, call, sequence):
    # Ordem de campos do struct Go Identity. Os valores da fixture são ASCII seguros.
    key = {"Node": node, "Boot": boot, "Call": call, "Sequence": sequence}
    return digest(json.dumps(key, separators=(",", ":")).encode("ascii")) + ".cdr"


def persisted_event(row):
    event = row["event"]
    ids = event["Identity"]
    if row["id"] != event_id(ids["Node"], ids["Boot"], ids["Call"], ids["Sequence"]):
        raise ValueError("hash de identidade do evento PostgreSQL divergente")
    cdr = event["CDR"]
    difference = datetime.fromisoformat(cdr["observed_at"]) - EPOCH
    observed_us = (difference.days * 86_400 + difference.seconds) * 1_000_000 + difference.microseconds
    return {"node": ids["Node"], "boot": ids["Boot"], "logical_call": ids["Call"],
            "leg": event["Leg"], "attempt": event["Attempt"], "phase": event["Kind"],
            "producer_sequence": ids["Sequence"], "observed_us": observed_us, "sip_response": cdr.get("sip_response")}


def verify_snapshot(snapshot, rows):
    identities = {identity(row) for row in rows}
    if snapshot["counts"] != {"sessions": len(identities), "events": len(rows), "milestones": len(rows)}:
        raise ValueError("cardinalidade CDR do PostgreSQL divergente")
    expected = {milestone_key(row) for row in rows}
    for name, observed in (("eventos", [persisted_event(row) for row in snapshot["events"]]),
                           ("marcos", snapshot["milestones"])):
        if len(observed) != len(rows) or {milestone_key(row) for row in observed} != expected:
            raise ValueError(f"{name} PostgreSQL divergem do journal CDR")
    sessions = snapshot["sessions"]
    if len(sessions) != len(identities) or {identity(row) for row in sessions} != identities:
        raise ValueError("projeção de sessões PostgreSQL diverge do journal CDR")


def read_limited(path):
    with path.open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError(f"evidência CDR excede {LIMIT} bytes")
    return raw


def read_snapshot(directory, deadline, *, mode="audit"):
    token = secrets.token_hex(16)
    request = directory / f"cdr-{mode}.request"
    temporary = directory / f"cdr-{mode}.{token}"
    # Ambos os lados publicam por rename no mesmo volume descartável.
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        stream.write(token)
    temporary.replace(request)
    while time.monotonic() < deadline:
        try:
            response = json.loads(read_limited(directory / f"cdr-{mode}.json"))
        except FileNotFoundError:
            response = {}
        if response.get("token") == token:
            return response
        time.sleep(0.1)
    raise ValueError("PostgreSQL P4 não publicou o snapshot CDR solicitado")


def wait_projection(directory, rows, deadline):
    while True:
        snapshot = read_snapshot(directory, deadline)
        if snapshot["counts"]["events"] >= len(rows) or time.monotonic() >= deadline:
            verify_snapshot(snapshot, rows)
            return snapshot["counts"]


def verify_active_projection(directory, journal_path, active_calls, *, timeout=8):
    deadline = time.monotonic() + timeout
    expected = {1: ("cdr.started", None), 2: ("cdr.answered", 200),
                4: ("cdr.started", None), 5: ("cdr.ended", 200)}
    while True:
        raw = read_limited(journal_path)
        _, rows = parse_journal(raw) if raw.endswith(b"\n") else (None, [])
        calls = defaultdict(dict)
        for row in rows:
            calls[identity(row)][row["producer_sequence"]] = (row["phase"], row["sip_response"])
        if len(rows) == active_calls * len(expected) and len(calls) == active_calls and all(
                phases == expected for phases in calls.values()):
            break
        if time.monotonic() >= deadline:
            raise ValueError("journal CDR não confirmou os diálogos ativos antes de CANCEL e BYE")
        time.sleep(0.1)
    counts = wait_projection(directory, rows, deadline)
    return {"status": "PASS", "postgres": counts, "origin_sha256": sorted({row["origin"] for row in rows})}


def verify_cdr(directory, lanes, journal_path, *, timeout=12):
    """Depois do último BYE, aguarda commit durável do lote antes de provar igualdade."""
    directory, journal_path = Path(directory), Path(journal_path)
    deadline = time.monotonic() + timeout
    while True:
        try:
            journal = read_limited(journal_path)
            format_name, rows = parse_journal(journal)
            calls = correlate_dialogs(lanes, rows)
            break
        except (FileNotFoundError, ValueError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.1)
    counts = wait_projection(directory, rows, deadline)
    return {"status": "PASS", "journal": {"format": format_name, "sha256": digest(journal),
                                            "bytes": len(journal), "records": len(rows)},
            "postgres": counts, "calls": calls}


def read_load_cdr_counts(credentials, *, timeout=8):
    """Amostra os commits do CDR durante a carga sem exportar eventos nem calcular hashes."""
    snapshot = read_snapshot(Path(credentials), time.monotonic() + timeout, mode="counts")
    return snapshot["counts"]


class IncompleteLoadJournal(ValueError):
    """O produtor ainda pode publicar eventos ao fim da carga."""


def summarize_load_journal(path, completed):
    phases = {1: ("", 0, "cdr.started", None), 2: ("", 0, "cdr.answered", 200),
              3: ("", 0, "cdr.ended", 200), 4: ("egress", 1, "cdr.started", None),
              5: ("egress", 1, "cdr.ended", 200)}
    expected_events = completed * len(phases)
    milestones, events = [], []
    sequences, origins = defaultdict(set), {}
    formats, nodes = set(), set()
    journal_hash = hashlib.sha256()
    bytes_read = 0
    with path.open("rb") as stream:
        while line := stream.readline(2048):
            if not line.endswith(b"\n"):
                if len(line) == 2048:
                    raise ValueError("registro longo demais no journal CDR de carga")
                raise IncompleteLoadJournal("registro CDR parcial ao fim do journal")
            journal_hash.update(line)
            bytes_read += len(line)
            format_name, row = parse_journal_record(line[:-1])
            formats.add(format_name)
            key = identity(row)
            nodes.add(key[:2])
            seq = row["producer_sequence"]
            phase = row["leg"], row["attempt"], row["phase"], row["sip_response"]
            if phases.get(seq) != phase or seq in sequences[key]:
                raise ValueError(f"fase ou sequência CDR inesperada para o diálogo {key[2]}: {seq}")
            sequences[key].add(seq)
            if origins.setdefault(row["origin"], key) != key:
                raise ValueError("digest Call-ID do journal associado a mais de um CDR lógico")
            # Mesma serialização do resumo SQL, com campos ASCII delimitados e nulos explícitos.
            canonical = "|".join("-" if value is None else str(value) for value in milestone_key(row)).encode("ascii")
            milestones.append(canonical)
            events.append(event_id(*key, seq).encode("ascii") + b"|" + canonical)
            if len(events) > expected_events or len(sequences) > completed:
                raise ValueError("journal CDR contém eventos ou diálogos além da contagem concluída")
        stat = os.fstat(stream.fileno())

    if len(events) < expected_events:
        raise IncompleteLoadJournal(f"journal CDR contém {len(events)} de {expected_events} eventos esperados")
    if bytes_read != stat.st_size:
        raise IncompleteLoadJournal("journal CDR mudou durante a leitura")
    if len(formats) != 1 or len(nodes) != 1 or len(origins) != completed or len(sequences) != completed or any(
            seen != phases.keys() for seen in sequences.values()):
        raise ValueError("journal CDR não prova um diálogo completo por Call-ID e uma geração OpenSIPS")
    sessions = ["|".join(key).encode("ascii") for key in sequences]
    expected = {
        "counts": {"sessions": completed, "events": expected_events, "milestones": expected_events},
        "sha256": {"sessions": digest(b"\n".join(sorted(sessions))), "events": digest(b"\n".join(sorted(events))),
                   "milestones": digest(b"\n".join(sorted(milestones)))},
    }
    journal = {"format": next(iter(formats)), "sha256": journal_hash.hexdigest(), "bytes": bytes_read,
               "records": expected_events, "node": next(iter(nodes))[0], "boot": next(iter(nodes))[1]}
    return expected, journal, stat


def spool_drain(state_dir, journal_stat):
    try:
        cursor = json.loads(read_limited(state_dir / ".evi-journal-cursor"))
    except FileNotFoundError:
        return None
    if (cursor["Device"], cursor["Inode"]) != (journal_stat.st_dev, journal_stat.st_ino):
        raise ValueError("cursor do spool aponta para outro journal CDR")
    if cursor.get("FrameGaps", 0) or cursor.get("FrameGapBytes", 0) or cursor.get("FrameSeparatorPending"):
        raise ValueError("cursor do spool registrou lacuna no journal CDR")
    pending = sum(path.suffix == ".cdr" or path.name == ".staged" for path in state_dir.iterdir())
    return {"cursor_bytes": cursor["Offset"], "journal_bytes": journal_stat.st_size, "pending_events": pending}


def verify_load_cdr(credentials, journal_path, completed, *, timeout=30, state_dir=None):
    """Reconcilia todos os eventos e marcos Bridge com SQL de resposta de tamanho constante."""
    if type(completed) is not int or completed < 1:
        raise ValueError("prova CDR de carga exige contagem positiva de diálogos concluídos")
    directory, journal_path = Path(credentials), Path(journal_path)
    deadline = time.monotonic() + timeout
    while True:
        try:
            expected, journal, stat = summarize_load_journal(journal_path, completed)
            break
        except (FileNotFoundError, IncompleteLoadJournal):
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.25)
    while True:
        snapshot = read_snapshot(directory, deadline, mode="summary")
        counts = snapshot["counts"]
        if any(counts[key] > value for key, value in expected["counts"].items()):
            raise ValueError(f"PostgreSQL contém CDRs extras: {counts}")
        if counts == expected["counts"]:
            if snapshot["sha256"] != expected["sha256"]:
                raise ValueError("identidades, eventos e marcos do PostgreSQL divergem do journal CDR")
            break
        if time.monotonic() + 0.25 >= deadline:
            raise ValueError(f"PostgreSQL não confirmou todos os CDRs: {counts}")
        time.sleep(0.25)
    evidence = {"status": "PASS", "journal": journal, "postgres": counts, "sha256_by_relation": snapshot["sha256"]}
    if state_dir is not None:
        while True:
            spool = spool_drain(Path(state_dir), stat)
            if spool is not None and spool["cursor_bytes"] == spool["journal_bytes"] and not spool["pending_events"]:
                evidence["spool"] = spool
                break
            if time.monotonic() >= deadline:
                raise ValueError(f"spool CDR não drenou após o commit PostgreSQL: {spool}")
            time.sleep(0.25)
    if (current := journal_path.stat()).st_ino != stat.st_ino or current.st_mtime_ns != stat.st_mtime_ns or current.st_size != stat.st_size:
        raise ValueError("journal CDR mudou durante a reconciliação")
    return evidence
