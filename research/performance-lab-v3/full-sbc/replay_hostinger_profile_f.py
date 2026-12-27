#!/usr/bin/env python3
"""Reproduz o Perfil F da Hostinger com o Console em túnel privado."""

import argparse
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import shlex
import socket
import subprocess
import sys
from threading import Thread
from time import monotonic


ROOT = Path(__file__).resolve().parents[3]
HISTORY = "2899e98d"
SUITE = "/var/tmp/luminor-p8-capture.6pLLLfUp"
CONSOLE_CHECK = "lab/performance/check-console-operations.cjs"
EVIDENCE = "lab/performance/evidence/observability-full-profile-32-caps-300s-hostinger.json"
TONE_SHA256 = "72a2726e6d5cab97ee5c9450d8a6db31a965b0c80279dcbafad97b7f0c632a19"
STANDARD_CODEC_SHA256 = "3c8586e46fc25e4cfb5a7d4ad76c0861e45116e8960c8541005dda8c29810c2d"
RC2_CODECS = {
    "reference": "d710246a5350d00055d171c01b7446c2151b074d24f85cb87d0082fa3de08d8d",
    "optimized": "0e681d9805e787a8976a9b655225dad75c410800b07ee747fdb1ef0e9db4b33b",
}
SIPP_SHA256 = "0e5f7d9d62a4082284a998db52a18490ccb04cbb0e2e2f6bd31d09872e55a4ac"
SIPP_WRAPPER_SHA256 = "83dd2aece619071b9d3db7a7d8d1ec71c9c0e904a0f25f19ee129c7d8deb17f5"
SSH = ("ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=8")
HOST = "luminor-hostinger-vps"
SAFE_STAGE = re.compile(rb"(?m)^PROFILE_F_STAGE_FAILED=([a-z_]+)$")


def remote_path(value):
    if not re.fullmatch(r"/[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)*", value) or ".." in value.split("/"):
        raise argparse.ArgumentTypeError("informe caminho remoto absoluto e canônico")
    return value


def ssh_command(script):
    return [*SSH, HOST, "bash -c " + shlex.quote(script)]


def remote(script, *, input_data=None, timeout=30, action="operação remota"):
    result = subprocess.run(ssh_command(script), input=input_data, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=timeout, check=False)
    if result.returncode:
        stage = SAFE_STAGE.search(result.stdout) if action == "preflight do Perfil F" else None
        detail = f", etapa {stage[1].decode('ascii')}" if stage else ""
        raise RuntimeError(f"{action} falhou (código {result.returncode}{detail})")
    return result.stdout


def historical_file(path):
    return subprocess.check_output(["git", "show", f"{HISTORY}:{path}"], cwd=ROOT)


def rc2_library(variant):
    return f"/tmp/luminor-cps10-rc2/{variant}/lib/libbcg729.so.0"


def preflight_script(args, evidence):
    expected = evidence["sha256_runtime"]
    files = {
        f"{args.suite}/suite.tar.gz": evidence["sha256_suite"],
        f"{args.suite}/lab/run-routing-benchmark-native.sh": historical_runner_hash(),
        f"{args.suite}/combined/lib/libbcg729.so.0": STANDARD_CODEC_SHA256,
        f"{args.generator}/bin/sipp": SIPP_SHA256,
        f"{args.generator}/path/sipp": SIPP_WRAPPER_SHA256,
        args.tone: TONE_SHA256,
        args.collector: expected["luminor-sip-trace-collector"],
    }
    if args.codec != "historical":
        files[rc2_library(args.codec)] = RC2_CODECS[args.codec]
    for name in ("opensips", "rtpengine", "luminor-cdr-spool", "tm.so", "b2b_logic.so",
                 "b2b_entities.so", "rtp_relay.so", "rtpengine.so", "httpd.so", "prometheus.so",
                 "tracer.so", "proto_hep.so"):
        folder = "modules" if name.endswith(".so") else "bin"
        files[f"{args.suite}/combined/{folder}/{name}"] = expected[name]
    for name in ("admin-bootstrap", "management-api", "luminorctl", "node-agent"):
        files[f"{args.suite}/operations/{name}"] = expected[name]
    checks = "".join(f"{digest}  {path}\n" for path, digest in files.items())
    pg = shlex.quote(args.pg + "/usr/lib/postgresql/17/bin")
    sipp = shlex.quote(args.generator + "/path/sipp")
    disk_mib = 512 + max(256, (args.calls + 7) // 8 + 64) + args.capture_mib
    ram_gib = 7 if args.calls > 9000 or args.seconds > 300 else 6 if args.calls > 2400 else 0
    candidate = candidate_preflight(args) if args.candidate_suite else ""
    return f"""set -euo pipefail
trap 'printf "PROFILE_F_STAGE_FAILED=%s\\n" "$stage"' ERR
stage=privilegio
test "$EUID" -eq 0
stage=cpus
python3 -c 'import os; assert {{0, 1, 2, 3}} <= os.sched_getaffinity(0)'
stage=ferramentas
for tool in socat ip flock systemd-run python3 sha256sum timeout; do command -v "$tool" >/dev/null; done
for item in {pg}/initdb {pg}/postgres {pg}/pg_ctl {pg}/psql {sipp}; do test -x "$item"; done
test -f {shlex.quote(args.suite + "/console/index.html")}
stage=disco
test "$(findmnt -n -o FSTYPE -T /var/tmp)" != tmpfs
test "$(findmnt -n -o FSTYPE -T /var/tmp)" != ramfs
test "$(df --output=avail -k -- /var/tmp | tail -1)" -ge {disk_mib * 1024}
stage=ram
test "$(awk '/^MemAvailable:/ {{print $2}}' /proc/meminfo)" -ge {ram_gib * 1024 * 1024}
stage=hashes
sha256sum --strict --status -c - <<'PROFILE_F_SHA256'
{checks}PROFILE_F_SHA256
{candidate}
uname -sr
date -u +%FT%TZ
free -m
df -Pk /var/tmp
"""


def candidate_preflight(args):
    validator = r"""from pathlib import Path
import re
root = Path.cwd()
paths = set()
for line in Path('MANIFEST.sha256').read_text(encoding='ascii').splitlines():
    match = re.fullmatch(
        r'[0-9a-f]{64}  ((?:lab|engines|database|console|operations)/[A-Za-z0-9_./-]+|profile-f-variant\.json)',
        line,
    )
    if not match:
        raise SystemExit('invalid suite entry')
    name = match[1]
    path = root / name
    if name in paths or path.resolve() != path or not path.is_file():
        raise SystemExit('invalid or repeated suite path')
    paths.add(name)
if not {'lab/run-routing-benchmark-native.sh', 'lab/verify-mixed-cdr.py', 'profile-f-variant.json'} <= paths:
    raise SystemExit('missing runner or verifier')
actual = set()
for path in root.rglob('*'):
    if path.is_symlink():
        raise SystemExit('symlink in candidate suite')
    if path.is_file():
        actual.add(path.relative_to(root).as_posix())
if actual != paths | {'MANIFEST.sha256'}:
    raise SystemExit('suite files do not match the manifest')
"""
    return f"""stage=candidate
(
cd -- {shlex.quote(args.candidate_suite)}
printf '%s  %s\\n' {args.candidate_manifest_sha256} MANIFEST.sha256 | sha256sum --strict --status -c -
python3 -c {shlex.quote(validator)}
sha256sum --strict --status -c MANIFEST.sha256
)
"""


def historical_runner_hash():
    # The retained suite includes the historical runner; require its exact bytes.
    return "5ca05ce65b534eb10d92ecf440ff9c549fc7bd4e1e7b654e505fb688b1e080c4"


def reference_command(args, output, engines):
    base = args.suite
    env = {
        "PYTHONDONTWRITEBYTECODE": "1",
        "LUMINOR_MIXED_BRIDGE_CPS": args.bridge_caps,
        "LUMINOR_MIXED_TRANSCODE_CPS": args.transcode_caps,
        "LUMINOR_MIXED_CDR_FORMAT": "v2",
        "LUMINOR_MIXED_SIP_TRACE_COLLECTOR": args.collector,
        "LUMINOR_MIXED_NATIVE_SIP_METRICS": "1",
        "LUMINOR_MIXED_OPERATIONS_BIN_DIR": base + "/operations",
        "LUMINOR_MIXED_OPERATIONS_WEB_ROOT": base + "/console",
        "LUMINOR_MIXED_OPERATIONS_BROWSER": "1",
        "LUMINOR_MIXED_HEALTH_AGENT": base + "/operations/node-agent",
        "LUMINOR_MIXED_PACKET_CAPTURE": "sip-media",
        "LUMINOR_MIXED_PACKET_CAPTURE_MIB": args.capture_mib,
    }
    runner_base = args.candidate_suite or base
    return "exec " + shlex.join([
        "env", *(f"{key}={value}" for key, value in env.items()),
        "bash", runner_base + "/lab/run-routing-benchmark-native.sh",
        args.pg, engines, args.generator, args.tone, output, str(args.seconds), "individual",
    ])


def codec_runtime(args, output):
    base = args.suite + "/combined"
    if args.codec == "historical":
        return base
    view = output + "/engines"
    remote(f"""set -eu
base={shlex.quote(base)}
view={shlex.quote(view)}
mkdir -m 0711 -- "$view" "$view/lib"
ln -s -- "$base/bin" "$base/modules" "$view/"
for file in "$base"/lib/*; do
    test -f "$file"
    if test "${{file##*/}}" != libbcg729.so.0; then ln -s -- "$file" "$view/lib/"; fi
done
ln -s -- {shlex.quote(rc2_library(args.codec))} "$view/lib/libbcg729.so.0"
""", action="preparação do runtime RC.2")
    return view


def verify_loaded_codec(args, work):
    if args.codec == "historical":
        return
    check = """import json
import sys
from pathlib import Path
report = json.loads(Path(sys.argv[1]).read_bytes())
for phase in ("start", "end"):
    observed = {item["sha256"] for item in report["bcg729_mappings_at_" + phase]}
    if observed != {sys.argv[2]}:
        raise SystemExit("RC.2 mapping differs from expected library")
"""
    command = shlex.join(["python3", "-B", "-c", check, f"{work}/1-individual/state/media-process.json",
                          RC2_CODECS[args.codec]])
    remote(command, action="verificação da biblioteca RC.2 no daemon")


def line_queue(stream, prefix):
    queue = Queue()

    def read():
        for line in stream:
            if line.startswith(prefix):
                queue.put(line[len(prefix):].strip())
        queue.put(None)

    Thread(target=read, daemon=True).start()
    return queue


def require_line(queue, timeout, stage):
    try:
        item = queue.get(timeout=timeout)
    except Empty:
        item = None
    if item is None:
        raise RuntimeError(f"marcador de {stage} não recebido")
    return item


def private_browser_password(operator, runner):
    secret = operator + "/browser-password.fifo"
    wait_fifo = f'while ! test -p {secret} || ! test -S {operator}/console.sock; do sleep .1; done; exec cat -- {secret}'
    with subprocess.Popen(ssh_command("timeout 60s bash -c " + shlex.quote(wait_fifo)),
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as handoff:
        deadline = monotonic() + 65
        try:
            while runner.poll() is None and monotonic() < deadline:
                try:
                    raw, _ = handoff.communicate(timeout=0.5)
                except subprocess.TimeoutExpired:
                    continue
                password = raw.strip()
                if handoff.returncode or not re.fullmatch(rb"[A-Za-z0-9_-]{32}", password):
                    break
                return password
            raise RuntimeError("transferência efêmera do Console falhou antes da prontidão")
        finally:
            if handoff.poll() is None:
                handoff.terminate()


def browser_proof(args, browser_env, operator, runner):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    tunnel = subprocess.Popen([*SSH, "-N", "-o", "ExitOnForwardFailure=yes", "-L",
                               f"127.0.0.1:{port}:{operator}/console.sock", HOST],
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        password = private_browser_password(operator, runner)
        if tunnel.poll() is not None:
            raise RuntimeError("canal efêmero do Console inválido")
        with subprocess.Popen(["node", str(args.console_check)], env=browser_env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as browser:
            try:
                # Only the browser receives the password, through its anonymous stdin pipe.
                browser.stdin.write(json.dumps({"base": f"http://127.0.0.1:{port}",
                                               "password": password.decode("ascii"),
                                               "executablePath": str(args.chrome),
                                               "workloadSeconds": args.seconds}).encode("utf-8"))
                browser.stdin.close()
                del password
                ready = line_queue(browser.stdout, b"BROWSER_")
                if require_line(ready, 35, "prontidão do navegador") != b"READY":
                    raise RuntimeError("sequência inesperada do navegador")
                remote(f"umask 077; set -C; : > {operator}/browser.ready", action="prontidão do Console")
                proof = require_line(ready, args.seconds + 30, "prova do navegador")
                if not proof.startswith(b"PROOF ") or len(proof) > 8192 or browser.wait(timeout=10):
                    raise RuntimeError("prova do navegador inválida")
                proof_data = json.dumps(json.loads(proof[6:])).encode("ascii") + b"\n"
                remote(f"umask 077; set -Ce; cat > {operator}/browser-proof.tmp; "
                       f"test ! -e {operator}/browser-result.json; "
                       f"mv -- {operator}/browser-proof.tmp {operator}/browser-result.json",
                       input_data=proof_data, action="publicação da prova do Console")
            finally:
                if browser.poll() is None:
                    browser.kill()
    finally:
        if tunnel.poll() is None:
            tunnel.terminate()
        tunnel.wait(timeout=10)


def run(args):
    evidence = json.loads(historical_file(EVIDENCE))
    if args.console_check.read_bytes().replace(b"\r\n", b"\n") != historical_file(CONSOLE_CHECK):
        raise RuntimeError(f"cliente do Console difere do commit histórico {HISTORY}")
    if not args.chrome.is_file() or not (args.node_path / "playwright" / "package.json").is_file():
        raise RuntimeError("Chrome ou Playwright local indisponível")
    env = dict(os.environ, NODE_PATH=str(args.node_path))
    result = remote(preflight_script(args, evidence), timeout=45, action="preflight do Perfil F")
    sys.stdout.write(result.decode("utf-8", errors="replace"))
    if args.check_only:
        print("Preflight sem geração de chamadas concluído.")
        return
    output = remote("set -eu; umask 077; root=$(mktemp -d /var/tmp/lf.XXXXXXXX); "
                    'chmod 0711 "$root"; printf "%s\\n" "$root"',
                    action="criação da pasta privada de evidências").decode("ascii").strip()
    remote_path(output)
    if not re.fullmatch(r"/var/tmp/lf\.[A-Za-z0-9]{8}", output):
        raise RuntimeError("pasta de evidências remota fora do escopo")
    print(f"Perfil F: {output}", flush=True)
    engines = codec_runtime(args, output)
    command = reference_command(args, output, engines) + f" 2>{output}/runner.stderr"
    with subprocess.Popen(ssh_command(command), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as runner:
        try:
            work = require_line(line_queue(runner.stdout, b"NATIVE_WORK="), 30, "diretório do executor")
            work = remote_path(work.decode("ascii"))
            if not work.startswith(output + "/luminor-p7-native."):
                raise RuntimeError("diretório do executor não pertence à execução")
            print(f"Evidência: {work}/1-individual", flush=True)
            browser_proof(args, env, work + "/1-individual/state/operator", runner)
            if runner.wait(timeout=args.seconds + 360):
                raise RuntimeError("o executor negou aprovação; confira os artefatos privados")
            verify_loaded_codec(args, work)
            print("Perfil F aprovado pelo executor de laboratório.")
        except BaseException:
            if runner.poll() is None:
                runner.terminate()
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=remote_path, default=SUITE)
    for option in ("pg", "generator", "tone", "collector"):
        parser.add_argument(f"--{option}", type=remote_path, required=True)
    for option in ("console-check", "node-path", "chrome"):
        parser.add_argument(f"--{option}", type=Path, required=True)
    parser.add_argument("--seconds", type=int, default=10)
    parser.add_argument("--bridge-caps", type=int, default=1)
    parser.add_argument("--transcode-caps", type=int, default=1)
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--candidate-suite", type=remote_path)
    parser.add_argument("--candidate-manifest-sha256")
    parser.add_argument("--codec", choices=("historical", *RC2_CODECS), default="historical")
    args = parser.parse_args()
    if not (10 <= args.seconds <= 1800 and all(1 <= rate <= 80 and rate * args.seconds <= 5100
                for rate in (args.bridge_caps, args.transcode_caps))):
        parser.error("duração ou taxa fora do orçamento verificado por classe")
    if args.candidate_suite:
        if not re.fullmatch("[0-9a-f]{64}", args.candidate_manifest_sha256 or ""):
            parser.error("--candidate-suite exige o SHA-256 do manifesto candidato")
    elif args.candidate_manifest_sha256:
        parser.error("o manifesto candidato exige --candidate-suite")
    if args.codec != "historical" and not args.candidate_suite:
        parser.error("o RC.2 exige uma suíte instrumentada para comprovar o mapeamento no daemon")
    args.calls = args.seconds * (args.bridge_caps + args.transcode_caps)
    # The historical 34 CAPS run used 896 MiB to retain the 850 MB operational PCAP.
    args.capture_mib = 896 if args.calls > 9600 else 768
    try:
        run(args)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
    except (OSError, ValueError, subprocess.SubprocessError, KeyError):
        # Never render an exception object that can carry a child command's private output.
        print("Perfil F não concluído. Confira o preflight e os artefatos privados da rodada.", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
