"""Restartable rotation and archival for Luminor event journals."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import time
from uuid import uuid4


MANIFEST_LIMIT = 2048


def identity(info):
    return info.st_dev, info.st_ino


def sidecar(path, suffix):
    return path.with_name(path.name + suffix)


def has_entry(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def sync_predecessor(path, *, confirmed_cdr_frame=False):
    with path.open("rb") as stream:
        if os.fstat(stream.fileno()).st_size:
            stream.seek(-1, os.SEEK_END)
            if stream.read(1) != b"\n":
                if not confirmed_cdr_frame or stream.tell() < len(b"|@END!"):
                    raise RuntimeError("cannot seal a partial journal record")
                stream.seek(-len(b"|@END!"), os.SEEK_END)
                if stream.read() != b"|@END!":
                    raise RuntimeError("cannot seal a partial CDR frame")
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
                or not 0 < info.st_size <= MANIFEST_LIMIT):
            raise RuntimeError("invalid manifest metadata")
        return json.load(stream)


@contextmanager
def rotation_lock(journal):
    lock_path = sidecar(journal, ".rotation.lock")
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "rb") as lock:
        info = os.fstat(lock.fileno())
        if info.st_uid != os.geteuid() or info.st_nlink != 1 or info.st_mode != (stat.S_IFREG | 0o600):
            raise RuntimeError("invalid rotation lock")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def resume(journal, writer_identity, rename, reopen, cut="none", *, confirmed_cdr_frame=False):
    with rotation_lock(journal):
        return rotation_locked(journal, writer_identity, rename, reopen, cut, confirmed_cdr_frame)


def rotation_locked(journal, writer_identity, rename, reopen, cut, confirmed_cdr_frame):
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
        manifest = {"id": uuid4().hex, "predecessor": list(files["active"]),
                    "successor": list(slot(prepared, owner)), "writer_start": writer_identity}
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
        sync_predecessor(pending, confirmed_cdr_frame=confirmed_cdr_frame)
        rename(pending, sealed, 1)
        sync_directory(journal.parent)
        cut_at("sealed", cut)
    if classify(snapshot(journal, owner), manifest) != "sealed":
        raise RuntimeError("rotation did not reach a sealed predecessor")
    return manifest


def inspect_segment(path, owner, inode=None):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (info.st_mode != (stat.S_IFREG | owner[2]) or info.st_nlink != 1 or
                (info.st_uid, info.st_gid) != owner[:2] or (inode is not None and identity(info) != inode)):
            raise RuntimeError(f"invalid segment during archive: {path}")
        return info.st_size, hashlib.file_digest(stream, "sha256").hexdigest()


def archive(journal, cursor, directory, rotation_id, rename, cut="none", *, payload_suffix=".r1"):
    validate_payload_suffix(payload_suffix)
    if not re.fullmatch(r"[0-9a-f]{32}", rotation_id):
        raise RuntimeError("invalid rotation identifier")
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700 or info.st_uid != os.geteuid():
        raise RuntimeError("invalid archive directory")
    with rotation_lock(journal):
        sync_directory(directory.parent)
        tombstone = directory / f"{rotation_id}.expired.json"
        if os.path.lexists(tombstone):
            validate_receipt(read_manifest(tombstone), rotation_id, require_time=True, payload_suffix=payload_suffix)
            if os.path.lexists(directory / f"{rotation_id}.json"):
                raise RuntimeError("invalid expiration tombstone")
            payload = directory / f"{rotation_id}{payload_suffix}"
            if os.path.lexists(payload):
                verified_receipt(tombstone, payload, (os.geteuid(), info.st_gid, 0o600), rotation_id,
                                 payload_suffix=payload_suffix)
            raise RuntimeError("archive retention has expired")
        return archive_locked(journal, cursor, directory, rotation_id, info.st_gid, rename, cut,
                              payload_suffix=payload_suffix)


def archive_locked(journal, cursor, directory, rotation_id, archive_gid, rename, cut, *, payload_suffix=".r1"):
    validate_payload_suffix(payload_suffix)
    manifest_path = sidecar(journal, ".rotation.json")
    destination = directory / f"{rotation_id}{payload_suffix}"
    receipt_path = directory / f"{rotation_id}.json"
    archive_owner = os.geteuid(), archive_gid, 0o600
    try:
        manifest = read_manifest(manifest_path)
    except FileNotFoundError:
        manifest = None
    if manifest is None or manifest["id"] != rotation_id:
        return verified_receipt(receipt_path, destination, archive_owner, rotation_id, payload_suffix=payload_suffix)
    sealed = sidecar(journal, ".sealed")
    active = journal.lstat()
    owner = active.st_uid, active.st_gid
    files = snapshot(journal, owner)
    old_inode, new_inode = tuple(manifest["predecessor"]), tuple(manifest["successor"])
    if files["active"] != new_inode or files["prepared"] is not None or files["pending"] is not None:
        raise RuntimeError("only a completed rotation can be archived")
    descriptor = os.open(cursor, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if info.st_mode != (stat.S_IFREG | 0o600) or info.st_nlink != 1 or not 0 < info.st_size <= 512:
            raise RuntimeError("invalid checkpoint file")
        checkpoint = json.load(stream)
    active = journal.lstat()
    if (identity(active) != new_inode or (checkpoint["Device"], checkpoint["Inode"]) != new_inode
            or not 0 <= checkpoint["Offset"] <= active.st_size):
        raise RuntimeError("checkpoint has not reached the successor")
    # The cursor file itself was synced by the spool before its rename.
    sync_directory(cursor.parent)

    if files["sealed"] is not None:
        # A copy or stage from an interrupted attempt already fixes the payload type.
        other_suffix = ".cdr" if payload_suffix == ".r1" else ".r1"
        other_payload = directory / f"{rotation_id}{other_suffix}"
        if os.path.lexists(other_payload) or os.path.lexists(sidecar(other_payload, ".stage")):
            raise RuntimeError("archive already contains a different payload type")
        if os.path.lexists(receipt_path):
            validate_receipt(read_manifest(receipt_path), rotation_id, payload_suffix=payload_suffix)
        size, digest = inspect_segment(sealed, (*owner, 0o640), old_inode)
        facts = {"rotation": manifest, "bytes": size, "sha256": digest}
        if payload_suffix != ".r1":
            facts["payload_suffix"] = payload_suffix
        if not os.path.lexists(destination):
            temporary = sidecar(destination, ".stage")
            write_archive_file(temporary, archive_owner, source=sealed, source_inode=old_inode)
            if inspect_segment(temporary, archive_owner) != (size, digest):
                raise RuntimeError("unverified staged archive")
            rename(temporary, destination, 1)
            sync_directory(directory)
        if inspect_segment(destination, archive_owner) != (size, digest):
            raise RuntimeError("archive copy differs from sealed predecessor")
        cut_at("archive-copy", cut)
        if not os.path.lexists(receipt_path):
            receipt_stage = sidecar(receipt_path, ".stage")
            receipt = {**facts, "archived_at_ns": time.time_ns()}
            write_archive_file(receipt_stage, archive_owner, receipt=receipt)
            rename(receipt_stage, receipt_path, 1)
            sync_directory(directory)
        receipt = read_manifest(receipt_path)
        if any(receipt.get(key) != value for key, value in facts.items()):
            raise RuntimeError("archive receipt differs from sealed predecessor")
        sync_directory(directory)
        cut_at("archive-receipt", cut)
        if slot(sealed, owner) != old_inode:
            raise RuntimeError("sealed predecessor changed")
        sealed.unlink()
        sync_directory(journal.parent)
        cut_at("archive-unlink", cut)
    else:
        receipt = verified_receipt(receipt_path, destination, archive_owner, rotation_id, payload_suffix=payload_suffix)
        if receipt["rotation"] != manifest:
            raise RuntimeError("archive receipt does not match current rotation")
        sync_directory(directory)
        sync_directory(journal.parent)
    manifest_path.unlink()
    sync_directory(journal.parent)
    return receipt


@contextmanager
def pinned_directory(path, expected_identity):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if expected_identity is not None and identity(os.fstat(descriptor)) != expected_identity:
            raise RuntimeError(f"directory changed before expiration: {path}")
        # Keep pathname operations on the opened directory even if its mount is detached.
        yield Path(f"/proc/self/fd/{descriptor}")
    finally:
        os.close(descriptor)


def expire(journal, directory, max_age_seconds, rename, *, now_ns=None, cut="none",
           journal_identity=None, archive_identity=None):
    return sweep_retention(journal, directory, max_age_seconds, rename, now_ns=now_ns, cut=cut,
                           journal_identity=journal_identity, archive_identity=archive_identity)["expired"]


def sweep_retention(journal, directory, max_age_seconds, rename, *, receipt_max_age_seconds=None,
                    now_ns=None, cut="none", journal_identity=None, archive_identity=None, payload_suffix=".r1"):
    validate_payload_suffix(payload_suffix)
    if type(max_age_seconds) is not int or max_age_seconds <= 0:
        raise ValueError("archive retention must be a positive number of seconds")
    if receipt_max_age_seconds is not None and (
            type(receipt_max_age_seconds) is not int or receipt_max_age_seconds <= 0):
        raise ValueError("receipt retention must be a positive number of seconds")
    with (pinned_directory(journal.parent, journal_identity) as journal_parent,
          pinned_directory(directory, archive_identity) as archive):
        return expire_archives(journal_parent / journal.name, archive, max_age_seconds,
                               receipt_max_age_seconds, rename, now_ns, cut, payload_suffix)


def record_completed_expiration(tombstone, receipt, owner, rename, clock, cut):
    completed = {**receipt, "expired_at_ns": max(clock(), receipt["archived_at_ns"])}
    if len(json.dumps(completed)) > MANIFEST_LIMIT:
        raise RuntimeError("expiration receipt exceeds manifest size limit")
    temporary = sidecar(tombstone, ".stage")
    write_archive_file(temporary, owner, receipt=completed)
    cut_at("expiry-receipt-written", cut)
    rename(temporary, tombstone, 0)
    sync_directory(tombstone.parent)


def expire_archives(journal, directory, max_age_seconds, receipt_max_age_seconds, rename, now_ns, cut, payload_suffix):
    info = directory.stat()
    if not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700 or info.st_uid != os.geteuid():
        raise RuntimeError("invalid archive directory")
    owner = os.geteuid(), info.st_gid, 0o600
    clock = time.time_ns if now_ns is None else lambda: now_ns
    now = clock()
    cutoff = now - max_age_seconds * 1_000_000_000
    receipt_cutoff = None if receipt_max_age_seconds is None else now - receipt_max_age_seconds * 1_000_000_000
    result = {"expired": []}
    if receipt_cutoff is not None:
        result["purged_receipts"] = []
    with rotation_lock(journal):
        absences_synced = False
        if receipt_cutoff is not None:
            # Confirm a receipt unlink from an interrupted sweep, even in an empty directory.
            sync_directory(directory)
            absences_synced = True
        try:
            active_id = read_manifest(sidecar(journal, ".rotation.json"))["id"]
        except FileNotFoundError:
            active_id = None
        # Visit each UUID once, including a tombstone left by an interrupted sweep.
        receipts = sorted(directory.glob("*.json"))
        for path in receipts:
            match = re.fullmatch(r"([0-9a-f]{32})(\.expired)?\.json", path.name)
            if not match or match[1] == active_id:
                continue
            rotation_id = match[1]
            if payload_suffix == ".cdr" and has_entry(directory / f"{rotation_id}.recovery.json"):
                continue
            data = directory / f"{rotation_id}{payload_suffix}"
            receipt = read_manifest(path)
            other_suffix = ".cdr" if payload_suffix == ".r1" else ".r1"
            if receipt.get("payload_suffix", ".r1") == other_suffix:
                continue
            validate_receipt(receipt, rotation_id, require_time=bool(match[2]), payload_suffix=payload_suffix)
            tombstone = directory / f"{rotation_id}.expired.json"
            if has_entry(tombstone) and has_entry(directory / f"{rotation_id}.json"):
                raise RuntimeError("active and expired receipts coexist")
            completed_at = receipt.get("expired_at_ns")
            if "expired_at_ns" in receipt and (
                    not match[2] or type(completed_at) is not int
                    or completed_at < receipt["archived_at_ns"] or has_entry(data)):
                raise RuntimeError("invalid completed expiration receipt")
            if match[2] is None:
                when = receipt.get("archived_at_ns")
                # Existing receipts without a recorded archive time are retained.
                if type(when) is not int or when <= 0 or when > cutoff:
                    continue
                verified_receipt(path, data, owner, rotation_id, payload_suffix=payload_suffix)
                rename(path, tombstone, 1)
            elif not has_entry(data):
                if completed_at is None:
                    # The same checkpoint confirms all preexisting absences under this lock.
                    if not absences_synced:
                        sync_directory(directory)
                        absences_synced = True
                    if receipt_cutoff is not None:
                        record_completed_expiration(tombstone, receipt, owner, rename, clock, cut)
                elif receipt_cutoff is not None and completed_at <= receipt_cutoff:
                    tombstone.unlink()
                    cut_at("expiry-receipt-unlink", cut)
                    sync_directory(directory)
                    result["purged_receipts"].append(rotation_id)
                continue
            else:
                verified_receipt(path, data, owner, rotation_id, payload_suffix=payload_suffix)
            sync_directory(directory)
            cut_at("expiry-mark", cut)
            data.unlink()
            cut_at("expiry-unlink", cut)
            sync_directory(directory)
            if receipt_cutoff is not None:
                record_completed_expiration(tombstone, receipt, owner, rename, clock, cut)
            result["expired"].append(rotation_id)
    return result


def verified_receipt(receipt_path, destination, owner, rotation_id, *, payload_suffix=".r1"):
    receipt = validate_receipt(read_manifest(receipt_path), rotation_id, payload_suffix=payload_suffix)
    if inspect_segment(destination, owner) != (receipt["bytes"], receipt["sha256"]):
        raise RuntimeError("cannot verify archive copy and receipt")
    return receipt


def validate_payload_suffix(payload_suffix):
    if payload_suffix not in (".r1", ".cdr"):
        raise RuntimeError("invalid archive payload suffix")


def validate_receipt(receipt, rotation_id, *, require_time=False, payload_suffix=".r1"):
    rotation = receipt.get("rotation")
    when = receipt.get("archived_at_ns")
    digest = receipt.get("sha256")
    size = receipt.get("bytes")
    if (not isinstance(rotation, dict) or rotation.get("id") != rotation_id
            or receipt.get("payload_suffix", ".r1") != payload_suffix
            or type(size) is not int or size < 0
            or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or ((require_time or "archived_at_ns" in receipt) and (type(when) is not int or when <= 0))):
        raise RuntimeError("invalid archive receipt")
    return receipt


def write_archive_file(path, owner, *, source=None, source_inode=None, receipt=None):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(descriptor, "wb") as target:
        info = os.fstat(target.fileno())
        if info.st_nlink != 1 or info.st_mode != (stat.S_IFREG | owner[2]) or info.st_uid != owner[0]:
            raise RuntimeError("invalid temporary archive file")
        os.fchown(target.fileno(), owner[0], owner[1])
        target.truncate(0)
        if source is not None:
            descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(descriptor, "rb") as predecessor:
                if identity(os.fstat(predecessor.fileno())) != source_inode:
                    raise RuntimeError("sealed predecessor changed during copy")
                shutil.copyfileobj(predecessor, target, length=128 * 1024)
        else:
            target.write(json.dumps(receipt).encode("ascii"))
        target.flush()
        os.fsync(target.fileno())
