"""Emit the license notices from the toolchain and modules linked into a Go binary."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def emit_notices(origin, paths):
    for path in paths:
        content = path.read_bytes()
        output = sys.stdout.buffer
        output.write(f"\n--- {origin} / {path.name} ---\n\n".encode("utf-8"))
        output.write(content)
        if not content.endswith(b"\n"):
            output.write(b"\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    build_info = subprocess.check_output(["go", "version", "-m", binary], text=True).splitlines()
    goroot, goversion = subprocess.check_output(["go", "env", "GOROOT", "GOVERSION"], text=True).splitlines()
    if not build_info or build_info[0].rsplit(": ", 1)[-1] != goversion:
        raise ValueError("use the same Go toolchain that built the binary")

    dependencies = []
    for row in build_info[1:]:
        kind, *fields = row.lstrip("\t").split("\t")
        if kind == "=>":
            raise ValueError("license notices require module sources recorded without replacements")
        if kind == "dep":
            name, version, checksum = fields
            dependencies.append((name, version, checksum))

    toolchain = Path(goroot)
    emit_notices(f"Go {goversion} (https://go.dev/)", [toolchain / "LICENSE", toolchain / "PATENTS"])
    offline = {**os.environ, "GOPROXY": "off", "GOSUMDB": "off"}
    prefixes = {"license", "licence", "copying", "notice", "patents"}
    for name, version, checksum in sorted(dependencies):
        module = f"{name}@{version}"
        metadata = subprocess.check_output(["go", "mod", "download", "-json", module], env=offline)
        resolved = json.loads(metadata)
        if not checksum or resolved.get("Sum") != checksum or not resolved.get("Dir"):
            raise ValueError(f"cached module does not match the binary: {module}")
        directory = Path(resolved["Dir"])
        notices = sorted(path for path in directory.iterdir()
                         if path.is_file() and not path.is_symlink() and path.name.lower().split(".")[0] in prefixes)
        if not any(path.name.lower().startswith(("license", "licence", "copying")) for path in notices):
            raise ValueError(f"module has no license notice in the cached source: {module}")
        emit_notices(module, notices)


if __name__ == "__main__":
    main()
