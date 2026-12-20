#!/usr/bin/env python3
"""Restore a Standard observability snapshot into an empty offline Debian guest."""

import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import signal
import stat
import subprocess
import uuid


LAB = Path(__file__).resolve().parent
CAPTURE = runpy.run_path(str(LAB / "capture-unified-observability.py"))
ALPHA_FILES = CAPTURE["ALPHA_FILES"]
DB_RESTORE = LAB / "restore-unified-clean-debian.sh"
RECOVERY = runpy.run_path(str(LAB / "observability-restore-recovery.py"))
RENAME_NOREPLACE, RENAME_EXCHANGE = 1, 2


def unique_fields(fields):
    result = dict(fields)
    if len(result) != len(fields):
        raise ValueError("duplicate snapshot manifest key")
    return result


def snapshot_manifest(root, trusted_hash, node, capture_id=None):
    streams = CAPTURE["snapshot_streams"](capture_id)
    queue_names = set(streams)
    if capture_id is not None:
        queue_names.add("rtcp-capture")
    directories = {"queues", "archive", *(f"queues/{name}" for name in queue_names),
                   *(f"archive/{stream}" for stream in streams)}
    mandatory = {"backup.dump", *(f"{stream}.journal" for stream in streams)}
    device = root.stat().st_dev
    files = {}
    found_dirs = set()
    for parent, subdirs, names in root.walk(follow_symlinks=False):
        for name in (*subdirs, *names):
            path = parent / name
            relative = path.relative_to(root).as_posix()
            info = path.lstat()
            if info.st_dev != device or info.st_uid != 0:
                raise RuntimeError(f"invalid snapshot owner or device: {relative}")
            if info.st_mode == stat.S_IFDIR | 0o700 and relative in directories | {"alpha"}:
                found_dirs.add(relative)
            elif info.st_mode == stat.S_IFREG | 0o600 and info.st_nlink == 1 and name in names:
                files[relative] = path
            else:
                raise RuntimeError(f"invalid snapshot entry: {relative}")
    if "alpha" in found_dirs:
        directories.add("alpha")
        mandatory.update(f"alpha/{name}" for name in ("COMMIT", *ALPHA_FILES))
    if found_dirs != directories or not (mandatory | {"manifest.json"}) <= files.keys():
        raise RuntimeError("snapshot directory or mandatory file is missing")
    with files.pop("manifest.json").open("rb") as manifest_file:
        if hashlib.file_digest(manifest_file, "sha256").hexdigest() != trusted_hash:
            raise RuntimeError("snapshot manifest hash mismatch")
        manifest_file.seek(0)
        manifest = json.load(manifest_file, object_pairs_hook=unique_fields)
    fields = {"format", "node", "counts", "files"}
    version = CAPTURE["FORMAT_VERSION"]
    if capture_id is not None:
        fields.add("capture_id")
        version = CAPTURE["W2_FORMAT_VERSION"]
    if (not isinstance(manifest, dict) or manifest.keys() != fields
            or type(manifest["format"]) is not int or manifest["format"] != version
            or manifest["node"] != node):
        raise RuntimeError("snapshot format or node mismatch")
    if capture_id is not None and (type(manifest["capture_id"]) is not int or manifest["capture_id"] != capture_id):
        raise RuntimeError("snapshot RTCP capture ID differs from the installed profile")
    counts = manifest["counts"]
    if (not isinstance(counts, list) or len(counts) != len(CAPTURE["count_tables"](capture_id))
            or any(type(n) is not int or n < 0 for n in counts)):
        raise RuntimeError("invalid snapshot counts")
    if not isinstance(manifest["files"], dict) or files.keys() != manifest["files"].keys():
        raise RuntimeError("snapshot inventory differs from manifest")
    allowed_streams = "|".join(streams)
    allowed_queues = "|".join(sorted(queue_names))
    for name, path in files.items():
        valid = (name in mandatory or re.fullmatch(rf"({allowed_streams})\.source-cursor\.json", name)
                 or re.fullmatch(rf"queues/({allowed_queues})/[0-9a-f]{{64}}\.cdr", name)
                 or re.fullmatch(r"archive/cdr/[0-9a-f]{32}\.(cdr|json|expired\.json|recovery\.json)", name)
                 or any(re.fullmatch(rf"archive/{stream}/[0-9a-f]{{32}}\.(r1|json|expired\.json)", name)
                        for stream, suffix in streams.items() if suffix == ".r1"))
        if not valid:
            raise RuntimeError(f"unexpected snapshot file: {name}")
        with path.open("rb") as data:
            if name.startswith("queues/"):
                digest = data.read(32)
                payload = data.read(64 * 1024 - 31)
                if len(payload) + 32 > 64 * 1024 or hashlib.sha256(payload).digest() != digest:
                    raise RuntimeError(f"corrupt spool entry: {name}")
                actual = hashlib.sha256(digest + payload).hexdigest()
            else:
                actual = hashlib.file_digest(data, "sha256").hexdigest()
        if actual != manifest["files"][name]:
            raise RuntimeError(f"snapshot checksum mismatch: {name}")
    if "alpha" in found_dirs:
        source_commit = files["alpha/COMMIT"].read_text(encoding="ascii").strip()
        if source_commit != CAPTURE["alpha_commit"]().parent.name:
            raise RuntimeError("snapshot and installed Alpha revision differ")
    return counts


def db(command, *args, **options):
    return subprocess.run(["/bin/bash", "-c", 'source "$1"; shift; "$@"', "p8",
                           str(DB_RESTORE), command, *args], text=True, **options)


def stage_file(source, temporary, owner, cut=None):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    with os.fdopen(os.open(temporary, flags, 0o600), "wb") as out, source.open("rb") as data:
        if cut == "preparation":
            out.write(data.read(1))
            out.flush()
            os.fsync(out.fileno())
            CAPTURE["fsync_dir"](temporary.parent)
            pause_for_cut("preparation", cut)
        shutil.copyfileobj(data, out)
        os.fchown(out.fileno(), *owner[:2])
        os.fchmod(out.fileno(), owner[2])
        out.flush()
        os.fsync(out.fileno())

def pause_for_cut(checkpoint, requested):
    if checkpoint == requested:
        with Path("/dev/console").open("w", encoding="ascii") as console:
            print(f"P8 RESTORE HARD CUT {checkpoint}", file=console, flush=True)
        while True:
            signal.pause()


def apply_snapshot(root, counts, archive_root, config, queues, journal_owner, spool_uid, tools, stack,
                   cut=None, *, capture_id=None):
    rotation = tools["rotation"]
    stage = []
    token = str(uuid.uuid4())
    pg_started = False
    pg_succeeded = False
    input_device = root.stat().st_dev
    archive_device = tools["mount_device"](archive_root)
    if input_device == archive_device:
        raise RuntimeError("snapshot and archive must use separate mounts")

    sql_flags = os.O_TMPFILE | os.O_RDWR
    with os.fdopen(os.open(RECOVERY["STATE"].parent, sql_flags, 0o600), "w+b") as sql:
        with (root / "backup.dump").open("rb") as dump:
            db("prepare_postgres_restore", "/dev/stdin", "/dev/stdout", stdin=dump, stdout=sql, check=True)
        tables = CAPTURE["count_tables"](capture_id)
        row_counts = ", ".join(f"(SELECT count(*) FROM luminor.{table})" for table in tables)
        empty = db("pg", "-c", f"SELECT {row_counts},"
                   "(SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()"
                   " AND pid<>pg_backend_pid()), current_setting('listen_addresses')",
                   check=True, stdout=subprocess.PIPE).stdout.strip()
        if empty != "0|" * (len(tables) + 1):
            raise RuntimeError("expected an empty destination PostgreSQL database on a local socket")
        try:
            for stream in CAPTURE["snapshot_streams"](capture_id):
                journal, identity = tools["provisioned_journal"](stream, config, journal_owner)
                if identity[0] in (input_device, archive_device):
                    raise RuntimeError("snapshot, journal and archive must use separate mounts")
                parent = stack.enter_context(rotation.pinned_directory(journal.parent, identity))
                destination = parent / journal.name
                entries = {p.name for p in parent.iterdir()}
                lock_name = journal.name + ".rotation.lock"
                if (journal.name not in entries or entries - {journal.name, lock_name}
                        or destination.stat().st_size != 0
                        or os.path.lexists(tools["recovery_path"](journal))):
                    raise RuntimeError(f"{stream} journal destination must be empty")
                if lock_name in entries:
                    stack.enter_context(rotation.rotation_lock(destination))
                original = rotation.identity(destination.lstat())
                stage.append((root / f"{stream}.journal", destination, (*journal_owner, 0o640), original))

                queue = queues[stream]
                if any(queue.iterdir()):
                    raise RuntimeError(f"{stream} queue destination must be empty")
                for source in sorted((root / "queues" / stream).iterdir()):
                    stage.append((source, queue / source.name, (spool_uid, queue.stat().st_gid, 0o600), None))

                folder = archive_root / stream
                info = tools["canonical_directory"](folder)
                if info.st_dev != archive_device or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o700:
                    raise RuntimeError(f"invalid {stream} archive destination")
                cold = stack.enter_context(rotation.pinned_directory(folder, rotation.identity(info)))
                if any(cold.iterdir()):
                    raise RuntimeError(f"{stream} archive destination must be empty")
                for source in sorted((root / "archive" / stream).iterdir()):
                    owner = (0, 0, 0o644) if source.name.endswith(".recovery.json") else (0, info.st_gid, 0o600)
                    stage.append((source, cold / source.name, owner, None))

            if capture_id is not None:
                queue = queues["rtcp-capture"]
                if any(queue.iterdir()):
                    raise RuntimeError("RTCP capture queue destination must be empty")
                for source in sorted((root / "queues" / "rtcp-capture").iterdir()):
                    stage.append((source, queue / source.name, (spool_uid, queue.stat().st_gid, 0o600), None))

            alpha_targets = set()
            if (root / "alpha").is_dir():
                saved = tools["settings"](root / "alpha/observability-compiler.env")
                seed_key = "LUMINOR_OBSERVABILITY_GENERATION"
                if (not re.fullmatch(r"[a-f0-9]{32}", saved.get(seed_key, ""))
                        or {k: v for k, v in saved.items() if k != seed_key}
                        != {k: v for k, v in config.items() if k != seed_key}):
                    raise RuntimeError("snapshot and installed observability paths differ")
                for name, (destination, mode) in ALPHA_FILES.items():
                    current = destination.lstat()
                    if (current.st_mode, current.st_uid, current.st_gid, current.st_nlink) != (
                            stat.S_IFREG | mode, 0, 0, 1):
                        raise RuntimeError(f"invalid Alpha restore target: {name}")
                    original = rotation.identity(current)
                    stage.append((root / "alpha" / name, destination, (0, 0, mode), original))
                    alpha_targets.add(destination)

            state = RECOVERY["prepare"](stage, token, db, CAPTURE["fsync_dir"], w2=capture_id is not None)
            staged = []
            for index, ((source, destination, owner, original), entry) in enumerate(
                    zip(stage, state["files"], strict=True)):
                temporary = destination.parent / Path(entry["reserve"]).name
                stage_file(source, temporary, owner, cut if index == 0 else None)
                if destination == CAPTURE["ALPHA_CONFIG"] / "opensips.cfg":
                    env = os.environ.copy()
                    key = CAPTURE["W2_JOURNAL_KEY"]
                    env[key] = config[key] if capture_id is not None else ""
                    subprocess.run(["/usr/lib/luminor/sbc/opensips-runtime.sh", "--check", str(temporary)],
                                   check=True, env=env)
                staged.append((temporary, destination, original))

            RECOVERY["seal"](state, CAPTURE["fsync_dir"])
            for index, (temporary, destination, original) in enumerate(staged):
                if original is not None:
                    current = destination.lstat()
                    changed = rotation.identity(current) != original
                    if destination not in alpha_targets:
                        changed |= current.st_size != 0 or not rotation.slot(destination, journal_owner)
                    if changed:
                        raise RuntimeError("restore target changed before publication")
                tools["rename"](temporary, destination, RENAME_EXCHANGE if original is not None else RENAME_NOREPLACE)
                CAPTURE["fsync_dir"](destination.parent)
                if index == 0:
                    pause_for_cut("publication", cut)

            pg_started = True
            sql.seek(0)
            result = db("restore_postgres", "/dev/stdin", "|".join(map(str, counts)), token,
                        stdin=sql, stdout=subprocess.PIPE)
            pg_succeeded = result.returncode == 0
            if not pg_succeeded:
                raise RuntimeError("PostgreSQL restore failed")
            pause_for_cut("commit", cut)
        finally:
            if os.path.lexists(RECOVERY["STATE"]):
                state = RECOVERY["load_state"]()
                if state["token"] != token:
                    raise RuntimeError("restore state belongs to another operation")
                if state.get("phase") == "preparing":
                    RECOVERY["discard_preparation"](state, CAPTURE["fsync_dir"])
                else:
                    did_commit = pg_started and RECOVERY["committed"](state, db)
                    if pg_succeeded and not did_commit:
                        raise RuntimeError("PostgreSQL acknowledged restore without a durable witness")
                    RECOVERY["settle"](state, did_commit, tools["rename"], CAPTURE["fsync_dir"])


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, nargs="?")
    parser.add_argument("manifest_sha256", nargs="?")
    parser.add_argument("archive_root", type=Path, nargs="?")
    parser.add_argument("--recover", action="store_true")
    parser.add_argument("--pause-after", choices=("preparation", "publication", "commit"))
    args = parser.parse_args()
    try:
        virt = subprocess.check_output(["systemd-detect-virt", "--vm"], text=True).strip()
        if (os.geteuid() != 0 or os.getegid() != 0 or virt != "qemu" or Path("/proc/1/comm").read_text().strip() != "systemd"
                or {entry.name for entry in Path("/sys/class/net").iterdir()} != {"lo"}):
            raise RuntimeError("use a dedicated, offline QEMU guest with systemd")
        tools = runpy.run_path(CAPTURE["MAINTENANCE"])
        if args.recover:
            if any((args.snapshot, args.manifest_sha256, args.archive_root, args.pause_after)):
                raise RuntimeError("recover takes no snapshot or archive arguments")
            with CAPTURE["quiescent_observability"](tools):
                if not os.path.lexists(RECOVERY["STATE"]):
                    print("No pending observability restore")
                    return
                state = RECOVERY["load_state"]()
                if state.get("phase") == "preparing":
                    RECOVERY["discard_preparation"](state, CAPTURE["fsync_dir"])
                    print("Discarded interrupted restore preparation")
                else:
                    did_commit = RECOVERY["committed"](state, db)
                    RECOVERY["settle"](state, did_commit, tools["rename"], CAPTURE["fsync_dir"])
                    print("Recovered committed restore" if did_commit else "Rolled back interrupted restore")
            return
        if not all((args.snapshot, args.manifest_sha256, args.archive_root)):
            raise RuntimeError("restore needs snapshot, manifest digest and archive directory")
        if os.path.lexists(RECOVERY["STATE"]):
            raise RuntimeError("recover the previous restore before continuing")
        tools["mount_device"](args.snapshot.parent)
        info = tools["canonical_directory"](args.snapshot)
        if (info.st_dev != args.snapshot.parent.stat().st_dev
                or not os.statvfs(args.snapshot).f_flag & os.ST_RDONLY):
            raise RuntimeError("snapshot must be on a dedicated read-only mount")

        rotation = tools["rotation"]
        with ExitStack() as stack:
            root = stack.enter_context(rotation.pinned_directory(args.snapshot, rotation.identity(info)))
            config = tools["settings"](tools["BASE"] / "observability-compiler.env")
            capture_id = CAPTURE["w2_capture_id"](config, tools)
            counts = snapshot_manifest(root, args.manifest_sha256, config[CAPTURE["NODE_KEY"]], capture_id)
            locked = stack.enter_context(CAPTURE["quiescent_observability"](tools))
            active_config, queues, journal_owner, spool_uid, active_capture_id = locked
            if active_config != config or active_capture_id != capture_id:
                raise RuntimeError("observability configuration changed during restore preflight")
            apply_snapshot(root, counts, args.archive_root, config, queues, journal_owner, spool_uid,
                           tools, stack, args.pause_after, capture_id=capture_id)
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, f"snapshot restore failed: {error}\n")


if __name__ == "__main__":
    main()
