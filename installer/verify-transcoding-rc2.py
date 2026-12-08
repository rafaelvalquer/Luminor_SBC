#!/usr/bin/env python3
"""Verify and optionally install the pinned internal Linux amd64 delivery."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile


ASSET = "luminor-transcoding-engine-1.0.0-rc.2-linux-x86-64-internal.tar.gz"
ARCHIVE_SHA256 = "63792ebdd7a6df3b4a11950c7d03f15eba1016529cc35256ed5a72769f104f50"
SOURCE = "3161bd6052fb5babdaa524b3e787462204447393"
UPSTREAM = "faaa895862165acde6df8add722ba4f85a25007d"
BACKPORTS = ["53d06732711b8b03d292a4218c9570ec464cb751"]
VERSION = "1.0.0-rc.2"
INSTALL_BASE = Path("/opt/luminor/transcoding-engine")
SONAME = "libbcg729.so.0"
PREFIXES = ("reference", "optimized")
METADATA = "share/luminor-transcoding-engine/luminor-engine.json"
LICENSE = "share/licenses/luminor-transcoding-engine/UPSTREAM-LICENSE.txt"
PREFIX_FILES = {
    "include/bcg729/decoder.h", "include/bcg729/encoder.h",
    "include/luminor/decoder_batch.h", "lib/libbcg729.a", f"lib/{SONAME}",
    METADATA, LICENSE,
}
FILES = {
    "manifest.json", "sbom.cdx.json", "docs/API_REFERENCE.md", "docs/CHANGELOG.md",
    "docs/COMPATIBILITY.md", "docs/HOMOLOGATION.md", "docs/INSTALL.md",
    "docs/SBC_INTEGRATION_HANDOFF.md",
} | {f"{variant}/{path}" for variant in PREFIXES for path in PREFIX_FILES}
LINKS = {f"{variant}/lib/libbcg729.so": SONAME for variant in PREFIXES}
DIRECTORIES = {
    str(parent) for path in FILES | LINKS.keys()
    for parent in PurePosixPath(path).parents if parent != PurePosixPath(".")
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_release(path):
    with path.open("rb") as file:
        data = file.read(377268)
    require(len(data) == 377267 and sha256(data) == ARCHIVE_SHA256,
            "tarball differs from the authenticated RC.2 SHA-256")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        members = {}
        for member in archive:
            name = member.name
            require(name not in members, f"duplicate tar member: {name}")
            require(
                (member.isdir() and name in DIRECTORIES)
                or (member.isfile() and name in FILES | {"SHA256SUMS"})
                or (member.issym() and name in LINKS and member.linkname == LINKS[name]),
                f"unexpected tar member: {name}",
            )
            members[name] = member
        require(members.keys() == DIRECTORIES | FILES | LINKS.keys() | {"SHA256SUMS"},
                "missing tar members")
        files = {name: archive.extractfile(members[name]).read() for name in FILES | {"SHA256SUMS"}}
    checksums = {}
    for line in files["SHA256SUMS"].decode("ascii").splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})  (.+)", line)
        require(match is not None, "malformed internal SHA256SUMS")
        digest, name = match.groups()
        require(name not in checksums, f"duplicate internal checksum: {name}")
        checksums[name] = digest
    require(checksums == {name: sha256(files[name]) for name in FILES},
            "internal SHA256SUMS does not match the archive")
    return files


def inspect_elf(shared, archive, temp):
    elf = temp / SONAME
    elf.write_bytes(shared)
    static = temp / "libbcg729.a"
    static.write_bytes(archive)
    env = {**os.environ, "LC_ALL": "C"}
    output = subprocess.check_output(
        ["/usr/bin/readelf", "-WhdV", "--dyn-syms", str(elf)], text=True, env=env, timeout=10,
    )
    require(re.search(r"Class:\s+ELF64", output)
            and re.search(r"Machine:\s+Advanced Micro Devices X86-64", output)
            and re.search(r"Type:\s+DYN", output), "unexpected ELF architecture or type")
    require(not re.search(r"\((?:RPATH|RUNPATH)\)", output), "unexpected ELF library search path")
    sonames = re.findall(r"\(SONAME\)[^\n]*\[([^\]]+)\]", output)
    require(sonames == [SONAME], "unexpected ELF SONAME")
    symbols = re.findall(
        r"^\s*\d+:\s+[0-9a-f]+\s+\d+\s+FUNC\s+GLOBAL\s+DEFAULT\s+\d+\s+(\w+)\s*$",
        output, re.MULTILINE,
    )
    members = subprocess.check_output(["/usr/bin/ar", "t", str(static)], text=True, env=env, timeout=10)
    return {
        "soname": SONAME,
        "needed": re.findall(r"\(NEEDED\)[^\n]*\[([^\]]+)\]", output),
        "glibc_versions": sorted(set(re.findall(r"Name: (GLIBC_[\d.]+)", output))),
        "exports": sorted(symbols),
    }, len(members.splitlines())


def verify(path, sums):
    expected = f"{ARCHIVE_SHA256}  {ASSET}\n".encode()
    with sums.open("rb") as file:
        require(file.read(len(expected) + 1) == expected,
                "external SHA256SUMS does not match the authenticated RC.2")
    files = read_release(path)
    manifest = json.loads(files["manifest.json"])
    sbom = json.loads(files["sbom.cdx.json"])
    require(manifest["distribution"] == "internal"
            and manifest["external_distribution_authorized"] is False
            and manifest["includes_static"] is True
            and manifest["source_commit"] == SOURCE and manifest["version"] == VERSION
            and manifest["platform"] == "linux-x86-64" and manifest["symlinks"] == LINKS
            and manifest["bcg729_revision"] == UPSTREAM and manifest["bcg729_backports"] == BACKPORTS,
            "unexpected RC.2 manifest identity or distribution policy")
    require(sbom["bomFormat"] == "CycloneDX" and sbom["specVersion"] == "1.5"
            and sbom["metadata"]["component"]["version"] == VERSION, "unexpected RC.2 SBOM")
    components = {entry["bom-ref"]: entry for entry in sbom["components"]}
    variants = {prefix.capitalize() for prefix in PREFIXES}
    require(len(components) == len(sbom["components"])
            and components.keys() == variants | {f"{name}:archive" for name in variants}
            | {"bcg729-source", "system:libc.so.6"}
            and components["bcg729-source"]["version"] == UPSTREAM
            and manifest["backends"].keys() == variants, "unexpected RC.2 component inventory")
    results = {}
    with tempfile.TemporaryDirectory() as directory:
        for prefix in PREFIXES:
            variant = prefix.capitalize()
            shared = files[f"{prefix}/lib/{SONAME}"]
            static = files[f"{prefix}/lib/libbcg729.a"]
            elf, count = inspect_elf(shared, static, Path(directory))
            shared_hash, static_hash = sha256(shared), sha256(static)
            backend = manifest["backends"][variant]
            metadata = json.loads(files[f"{prefix}/{METADATA}"])
            require(metadata["variant"] == variant and metadata["source_commit"] == SOURCE
                    and metadata["distribution"] == "internal" and metadata["version"] == VERSION
                    and metadata["architecture"] == "x86-64" and metadata["platform"] == "Linux"
                    and metadata["bcg729_revision"] == UPSTREAM and metadata["bcg729_backports"] == BACKPORTS
                    and metadata["notice_sha256"] == sha256(files[f"{prefix}/{LICENSE}"])
                    and backend["version"] == VERSION and backend["bcg729_revision"] == UPSTREAM
                    and backend["backports"] == BACKPORTS, f"{variant}: inconsistent metadata")
            for entry in (backend, metadata):
                require(entry["elf"] == elf and entry["archive_member_count"] == count
                        and entry["shared_sha256"] == shared_hash and entry["archive_sha256"] == static_hash,
                        f"{variant}: binary differs from its manifest")
            for component, digest in ((variant, shared_hash), (f"{variant}:archive", static_hash)):
                require(components[component]["hashes"] == [{"alg": "SHA-256", "content": digest}],
                        f"{component}: binary differs from its SBOM")
            results[prefix] = {"shared_sha256": shared_hash, "archive_sha256": static_hash, **elf}
    files["SHA256SUMS.release"] = expected
    return ({"version": VERSION, "source_commit": SOURCE, "artifact_sha256": ARCHIVE_SHA256,
             "distribution": "internal", "variants": results}, files)


def root_owned(info):
    return info.st_uid == 0 and info.st_gid == 0


def check_installation(release, files):
    for path in [release] + [release / name for name in sorted(DIRECTORIES)]:
        info = path.lstat()
        require(root_owned(info) and info.st_mode == stat.S_IFDIR | 0o555,
                f"versioned directory differs from release: {path}")
    paths = {str(path.relative_to(release)) for path in release.rglob("*")}
    require(paths == DIRECTORIES | files.keys() | LINKS.keys(), "installed inventory differs from release")
    for name, payload in files.items():
        path = release / name
        info = path.lstat()
        require(root_owned(info) and info.st_mode == stat.S_IFREG | 0o444
                and info.st_size == len(payload) and path.read_bytes() == payload,
                f"installed file differs from release: {name}")
    for name, target in LINKS.items():
        path = release / name
        info = path.lstat()
        require(root_owned(info) and stat.S_ISLNK(info.st_mode) and os.readlink(path) == target,
                f"installed link differs from release: {name}")


def open_install_base():
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    # The CLI is single threaded. New parents need to be traversable by DynamicUser.
    previous = os.umask(0o022)
    try:
        for path in (Path("/opt"), INSTALL_BASE.parent, INSTALL_BASE):
            path.mkdir(mode=0o755, exist_ok=True)
            info = path.lstat()
            require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0
                    and not info.st_mode & 0o022 and info.st_mode & 0o001,
                    f"unsafe installation parent: {path}")
            fd = os.open(path.parent, directory_flags)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        os.umask(previous)
    return os.open(INSTALL_BASE, directory_flags)


def install(files):
    require(sys.platform == "linux" and platform.machine() == "x86_64" and os.geteuid() == 0,
            "installation requires root on Linux x86-64")
    import fcntl

    # Only root can modify the hierarchy during staging, verification and rename.
    release = INSTALL_BASE / VERSION
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    base_fd = open_install_base()
    try:
        fcntl.flock(base_fd, fcntl.LOCK_EX)
        if release.exists() or release.is_symlink():
            check_installation(release, files)
            os.fsync(base_fd)
            return release, False
        staging = Path(tempfile.mkdtemp(prefix=".rc2-", dir=INSTALL_BASE))
        try:
            directories = [staging]
            for name in sorted(DIRECTORIES):
                path = staging / name
                path.mkdir(mode=0o700)
                directories.append(path)
            for name, payload in files.items():
                with (staging / name).open("xb") as stream:
                    stream.write(payload)
                    stream.flush()
                    os.fchown(stream.fileno(), 0, 0)
                    os.fchmod(stream.fileno(), 0o444)
                    os.fsync(stream.fileno())
            for name, target in LINKS.items():
                path = staging / name
                os.symlink(target, path)
                os.chown(path, 0, 0, follow_symlinks=False)
            for path in reversed(directories):
                fd = os.open(path, directory_flags)
                try:
                    os.fchown(fd, 0, 0)
                    os.fchmod(fd, 0o555)
                    os.fsync(fd)
                finally:
                    os.close(fd)
            check_installation(staging, files)
            staging.rename(release)
            os.fsync(base_fd)
        finally:
            if staging.exists():
                shutil.rmtree(staging)
        return release, True
    finally:
        os.close(base_fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("sha256sums", type=Path)
    parser.add_argument("--install", action="store_true", help=f"publish under {INSTALL_BASE / VERSION}")
    args = parser.parse_args()
    try:
        result, files = verify(args.archive, args.sha256sums)
        if args.install:
            path, created = install(files)
            result["installation"] = {"path": str(path), "created": created}
    except (KeyError, OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as error:
        parser.exit(1, f"RC.2 verification failed: {error}\n")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
