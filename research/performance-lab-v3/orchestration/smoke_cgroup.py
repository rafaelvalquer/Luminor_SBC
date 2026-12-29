"""Valida o coordenador com comandos descartáveis, sem SBC ou tráfego."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from .resources import discover


WORK = """import fcntl, hashlib, json, os, subprocess, sys, time
from pathlib import Path
phase, directory, expected = sys.argv[1:]
root = Path(directory)
assert os.sched_getaffinity(0) == {int(expected)}
own_group = Path('/sys/fs/cgroup' + Path('/proc/self/cgroup').read_text().strip().split('::')[1])
assert (own_group / 'memory.max').read_text().strip() == '134217728'
if phase == 'detached':
    time.sleep(0.2)
    with (root.parent / 'native.lock').open('ab') as contention:
        try:
            fcntl.flock(contention, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            (root / 'detached-observed.txt').write_text('held')
        else:
            raise RuntimeError('a trava nativa foi liberada enquanto o cgroup estava ocupado')
elif phase == 'audit-detached':
    subprocess.Popen([sys.executable, __file__, 'detached', directory, expected],
                     close_fds=True, start_new_session=True)
elif phase.startswith('run'):
    root.mkdir()
    (root / 'synthetic.txt').write_text('ensaio descartavel')
    if phase == 'run-prewritten':
        (root / 'verdict.json').write_text('{}')
else:
    with (root.parent / 'native.lock').open('ab') as contention:
        try:
            fcntl.flock(contention, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            pass
        else:
            raise RuntimeError('um lançador legado conseguiria iniciar durante o replay')
    artifact = root / 'synthetic.txt'
    manifest = {'job_id': 'fixture', 'status': 'PASS',
                'sha256': {artifact.name: hashlib.sha256(artifact.read_bytes()).hexdigest()}}
    (root / 'verdict.json').write_text(json.dumps(manifest))
"""


def smoke(parent):
    topology = discover()
    pair = next(group for group in topology["cores"] if group["eligible"])
    cpu, *_ = pair["threads"]
    with TemporaryDirectory(prefix="luminor-lab-smoke-", dir="/var/tmp") as tmp:
        root = Path(tmp)
        group = parent / root.name
        group.mkdir()
        try:
            (group / "cgroup.subtree_control").write_text("+cpuset +memory")
            config = root / "config.json"
            config.write_text(json.dumps({
                "machine": "fixture", "evidence_root": str(root),
                "cgroup_parent": str(group), "storage": {"fixture": [tmp]},
                "native_lock": str(root / "native.lock"), "official_lab_qualified": True,
            }))
            worker = root / "worker.py"
            worker.write_text(WORK)
            evidence = str(root / "evidence")
            path = root / "job.json"
            spec = {
                "id": "fixture", "agent": "g729", "machine": "fixture", "class": "A",
                "priority": 1, "cpu_cores": [f"{pair['package']}:{pair['core']}"],
                "cpus": pair["threads"], "execution_cpus": [cpu], "memory_bytes": 134217728,
                "evidence_dir": evidence, "network": ["synthetic"], "storage": ["fixture"],
                "disk_bytes": 4096, "heavy_io": False, "verdict_file": "verdict.json",
                "argv": [sys.executable, str(worker), "run", evidence, str(cpu)],
                "audit_argv": [sys.executable, str(worker), "audit", evidence, str(cpu)],
            }
            path.write_text(json.dumps(spec))
            cli = [
                sys.executable, "-B", "-m", "orchestration.coordinator",
                "--state-dir", str(root / "state"), "--config", str(config),
            ]

            def call(*arguments):
                return json.loads(subprocess.check_output(cli + list(arguments), text=True, timeout=20))

            assert call("enqueue", str(path))["state"] == "QUEUED"
            done = call("run-next")
            assert done["state"] == "PASS", done
            history = [event["state"] for event in done["history"]]
            assert history[-3:] == ["RUNNING", "AUDITING", "PASS"], history
            assert call("status")["jobs"][0]["state"] == "PASS"
            assert call("recover") == []
            rejected = str(root / "prewritten")
            spec.update(
                id="prewritten", evidence_dir=rejected,
                argv=[sys.executable, str(worker), "run-prewritten", rejected, str(cpu)],
                audit_argv=[sys.executable, str(worker), "audit", rejected, str(cpu)],
            )
            path.write_text(json.dumps(spec))
            assert call("enqueue", str(path))["state"] == "QUEUED"
            invalid = call("run-next")
            assert invalid["state"] == "INVALID", invalid
            assert all(item["state"] != "AUDITING" for item in invalid["history"]), invalid
            detached = root / "detached"
            spec.update(
                id="detached", evidence_dir=str(detached),
                argv=[sys.executable, str(worker), "run", str(detached), str(cpu)],
                audit_argv=[sys.executable, str(worker), "audit-detached", str(detached), str(cpu)],
            )
            path.write_text(json.dumps(spec))
            assert call("enqueue", str(path))["state"] == "QUEUED"
            assert call("run-next")["state"] == "INVALID"
            assert (detached / "detached-observed.txt").read_text() == "held"
        finally:
            group.rmdir()
    print("PASS fila, cgroup, afinidade, memória, trava nativa, veredito fresco, dashboard e recuperação")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parent", type=Path, help="cgroup v2 delegado para a fixture")
    smoke(parser.parse_args().parent.resolve(strict=True))
