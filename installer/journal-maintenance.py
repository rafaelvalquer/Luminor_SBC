#!/usr/bin/python3 -I
"""Rotate and archive a provisioned Luminor journal in a maintenance window."""

import argparse
from contextlib import contextmanager
import ctypes
import fcntl
import grp
import json
import os
from pathlib import Path
import pwd
import re
import shlex
import stat
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import journal_rotation_recovery as rotation  # noqa: E402


BASE = Path("/etc/luminor/sbc")
WRITER_LOCK = Path("/run/lock/luminor-sbc-journal-writer.lock")
SIGNALING = "luminor-sbc-signaling.service"
SPOOL = "luminor-sbc-cdr-spool.service"
OFFLINE_WRITER = "maintenance-offline-v1"
DEPLOY_LOCK = BASE / "opensips.cfg.deployment-lock"
CURSOR = ".evi-journal-cursor"
STATES = {
    "cdr": Path("/var/lib/luminor-cdr-spool"),
    "routing": Path("/var/lib/luminor-cdr-routing"),
}


def rename(source, destination, flags):
    libc = ctypes.CDLL(None, use_errno=True)
    at_fdcwd = -100
    if libc.renameat2(at_fdcwd, os.fsencode(source), at_fdcwd, os.fsencode(destination), flags) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(source), None, str(destination))


def read_private(path, owner, limit):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if info.st_mode != (stat.S_IFREG | 0o600) or info.st_uid != owner or info.st_nlink != 1:
            raise RuntimeError(f"invalid private file: {path}")
        contents = stream.read(limit + 1)
    if not 0 < len(contents) <= limit:
        raise RuntimeError(f"invalid private file size: {path}")
    return contents


def settings(path):
    result = {}
    for line in read_private(path, 0, 4096).decode("ascii").splitlines():
        key, found, value = line.partition("=")
        if not found or key in result or not key.startswith("LUMINOR_OBSERVABILITY_") or not value:
            raise RuntimeError("invalid provisioned observability contract")
        result[key] = value
    return result


def canonical_directory(path):
    if not path.is_absolute() or path.resolve(strict=True) != path or not path.is_dir():
        raise RuntimeError(f"expected an absolute, canonical directory: {path}")
    return path.stat()


def mount_device(path):
    info = canonical_directory(path)
    if (info.st_uid != 0 or stat.S_IMODE(info.st_mode) & 0o022 or not path.is_mount()
            or info.st_dev in (Path("/").stat().st_dev, Path("/var/lib").stat().st_dev)):
        raise RuntimeError(f"expected a separate root-owned mount: {path}")
    return info.st_dev


def provisioned_journal(stream, config, owner):
    suffix = "CDR" if stream == "cdr" else "ROUTING"
    configured = Path(config.get(f"LUMINOR_OBSERVABILITY_{suffix}_JOURNAL", ""))
    root = configured.parent.parent
    device = mount_device(root)
    directory = root / stream
    info = canonical_directory(directory)
    if (configured != directory / "events.log" or info.st_dev != device
            or (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) != (*owner, 0o750)
            or not rotation.slot(configured, owner) or configured.lstat().st_dev != device):
        raise RuntimeError("invalid provisioned journal path or metadata")
    return configured, device


@contextmanager
def locked_file(path, mode, create, group=0):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    if create:
        flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
    descriptor = os.open(path, flags, mode)
    try:
        info = os.fstat(descriptor)
        if (info.st_mode != (stat.S_IFREG | mode) or
                (info.st_uid, info.st_gid, info.st_nlink) != (0, group, 1)):
            raise RuntimeError(f"invalid lock file: {path}")
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(descriptor)


@contextmanager
def locked_state(path, owner, *, require_drained):
    canonical_directory(path)
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(descriptor)
        if info.st_uid != owner or stat.S_IMODE(info.st_mode) != 0o700:
            raise RuntimeError("invalid spool state directory")
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if require_drained and os.listdir(descriptor) != [CURSOR]:
            raise RuntimeError("spool must be drained and have a committed checkpoint")
        yield
    finally:
        os.close(descriptor)


def unit_status(unit):
    command = ["/usr/bin/systemctl", "show", "--property=ActiveState,MainPID,ControlPID,LoadState,KillMode,Environment", unit]
    raw = subprocess.check_output(command, text=True, stderr=subprocess.DEVNULL, timeout=5)
    return dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)


def require_stopped():
    for unit in (SIGNALING, SPOOL):
        status = unit_status(unit)
        if (status.get("LoadState") != "loaded" or status.get("ActiveState") not in ("inactive", "failed")
                or status.get("MainPID") != "0" or status.get("ControlPID") != "0"):
            raise RuntimeError(f"stop {unit} before journal maintenance")
        if unit == SIGNALING:
            expected = f"LUMINOR_OBSERVABILITY_WRITER_LOCK={WRITER_LOCK}"
            if (status.get("KillMode") != "control-group"
                    or expected not in shlex.split(status.get("Environment", ""))):
                raise RuntimeError("the signaling writer lock is not provisioned")


def cursor_passed(journal, cursor):
    active = journal.lstat()
    return ((cursor["Device"], cursor["Inode"]) == rotation.identity(active)
            and 0 <= cursor["Offset"] <= active.st_size)


def durable_rotate(journal, cursor, owner):
    sealed = rotation.sidecar(journal, ".sealed")
    pending = rotation.sidecar(journal, ".pending")
    manifest = rotation.sidecar(journal, ".rotation.json")
    if not manifest.exists():
        if not cursor_passed(journal, cursor) or cursor["Offset"] != journal.lstat().st_size:
            raise RuntimeError("first wait for the checkpoint to reach journal EOF")
        if cursor["Offset"] == 0:
            raise RuntimeError("journal has no records to rotate")
    elif not sealed.exists():
        # While pending exists replay cannot advance. A prepared successor
        # also cannot acquire the cursor before the exchange.
        recorded = rotation.read_manifest(manifest)
        old = tuple(recorded["predecessor"])
        if (cursor["Device"], cursor["Inode"]) != old:
            raise RuntimeError("checkpoint differs from the rotation predecessor")
        predecessor = journal if rotation.slot(journal, owner) == old else pending
        if rotation.slot(predecessor, owner) != old or cursor["Offset"] > predecessor.lstat().st_size:
            raise RuntimeError("checkpoint is outside the rotation predecessor")

    def stopped_rename(source, destination, flags):
        require_stopped()
        rename(source, destination, flags)

    def stopped_reopen(_predecessor):
        require_stopped()

    return rotation.resume(journal, OFFLINE_WRITER, stopped_rename, stopped_reopen)


def run(args):
    if os.geteuid() != 0:
        raise RuntimeError("journal maintenance requires root")
    owner = pwd.getpwnam("opensips").pw_uid, grp.getgrnam("luminor-sbc-evi").gr_gid
    spool_uid = pwd.getpwnam("luminor_cdr_writer").pw_uid
    state = STATES[args.stream]
    writer_group = grp.getgrnam("opensips").gr_gid
    with (locked_file(DEPLOY_LOCK, 0o600, create=True),
          locked_file(WRITER_LOCK, 0o640, create=False, group=writer_group)):
        with (locked_state(STATES["cdr"], spool_uid, require_drained=args.stream == "cdr"),
              locked_state(STATES["routing"], spool_uid, require_drained=args.stream == "routing")):
            require_stopped()
            journal, device = provisioned_journal(args.stream, settings(BASE / "observability-compiler.env"), owner)
            cursor_path = state / CURSOR
            cursor = json.loads(read_private(cursor_path, spool_uid, 512))
            if not isinstance(cursor, dict) or any(
                    type(cursor.get(field)) is not int or cursor[field] < 0 for field in (
                        "Device", "Inode", "Offset")):
                raise RuntimeError("invalid spool checkpoint")
            if args.action == "rotate":
                return durable_rotate(journal, cursor, owner)
            if not cursor_passed(journal, cursor):
                raise RuntimeError("checkpoint has not reached the successor")
            if mount_device(args.archive_root) == device:
                raise RuntimeError("archives must use a different dedicated mount")
            directory = args.archive_root / args.stream
            directory.mkdir(mode=0o700, exist_ok=True)
            if canonical_directory(directory).st_dev != args.archive_root.stat().st_dev:
                raise RuntimeError("archive directory is not on the declared archive mount")
            extension = ".cdr" if args.stream == "cdr" else ".r1"
            return rotation.archive(journal, cursor_path, directory, args.rotation_id, rename, payload_suffix=extension)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    rotate = commands.add_parser("rotate")
    archive = commands.add_parser("archive")
    for command in (rotate, archive):
        command.add_argument("stream", choices=tuple(STATES))
    archive.add_argument("rotation_id")
    archive.add_argument("--archive-root", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = run(args)
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, f"FAIL: {error}\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
