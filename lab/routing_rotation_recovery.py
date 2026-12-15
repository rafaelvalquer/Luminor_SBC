"""Restartable rotation state for the isolated Routing Trace proof."""

import fcntl
import json
import os
from pathlib import Path
import signal
import stat


def identity(info):
    return info.st_dev, info.st_ino


def sidecar(path, suffix):
    return path.with_name(path.name + suffix)


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def sync_predecessor(path):
    with path.open("rb") as stream:
        if os.fstat(stream.fileno()).st_size:
            stream.seek(-1, os.SEEK_END)
            if stream.read(1) != b"\n":
                raise RuntimeError("cannot seal a partial journal record")
        os.fsync(stream.fileno())


def slot(path, owner):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if info.st_nlink != 1 or info.st_mode != (stat.S_IFREG | 0o640) or (info.st_uid, info.st_gid) != owner:
        raise RuntimeError(f"invalid journal file: {path}")
    return identity(info)


def cut_at(phase, cut):
    if phase == cut:
        os.kill(os.getpid(), signal.SIGKILL)


def snapshot(journal, owner):
    return {name: slot(sidecar(journal, suffix), owner) for name, suffix in
            (("active", ""), ("prepared", ".next"), ("pending", ".pending"), ("sealed", ".sealed"))}


def classify(files, manifest):
    predecessor = tuple(manifest["predecessor"])
    successor = tuple(manifest["successor"])
    layout = tuple(files[name] for name in ("active", "prepared", "pending", "sealed"))
    if predecessor != successor:
        for phase, expected in (
            ("prepared", (predecessor, successor, None, None)),
            ("staged", (predecessor, None, successor, None)),
            ("exchanged", (successor, None, predecessor, None)),
            ("sealed", (successor, None, None, predecessor)),
        ):
            if layout == expected:
                return phase
    raise RuntimeError(f"journal files disagree with rotation manifest: {files}")


def read_manifest(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (info.st_nlink != 1 or info.st_mode != (stat.S_IFREG | 0o600) or info.st_uid != os.geteuid()
                or not 0 < info.st_size <= 512):
            raise RuntimeError("invalid manifest metadata")
        return json.load(stream)


def resume(journal, writer_identity, rename, reopen, cut="none"):
    lock_path = sidecar(journal, ".rotation.lock")
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "rb") as lock:
        info = os.fstat(lock.fileno())
        if info.st_uid != os.geteuid() or info.st_nlink != 1 or info.st_mode != (stat.S_IFREG | 0o600):
            raise RuntimeError("invalid rotation lock")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return rotation_locked(journal, writer_identity, rename, reopen, cut)


def rotation_locked(journal, writer_identity, rename, reopen, cut):
    active = journal.lstat()
    owner = active.st_uid, active.st_gid
    manifest_path = sidecar(journal, ".rotation.json")
    manifest_stage = sidecar(journal, ".rotation.stage")
    prepared = sidecar(journal, ".next")
    prepared_stage = sidecar(journal, ".next.stage")
    pending = sidecar(journal, ".pending")
    sealed = sidecar(journal, ".sealed")
    files = snapshot(journal, owner)
    try:
        manifest = read_manifest(manifest_path)
    except FileNotFoundError:
        if files["pending"] or files["sealed"] or not files["active"]:
            raise RuntimeError("cannot initiate rotation alongside an unfinished or retained segment")
        if not files["prepared"]:
            descriptor = os.open(prepared_stage, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
            with os.fdopen(descriptor, "wb") as successor:
                info = os.fstat(successor.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != 0
                        or info.st_uid not in (os.geteuid(), owner[0])):
                    raise RuntimeError("invalid staged successor")
                os.fchown(successor.fileno(), *owner)
                os.fchmod(successor.fileno(), 0o640)
                os.fsync(successor.fileno())
            rename(prepared_stage, prepared, 1)
            sync_directory(journal.parent)
        if prepared.stat().st_size != 0:
            raise RuntimeError("prepared successor already has data")
        # A stage without a committed manifest cannot have reached exchange.
        if os.path.lexists(manifest_stage):
            info = manifest_stage.lstat()
            if info.st_uid != os.geteuid() or info.st_nlink != 1 or info.st_mode != (stat.S_IFREG | 0o600):
                raise RuntimeError("invalid staged rotation manifest")
            manifest_stage.unlink()
        manifest = {"predecessor": list(files["active"]), "successor": list(slot(prepared, owner)),
                    "writer_start": writer_identity}
        descriptor = os.open(manifest_stage, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            json.dump(manifest, stream)
            stream.flush()
            os.fsync(stream.fileno())
        rename(manifest_stage, manifest_path, 1)  # RENAME_NOREPLACE
        sync_directory(journal.parent)
        cut_at("manifest", cut)
    if manifest["writer_start"] != writer_identity:
        raise RuntimeError("OpenSIPS writer changed during the rotation")

    phase = classify(snapshot(journal, owner), manifest)
    if phase == "prepared":
        rename(prepared, pending, 1)
        sync_directory(journal.parent)
        phase = "staged"
        cut_at("pending", cut)
    if phase == "staged":
        rename(journal, pending, 2)  # RENAME_EXCHANGE
        sync_directory(journal.parent)
        phase = "exchanged"
        cut_at("exchange", cut)
    if phase == "exchanged":
        reopen(tuple(manifest["predecessor"]))
        cut_at("mi", cut)
        sync_predecessor(pending)
        rename(pending, sealed, 1)
        sync_directory(journal.parent)
        cut_at("sealed", cut)
    if classify(snapshot(journal, owner), manifest) != "sealed":
        raise RuntimeError("rotation did not reach a sealed predecessor")
    return manifest
