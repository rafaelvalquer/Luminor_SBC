"""Envie a prova RC.2 à Hostinger e preserve o checkpoint remoto sob a trava existente."""
import argparse
from hashlib import sha256
import io
from pathlib import Path
import secrets
import shlex
import subprocess
import tarfile

from routed_calibration import HERE, HOSTS, ROOT, SSH, runtime_index


STAGED_SHA256 = "913ebd60f34d67898d384ef97335b2df58b27ef58f09da22c5c38c7315b4f900"


def bundle(runtime, inputs):
    runtime_index(runtime)
    artifact = inputs.read_bytes()
    if sha256(artifact).hexdigest() != STAGED_SHA256:
        raise ValueError("O pacote privado RC.2 diverge do manifesto verificado")
    compiler = ROOT / "engines/opensips"
    paths = [
        HERE / "hold_sip.py",
        HERE / "rc2_runner.py",
        HERE / "rc2_report.py",
        ROOT / "lab/rtpengine_ng.py",
        ROOT / "lab/verify-rc2-dual-rtpengine.py",
        ROOT / "lab/sipp/p0-uac.xml",
        ROOT / "lab/sipp/p0-uas-g729.xml",
        compiler / "templates/p0.cfg",
        compiler / "templates/p1-trunks.example.json",
        *sorted(compiler.glob("*.py")),
    ]
    files = {p.relative_to(ROOT).as_posix(): p.read_bytes().replace(b"\r\n", b"\n") for p in paths}
    files.update({"runtime.json": runtime.read_bytes(), "inputs.tar.gz": artifact})
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        for name, value in files.items():
            entry = tarfile.TarInfo(name)
            entry.mode, entry.size = 0o600, len(value)
            archive.addfile(entry, io.BytesIO(value))
    return stream.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--series", type=int, choices=(1, 3), default=3)
    args = parser.parse_args()
    content = bundle(args.runtime, args.inputs)
    job = secrets.token_hex(6)
    root = f"/var/tmp/luminor-rc2-load-{job}"
    transport = f"set -eu; umask 077; mkdir -m 700 {root}; cat > {root}/suite.tar.gz"
    run = f"""set -euo pipefail
umask 077
cd {root}
printf '%s  suite.tar.gz\\n' {sha256(content).hexdigest()} | sha256sum -c -
tar --no-same-owner -xzf suite.tar.gz
printf '%s  inputs.tar.gz\\n' {STAGED_SHA256} | sha256sum -c -
mkdir -m 700 inputs
tar --no-same-owner -xzf inputs.tar.gz -C inputs
(cd inputs; sha256sum -c --strict SHA256SUMS)
snapshot() {{
  ip -br address | sort
  ip -4 route show default
  ip -6 route show default | sed -E 's/ expires [0-9]+sec//g'
  ss -H -lntu | awk '{{print $1, $5, $6}}' | sort
  iptables-save | sed '/^#/d' | sha256sum
  ip6tables-save | sed '/^#/d' | sha256sum
}}
snapshot > host.before
rc=0
PATH=/var/tmp/luminor-p7-sipp377.RvuCFBmY/path:$PATH unshare --net python3 -B -u \
  lab/performance/rc2_runner.py --runtime runtime.json --inputs inputs --series {args.series} --evidencias rodadas || rc=$?
snapshot > host.after
cmp host.before host.after
if ((rc == 0)); then sha256sum rodadas/comparacao.json > resultado.sha256; fi
printf '%s\\n' 'TEARDOWN OK'
exit "$rc"
"""
    ssh = [*SSH, HOSTS["hostinger"]]
    print(f"Diretório privado: {root}", flush=True)
    subprocess.run([*ssh, "bash -c " + shlex.quote(transport)], input=content, check=True, timeout=30)
    unit = (
        f"systemd-run --quiet --pipe --wait --collect --unit=luminor-rc2-load-{job} "
        "-p RuntimeMaxSec=850s -p TimeoutStopSec=15s -p KillMode=control-group "
        "-p TasksMax=128 -p MemoryMax=350M -p LimitFSIZE=32M -p UMask=0077 "
        "/usr/bin/flock -n -E 75 /run/luminor-p7-native.lock /bin/bash -c " + shlex.quote(run)
    )
    return subprocess.run([*ssh, unit], check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
