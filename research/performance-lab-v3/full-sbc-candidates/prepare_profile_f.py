#!/usr/bin/env python3
"""Prepare uma cópia privada do Perfil F para comparar o tamanho do poller."""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile


ARCHIVE_SHA256 = "846242e3c4c7e7df0a86d9875321353953c1ce825f8b832f473ca1c3d4f4b4c3"
OVERLAY_SHA256 = "4be2fef133ad56dbb683aaf23e94fedaa45d0a9e52bc08621832d97d90109026"
VERIFIER_SHA256 = "f42eaf0afa713fe0b3acf6f70c14e9cd67c794f06f1f6115472e41d6fa75e981"
RTPENGINE_SHA256 = "79c51373dcb442aa3b0b20d90797a09ab08359c71d626f975faf73a0292455e5"
VERIFIER = Path("lab/verify-mixed-cdr.py")
OPTIONS = {"reference": [], "poller16": ["--poller-size=16"]}
OVERLAY_FILES = {
    "lab/run-routing-benchmark-native.sh",
    "lab/run-mixed-cdr-generator.sh",
    "lab/mixed_workload_budget.py",
    "lab/verify-mixed-cdr.py",
    "lab/mixed_operational_queries.py",
    "lab/mixed_health_units.py",
}

CODEC_PROBE = r'''def observed_bcg729(media_proc):
    mappings = {}
    for line in (media_proc / "maps").read_text().splitlines():
        fields = line.split(maxsplit=5)
        if len(fields) != 6:
            continue
        mapped = fields[5]
        path = Path(mapped.removesuffix(" (deleted)"))
        if not re.fullmatch(r"libbcg729\.so(?:\.\d+)*", path.name) or mapped in mappings:
            continue
        item = {"path": mapped, "device": fields[3], "inode": int(fields[4]), "sha256": None}
        mappings[mapped] = item
        major, minor = (int(component, 16) for component in fields[3].split(":"))
        if mapped.endswith(" (deleted)"):
            continue
        try:
            with path.open("rb") as library:
                fs = os.fstat(library.fileno())
                if (os.major(fs.st_dev), os.minor(fs.st_dev), fs.st_ino) == (major, minor, item["inode"]):
                    item["sha256"] = hashlib.file_digest(library, "sha256").hexdigest()
        except OSError:
            continue
    return list(mappings.values())


'''


def sha256(path):
    with path.open("rb") as binary:
        return hashlib.file_digest(binary, "sha256").hexdigest()


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"contexto esperado não é único: {old.strip()!r}")
    return source.replace(old, new, 1)


def instrument(source, variant):
    # A coleta ocorre antes de sinalizar prontidão, igualmente nos dois braços.
    source = replace_once(source, "def main():\n", CODEC_PROBE + "def main():\n")
    launch = "        media_context = (health_units.service("
    source = replace_once(source, launch, f"        media_command.extend({OPTIONS[variant]!r})\n" + launch)
    start = "        media = stack.enter_context(media_context)\n"
    probe = f'''        media_pid = health_units.identities["media"]["pid"] if health_units else media.pid
        media_proc = Path("/proc") / str(media_pid)
        media_argv = [os.fsdecode(arg) for arg in (media_proc / "cmdline").read_bytes().rstrip(b"\\0").split(b"\\0")]
        with (media_proc / "exe").open("rb") as media_executable:
            media_sha256 = hashlib.file_digest(media_executable, "sha256").hexdigest()
        media_process = {{"variant": {variant!r}, "pid": media_pid, "argv": media_argv,
                         "executable_sha256": media_sha256,
                         "bcg729_mappings_at_start": observed_bcg729(media_proc)}}
        (directory / "media-process.json").write_text(json.dumps(media_process) + "\\n", encoding="utf-8")
        if media_argv != media_command or media_sha256 != {RTPENGINE_SHA256!r}:
            raise RuntimeError("RTPengine argv or executable differs from the pinned Profile F arm")
'''
    source = replace_once(source, start, start + probe)
    report = '        report = {"seconds_per_class": args.seconds,'
    source = replace_once(source, report,
                          '        media_process["bcg729_mappings_at_end"] = observed_bcg729(media_proc)\n'
                          '        (directory / "media-process.json").write_text(json.dumps(media_process) + "\\n", encoding="utf-8")\n'
                          + report)
    output = '    args.report.write_text(json.dumps(report, indent=2) + "\\n")\n'
    return replace_once(source, output, '    report["media_process"] = media_process\n' + output)


def seal(directory):
    lines = []
    for artifact in sorted(directory.rglob("*")):
        if artifact.is_symlink():
            raise ValueError(f"o manifesto da suite não admite links simbólicos: {artifact}")
        if artifact.is_dir():
            continue
        relative = artifact.relative_to(directory).as_posix()
        if not artifact.is_file() or any(character in relative for character in "\r\n\\"):
            raise ValueError(f"caminho inválido no manifesto da suite: {artifact}")
        lines.append(f"{sha256(artifact)}  {relative}\n")
    for required in (VERIFIER, Path("lab/run-routing-benchmark-native.sh")):
        if not (directory / required).is_file():
            raise ValueError(f"arquivo necessário ausente do manifesto: {required}")
    manifest = directory / "MANIFEST.sha256"
    with manifest.open("xb") as target:
        target.write("".join(lines).encode("utf-8"))
    return sha256(manifest)


def private_suite_member(member, destination):
    if member.name.rstrip("/") in ("", "."):
        return None
    return tarfile.data_filter(member, destination)


def apply_overlay(overlay, destination):
    with overlay.open("rb") as compressed:
        digest = hashlib.file_digest(compressed, "sha256").hexdigest()
        if digest != OVERLAY_SHA256:
            raise ValueError("o SHA-256 da sobreposição histórica diverge do Perfil F")
        compressed.seek(0)
        with tarfile.open(fileobj=compressed, mode="r:gz") as suite:
            members = {}
            for member in suite.getmembers():
                path = PurePosixPath(member.name).as_posix()
                if member.isdir() and path in {".", "lab"}:
                    continue
                if not member.isfile() or path not in OVERLAY_FILES or path in members:
                    raise ValueError(f"entrada inesperada ou duplicada na sobreposição: {member.name}")
                members[path] = member
            if members.keys() != OVERLAY_FILES:
                raise ValueError("a sobreposição não contém os seis arquivos históricos esperados")

            root = destination.resolve(strict=True)
            for path, member in members.items():
                target = root / path
                if target.is_symlink() or target.resolve() != target or (target.exists() and not target.is_file()):
                    raise ValueError(f"destino inválido para o arquivo da sobreposição: {path}")
                existed = target.exists()
                with suite.extractfile(member) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
                if not existed:
                    target.chmod(0o600 | (member.mode & 0o100))
    return digest


def prepare(archive, overlay, destination, rtpengine, variant):
    binary = rtpengine.resolve(strict=True)
    if sha256(binary) != RTPENGINE_SHA256:
        raise ValueError("o binário não coincide com o RTPengine histórico do Perfil F")
    result = subprocess.run(
        [str(binary), "--help"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        timeout=10, env={"PATH": os.defpath, "LC_ALL": "C", "LD_LIBRARY_PATH": str(binary.parent.parent / "lib")},
    )
    if not re.search(rb"(?m)^\s*--poller-size(?:=|\s)", result.stdout):
        raise ValueError("o --help do RTPengine histórico não confirmou --poller-size")

    with archive.open("rb") as compressed:
        digest = hashlib.file_digest(compressed, "sha256").hexdigest()
        if digest != ARCHIVE_SHA256:
            raise ValueError("o SHA-256 do arquivo da suite histórica diverge do Perfil F")
        compressed.seek(0)
        with tarfile.open(fileobj=compressed, mode="r:gz") as suite:
            destination.mkdir(mode=0o700)
            suite.extractall(destination, filter=private_suite_member)
    overlay_digest = apply_overlay(overlay, destination)

    verifier = destination / VERIFIER
    if verifier.resolve(strict=True) != destination.resolve(strict=True) / VERIFIER:
        raise ValueError("o verificador extraído não é o arquivo regular esperado")
    original = verifier.read_bytes()
    if hashlib.sha256(original).hexdigest() != VERIFIER_SHA256:
        raise ValueError("o verificador extraído não coincide com a revisão histórica")
    modified = instrument(original.decode("utf-8"), variant)
    compile(modified, str(verifier), "exec")
    verifier.write_bytes(modified.encode("utf-8"))
    manifest = {
        "variant": variant,
        "argv_delta": OPTIONS[variant],
        "historical_archive_sha256": digest,
        "historical_overlay_sha256": overlay_digest,
        "rtpengine_sha256": RTPENGINE_SHA256,
        "original_verifier_sha256": VERIFIER_SHA256,
        "prepared_verifier_sha256": sha256(verifier),
    }
    (destination / "profile-f-variant.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8",
    )
    manifest["manifest_sha256"] = seal(destination)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--overlay", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--rtpengine", type=Path, required=True)
    parser.add_argument("--variant", choices=OPTIONS, required=True)
    args = parser.parse_args()
    try:
        manifest = prepare(args.archive, args.overlay, args.destination, args.rtpengine, args.variant)
    except (OSError, ValueError, tarfile.TarError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
