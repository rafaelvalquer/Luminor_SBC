#!/usr/bin/env python3
"""Durable publication state for the offline observability restore."""

import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import uuid


STATE = Path("/etc/luminor/sbc/observability-restore.pending")
GUARD = "zz-observability-restore.conf"
UNITS = (
    "luminor-sbc-alpha.target", "luminor-sbc-api.service", "luminor-sbc-agent.service",
    "luminor-sbc-signaling.service", "luminor-sbc-cdr-spool.service", "luminor-sbc-sip-trace.service",
    "luminor-sbc-cdr-archive-retention.service", "luminor-sbc-routing-archive-retention.service",
    "luminor-sbc-cdr-archive-retention.timer", "luminor-sbc-routing-archive-retention.timer",
)
W2_UNITS = (
    "luminor-sbc-media.service", "luminor-sbc-rtcp-capture.service", "luminor-sbc-rtcp-admission.service",
    "luminor-sbc-rtcp-window-archive-retention.service", "luminor-sbc-rtcp-window-archive-retention.timer",
)
STANDARD_UNIT = "luminor-sbc-media-standard.service"
WITNESS = "luminor_lab_recovery.observability_commit"


def atomic_write(path, body, sync_dir, successor=None):
    # No named inode exists until the complete record has reached disk.
    with os.fdopen(os.open(path.parent, os.O_TMPFILE | os.O_WRONLY, 0o600), "wb") as out:
        os.fchown(out.fileno(), -1, os.getegid())
        out.write(body)
        out.flush()
        os.fsync(out.fileno())
        link = path if successor is None else successor
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.linkat(-100, os.fsencode(f"/proc/self/fd/{out.fileno()}"),
                       -100, os.fsencode(link), 0x400):  # AT_FDCWD, AT_SYMLINK_FOLLOW
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error), link)
        if successor is not None:
            os.replace(successor, path)
        sync_dir(path.parent)


def seal_path(state):
    return STATE.with_name(".p8-seal-" + state["token"])


def write_state(state, sync_dir, successor=None):
    body = (json.dumps(state, sort_keys=True) + "\n").encode("utf-8")
    atomic_write(STATE, body, sync_dir, successor)


def guard_services(sync_dir, *, w2=False, media_pair=None):
    body = f"[Unit]\nConditionPathExists=!{STATE}\n".encode("ascii")
    units = UNITS + (W2_UNITS if w2 else ())
    if media_pair is not None:
        units += (STANDARD_UNIT,)
    for unit in units:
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


def prepare(stage, token, db, sync_dir, *, w2=False, media_codec_history=False,
            media_offer_refusal_history=False, routing_relay_affinity=False, media_pair=None):
    if os.path.lexists(STATE):
        raise RuntimeError("recover the previous restore before continuing")
    guard_services(sync_dir, w2=w2, media_pair=media_pair)
    files = []
    for index, (_, destination, owner, original) in enumerate(stage):
        parent = destination.parent.resolve(strict=True)
        final = parent / destination.name
        reserve = parent / f".restore-{token}-{index}"
        old = fingerprint(final)
        if os.path.lexists(reserve) or (original is None) != (old is None):
            raise RuntimeError(f"restore target changed before recording intent: {final.name}")
        if old is not None and (final.lstat().st_dev, old["inode"]) != original:
            raise RuntimeError(f"restore target identity changed: {final.name}")
        info = parent.stat()
        initial_gid = info.st_gid if info.st_mode & stat.S_ISGID else 0
        files.append({"final": str(final), "reserve": str(reserve), "volume": parent_uuid(parent),
                      "original": old, "owner": owner, "initial_gid": initial_gid})
    state = {"format": 1, "phase": "preparing", "token": token,
             "cluster": cluster_identity(db), "files": files}
    if media_codec_history:
        state["media_codec_history"] = True
    if media_offer_refusal_history:
        state["media_offer_refusal_history"] = True
    if routing_relay_affinity:
        state["routing_relay_affinity"] = True
    if media_pair is not None:
        state["media_pair_sha256"] = media_pair
    write_state(state, sync_dir)
    return state


def seal(state, sync_dir, *, expected_digests=None):
    for entry in state["files"]:
        final, reserve = paths(entry)
        if fingerprint(final) != entry["original"]:
            raise RuntimeError(f"restore destination changed during preparation: {final}")
        new = fingerprint(reserve)
        if new is None or [new["uid"], new["gid"], new["mode"]] != list(entry["owner"]):
            raise RuntimeError(f"invalid staged restore file: {reserve}")
        if expected_digests is not None and entry["final"] in expected_digests:
            if new["sha256"] != expected_digests[entry["final"]]:
                raise RuntimeError(f"staged restore configuration checksum changed: {final.name}")
        entry["new"] = new
        sync_dir(final.parent)
    state["phase"] = "prepared"
    write_state(state, sync_dir, seal_path(state))

def load_state():
    info = STATE.lstat()
    if (info.st_mode, info.st_uid, info.st_gid, info.st_nlink) != (stat.S_IFREG | 0o600, 0, 0, 1):
        raise RuntimeError("invalid restore state file")
    state = json.loads(STATE.read_text(encoding="utf-8"))
    if (state["format"] != 1 or state.get("phase", "prepared") not in ("preparing", "prepared")
            or type(state.get("media_codec_history", False)) is not bool
            or type(state.get("media_offer_refusal_history", False)) is not bool
            or type(state.get("routing_relay_affinity", False)) is not bool
            or ("media_pair_sha256" in state and
                (not isinstance(state["media_pair_sha256"], str)
                 or not re.fullmatch(r"[0-9a-f]{64}", state["media_pair_sha256"])))
            or str(uuid.UUID(state["token"])) != state["token"]):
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


def paths(entry):
    final, reserve = (Path(entry[key]) for key in ("final", "reserve"))
    if final.parent != reserve.parent or parent_uuid(final.parent) != entry["volume"]:
        raise RuntimeError(f"restore filesystem changed: {final.parent}")
    return final, reserve


def discard_preparation(state, sync_dir):
    planned = []
    for index, entry in enumerate(state["files"]):
        final, reserve = paths(entry)
        if reserve.name != f".restore-{state['token']}-{index}" or fingerprint(final) != entry["original"]:
            raise RuntimeError(f"restore target changed during interrupted preparation: {final}")
        if os.path.lexists(reserve):
            info = reserve.lstat()
            uid, gid, mode = entry["owner"]
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or (info.st_uid, info.st_gid) not in ((0, entry.get("initial_gid", 0)), (uid, gid))
                    or stat.S_IMODE(info.st_mode) not in (0o600, mode)):
                raise RuntimeError(f"unexpected temporary restore file: {reserve}")
        planned.append(reserve)
    successor = seal_path(state)
    if os.path.lexists(successor):
        info = successor.lstat()
        if (info.st_mode, info.st_uid, info.st_gid, info.st_nlink) != (stat.S_IFREG | 0o600, 0, 0, 1):
            raise RuntimeError("invalid staged restore record")
        planned.append(successor)
    for reserve in planned:
        reserve.unlink(missing_ok=True)
    for parent in {path.parent for path in planned}:
        sync_dir(parent)
    STATE.unlink()
    sync_dir(STATE.parent)

def settle(state, did_commit, rename, sync_dir, *, after_rollback_exchange=None):
    actions = []
    for entry in state["files"]:
        final, reserve = paths(entry)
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
        if undo == "exchange" and after_rollback_exchange is not None:
            after_rollback_exchange(final)
    STATE.unlink()
    sync_dir(STATE.parent)
