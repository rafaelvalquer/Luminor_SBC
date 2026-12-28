"""Build and compare the pinned OpenSIPS callback with and without the P5 patch."""

import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
PATCH = HERE.parent / "engines/opensips/patches/3.6.10-publish-b2b-lifetime-with-dialog.patch"
LOGIC = Path("modules/b2b_logic/logic.c")
FUNCTIONS = ("entity_add_dlginfo", "b2b_add_dlginfo")


def function(text, name):
    matches = re.findall(rf"^int {name}\([^\n]*\)\n\{{.*?^\}}", text, re.MULTILINE | re.DOTALL)
    if len(matches) != 1:
        raise ValueError(f"expected one complete OpenSIPS function: {name}")
    return matches[0]


def build_and_run(tree, source, copy_macro, label, sanitize):
    text = source.read_text()
    code = "\n\n".join((copy_macro, *(function(text, name) for name in FUNCTIONS)))
    (tree / "logic-under-test.inc").write_text(code)
    exe = tree / label
    flags = ["-std=c11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter"]
    if sanitize:
        flags.extend(("-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                      "-fno-omit-frame-pointer", "-no-pie"))
    subprocess.run(["cc", *flags, "-I", str(tree), str(HERE / "p5-dialog-allocation-harness.c"),
                    "-o", str(exe)], check=True)
    result = subprocess.run([str(exe)], capture_output=True, text=True, timeout=10)
    print(f"{label} status={result.returncode}\n{result.stdout}{result.stderr}", end="")
    if result.stderr:
        raise SystemExit(f"unexpected diagnostic from {label}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="OpenSIPS 3.6.10 tree before the P5 dialog patch")
    parser.add_argument("--sanitize", action="store_true", help="use AddressSanitizer and UndefinedBehaviorSanitizer")
    args = parser.parse_args()
    definitions = args.source / "Makefile.defs"
    version = dict(re.findall(r"^VERSION_(MAJOR|MINOR|SUBMINOR)\s*=\s*(\d+)\s*$",
                              definitions.read_text(), re.MULTILINE))
    if version != {"MAJOR": "3", "MINOR": "6", "SUBMINOR": "10"}:
        raise SystemExit("expected OpenSIPS 3.6.10 source definitions")
    original = args.source / LOGIC
    copy_header = args.source / "modules/presence/hash.h"
    header = copy_header.read_text()
    copy_macro, = re.findall(r"^#define CONT_COPY\([^\n]+\)\\\n(?:[^\n]*\\\n)*[^\n]+",
                             header, re.MULTILINE)
    for file in (definitions, original, copy_header, PATCH):
        print(f"{hashlib.sha256(file.read_bytes()).hexdigest()}  {file.name}", flush=True)
    with tempfile.TemporaryDirectory(prefix="luminor-p5-dialog-allocation-") as directory:
        tree = Path(directory)
        candidate = tree / LOGIC
        candidate.parent.mkdir(parents=True)
        shutil.copyfile(original, candidate)
        base = build_and_run(tree, candidate, copy_macro, "baseline", args.sanitize)
        if base.returncode != 1 or "dialog_preserved=0 lifetime_preserved=0" not in base.stdout:
            raise SystemExit("baseline did not reproduce loss of both previous values")
        with PATCH.open("rb") as patch:
            subprocess.run(["patch", "-F0", "-p1", "-d", str(tree)], stdin=patch, check=True)
        fixed = build_and_run(tree, candidate, copy_macro, "candidate", args.sanitize)
        fixed.check_returncode()
        if "successful retry" not in fixed.stdout:
            raise SystemExit("candidate did not run all allocation controls")


if __name__ == "__main__":
    main()
