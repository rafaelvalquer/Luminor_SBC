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
import tempfile
import uuid


LAB = Path(__file__).resolve().parent
CAPTURE = runpy.run_path(str(LAB / "capture-unified-observability.py"))
DB_RESTORE = LAB / "restore-unified-clean-debian.sh"
RECOVERY = runpy.run_path(str(LAB / "observability-restore-recovery.py"))
RENAME_NOREPLACE, RENAME_EXCHANGE = 1, 2
DUAL_CONFIG_NAMES = ("opensips.cfg", "rtpengine.conf", CAPTURE["STANDARD_CONFIG"].name)
REGISTRANT_EXPORT_NAME = CAPTURE["REGISTRANT_EXPORT_NAME"]
REGISTRANT_BINDINGS_NAME = CAPTURE["REGISTRANT_BINDINGS_NAME"]
REGISTRANT_NAMES = {REGISTRANT_EXPORT_NAME, REGISTRANT_BINDINGS_NAME}
REGISTRANT_SNAPSHOT_FILES = {f"alpha/{name}" for name in REGISTRANT_NAMES}
REGISTRANT_MAX_BYTES = 64 * 1024


def unique_fields(fields):
    result = dict(fields)
    if len(result) != len(fields):
        raise ValueError("duplicate snapshot manifest key")
    return result


MEDIA_READERS = {
    "m3": ("media-observation-format", "media_codec_history"),
    "mf1": ("media-offer-refusal-format", "media_offer_refusal_history"),
    "r4": ("routing-relay-affinity-format", "routing_relay_affinity"),
}


def queued_media_format(payload):
    event = json.loads(payload)
    if event["Kind"] == "routing.attempted" and "media_relay_mode" in event["CDR"]:
        return "r4"
    if event["Kind"] != "media.finalized":
        return None
    observation = event["CDR"]
    if "offer_refusal" in observation:
        return "mf1"
    if any("received_audio_codec" in observation[leg] for leg in ("ingress", "egress")):
        return "m3"
    return None


def require_media_readers(formats):
    spool = "/opt/luminor/sbc/bin/luminor-cdr-spool"
    for version in sorted(formats):
        if subprocess.check_output([spool, MEDIA_READERS[version][0]], text=True, timeout=1) != f"{version}\n":
            raise RuntimeError(f"snapshot media records require an {version}-compatible spool")


def check_media_recovery(state, committed):
    if committed:
        require_media_readers(version for version, (_, key) in MEDIA_READERS.items() if state.get(key, False))


def snapshot_manifest(root, trusted_hash, node, capture_id=None, *, media_pair=None):
    counts, media_formats, _ = verified_snapshot_manifest(root, trusted_hash, node, capture_id, media_pair=media_pair)
    return counts, media_formats


def verified_snapshot_manifest(root, trusted_hash, node, capture_id=None, *, media_pair=None):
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
    if media_pair is not None and ("alpha" not in found_dirs or capture_id is None):
        raise RuntimeError("Standard/W2 requires a complete snapshot")
    if "alpha" in found_dirs:
        directories.add("alpha")
        mandatory.update(f"alpha/{name}" for name in ("COMMIT", *CAPTURE["alpha_files"](media_pair)))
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
    if media_pair is not None:
        fields.add("media_pair_sha256")
        version = CAPTURE["DUAL_FORMAT_VERSION"]
    if (not isinstance(manifest, dict) or manifest.keys() != fields
            or type(manifest["format"]) is not int or manifest["format"] != version
            or manifest["node"] != node):
        raise RuntimeError("snapshot format or node mismatch")
    if capture_id is not None and (type(manifest["capture_id"]) is not int or manifest["capture_id"] != capture_id):
        raise RuntimeError("snapshot RTCP capture ID differs from the installed profile")
    if media_pair is not None and manifest["media_pair_sha256"] != media_pair:
        raise RuntimeError("snapshot and installed Standard/W2 media pairs differ")
    counts = manifest["counts"]
    if (not isinstance(counts, list) or len(counts) != len(CAPTURE["count_tables"](capture_id))
            or any(type(n) is not int or n < 0 for n in counts)):
        raise RuntimeError("invalid snapshot counts")
    if not isinstance(manifest["files"], dict) or files.keys() != manifest["files"].keys():
        raise RuntimeError("snapshot inventory differs from manifest")
    registrant_files = REGISTRANT_SNAPSHOT_FILES & files.keys()
    if any(files[name].lstat().st_gid != 0 for name in registrant_files):
        raise RuntimeError("invalid REGISTER snapshot group")
    allowed_streams = "|".join(streams)
    allowed_queues = "|".join(sorted(queue_names))
    media_formats = set()
    media_prefixes = {f"{version}|".encode("ascii"): version for version in MEDIA_READERS}
    for name, path in files.items():
        valid = (name in mandatory or name in REGISTRANT_SNAPSHOT_FILES
                 or re.fullmatch(rf"({allowed_streams})\.source-cursor\.json", name)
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
                if name.startswith("queues/routing/"):
                    version = queued_media_format(payload)
                    if version:
                        media_formats.add(version)
            else:
                actual = hashlib.file_digest(data, "sha256").hexdigest()
                if media_formats != MEDIA_READERS.keys() and (name == "routing.journal" or
                        re.fullmatch(r"archive/routing/[0-9a-f]{32}\.r1", name)):
                    data.seek(0)
                    for line in data:
                        for prefix, version in media_prefixes.items():
                            if line.startswith(prefix):
                                media_formats.add(version)
                        if media_formats == MEDIA_READERS.keys():
                            break
        if actual != manifest["files"][name]:
            raise RuntimeError(f"snapshot checksum mismatch: {name}")
    if "alpha" in found_dirs:
        source_commit = files["alpha/COMMIT"].read_text(encoding="ascii").strip()
        if source_commit != CAPTURE["alpha_commit"]().parent.name:
            raise RuntimeError("snapshot and installed Alpha revision differ")
    require_media_readers(media_formats)
    config_digests = {}
    if media_pair is not None:
        config_digests = {name: manifest["files"][f"alpha/{name}"] for name in DUAL_CONFIG_NAMES}
    snapshot_signaling = files.get("alpha/opensips.cfg")
    registered = snapshot_signaling is not None and CAPTURE["registrant_artifact_selected"](snapshot_signaling)
    if registrant_files != (REGISTRANT_SNAPSHOT_FILES if registered else set()):
        raise RuntimeError("REGISTER snapshot files and signaling selection differ")
    if registered:
        config_digests["opensips.cfg"] = manifest["files"]["alpha/opensips.cfg"]
        config_digests.update((name, manifest["files"][f"alpha/{name}"]) for name in REGISTRANT_NAMES)
    return counts, media_formats, config_digests


def db(command, *args, **options):
    return subprocess.run(["/bin/bash", "-c", 'source "$1"; shift; "$@"', "p8",
                           str(DB_RESTORE), command, *args], text=True, **options)


NG_MANIFEST = Path("/usr/lib/luminor/sbc/b2b-ng-context-identity-v1.sha256")
NG_SELECTION = Path("/etc/luminor/sbc/ng-context-identity.env")
NG_LAUNCHER = "/usr/lib/luminor/sbc/opensips-runtime.sh"
NG_VARIABLE = "LUMINOR_B2B_NG_CONTEXT_IDENTITY"


def installed_ng_context_identity():
    capabilities = [
        subprocess.check_output(["dpkg-query", "-W",
                                 "-f=${db:Status-Status}:${X-Luminor-B2B-NG-Identity}", package],
                                text=True)
        for package in ("luminor-sbc-opensips-modules", "luminor-sbc-config")
    ]
    if capabilities == ["installed:v1", "installed:v1"]:
        for path, mode in ((NG_MANIFEST, 0o644), (NG_SELECTION, 0o600)):
            info = path.lstat()
            if (info.st_mode, info.st_uid, info.st_gid, info.st_nlink) != (stat.S_IFREG | mode, 0, 0, 1):
                raise RuntimeError(f"invalid B2B NG identity contract: {path}")
        if (NG_SELECTION.read_bytes() != b"LUMINOR_B2B_NG_CONTEXT_IDENTITY=1\n"
                or os.environ.get(NG_VARIABLE, "1") != "1"):
            raise RuntimeError("invalid persistent B2B NG identity selection")
        return True
    if (capabilities != ["installed:", "installed:"] or os.path.lexists(NG_MANIFEST)
            or os.path.lexists(NG_SELECTION) or os.environ.get(NG_VARIABLE, "0") not in ("", "0")):
        raise RuntimeError("incompatible B2B NG identity packages or selection")
    return False


def check_ng_artifact(artifact, required, *, quiet=False):
    if required:
        env = os.environ.copy()
        env[NG_VARIABLE] = "1"
        # Resolve the artifact in this process while the snapshot directory is pinned.
        with artifact.open("rb") as source:
            descriptor = source.fileno()
            subprocess.run([NG_LAUNCHER, "--check-ng-identity-artifact", f"/proc/self/fd/{descriptor}"],
                           pass_fds=(descriptor,), check=True, timeout=15, env=env,
                           stdout=subprocess.DEVNULL if quiet else None,
                           stderr=subprocess.DEVNULL if quiet else None)
    elif re.search(r'^# luminor-requires: b2b-ng-context-identity|'
                   r'^[ \t]*modparam[ \t]*\([ \t]*[^,\n]+,[ \t]*"b2b_ng_context_identity"',
                   artifact.read_text(), re.MULTILINE):
        raise RuntimeError("restore configuration requires B2B NG identity v1")


def check_restore_artifact(artifact, required, config, capture_id, media_pair=None):
    check_ng_artifact(artifact, required, quiet=media_pair is not None)
    content = artifact.read_text()
    for version, requirement, parameter in (
        ("m3", "media-observation-m3", "media_audio_codec"),
        ("mf1", "media-offer-refusal-mf1", "media_offer_refusal"),
    ):
        if not re.search(rf'^# luminor-requires: {requirement}|'
                         rf'^[ \t]*modparam[ \t]*\([ \t]*[^,\n]+,[ \t]*"{parameter}"',
                         content, re.MULTILINE):
            continue
        with artifact.open("rb") as source:
            descriptor = source.fileno()
            # awk treats /dev/stdin as its existing input stream. The launcher
            # must be able to reopen the pinned file for each capability check.
            capability = subprocess.check_output([NG_LAUNCHER, f"--check-media-{version}-offline-artifact",
                                                  f"/proc/self/fd/{descriptor}"],
                                                 pass_fds=(descriptor,), text=True, timeout=15,
                                                 env=signaling_env(required, config, capture_id, media_pair),
                                                 stderr=subprocess.DEVNULL if media_pair is not None else None)
        if capability != f"{version}\n":
            raise RuntimeError(f"restore configuration requires media observation {version}")


def check_registrant_selection(artifact):
    installed = CAPTURE["registrant_selected"]()
    selected = os.path.lexists(artifact) and CAPTURE["registrant_artifact_selected"](artifact)
    if selected != installed:
        raise RuntimeError("restore signaling differs from the installed REGISTER selection")
    return installed


def open_registrant_input(path, mode, *, device=None):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    source = os.fdopen(os.open(path, flags), "rb")
    try:
        info = os.fstat(source.fileno())
        if ((info.st_mode, info.st_uid, info.st_gid, info.st_nlink) != (stat.S_IFREG | mode, 0, 0, 1)
                or device is not None and info.st_dev != device):
            raise RuntimeError("invalid mode, owner or device for protected REGISTER input")
        return source
    except BaseException:
        source.close()
        raise


def read_registrant_json(path, expected_digest=None, *, mode=0o600, device=None):
    with open_registrant_input(path, mode, device=device) as source:
        data = source.read(REGISTRANT_MAX_BYTES + 1)
    if not data or len(data) > REGISTRANT_MAX_BYTES:
        raise RuntimeError("invalid size for protected REGISTER input")
    if expected_digest is not None and hashlib.sha256(data).hexdigest() != expected_digest:
        raise RuntimeError("REGISTER snapshot input differs from its authenticated checksum")
    try:
        return json.loads(data, object_pairs_hook=unique_fields)
    except ValueError:
        raise RuntimeError("invalid protected REGISTER input") from None


def registrant_records(path, expected_digest=None, *, device=None):
    config = read_registrant_json(path, expected_digest, device=device)
    records = config.get("registrations") if isinstance(config, dict) and config.keys() == {"registrations"} else None
    if not isinstance(records, list) or len(records) > 128:
        raise RuntimeError("invalid protected REGISTER export")
    fields = ("trunk", "aor", "username", "password")
    result = []
    for row in records:
        required = {*fields, "expiry"}
        if (not isinstance(row, dict) or not required <= row.keys() or row.keys() - required - {"enabled"}
                or any(not isinstance(row[field], str) for field in fields)
                or type(row["expiry"]) is not int or type(row.get("enabled", True)) is not bool):
            raise RuntimeError("invalid protected REGISTER export")
        result.append(tuple(row[field] for field in fields) + (row["expiry"], row.get("enabled", True)))
    if len(result) != len(set(result)):
        raise RuntimeError("duplicate protected REGISTER export entry")
    return sorted(result)


def registrant_bindings(path, expected_digest=None, *, mode=0o600, device=None):
    bindings = read_registrant_json(path, expected_digest, mode=mode, device=device)
    if (not isinstance(bindings, dict) or len(bindings) > 128
            or any(not isinstance(endpoints, list) or len(endpoints) != 3
                   or any(not isinstance(endpoint, str) or not endpoint for endpoint in endpoints)
                   for endpoints in bindings.values())):
        raise RuntimeError("invalid protected REGISTER endpoint contract")
    return bindings


def verify_registrant_destination(active, snapshot, authenticated):
    installed = check_registrant_selection(active)
    selected = os.path.lexists(snapshot) and CAPTURE["registrant_artifact_selected"](snapshot)
    if installed != selected or (authenticated.keys() & REGISTRANT_NAMES) != (REGISTRANT_NAMES if selected else set()):
        raise RuntimeError("restore snapshot and installed REGISTER selection differ")
    if not installed:
        return
    records = registrant_records(snapshot.with_name(REGISTRANT_EXPORT_NAME), authenticated[REGISTRANT_EXPORT_NAME])
    expected = registrant_bindings(snapshot.with_name(REGISTRANT_BINDINGS_NAME),
                                  authenticated[REGISTRANT_BINDINGS_NAME])
    local = CAPTURE["ALPHA_CONFIG"] / REGISTRANT_BINDINGS_NAME
    if registrant_bindings(local, mode=0o644) != expected:
        raise RuntimeError("restore REGISTER endpoints differ from the provisioned destination")
    with tempfile.TemporaryDirectory(prefix="luminor-registrant-", dir="/run") as temporary:
        exported = Path(temporary) / REGISTRANT_EXPORT_NAME
        CAPTURE["export_registrant"](exported)
        if registrant_records(exported) != records:
            raise RuntimeError("restore REGISTER export differs from the provisioned destination")


def authenticated_registrant_input(root, trusted_hash):
    """Verify the provisioning input without requiring an installed SBC."""
    device = root.stat().st_dev
    alpha = root / "alpha"
    info = alpha.lstat()
    if (info.st_mode, info.st_uid, info.st_gid, info.st_dev) != (stat.S_IFDIR | 0o700, 0, 0, device):
        raise RuntimeError("invalid REGISTER snapshot configuration directory")
    with open_registrant_input(root / "manifest.json", 0o600, device=device) as manifest_file:
        if hashlib.file_digest(manifest_file, "sha256").hexdigest() != trusted_hash:
            raise RuntimeError("snapshot manifest hash mismatch")
        manifest_file.seek(0)
        manifest = json.load(manifest_file, object_pairs_hook=unique_fields)
    files = manifest.get("files") if isinstance(manifest, dict) else None
    required = REGISTRANT_SNAPSHOT_FILES | {"alpha/opensips.cfg"}
    if (not isinstance(files, dict) or not required <= files.keys()
            or any(not isinstance(files[name], str) or not re.fullmatch(r"[0-9a-f]{64}", files[name])
                   for name in required)):
        raise RuntimeError("snapshot manifest lacks authenticated REGISTER input")
    with open_registrant_input(alpha / "opensips.cfg", 0o600, device=device) as signaling:
        if hashlib.file_digest(signaling, "sha256").hexdigest() != files["alpha/opensips.cfg"]:
            raise RuntimeError("snapshot signaling checksum mismatch")
    if not CAPTURE["registrant_artifact_selected"](alpha / "opensips.cfg"):
        raise RuntimeError("snapshot signaling does not select REGISTER")
    records = registrant_records(alpha / REGISTRANT_EXPORT_NAME, files[f"alpha/{REGISTRANT_EXPORT_NAME}"], device=device)
    bindings = registrant_bindings(alpha / REGISTRANT_BINDINGS_NAME, files[f"alpha/{REGISTRANT_BINDINGS_NAME}"], device=device)
    if set(bindings) != {row[0] for row in records}:
        raise RuntimeError("snapshot REGISTER endpoints and registrations differ")


def verify_registrant_input_mount(root, trusted_hash):
    if not root.is_absolute() or root.resolve(strict=True) != root:
        raise RuntimeError("REGISTER snapshot must be an absolute canonical directory")
    mount = root.parent
    mount_info = mount.stat()
    if (not mount.is_mount() or mount_info.st_uid != 0 or mount_info.st_mode & 0o022
            or mount_info.st_dev in (Path("/").stat().st_dev, Path("/var/lib").stat().st_dev)):
        raise RuntimeError("REGISTER snapshot requires a separate root-owned mount")
    descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(descriptor)
        if (info.st_mode, info.st_uid, info.st_gid, info.st_dev) != (stat.S_IFDIR | 0o700, 0, 0, mount_info.st_dev):
            raise RuntimeError("invalid REGISTER snapshot directory")
        if not os.fstatvfs(descriptor).f_flag & os.ST_RDONLY:
            raise RuntimeError("REGISTER snapshot mount must be read-only")
        authenticated_registrant_input(Path(f"/proc/self/fd/{descriptor}"), trusted_hash)
    finally:
        os.close(descriptor)


def recoverable_file(state, destination, committed):
    for entry in state["files"]:
        if Path(entry["final"]) != destination:
            continue
        final, reserve = RECOVERY["paths"](entry)
        expected = entry["new"] if committed else entry["original"]
        for candidate in (final, reserve):
            if RECOVERY["fingerprint"](candidate) == expected and expected is not None:
                return candidate
        raise RuntimeError(f"restore artifact cannot be identified: {destination.name}")
    return None


def check_signaling_recovery(state, required, committed, config, capture_id, media_pair=None):
    signaling = CAPTURE["ALPHA_CONFIG"] / "opensips.cfg"
    candidate = recoverable_file(state, signaling, committed)
    registered = check_registrant_selection(candidate if candidate is not None else signaling)
    if registered and candidate is None:
        raise RuntimeError("REGISTER restore requires a complete snapshot")
    if media_pair is not None:
        primary = recoverable_file(state, CAPTURE["ALPHA_CONFIG"] / "rtpengine.conf", committed)
        standard = recoverable_file(state, CAPTURE["STANDARD_CONFIG"], committed)
        if any(path is None for path in (candidate, primary, standard)):
            raise RuntimeError("Standard/W2 restore lacks coordinated configuration files")
        CAPTURE["check_media_pair"](primary, standard, candidate)
        check_staged_signaling(candidate, required, config, capture_id, media_pair)
    if candidate is not None:
        check_restore_artifact(candidate, required, config, capture_id, media_pair)
        if registered and media_pair is None:
            check_staged_signaling(candidate, required, config, capture_id)
        return
    # A journal-only restoration does not exchange signaling configuration.
    if required or signaling.exists():
        check_restore_artifact(signaling, required, config, capture_id)


def signaling_env(required, config, capture_id, media_pair=None):
    env = os.environ.copy()
    key = CAPTURE["W2_JOURNAL_KEY"]
    deferred = CAPTURE["W2_DEFERRED_KEY"]
    env[key] = config[key] if capture_id is not None else ""
    env[deferred] = config.get(deferred, "0") if capture_id is not None else "0"
    env[NG_VARIABLE] = "1" if required else "0"
    env[CAPTURE["STANDARD_VARIABLE"]] = "1" if media_pair is not None else "0"
    return env


def check_staged_signaling(artifact, required, config, capture_id, media_pair=None):
    output = subprocess.DEVNULL if media_pair is not None else None
    subprocess.run([NG_LAUNCHER, "--check", str(artifact)], check=True,
                   env=signaling_env(required, config, capture_id, media_pair), stdout=output, stderr=output)


def require_matching_media_resources(active_paths, staged_paths):
    destination = CAPTURE["check_media_pair"](*active_paths)
    restored = CAPTURE["check_media_pair"](*staged_paths)
    if restored != destination:
        raise RuntimeError("snapshot Standard/W2 resources differ from the provisioned destination")


def stage_file(source, temporary, owner, cut=None, *, expected_sha256=None, source_device=None):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    if expected_sha256 is None:
        data = source.open("rb")
    else:
        data = os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb")
    with data, os.fdopen(os.open(temporary, flags, 0o600), "wb") as out:
        if expected_sha256 is not None:
            info = os.fstat(data.fileno())
            if (info.st_mode != stat.S_IFREG | 0o600 or info.st_uid != 0 or info.st_nlink != 1
                    or info.st_dev != source_device):
                raise RuntimeError(f"invalid snapshot configuration source: {source.name}")
        if cut == "preparation":
            out.write(data.read(1))
            out.flush()
            os.fsync(out.fileno())
            CAPTURE["fsync_dir"](temporary.parent)
            pause_for_cut("preparation", cut)
        if expected_sha256 is None:
            shutil.copyfileobj(data, out)
        else:
            digest = hashlib.sha256()
            while block := data.read(128 * 1024):
                out.write(block)
                digest.update(block)
            if digest.hexdigest() != expected_sha256:
                raise RuntimeError(f"snapshot configuration changed during staging: {source.name}")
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
                   cut=None, *, capture_id=None, media_formats=(), media_pair=None, config_digests=None):
    required = installed_ng_context_identity()
    active_artifact = CAPTURE["ALPHA_CONFIG"] / "opensips.cfg"
    if required or active_artifact.exists():
        check_restore_artifact(active_artifact, required, config, capture_id, media_pair)
    snapshot_alpha = root / "alpha"
    snapshot_artifact = snapshot_alpha / "opensips.cfg"
    authenticated = config_digests or {}
    managed_registrant = REGISTRANT_EXPORT_NAME in authenticated
    verify_registrant_destination(active_artifact, snapshot_artifact, authenticated)
    if media_pair is None and snapshot_artifact.exists():
        check_restore_artifact(snapshot_artifact, required, config, capture_id, media_pair)
    standard = CAPTURE["STANDARD_CONFIG"]
    primary = CAPTURE["ALPHA_CONFIG"] / "rtpengine.conf"
    if media_pair is not None:
        if authenticated.keys() - REGISTRANT_NAMES != set(DUAL_CONFIG_NAMES):
            raise RuntimeError("Standard/W2 restore requires authenticated configuration digests")
        CAPTURE["check_media_pair"](primary, standard, active_artifact)
        check_staged_signaling(active_artifact, required, config, capture_id, media_pair)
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
                for name, (destination, mode) in CAPTURE["alpha_files"](media_pair).items():
                    current = destination.lstat()
                    if (current.st_mode, current.st_uid, current.st_gid, current.st_nlink) != (
                            stat.S_IFREG | mode, 0, 0, 1):
                        raise RuntimeError(f"invalid Alpha restore target: {name}")
                    original = rotation.identity(current)
                    stage.append((root / "alpha" / name, destination, (0, 0, mode), original))
                    alpha_targets.add(destination)

            state = RECOVERY["prepare"](stage, token, db, CAPTURE["fsync_dir"], w2=capture_id is not None,
                                        media_codec_history="m3" in media_formats,
                                        media_offer_refusal_history="mf1" in media_formats,
                                        routing_relay_affinity="r4" in media_formats, media_pair=media_pair)
            staged = []
            prepared_digests = {}
            for index, ((source, destination, owner, original), entry) in enumerate(
                    zip(stage, state["files"], strict=True)):
                temporary = destination.parent / Path(entry["reserve"]).name
                expected_sha256 = None
                if destination in alpha_targets:
                    expected_sha256 = authenticated.get(destination.name)
                stage_file(source, temporary, owner, cut if index == 0 else None,
                           expected_sha256=expected_sha256, source_device=input_device)
                if expected_sha256 is not None:
                    prepared_digests[entry["final"]] = expected_sha256
                if destination == CAPTURE["ALPHA_CONFIG"] / "opensips.cfg":
                    check_staged_signaling(temporary, required, config, capture_id, media_pair)
                staged.append((temporary, destination, original))

            if installed_ng_context_identity() != required:
                raise RuntimeError("B2B NG identity selection changed during restore preparation")
            if CAPTURE["selected_media_pair"]() != media_pair:
                raise RuntimeError("installed Standard/W2 media selection changed during restore preparation")
            if check_registrant_selection(active_artifact) != managed_registrant:
                raise RuntimeError("installed REGISTER selection changed during restore preparation")
            if media_pair is not None:
                prepared_media = {destination: temporary for temporary, destination, _ in staged}
                media_paths = (primary, standard, active_artifact)
                require_matching_media_resources(media_paths, tuple(prepared_media[path] for path in media_paths))
            require_media_readers(media_formats)
            RECOVERY["seal"](state, CAPTURE["fsync_dir"], expected_digests=prepared_digests)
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
                if media_pair is not None and destination == primary:
                    pause_for_cut("media-publication", cut)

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
                    if media_pair is not None or managed_registrant:
                        check_signaling_recovery(state, required, did_commit, config, capture_id, media_pair)
                    check_media_recovery(state, did_commit)
                    RECOVERY["settle"](state, did_commit, tools["rename"], CAPTURE["fsync_dir"])


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, nargs="?")
    parser.add_argument("manifest_sha256", nargs="?")
    parser.add_argument("archive_root", type=Path, nargs="?")
    parser.add_argument("--recover", action="store_true")
    parser.add_argument("--verify-registrant-input", action="store_true",
                        help="authenticate a read-only snapshot's REGISTER input before installation")
    parser.add_argument("--pause-after", choices=("preparation", "publication", "media-publication",
                                                  "media-rollback", "commit"))
    args = parser.parse_args()
    try:
        virt = subprocess.check_output(["systemd-detect-virt", "--vm"], text=True).strip()
        if (os.geteuid() != 0 or os.getegid() != 0 or virt != "qemu" or Path("/proc/1/comm").read_text().strip() != "systemd"
                or {entry.name for entry in Path("/sys/class/net").iterdir()} != {"lo"}):
            raise RuntimeError("use a dedicated, offline QEMU guest with systemd")
        if args.verify_registrant_input:
            if (args.snapshot is None or not re.fullmatch(r"[0-9a-f]{64}", args.manifest_sha256 or "")
                    or args.archive_root is not None or args.recover or args.pause_after):
                raise RuntimeError("REGISTER input verification requires only snapshot and manifest digest")
            verify_registrant_input_mount(args.snapshot, args.manifest_sha256)
            print("Verified protected REGISTER input")
            return
        tools = runpy.run_path(CAPTURE["MAINTENANCE"])
        if args.recover:
            if any((args.snapshot, args.manifest_sha256, args.archive_root)) or args.pause_after not in (None, "media-rollback"):
                raise RuntimeError("recover takes no snapshot or archive arguments")
            media_pair = CAPTURE["selected_media_pair"]()
            with CAPTURE["quiescent_observability"](tools, media_pair) as (config, _, _, _, capture_id):
                if not os.path.lexists(RECOVERY["STATE"]):
                    print("No pending observability restore")
                    return
                state = RECOVERY["load_state"]()
                if state.get("media_pair_sha256") != media_pair:
                    raise RuntimeError("installed Standard/W2 media selection differs from restore state")
                if args.pause_after and (media_pair is None or state.get("phase") == "preparing"):
                    raise RuntimeError("media rollback cut requires a published Standard/W2 restore")
                required = installed_ng_context_identity()
                if state.get("phase") == "preparing":
                    check_signaling_recovery(state, required, False, config, capture_id, media_pair)
                    RECOVERY["discard_preparation"](state, CAPTURE["fsync_dir"])
                    print("Discarded interrupted restore preparation")
                else:
                    did_commit = RECOVERY["committed"](state, db)
                    if args.pause_after and did_commit:
                        raise RuntimeError("media rollback cut requires an uncommitted restore")
                    check_signaling_recovery(state, required, did_commit, config, capture_id, media_pair)
                    check_media_recovery(state, did_commit)

                    def after_media_rollback(final):
                        if final == CAPTURE["ALPHA_CONFIG"] / "rtpengine.conf":
                            pause_for_cut("media-rollback", args.pause_after)

                    RECOVERY["settle"](state, did_commit, tools["rename"], CAPTURE["fsync_dir"],
                                       after_rollback_exchange=after_media_rollback if args.pause_after else None)
                    print("Recovered committed restore" if did_commit else "Rolled back interrupted restore")
            return
        if not all((args.snapshot, args.manifest_sha256, args.archive_root)):
            raise RuntimeError("restore needs snapshot, manifest digest and archive directory")
        if args.pause_after == "media-rollback":
            raise RuntimeError("media rollback cut requires --recover")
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
            media_pair = CAPTURE["selected_media_pair"]()
            if args.pause_after == "media-publication" and media_pair is None:
                raise RuntimeError("media publication cut requires a Standard/W2 destination")
            counts, media_formats, config_digests = verified_snapshot_manifest(
                root, args.manifest_sha256, config[CAPTURE["NODE_KEY"]], capture_id, media_pair=media_pair)
            locked = stack.enter_context(CAPTURE["quiescent_observability"](tools, media_pair))
            active_config, queues, journal_owner, spool_uid, active_capture_id = locked
            if active_config != config or active_capture_id != capture_id:
                raise RuntimeError("observability configuration changed during restore preflight")
            apply_snapshot(root, counts, args.archive_root, config, queues, journal_owner, spool_uid,
                           tools, stack, args.pause_after, capture_id=capture_id, media_formats=media_formats,
                           media_pair=media_pair, config_digests=config_digests)
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, f"snapshot restore failed: {error}\n")


if __name__ == "__main__":
    main()
