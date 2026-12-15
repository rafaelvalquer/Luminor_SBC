#!/usr/bin/env python3
"""Durable publication state for the offline observability restore."""

import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import uuid


STATE = Path("/etc/luminor/sbc/observability-restore.pending")
GUARD = "zz-observability-restore.conf"
UNITS = (
    "luminor-sbc-alpha.target", "luminor-sbc-api.service", "luminor-sbc-agent.service",
    "luminor-sbc-signaling.service", "luminor-sbc-cdr-spool.service", "luminor-sbc-sip-trace.service",
    "luminor-sbc-cdr-archive-retention.service", "luminor-sbc-routing-archive-retention.service",
    "luminor-sbc-cdr-archive-retention.timer", "luminor-sbc-routing-archive-retention.timer",
)
WITNESS = "luminor_lab_recovery.observability_commit"


def atomic_write(path, body, sync_dir):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".p8-state-", delete=False) as out:
        temporary = Path(out.name)
        try:
            out.write(body)
            out.flush()
            os.fsync(out.fileno())
            if os.path.lexists(path):
                raise RuntimeError(f"restore state already exists: {path}")
            os.replace(temporary, path)
            sync_dir(path.parent)
        finally:
            temporary.unlink(missing_ok=True)


def guard_services(sync_dir):
    body = f"[Unit]\nConditionPathExists=!{STATE}\n".encode("ascii")
    for unit in UNITS:
        folder = Path("/etc/systemd/system") / (unit + ".d")
        folder.mkdir(mode=0o755, exist_ok=True)
        dropin = folder / GUARD
        if os.path.lexists(dropin):
            info = dropin.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or dropin.read_bytes() != body:
                raise RuntimeError(f"conflicting restore guard for {unit}")
        else:
            atomic_write(dropin, body, sync_dir)
        sync_dir(folder.parent)
    subprocess.run(["systemctl", "daemon-reload"], check=True)


def parent_uuid(path):
    value = subprocess.check_output(
        ["findmnt", "--noheadings", "--output", "UUID", "--target", str(path)], text=True).strip()
    if not value:
        raise RuntimeError(f"restore filesystem must have a UUID: {path}")
    return str(uuid.UUID(value))


def fingerprint(path):
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(descriptor, "rb") as data:
        info = os.fstat(data.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise RuntimeError(f"unexpected restore pathname: {path}")
        return {
            "inode": info.st_ino, "uid": info.st_uid, "gid": info.st_gid,
            "mode": stat.S_IMODE(info.st_mode), "bytes": info.st_size,
            "sha256": hashlib.file_digest(data, "sha256").hexdigest(),
        }


def cluster_identity(db):
    result = db("pg", "-c", "SELECT system_identifier, (SELECT oid FROM pg_database "
                "WHERE datname=current_database()), pg_is_in_recovery(), current_setting('fsync'), "
                "current_setting('synchronous_commit'), (SELECT count(*) FROM pg_stat_activity "
                "WHERE datname=current_database() AND pid<>pg_backend_pid()) FROM pg_control_system()",
                check=True, stdout=subprocess.PIPE).stdout.strip().split("|")
    if len(result) != 6 or result[2:] != ["f", "on", "on", "0"]:
        raise RuntimeError("restore requires the primary PostgreSQL cluster with durable commit")
    return result[:2]


def prepare(stage, db, sync_dir):
    if os.path.lexists(STATE):
        raise RuntimeError("recover the previous restore before continuing")
    guard_services(sync_dir)
    files = []
    for temporary, destination, original in stage:
        parent = destination.parent.resolve(strict=True)
        final = parent / destination.name
        reserve = parent / temporary.name
        old = fingerprint(final)
        new = fingerprint(reserve)
        if new is None or (original is None) != (old is None):
            raise RuntimeError(f"restore target changed before recording intent: {final.name}")
        if old is not None and (final.lstat().st_dev, old["inode"]) != original:
            raise RuntimeError(f"restore target identity changed: {final.name}")
        sync_dir(parent)
        files.append({"final": str(final), "reserve": str(reserve), "volume": parent_uuid(parent),
                      "original": old, "new": new})
    state = {"format": 1, "token": str(uuid.uuid4()), "cluster": cluster_identity(db), "files": files}
    atomic_write(STATE, (json.dumps(state, sort_keys=True) + "\n").encode("utf-8"), sync_dir)
    return state


def load_state():
    info = STATE.lstat()
    if (info.st_mode, info.st_uid, info.st_gid, info.st_nlink) != (stat.S_IFREG | 0o600, 0, 0, 1):
        raise RuntimeError("invalid restore state file")
    state = json.loads(STATE.read_text(encoding="utf-8"))
    if state["format"] != 1 or str(uuid.UUID(state["token"])) != state["token"]:
        raise RuntimeError("invalid restore state identity")
    return state


def committed(state, db):
    if cluster_identity(db) != state["cluster"]:
        raise RuntimeError("restore cluster identity changed")
    exists = db("pg", "-c", f"SELECT to_regclass('{WITNESS}') IS NOT NULL",
                check=True, stdout=subprocess.PIPE).stdout.strip()
    if exists == "f":
        return False
    if exists != "t":
        raise RuntimeError("cannot read PostgreSQL restore witness")
    token = state["token"]
    status = db("pg", "-c", f"SELECT EXISTS (SELECT FROM {WITNESS} WHERE token='{token}'::uuid)",
                check=True, stdout=subprocess.PIPE).stdout.strip()
    if status not in ("t", "f"):
        raise RuntimeError("invalid PostgreSQL restore witness")
    return status == "t"


def settle(state, did_commit, rename, sync_dir):
    actions = []
    for entry in state["files"]:
        final, reserve = (Path(entry[key]) for key in ("final", "reserve"))
        if final.parent != reserve.parent or parent_uuid(final.parent) != entry["volume"]:
            raise RuntimeError(f"restore filesystem changed: {final.parent}")
        old, new = entry["original"], entry["new"]
        published, staged = fingerprint(final), fingerprint(reserve)
        if did_commit:
            if published != new or staged not in (old, None):
                raise RuntimeError(f"committed restore file differs: {final}")
            actions.append((final, reserve, None))
        elif published == old and staged in (new, None):
            actions.append((final, reserve, None))
        elif published == new and staged == old:
            actions.append((final, reserve, "remove" if old is None else "exchange"))
        else:
            raise RuntimeError(f"unrecognized restore publication state: {final}")

    for final, reserve, undo in reversed(actions):
        if undo == "remove":
            final.unlink()
        elif undo == "exchange":
            rename(final, reserve, 2)  # RENAME_EXCHANGE
        reserve.unlink(missing_ok=True)
        sync_dir(final.parent)
    STATE.unlink()
    sync_dir(STATE.parent)
