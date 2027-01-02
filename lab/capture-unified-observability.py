#!/usr/bin/env python3
"""Capture a stopped Standard observability node in an offline Debian guest."""

import argparse
from contextlib import ExitStack, contextmanager
import grp
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import runpy
import shutil
import stat
import subprocess
import tempfile


MAINTENANCE = "/usr/lib/luminor/sbc/journal-maintenance"
STREAMS = {"cdr": ".cdr", "routing": ".r1"}
W2_STREAMS = {**STREAMS, "rtcp-window": ".r1"}
W2_CAPTURE_QUEUE = Path("/var/lib/luminor-rtcp-capture")
W2_JOURNAL_KEY = "LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL"
W2_DEFERRED_KEY = "LUMINOR_RTCP_W2_DEFERRED"
WRITERS = ("luminor-sbc-sip-trace.service", "luminor-sbc-api.service",
           "luminor-sbc-agent.service")
NODE_KEY = "LUMINOR_OBSERVABILITY_NODE"
FORMAT_VERSION = 1
W2_FORMAT_VERSION = 2
DUAL_FORMAT_VERSION = 3
COUNT_TABLES = ("commercial_session", "cdr_milestone", "sip_trace_message", "call_routing_attempt")
W2_COUNT_TABLES = (*COUNT_TABLES, "call_media_rtcp_window", "call_media_rtcp_window_conflict",
                   "call_media_rtcp_observation")
PG = ["/usr/sbin/runuser", "-u", "postgres", "--"]

ALPHA_RELEASES = Path("/opt/luminor/sbc/alpha/releases")
ALPHA_CONFIG = Path("/etc/luminor/sbc")
ALPHA_FILES = {
    "opensips.cfg": (ALPHA_CONFIG / "opensips.cfg", 0o644),
    "rtpengine.conf": (ALPHA_CONFIG / "rtpengine.conf", 0o644),
    "observability-compiler.env": (ALPHA_CONFIG / "observability-compiler.env", 0o600),
    "totp-key": (ALPHA_CONFIG / "alpha/totp-key", 0o600),
    "initial-admin-password": (ALPHA_CONFIG / "alpha/initial-admin-password", 0o600),
}
STANDARD_UNIT = "luminor-sbc-media-standard.service"
STANDARD_CONFIG = ALPHA_CONFIG / "rtpengine-standard.conf"
STANDARD_SELECTION = Path("/etc/systemd/system/luminor-sbc-agent.service.d/w2-standard-affinity.conf")
PRIMARY_REQUIREMENT = Path("/etc/systemd/system/luminor-sbc-signaling.service.d/20-require-primary-media.conf")
PAIR_MANIFEST = Path("/usr/lib/luminor/sbc/rtcp-w2-deferred-pair-v1.manifest")
PAIR_VERIFIER = PAIR_MANIFEST.with_name("verify-w2-deferred-runtime.sh")
RTPENGINE_RUNTIME = PAIR_MANIFEST.with_name("rtpengine-runtime.py")
STANDARD_VARIABLE = "LUMINOR_W2_STANDARD_AFFINITY"
REGISTRANT_ARTIFACT_MARKER = b"# luminor-requires: registrant-unix-v1"
REGISTRANT_SELECTION = b"registrant-unix-v1\n"
REGISTRANT_EXPORT_NAME = "registrant.json"
REGISTRANT_BINDINGS_NAME = "registrant-bindings.json"
REGISTRANT_HELPER = Path("/usr/lib/luminor/sbc/registrant.py")


def alpha_files(media_pair):
    if media_pair is None:
        return ALPHA_FILES
    return {**ALPHA_FILES, STANDARD_CONFIG.name: (STANDARD_CONFIG, 0o644)}


def selected_media_pair():
    if not os.path.lexists(STANDARD_SELECTION):
        if os.path.lexists(PRIMARY_REQUIREMENT) or os.path.lexists(STANDARD_CONFIG):
            raise RuntimeError("incomplete Standard/W2 media selection")
        return None
    selection = STANDARD_SELECTION.lstat()
    mask = PRIMARY_REQUIREMENT.lstat()
    if ((selection.st_mode, selection.st_uid, selection.st_gid, selection.st_nlink)
            != (stat.S_IFREG | 0o644, 0, 0, 1)
            or STANDARD_SELECTION.read_bytes() != f"[Service]\nEnvironment={STANDARD_VARIABLE}=1\n".encode("ascii")
            or not stat.S_ISLNK(mask.st_mode) or (mask.st_uid, mask.st_gid) != (0, 0)
            or os.readlink(PRIMARY_REQUIREMENT) != "/dev/null"):
        raise RuntimeError("invalid persistent Standard/W2 media selection")
    info = PAIR_MANIFEST.lstat()
    if ((info.st_mode, info.st_uid, info.st_gid, info.st_nlink) != (stat.S_IFREG | 0o644, 0, 0, 1)
            or PAIR_MANIFEST.resolve(strict=True) != PAIR_MANIFEST):
        raise RuntimeError("invalid installed media pair manifest")
    manifest = PAIR_MANIFEST.read_bytes()
    if not re.match(rb"schema=sip-ng-receipts-v1\nopensips_version=[^\n]+\+w2deferred5\n", manifest):
        raise RuntimeError("installed media pair does not support Standard/W2")
    if subprocess.run(["/bin/bash", PAIR_VERIFIER], stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL, timeout=15).returncode:
        raise RuntimeError("installed Standard/W2 media pair did not verify")
    if PAIR_MANIFEST.read_bytes() != manifest:
        raise RuntimeError("installed Standard/W2 media pair changed during verification")
    return hashlib.sha256(manifest).hexdigest()


def check_media_pair(primary, standard, signaling):
    with ExitStack() as stack:
        descriptors = tuple(stack.enter_context(path.open("rb")).fileno()
                            for path in (primary, standard, signaling))
        primary_fd, standard_fd, signaling_fd = (f"/proc/self/fd/{fd}" for fd in descriptors)
        result = subprocess.run(["/usr/bin/python3", "-B", RTPENGINE_RUNTIME, "--check-standard-pair", standard_fd,
                                 "--signaling-config", signaling_fd, primary_fd], pass_fds=descriptors,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15)
        if result.returncode:
            raise RuntimeError("invalid Standard/W2 signaling or relay configuration")
    inventory = json.loads(result.stdout)
    fields = {"media_bind", "w2_rtp", "standard_rtp", "sip_listeners"}
    if (not isinstance(inventory, dict) or not fields <= inventory.keys() <= fields | {"media_interfaces"}
            or any(not isinstance(inventory[key], str) for key in ("media_bind", "w2_rtp", "standard_rtp"))
            or not isinstance(inventory["sip_listeners"], list)
            or any(not isinstance(listener, str) for listener in inventory["sip_listeners"])):
        raise RuntimeError("invalid Standard/W2 resource inventory")
    if "media_interfaces" in inventory:
        interfaces = inventory["media_interfaces"]
        if (not isinstance(interfaces, list) or not 1 <= len(interfaces) <= 16
                or any(not isinstance(item, dict) or item.keys() != {"name", "bind", "advertised_ip"}
                       or not isinstance(item["name"], str) or not isinstance(item["bind"], str)
                       or item["advertised_ip"] is not None and not isinstance(item["advertised_ip"], str)
                       for item in interfaces)
                or interfaces[0]["bind"] != inventory["media_bind"]):
            raise RuntimeError("invalid Standard/W2 media interface inventory")
    inventory["sip_listeners"].sort()
    return inventory


def alpha_commit():
    current = ALPHA_RELEASES.parent / "current"
    release = current.resolve(strict=True)
    if not current.is_symlink() or release.parent != ALPHA_RELEASES or not re.fullmatch(r"[0-9a-f]{40}", release.name):
        raise RuntimeError("invalid installed Alpha release")
    commit = (release / "COMMIT").read_text(encoding="ascii").strip()
    if commit != release.name:
        raise RuntimeError("installed Alpha release and COMMIT differ")
    return release / "COMMIT"


def registrant_artifact_selected(artifact):
    markers = [line for line in artifact.read_bytes().split(b"\n")
               if re.match(rb"^\s*#\s*luminor-requires:\s*registrant", line)]
    if not markers:
        return False
    if markers != [REGISTRANT_ARTIFACT_MARKER]:
        raise RuntimeError("invalid REGISTER signaling artifact marker")
    return True


def require_registrant_file(path, mode):
    info = path.lstat()
    if (info.st_mode, info.st_uid, info.st_gid, info.st_nlink) != (stat.S_IFREG | mode, 0, 0, 1):
        raise RuntimeError(f"invalid protected REGISTER file: {path.name}")
    return info


def registrant_selected():
    marker = ALPHA_CONFIG / "registrant.enabled"
    bindings = ALPHA_CONFIG / REGISTRANT_BINDINGS_NAME
    selected = os.path.lexists(marker)
    if selected != os.path.lexists(bindings):
        raise RuntimeError("incomplete local REGISTER selection")
    if not selected:
        return False
    if require_registrant_file(marker, 0o644).st_size != len(REGISTRANT_SELECTION) or (
            marker.read_bytes() != REGISTRANT_SELECTION):
        raise RuntimeError("invalid local REGISTER selection")
    require_registrant_file(bindings, 0o644)
    if bindings.resolve(strict=True) != bindings:
        raise RuntimeError("REGISTER endpoint contract must use a canonical path")
    return True


def export_registrant(destination, *, bindings=None):
    if bindings is None:
        bindings = ALPHA_CONFIG / REGISTRANT_BINDINGS_NAME
    result = subprocess.run(["/usr/bin/python3", "-IB", REGISTRANT_HELPER, "export", "--bindings", bindings, destination],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
    if result.returncode or not require_registrant_file(destination, 0o600).st_size:
        raise RuntimeError("could not capture the protected REGISTER store")


def capture_registrant(target):
    selected = registrant_selected()
    if registrant_artifact_selected(target / "opensips.cfg") != selected:
        raise RuntimeError("REGISTER signaling artifact differs from the local selection")
    if selected:
        bindings = ALPHA_CONFIG / REGISTRANT_BINDINGS_NAME
        snapshot_bindings = target / REGISTRANT_BINDINGS_NAME
        copy_checked(bindings, snapshot_bindings, bindings.lstat().st_dev, (0, 0, 0o644))
        export_registrant(target / REGISTRANT_EXPORT_NAME, bindings=snapshot_bindings)


def capture_alpha(stage, media_pair=None):
    target = stage / "alpha"
    target.mkdir(mode=0o700)
    commit = alpha_commit()
    for name, (source, mode) in {"COMMIT": (commit, 0o644), **alpha_files(media_pair)}.items():
        copy_checked(source, target / name, source.lstat().st_dev, (0, 0, mode))
    if alpha_commit() != commit:
        raise RuntimeError("Alpha release changed during capture")
    if media_pair is not None:
        signaling = target / "opensips.cfg"
        if b"# luminor-requires: w2-standard-affinity-v1" not in signaling.read_bytes().splitlines():
            raise RuntimeError("Standard/W2 snapshot requires its signaling capability")
        check_media_pair(target / "rtpengine.conf", target / STANDARD_CONFIG.name, signaling)
    capture_registrant(target)


def fsync_dir(path):
    flags = os.O_RDONLY | os.O_DIRECTORY
    descriptor = os.open(path, flags)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def copy_checked(source, target, device, owner):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(source, flags), "rb") as data:
        before = os.fstat(data.fileno())
        if (before.st_dev != device or before.st_nlink != 1
                or (before.st_uid, before.st_gid, before.st_mode) != (*owner[:2], stat.S_IFREG | owner[2])):
            raise RuntimeError(f"invalid snapshot input: {source.name}")
        with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as copy:
            shutil.copyfileobj(data, copy)
            copy.flush()
            os.fsync(copy.fileno())
        after = os.fstat(data.fileno())
        if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise RuntimeError(f"snapshot input changed: {source.name}")


def capture_archive(source, target, device, suffix, tools):
    info = source.stat()
    if info.st_dev != device or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o700:
        raise RuntimeError("invalid archive directory")
    names = {entry.name for entry in source.iterdir()}
    allowed = set()
    archive = tools["rotation"]
    for name in sorted(names):
        match = re.fullmatch(r"([0-9a-f]{32})(\.expired)?\.json", name)
        if not match:
            continue
        key, expired = match.groups()
        receipt = target / name
        data_name = key + suffix
        proof_name = key + ".recovery.json"
        copy_checked(source / name, receipt, device, (0, info.st_gid, 0o600))
        allowed.add(name)
        if expired:
            value = archive.validate_receipt(archive.read_manifest(receipt), key,
                                             require_time=True, payload_suffix=suffix)
            finished = value.get("expired_at_ns")
            if (("expired_at_ns" in value and (type(finished) is not int or finished < value["archived_at_ns"]))
                    or {key + ".json", data_name, proof_name} & names):
                raise RuntimeError("unfinished or conflicting archive expiration")
            continue
        if key + ".expired.json" in names:
            raise RuntimeError("active and expired archive receipts coexist")
        copy_checked(source / data_name, target / data_name, device, (0, info.st_gid, 0o600))
        allowed.add(data_name)
        value = archive.verified_receipt(receipt, target / data_name, (0, os.getegid(), 0o600),
                                         key, payload_suffix=suffix)
        if suffix == ".cdr" and proof_name in names:
            copy_checked(source / proof_name, target / proof_name, device, (0, 0, 0o644))
            # Validate the proof's original metadata with the same packaged parser.
            proof = tools["read_recovery"](source / proof_name)
            if json.loads((target / proof_name).read_text(encoding="ascii")) != proof:
                raise RuntimeError("CDR recovery proof changed during capture")
            if (proof.get("size"), proof.get("sha256"), [proof.get("device"), proof.get("inode")]) != (
                    value["bytes"], value["sha256"], value["rotation"].get("predecessor")):
                raise RuntimeError("archived CDR recovery proof differs from the receipt")
            allowed.add(proof_name)
    if names != allowed:
        raise RuntimeError("unexpected archive entry or orphaned payload")


def count_tables(capture_id):
    return W2_COUNT_TABLES if capture_id is not None else COUNT_TABLES


def postgres_snapshot(stage, capture_id=None):
    client = ["--host=/var/run/postgresql", "--port=5432", "--username=postgres",
              "--no-password", "--dbname=luminor_alpha"]
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "PGCONNECT_TIMEOUT": "5"}
    psql = [*PG, "psql", "-XAtq", "-v", "ON_ERROR_STOP=1", *client]
    check = ("SELECT current_setting('listen_addresses'), current_setting('fsync'),"
             " (SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()"
             " AND pid<>pg_backend_pid())")

    if subprocess.check_output([*psql, "-c", check], env=env, text=True).strip() != "|on|0":
        raise RuntimeError("expected a quiet PostgreSQL database on a local socket")

    counts = ", ".join(f"(SELECT count(*) FROM luminor.{table})" for table in count_tables(capture_id))
    # Keep pg_dump and its recorded counts on exactly the same MVCC snapshot.
    with subprocess.Popen(psql, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as anchor:
        try:
            anchor.stdin.write(
                "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;\n"
                "SET LOCAL statement_timeout = '30s';\n"
                "SELECT EXISTS (SELECT FROM luminor.users u "
                "WHERE to_jsonb(u)->>'password_change_required' = 'true');\n"
                "SELECT pg_export_snapshot();\n"
                f"SELECT {counts};\n")
            anchor.stdin.flush()
            if anchor.stdout.readline().strip() != "f":
                raise RuntimeError("Conclua a primeira troca de senha do administrador antes do backup.")
            snapshot = anchor.stdout.readline().strip()
            result = anchor.stdout.readline().strip()
            if not re.fullmatch(r"[A-Fa-f0-9]+-[A-Fa-f0-9]+-[0-9]+", snapshot):
                raise RuntimeError("could not export PostgreSQL backup snapshot")
            if not re.fullmatch(r"[0-9]+(?:\|[0-9]+){" + str(len(count_tables(capture_id)) - 1) + "}", result):
                raise RuntimeError("could not read PostgreSQL backup counts")
            with (stage / "backup.dump").open("xb") as dump:
                subprocess.run([*PG, "pg_dump", *client, "--format=custom", "--no-owner", "--no-acl",
                                "--exclude-schema=luminor_lab_recovery", "--snapshot=" + snapshot], env=env, stdout=dump, check=True)
                dump.flush()
                os.fsync(dump.fileno())
        finally:
            anchor.stdin.close()
        if anchor.wait() != 0:
            raise RuntimeError("PostgreSQL backup snapshot ended unsuccessfully")
    if subprocess.check_output([*psql, "-c", check], env=env, text=True).strip() != "|on|0":
        raise RuntimeError("a client connected during PostgreSQL capture")
    return [int(value) for value in result.split("|")]


def w2_capture_id(config, tools):
    env = tools["BASE"] / "rtcp-w2.env"
    has_journal = W2_JOURNAL_KEY in config
    deferred = config.get(W2_DEFERRED_KEY)
    if W2_DEFERRED_KEY in config and (deferred != "1" or not has_journal):
        raise RuntimeError("invalid RTCP W2 deferred selection")
    if not has_journal and not os.path.lexists(env):
        return None
    if not has_journal or not os.path.lexists(env) or "rtcp-window" not in tools["STATES"]:
        raise RuntimeError("RTCP W2 snapshot requires the provisioned journal and capture configuration")
    values = {}
    for line in tools["read_private"](env, 0, 4096).decode("ascii").splitlines():
        key, separator, value = line.partition("=")
        if not separator or key in values:
            raise RuntimeError("invalid RTCP W2 capture configuration")
        values[key] = value
    expected = {"LUMINOR_CDR_NODE", "LUMINOR_RTCP_CAPTURE_ID", "LUMINOR_RTCP_PUBLISHER_UID",
                "LUMINOR_RTCP_PUBLISHER_GID"}
    if deferred == "1":
        expected.add(W2_DEFERRED_KEY)
    if values.get(W2_DEFERRED_KEY) != deferred:
        raise RuntimeError("RTCP W2 deferred selection differs between provisioned files")
    if values.keys() != expected or values["LUMINOR_CDR_NODE"] != config[NODE_KEY]:
        raise RuntimeError("RTCP W2 capture configuration does not match the observability node")
    capture_id = values["LUMINOR_RTCP_CAPTURE_ID"]
    if not re.fullmatch(r"[1-9][0-9]{0,9}", capture_id) or int(capture_id) > 2147483647:
        raise RuntimeError("invalid RTCP W2 capture ID")
    media_uid = pwd.getpwnam("luminor-rtpengine-hep").pw_uid
    capture_gid = grp.getgrnam("luminor-rtcp-hep").gr_gid
    if (media_uid == 0 or capture_gid == 0 or values["LUMINOR_RTCP_PUBLISHER_UID"] != str(media_uid)
            or values["LUMINOR_RTCP_PUBLISHER_GID"] != str(capture_gid)):
        raise RuntimeError("RTCP W2 capture configuration does not match the installed publisher identity")
    return int(capture_id)


def snapshot_streams(capture_id):
    return W2_STREAMS if capture_id is not None else STREAMS


@contextmanager
def quiescent_observability(tools, media_pair=None):
    rotation = tools["rotation"]
    journal_owner = (pwd.getpwnam("opensips").pw_uid, grp.getgrnam("luminor-sbc-evi").gr_gid)
    spool = pwd.getpwnam("luminor_cdr_writer")
    with ExitStack() as stack:
        enter = stack.enter_context
        enter(tools["locked_file"](tools["DEPLOY_LOCK"], 0o600, create=True))
        enter(tools["locked_file"](tools["WRITER_LOCK"], 0o640, create=False,
                                  group=grp.getgrnam("opensips").gr_gid))
        config = tools["settings"](tools["BASE"] / "observability-compiler.env")
        capture_id = w2_capture_id(config, tools)
        if selected_media_pair() != media_pair:
            raise RuntimeError("installed Standard/W2 media selection differs")
        if media_pair is not None and (capture_id is None or config.get(W2_DEFERRED_KEY) != "1"):
            raise RuntimeError("Standard/W2 requires deferred W2 observability")
        states = {stream: tools["STATES"][stream] for stream in snapshot_streams(capture_id)}
        writers = WRITERS
        if capture_id is not None:
            states["rtcp-capture"] = W2_CAPTURE_QUEUE
            writers += ("luminor-sbc-media.service", "luminor-sbc-rtcp-capture.service",
                        "luminor-sbc-rtcp-admission.service")
        if media_pair is not None:
            writers += (STANDARD_UNIT,)
        queues = {}
        for stream, directory in states.items():
            info = tools["canonical_directory"](directory)
            if stream == "rtcp-capture" and info.st_gid != grp.getgrnam("luminor-rtcp-hep").gr_gid:
                raise RuntimeError("invalid RTCP W2 capture queue group")
            enter(tools["locked_state"](directory, spool.pw_uid, require_drained=False))
            queues[stream] = enter(rotation.pinned_directory(directory, rotation.identity(info)))
        tools["require_stopped"]()
        for unit in writers:
            status = tools["unit_status"](unit)
            if (status.get("LoadState") != "loaded" or status.get("ActiveState") != "inactive"
                    or status.get("MainPID") != "0" or status.get("ControlPID") != "0"):
                raise RuntimeError(f"stop {unit} before taking a snapshot")

        yield config, queues, journal_owner, spool.pw_uid, capture_id


def capture(output, archive_root, tools, include_alpha=False):
    rotation = tools["rotation"]
    media_pair = selected_media_pair()
    if registrant_selected() and not include_alpha:
        raise RuntimeError("REGISTER requires a complete snapshot with --include-alpha")
    if media_pair is not None and not include_alpha:
        raise RuntimeError("Standard/W2 requires a complete snapshot with --include-alpha")
    with quiescent_observability(tools, media_pair) as locked, ExitStack() as stack:
        config, queues, journal_owner, spool_uid, capture_id = locked
        enter = stack.enter_context
        node = config[NODE_KEY]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", node):
            raise RuntimeError("invalid observability node")
        archive_device = tools["mount_device"](archive_root)
        output_device = tools["mount_device"](output.parent)
        if archive_device == output_device or os.path.lexists(output):
            raise RuntimeError("backup must use a separate mount and a new directory")

        stage = Path(enter(tempfile.TemporaryDirectory(prefix=".capture-", dir=output.parent)))
        for stream, suffix in snapshot_streams(capture_id).items():
            journal, identity = tools["provisioned_journal"](stream, config, journal_owner)
            if identity[0] in (archive_device, output_device):
                raise RuntimeError("journal, archive and backup must use separate mounts")
            if stream == "cdr" and os.path.lexists(tools["recovery_path"](journal)):
                raise RuntimeError("resolve active CDR recovery before capture")
            journal_parent = enter(rotation.pinned_directory(journal.parent, identity))
            if {entry.name for entry in journal_parent.iterdir()} - {"events.log", "events.log.rotation.lock"}:
                raise RuntimeError(f"resolve active {stream} rotation before capture")
            copy_checked(journal_parent / "events.log", stage / f"{stream}.journal",
                         identity[0], (*journal_owner, 0o640))
            queue = stage / "queues" / stream
            queue.mkdir(parents=True)
            queue_info = queues[stream].stat()
            for record in sorted(queues[stream].iterdir()):
                if record.name == tools["CURSOR"]:
                    # Source inode/offset is forensic evidence, never a live checkpoint.
                    target = stage / f"{stream}.source-cursor.json"
                elif re.fullmatch(r"[0-9a-f]{64}\.cdr", record.name):
                    target = queue / record.name
                else:
                    raise RuntimeError(f"unexpected {stream} queue entry")
                copy_checked(record, target, queue_info.st_dev, (spool_uid, queue_info.st_gid, 0o600))
            cold = stage / "archive" / stream
            cold.mkdir(parents=True)
            archive_path = archive_root / stream
            archive_identity = rotation.identity(tools["canonical_directory"](archive_path))
            parent = enter(rotation.pinned_directory(archive_path, archive_identity))
            capture_archive(parent, cold, archive_device, suffix, tools)

        if capture_id is not None:
            source = queues["rtcp-capture"]
            target = stage / "queues" / "rtcp-capture"
            target.mkdir()
            info = source.stat()
            for record in sorted(source.iterdir()):
                if not re.fullmatch(r"[0-9a-f]{64}\.cdr", record.name):
                    raise RuntimeError("unexpected RTCP capture queue entry")
                copy_checked(record, target / record.name, info.st_dev, (spool_uid, info.st_gid, 0o600))

        if include_alpha:
            capture_alpha(stage, media_pair)
        counts = postgres_snapshot(stage, capture_id)
        files = {}
        for path in sorted(stage.rglob("*")):
            if path.is_file():
                with path.open("rb") as data:
                    files[path.relative_to(stage).as_posix()] = hashlib.file_digest(data, "sha256").hexdigest()
        manifest = {"format": FORMAT_VERSION, "node": node, "counts": counts, "files": files}
        if capture_id is not None:
            manifest.update(format=W2_FORMAT_VERSION, capture_id=capture_id)
        if media_pair is not None:
            if selected_media_pair() != media_pair:
                raise RuntimeError("installed Standard/W2 media selection changed during capture")
            manifest.update(format=DUAL_FORMAT_VERSION, media_pair_sha256=media_pair)
        with (stage / "manifest.json").open("x", encoding="ascii") as output_manifest:
            json.dump(manifest, output_manifest, sort_keys=True)
            output_manifest.write("\n")
            output_manifest.flush()
            os.fsync(output_manifest.fileno())
        for directory in sorted((path for path in stage.rglob("*") if path.is_dir()), reverse=True):
            fsync_dir(directory)
        fsync_dir(stage)
        tools["rename"](stage, output, 1)  # RENAME_NOREPLACE
        fsync_dir(output.parent)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive_root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--include-alpha", action="store_true")
    args = parser.parse_args()
    try:
        virt = subprocess.check_output(["systemd-detect-virt", "--vm"], text=True).strip()
        if (os.geteuid() != 0 or virt != "qemu" or Path("/proc/1/comm").read_text().strip() != "systemd"
                or {entry.name for entry in Path("/sys/class/net").iterdir()} != {"lo"}):
            raise RuntimeError("use a dedicated, offline QEMU guest with systemd")
        capture(args.output, args.archive_root, runpy.run_path(MAINTENANCE), args.include_alpha)
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, f"snapshot capture failed: {error}\n")


if __name__ == "__main__":
    main()
