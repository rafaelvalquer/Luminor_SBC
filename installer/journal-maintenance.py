#!/usr/bin/python3 -I
"""Maintain provisioned Luminor journals and archives."""

import argparse
from contextlib import ExitStack, contextmanager
import ctypes
import fcntl
import grp
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shlex
import stat
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import journal_rotation_recovery as rotation  # noqa: E402


BASE = Path("/etc/luminor/sbc")
WRITER_LOCK = Path("/run/lock/luminor-sbc-journal-writer.lock")
SIGNALING = "luminor-sbc-signaling.service"
SPOOL = "luminor-sbc-cdr-spool.service"
OFFLINE_WRITER = "maintenance-offline-v1"
DEPLOY_LOCK = BASE / "opensips.cfg.deployment-lock"
CURSOR = ".evi-journal-cursor"
RETENTION_POLICIES = {
    "routing": BASE / "routing-archive-retention.json",
    "cdr": BASE / "cdr-archive-retention.json",
    "rtcp-window": BASE / "rtcp-window-archive-retention.json",
}
STATES = {
    "cdr": Path("/var/lib/luminor-cdr-spool"),
    "routing": Path("/var/lib/luminor-cdr-routing"),
    "rtcp-window": Path("/var/lib/luminor-cdr-rtcp-window"),
}
RTCP_WINDOW_JOURNAL = "LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL"
RTCP_W2_DEFERRED = "LUMINOR_RTCP_W2_DEFERRED"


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
        if (not found or key in result or not value
                or not (key.startswith("LUMINOR_OBSERVABILITY_") or key == RTCP_W2_DEFERRED)):
            raise RuntimeError("invalid provisioned observability contract")
        result[key] = value
    if RTCP_W2_DEFERRED in result and (result[RTCP_W2_DEFERRED] != "1" or RTCP_WINDOW_JOURNAL not in result):
        raise RuntimeError("invalid provisioned RTCP W2 deferred selection")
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
    suffix = stream.upper().replace("-", "_")
    key = f"LUMINOR_OBSERVABILITY_{suffix}_JOURNAL"
    if key not in config:
        raise RuntimeError(f"journal stream is not provisioned: {stream}")
    configured = Path(config[key])
    root = configured.parent.parent
    device = mount_device(root)
    directory = root / stream
    info = canonical_directory(directory)
    if (configured != directory / "events.log" or info.st_dev != device
            or (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) != (*owner, 0o750)
            or not rotation.slot(configured, owner) or configured.lstat().st_dev != device):
        raise RuntimeError("invalid provisioned journal path or metadata")
    return configured, rotation.identity(info)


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
def locked_state(path, owner, *, require_drained, allow_empty=False):
    canonical_directory(path)
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(descriptor)
        if info.st_uid != owner or stat.S_IMODE(info.st_mode) != 0o700:
            raise RuntimeError("invalid spool state directory")
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if require_drained:
            entries = os.listdir(descriptor)
            if entries != [CURSOR] and not (allow_empty and not entries):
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


def durable_rotate(journal, cursor, owner, *, recovery=False):
    sealed = rotation.sidecar(journal, ".sealed")
    pending = rotation.sidecar(journal, ".pending")
    manifest = rotation.sidecar(journal, ".rotation.json")
    predecessor = journal
    if not manifest.exists():
        if not cursor_passed(journal, cursor) or (
                not recovery and cursor["Offset"] != journal.lstat().st_size):
            raise RuntimeError("first wait for the checkpoint to reach journal EOF")
        if not recovery and cursor["Offset"] == 0:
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

    confirmed_cdr_frame = (
        journal.parent.name == "cdr" and cursor.get("FrameSeparatorPending") is True
        and cursor_passed(predecessor, cursor) and cursor["Offset"] == predecessor.lstat().st_size
    )
    return rotation.resume(journal, OFFLINE_WRITER, stopped_rename, stopped_reopen,
                           confirmed_cdr_frame=confirmed_cdr_frame)


RECOVERY_NAME = "cdr.recovery.json"
MAX_RECOVERY_FRAGMENT = 4096


def recovery_path(journal):
    return journal.parent.parent / RECOVERY_NAME


def read_recovery(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (info.st_mode != (stat.S_IFREG | 0o644) or
                (info.st_uid, info.st_gid, info.st_nlink) != (0, 0, 1) or not 0 < info.st_size <= 1024):
            raise RuntimeError("invalid CDR recovery authorization")
        return json.load(stream)


def publish_recovery(path, proof):
    if os.path.lexists(path):
        if read_recovery(path) != proof:
            raise RuntimeError("a different CDR recovery authorization already exists")
        rotation.sync_directory(path.parent)
        return
    with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=path.parent, delete=False) as temporary:
        stage = Path(temporary.name)
    try:
        with stage.open("w", encoding="ascii") as stream:
            json.dump(proof, stream, sort_keys=True)
            stream.flush()
            os.fchmod(stream.fileno(), 0o644)
            os.fsync(stream.fileno())
        rename(stage, path, 1)
        rotation.sync_directory(path.parent)
    finally:
        stage.unlink(missing_ok=True)


def recover_cdr(journal, cursor, owner, node, expected, resume):
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise RuntimeError("expected the recorded SHA-256 of the unmodified journal")
    manifest = rotation.sidecar(journal, ".rotation.json")
    if os.path.lexists(manifest):
        original = tuple(rotation.read_manifest(manifest)["predecessor"])
        predecessor = next((segment for segment in (
            rotation.sidecar(journal, ".sealed"), rotation.sidecar(journal, ".pending"), journal
        ) if rotation.slot(segment, owner) == original), None)
        if predecessor is None:
            raise RuntimeError("could not identify the rotation predecessor")
    else:
        predecessor = journal
        original = rotation.slot(predecessor, owner)
    offset = cursor["Offset"] if cursor is not None else 0
    if cursor is not None and (cursor["Device"], cursor["Inode"]) != original:
        raise RuntimeError("checkpoint is not on the recovery predecessor")
    if not 0 < resume - offset <= MAX_RECOVERY_FRAGMENT:
        raise RuntimeError("resume offset must follow the checkpoint by at most 4096 bytes")
    size, digest = rotation.inspect_segment(predecessor, (*owner, 0o640), original)
    if size <= resume or digest != expected:
        raise RuntimeError("segment size or SHA-256 does not match the recovery evidence")
    with predecessor.open("rb") as segment:
        segment.seek(max(offset - 1, 0))
        if offset and segment.read(1) != b"\n":
            raise RuntimeError("checkpoint is not on a record boundary")
        gap = segment.read(resume - offset)
        if b"\n" in gap or len(gap) != resume - offset:
            raise RuntimeError("authorized fragment crosses a journal line boundary")
        line = segment.readline(MAX_RECOVERY_FRAGMENT + 1)
        if not line.endswith(b"\n") or line == b"\n":
            raise RuntimeError("resume offset does not lead to a complete line")
    proof = {"version": 1, "device": original[0], "inode": original[1], "size": size,
             "offset": offset, "resume": resume, "sha256": digest,
             "gap_sha256": hashlib.sha256(gap).hexdigest()}
    subprocess.run(
        ["/opt/luminor/sbc/bin/luminor-cdr-spool", "verify-journal-recovery",
         str(predecessor), node, str(owner[0]), str(owner[1])],
        input=json.dumps(proof), text=True, check=True, timeout=120,
    )
    path = recovery_path(journal)
    if os.path.lexists(path) and read_recovery(path) != proof:
        raise RuntimeError("archive the previous CDR recovery before authorizing another one")
    if cursor is None:
        cursor = {"Device": original[0], "Inode": original[1], "Offset": offset}
    result = durable_rotate(journal, cursor, owner, recovery=True)
    # The reader only sees an authorization after the original has been sealed.
    publish_recovery(path, proof)
    return {**result, "recovery": proof}


def archive_cdr(journal, cursor_path, directory, rotation_id):
    path = recovery_path(journal)
    proof = None
    saved = directory / f"{rotation_id}.recovery.json"
    if os.path.lexists(path):
        if not re.fullmatch(r"[0-9a-f]{32}", rotation_id):
            raise RuntimeError("invalid rotation identifier")
        info = directory.lstat()
        if info.st_mode != (stat.S_IFDIR | 0o700) or info.st_uid != 0:
            raise RuntimeError("invalid archive directory")
        proof = read_recovery(path)
        manifest = rotation.sidecar(journal, ".rotation.json")
        current = rotation.read_manifest(manifest) if os.path.lexists(manifest) else None
        if (current is not None and current["id"] == rotation_id and
                current["predecessor"] == [proof["device"], proof["inode"]]):
            sealed = rotation.sidecar(journal, ".sealed")
            if os.path.lexists(sealed):
                active = journal.lstat()
                size, digest = rotation.inspect_segment(
                    sealed, (active.st_uid, active.st_gid, 0o640), tuple(current["predecessor"]))
                if (size, digest) != (proof["size"], proof["sha256"]):
                    raise RuntimeError("sealed CDR does not match the recovery evidence")
            publish_recovery(saved, proof)
        elif not os.path.lexists(saved) or read_recovery(saved) != proof:
            raise RuntimeError("archive identifier does not match the active CDR recovery")
    receipt = rotation.archive(journal, cursor_path, directory, rotation_id, rename, payload_suffix=".cdr")
    if proof is not None:
        if (receipt["sha256"] != proof["sha256"] or receipt["bytes"] != proof["size"] or
                receipt["rotation"]["predecessor"] != [proof["device"], proof["inode"]]):
            raise RuntimeError("archived CDR does not match the recovery evidence")
        path.unlink()
        rotation.sync_directory(path.parent)
    return receipt



def expire_archive(stream, policy_path, owner):
    policy = json.loads(read_private(policy_path, 0, 4096))
    required = {"archive_root", "max_age_seconds"}
    if (not isinstance(policy, dict) or not required <= policy.keys()
            or policy.keys() - required - {"receipt_max_age_seconds"}
            or not isinstance(policy["archive_root"], str)
            or type(policy["max_age_seconds"]) is not int or policy["max_age_seconds"] <= 0):
        raise RuntimeError("invalid archive retention policy")
    receipt_age = policy.get("receipt_max_age_seconds")
    if "receipt_max_age_seconds" in policy and (type(receipt_age) is not int or receipt_age <= 0):
        raise RuntimeError("invalid archive receipt retention age")
    archive_root = Path(policy["archive_root"])
    with locked_file(DEPLOY_LOCK, 0o600, create=True):
        if stream == "rtcp-window" and rotation.has_entry(BASE / "observability-restore.pending"):
            raise RuntimeError("RTCP W2 retention is suspended during an observability restore")
        config = settings(BASE / "observability-compiler.env")
        journal, journal_identity = provisioned_journal(stream, config, owner)
        archive_device = mount_device(archive_root)
        if journal_identity[0] == archive_device:
            raise RuntimeError("archives must use a different dedicated mount")
        directory = archive_root / stream
        archive_identity = rotation.identity(canonical_directory(directory))
        if archive_identity[0] != archive_device:
            raise RuntimeError("archive directory is not on the declared archive mount")
        journal_root = journal.parent.parent
        root_identity = rotation.identity(canonical_directory(journal_root))
        if root_identity[0] != journal_identity[0]:
            raise RuntimeError("journal mount changed before expiration")
        with rotation.pinned_directory(journal_root, root_identity) as pinned_root:
            if stream == "cdr" and rotation.has_entry(pinned_root / RECOVERY_NAME):
                skipped = {"expired": [], "skipped": "cdr-recovery-active"}
                if receipt_age is not None:
                    skipped["purged_receipts"] = []
                return skipped
            return rotation.sweep_retention(pinned_root / stream / journal.name, directory,
                                            policy["max_age_seconds"], rename,
                                            receipt_max_age_seconds=receipt_age, journal_identity=journal_identity,
                                            archive_identity=archive_identity,
                                            payload_suffix=".cdr" if stream == "cdr" else ".r1")


def run(args):
    if os.geteuid() != 0:
        raise RuntimeError("journal maintenance requires root")
    owner = pwd.getpwnam("opensips").pw_uid, grp.getgrnam("luminor-sbc-evi").gr_gid
    if args.action == f"expire-{args.stream}":
        return expire_archive(args.stream, args.policy, owner)
    spool_uid = pwd.getpwnam("luminor_cdr_writer").pw_uid
    state = STATES[args.stream]
    writer_group = grp.getgrnam("opensips").gr_gid
    with (locked_file(DEPLOY_LOCK, 0o600, create=True),
          locked_file(WRITER_LOCK, 0o640, create=False, group=writer_group)):
        config = settings(BASE / "observability-compiler.env")
        provisioned_states = ("cdr", "routing")
        if RTCP_WINDOW_JOURNAL in config:
            provisioned_states += ("rtcp-window",)
        if args.stream not in provisioned_states:
            raise RuntimeError(f"journal stream is not provisioned: {args.stream}")
        with ExitStack() as locks:
            for stream in provisioned_states:
                locks.enter_context(locked_state(
                    STATES[stream], spool_uid, require_drained=args.stream == stream,
                    allow_empty=args.action == "recover-cdr" and stream == "cdr"))
            require_stopped()
            journal, journal_identity = provisioned_journal(args.stream, config, owner)
            cursor_path = state / CURSOR
            cursor = None
            if args.action != "recover-cdr" or os.path.lexists(cursor_path):
                cursor = json.loads(read_private(cursor_path, spool_uid, 512))
                if not isinstance(cursor, dict) or any(
                        type(cursor.get(field)) is not int or cursor[field] < 0 for field in (
                            "Device", "Inode", "Offset")):
                    raise RuntimeError("invalid spool checkpoint")
            if args.action == "recover-cdr":
                node = config["LUMINOR_OBSERVABILITY_NODE"]
                if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", node):
                    raise RuntimeError("invalid observability node")
                return recover_cdr(journal, cursor, owner, node, args.segment_sha256, args.resume_offset)
            if args.action == "rotate":
                return durable_rotate(journal, cursor, owner)
            if not cursor_passed(journal, cursor):
                raise RuntimeError("checkpoint has not reached the successor")
            if mount_device(args.archive_root) == journal_identity[0]:
                raise RuntimeError("archives must use a different dedicated mount")
            directory = args.archive_root / args.stream
            directory.mkdir(mode=0o700, exist_ok=True)
            if canonical_directory(directory).st_dev != args.archive_root.stat().st_dev:
                raise RuntimeError("archive directory is not on the declared archive mount")
            if args.stream == "cdr":
                return archive_cdr(journal, cursor_path, directory, args.rotation_id)
            return rotation.archive(journal, cursor_path, directory, args.rotation_id, rename)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    rotate = commands.add_parser("rotate")
    archive = commands.add_parser("archive")
    for stream, path in RETENTION_POLICIES.items():
        expire = commands.add_parser(f"expire-{stream}")
        expire.set_defaults(stream=stream)
        expire.add_argument("--policy", type=Path, default=path)
    recover = commands.add_parser("recover-cdr")
    recover.set_defaults(stream="cdr")
    recover.add_argument("--segment-sha256", required=True)
    recover.add_argument("--resume-offset", type=int, required=True)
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
