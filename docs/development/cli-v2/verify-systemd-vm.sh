#!/bin/sh
# Execute somente em contêiner Docker descartável, com --network none.
set -eu
umask 077

guest() {
    [ "$(systemd-detect-virt --vm)" = qemu ]
    [ "$(cat /proc/1/comm)" = systemd ]
    [ "$(cat /etc/luminor-cli-vm-fixture)" = luminor-cli-v2 ]
    [ "$(ip -o link show | wc -l)" -eq 1 ]
    ip -o link show dev lo >/dev/null
    [ -z "$(ip -4 route show default)" ]
    [ -z "$(ip -6 route show default)" ]
    printf 'VM_DEBIAN=%s KERNEL=%s SYSTEMD=%s\n' "$(cat /etc/debian_version)" "$(uname -r)" "$(systemctl --version | head -1)"
    dpkg-query -W opensips rtpengine-daemon systemd
    lab=/opt/luminor-cli-vm
    ctl=/opt/luminor/sbc/bin/luminorctl
    sha256sum "$ctl"
    chmod 0755 "$lab"
    cat >"$lab/opensips.cfg" <<'CFG'
mpath="/usr/lib/x86_64-linux-gnu/opensips/modules/"
socket=udp:127.0.0.1:5060
udp_workers=1
loadmodule "proto_udp.so"
loadmodule "signaling.so"
loadmodule "sl.so"
loadmodule "tm.so"
route { if ($rm == "OPTIONS") { send_reply(200, "OK"); } exit; }
CFG
    cat >/run/systemd/system/luminor-sbc-signaling.service <<'UNIT'
[Service]
Type=exec
ExecStartPre=/usr/bin/echo CLI_VM_JOURNAL_SYNTHETIC_CREDENTIAL
ExecStart=/usr/sbin/opensips -F -P /run/luminor-cli-opensips.pid -f /opt/luminor-cli-vm/opensips.cfg
UNIT
    cat >/run/systemd/system/luminor-sbc-media.service <<'UNIT'
[Service]
Type=exec
Environment=NG_PORT=2223
EnvironmentFile=-/run/luminor-cli-media.env
ExecStart=/usr/bin/rtpengine --config-file=none --foreground --log-stderr --table=-1 --pidfile=/run/luminor-cli-rtpengine.pid --interface=127.0.0.1 --listen-ng=127.0.0.1:${NG_PORT} --port-min=31000 --port-max=31499 --delete-delay=0
UNIT
    if [ -d "$lab/private" ]; then
        python3 "$lab/verify-transcoding-rc2.py" --install "$lab/private/luminor-transcoding-engine-1.0.0-rc.2-linux-x86-64-internal.tar.gz" "$lab/private/SHA256SUMS" >"$lab/rc2-verification.json"
    fi
    systemctl daemon-reload
    systemctl start luminor-sbc-signaling.service luminor-sbc-media.service
    python3 - "$ctl" <<'PY'
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import sys
import tarfile
import time
sys.path.insert(0, "/opt/luminor-cli-vm")
from rtpengine_ng import exchange

ctl = sys.argv[1]
legacy = Path("/opt/luminor-cli-vm/luminorctl-legacy")
sip, media = "luminor-sbc-signaling.service", "luminor-sbc-media.service"
marker = b"CLI_VM_JOURNAL_SYNTHETIC_CREDENTIAL"

def cli(*args, code=0, user=None):
    command = [ctl, "--json", *args]
    if user:
        command = ["runuser", "-u", user, "--", *command]
    run = subprocess.run(command, text=True, capture_output=True, timeout=14)
    assert run.returncode == code, (command, run.returncode, run.stderr, run.stdout)
    return json.loads(run.stdout) if run.stdout else None

def legacy_output(*args, code=0, as_json=True):
    command = [legacy, *(["--json"] if as_json else []), *args]
    run = subprocess.run(command, text=True, capture_output=True, timeout=14)
    assert run.returncode == code, (args, run.returncode, run.stderr)
    if not as_json:
        return run.stdout
    return json.loads(run.stdout) if run.stdout else None

def compare_legacy(*args, code=0):
    expected = legacy_output(*args, code=code)
    actual = cli(*args, code=code)
    if isinstance(expected, dict):
        assert expected.keys() <= actual.keys(), (args, expected.keys(), actual.keys())
        projection = {key: actual[key] for key in expected}
        if code and "rtpengine_ng" in expected:
            # A refused UDP read reports the ephemeral source port of this invocation.
            ephemeral = r"127\.0\.0\.1:\d+(?=->127\.0\.0\.1:2223:)"
            for report in (expected, projection):
                report["rtpengine_ng"] = re.sub(ephemeral, "127.0.0.1:<port>", report["rtpengine_ng"])
        assert projection == expected, (args, expected, projection)
    else:
        assert actual == expected, (args, actual, expected)

def systemctl(*args):
    subprocess.run(["systemctl", *args], check=True, timeout=15)

def wait_for(probe):
    for _ in range(35):
        if probe():
            return
        time.sleep(0.15)
    raise AssertionError("prazo da sonda")

def sip_ok():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        request = "\r\n".join([
            "OPTIONS sip:127.0.0.1 SIP/2.0",
            f"Via: SIP/2.0/UDP 127.0.0.1:{port};branch=z9hG4bK-cli-vm",
            "From: <sip:fixture@127.0.0.1>;tag=cli-vm",
            "To: <sip:127.0.0.1>",
            "Call-ID: cli-vm-options",
            "CSeq: 1 OPTIONS",
            "Max-Forwards: 3",
            "Content-Length: 0", "", "",
        ])
        sock.settimeout(0.2)
        sock.sendto(request.encode(), ("127.0.0.1", 5060))
        try:
            return sock.recv(4096).startswith(b"SIP/2.0 200")
        except TimeoutError:
            return False

def ng_ok():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(0.2)
        sock.sendto(b"cli-vm d7:command4:pinge", ("127.0.0.1", 2223))
        try:
            return b"4:pong" in sock.recv(256)
        except TimeoutError:
            return False

wait_for(sip_ok)
wait_for(ng_ok)
view = cli("health")
assert view["healthy"] is True and view["rtpengine_ng"] == "pong"
assert all(unit["active_state"] == "active" for unit in view["units"])
first = cli("sip", "status")
time.sleep(0.35)
second = cli("sip", "status")
age = first["sip"]["process_uptime_seconds"]
later = second["sip"]["process_uptime_seconds"]
assert 0 < age < later < second["host"]["uptime_seconds"], (age, later)
text_status = subprocess.check_output([ctl,"sip","status"], text=True, timeout=14)
assert "Uptime do processo OpenSIPS" in text_status and "Health Intelligence" in text_status
build = cli("media", "codecs")
assert {"PCMA", "PCMU", "G729"}.issubset(build["available"]), build
assert build["local_build"]["binary"] == "/usr/bin/rtpengine"
assert build["local_build"]["package_version"] == "12.5.1.31-1"
capabilities = {row["codec"]: row["support"] for row in build["local_build"]["capabilities"]}
assert capabilities["PCMA"] == "encode_decode" and capabilities["QCELP"] == "decode_only"
assert "QCELP" not in build["available"]
assert build["observed"] is None and build["negotiated"] is None
missing = cli("media", "codecs", "--session", "cli-no-such-session", code=1)
assert missing["observed"] is None and missing["available"] == build["available"]
assert "cli-no-such-session" not in json.dumps(missing)
print("PASS 12.2: inventário do binário Debian distingue suporte bidirecional e só decodificação", flush=True)

default_doctor = {row["id"]: row for row in cli("doctor", code=1)["checks"]}
assert "rtpengine-codecs" not in default_doctor
with_codecs = {row["id"]: row for row in cli("doctor", "--media-codecs", code=1)["checks"]}
codec_check = with_codecs["rtpengine-codecs"]
assert codec_check["result"] == "PASS" and with_codecs["rtpengine-ng"]["result"] == "PASS"
assert codec_check["evidence"] == {"local_build": build["local_build"], "available": build["available"]}

# Replace the executable only for this invocation. The RTPengine service stays in its own mount namespace view.
unavailable = subprocess.run(
    ["unshare", "--mount", "--propagation", "private", "sh", "-ec",
     'mount --bind /bin/false /usr/bin/rtpengine; exec "$1" --json doctor --media-codecs',
     "doctor-codec-fixture", ctl], text=True, capture_output=True, timeout=14,
)
assert unavailable.returncode == 1, unavailable.stderr
masked = {row["id"]: row for row in json.loads(unavailable.stdout)["checks"]}
assert masked["rtpengine-codecs"]["result"] == "UNKNOWN" and masked["rtpengine-codecs"]["evidence"] is None
assert masked["rtpengine-ng"]["result"] == "PASS" and ng_ok()
assert cli("media", "codecs")["local_build"] == build["local_build"]
print("PASS 10.4 Doctor codecs: coleta opt-in, inventário equivalente e indisponibilidade isolada do binário", flush=True)
observed = cli("media", "status")["media"]
assert observed["statistics"]["sessions"] == 0
assert observed["runtime"]["processing_mode"] == "idle"
assert observed["runtime"]["kernel_forwarding_observed"] is False
assert observed["runtime"]["streams"] == {"userspace": 0, "kernel": 0, "mixed": 0}
endpoint, = observed["runtime"]["interfaces"]
assert endpoint["address"] == "127.0.0.1"
assert endpoint["port_pool"] == {"min": 31000, "max": 31499, "used": 0, "free": 500, "total": 500}
bindings = cli("network", "check")["media_bindings"]
assert any(row["address"] == "127.0.0.1" and row["in_local_inventory"] is True for row in bindings)
print("PASS 12.1/15: interface NG corresponde ao inventário local, pool e ociosidade confirmados", flush=True)
listed = cli("media", "sessions")
assert listed == {"calls": [], "limit": 64, "limit_reached": False}
print("PASS 7/9: OpenSIPS OPTIONS 200, RTPengine PONG e CLI health saudável", flush=True)
if legacy.is_file():
    for command in (("version",), ("status",), ("health",), ("sip", "status"),
                    ("media", "status"), ("media", "sessions")):
        compare_legacy(*command)
        expected = legacy_output(*command, as_json=False)
        actual = subprocess.check_output([ctl, *command], text=True, timeout=14)
        assert actual.startswith(expected), (command, expected, actual)

systemctl("stop", sip)
assert cli("sip", "status")["sip"]["process_uptime_seconds"] is None
view = cli("health", code=1)
assert view["healthy"] is False
assert {u["unit"]: u["active_state"] for u in view["units"]} == {sip: "inactive", media: "active"}
if legacy.is_file():
    compare_legacy("health", code=1)
    compare_legacy("sip", "status")
systemctl("start", sip)
wait_for(sip_ok)
assert cli("sip", "status")["sip"]["process_uptime_seconds"] is not None
print("PASS 8/11.1: idade monotônica crescente do processo OpenSIPS, distinta do host, nula após parada e disponível na recuperação", flush=True)

Path("/run/luminor-cli-media.env").write_text("NG_PORT=22239\n")
systemctl("restart", media)
view = cli("health", code=1)
assert view["healthy"] is False and view["rtpengine_ng"] != "pong"
assert all(unit["active_state"] == "active" for unit in view["units"])
assert int(subprocess.check_output(["systemctl", "show", "-P", "MainPID", media])) > 1
assert cli("media", "status", code=1)["media"]["runtime"] is None
doctor = {row["id"]: row for row in cli("doctor", code=1)["checks"]}
assert doctor["rtpengine-ng"]["result"] == "UNKNOWN"
assert doctor["rtpengine-media-runtime"]["result"] == "UNKNOWN"
assert doctor["rtpengine-media-runtime"]["evidence"] is None
link = doctor["link-counters"]
assert link["result"] == "PASS", link
loopback, = link["evidence"]
assert loopback["ifname"] == "lo"
assert loopback["stats64"] == {"rx": {"dropped": 0, "errors": 0}, "tx": {"dropped": 0, "errors": 0}}
for family in (4, 6):
    route_check = doctor[f"routes-{family}"]
    assert route_check["result"] == "PASS", route_check
    assert route_check["evidence"]["routes_observed"] > 0
    assert route_check["evidence"]["default_routes_observed"] == 0
print("PASS 10.3: Doctor observou rotas IPv4/IPv6 e contadores reais no loopback", flush=True)
print("PASS 10.4: Doctor distinguiu amostra NG indisponível de estatísticas observadas", flush=True)
assert not ng_ok() and sip_ok()
if legacy.is_file():
    compare_legacy("health", code=1)
    compare_legacy("media", "status", code=1)
    compare_legacy("media", "sessions", code=1)
Path("/run/luminor-cli-media.env").unlink()
systemctl("restart", media)
wait_for(ng_ok)
assert cli("health")["healthy"] is True
print("PASS 10: RTPengine em execução sem resposta na porta NG configurada na CLI e recuperação", flush=True)

systemctl("is-active", "systemd-journald")
raw = subprocess.check_output(["journalctl", "--quiet", "--no-pager", "--system", "-u", sip])
assert marker in raw
authorized = cli("logs", "--service", "opensips", "--lines", "20")
assert len(authorized["events"]) > 0
assert all(set(event) == {"time", "priority"} for event in authorized["events"])
assert marker not in json.dumps(authorized).encode()
cli("logs", "--service", "opensips", user="nobody", code=1)
report = cli("support-bundle", "--output-dir", "/root", "--journal")
bundle = Path(report["path"])
assert stat.S_IMODE(bundle.stat().st_mode) == 0o600
assert stat.S_IMODE(bundle.parent.stat().st_mode) == 0o700
assert hashlib.sha256(bundle.read_bytes()).hexdigest() == report["sha256"]
with tarfile.open(bundle, "r:gz") as archive:
    assert all(marker not in archive.extractfile(entry).read() for entry in archive if entry.isfile())
    manifest = json.load(archive.extractfile("manifest.json"))
    assert manifest["cli_version"] == cli("version")["version"]
    assert manifest["sanitization_policy"] == "luminor-support-allowlist-v2"
    network = json.load(archive.extractfile("network/route-counts.json"))
    assert set(network) == {"ipv4", "ipv6"}
    for snapshot in network.values():
        assert set(snapshot) == {"routes_observed", "default_routes_observed"}
        assert snapshot["routes_observed"] > 0 and snapshot["default_routes_observed"] == 0
    aggregates = json.load(archive.extractfile("media/aggregates.json"))
    assert aggregates["processing_mode"] == "idle"
    assert set(aggregates["statistics"]) == {"sessions", "transcoded_media", "relayed_packets", "relay_errors"}
    assert aggregates["statistics"]["sessions"] == 0
    assert "configuration/applied-revision.json" not in archive.getnames()
    for name, digest in manifest["sha256"].items():
        assert hashlib.sha256(archive.extractfile(name).read()).hexdigest() == digest
    print("PASS 19 bundle: contagens de rede e mídia, manifesto e checksums", flush=True)
    entry = "services/opensips-events.json"
    data = archive.extractfile(entry).read()
    assert json.loads(data) and hashlib.sha256(data).hexdigest() == manifest["sha256"][entry]
print("PASS 27/28: journal real, filtro por permissão, metadados e bundle sem a credencial de teste", flush=True)

created = []
try:
    for index in range(65):
        call = f"cli-vm-limit-{index}"
        answer = exchange({"command": "offer", "call-id": call, "from-tag": call,
                           "sdp": "v=0\r\no=- 1 1 IN IP4 127.0.0.1\r\ns=CLI\r\nc=IN IP4 127.0.0.1\r\n"
                                  "t=0 0\r\nm=audio 25000 RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\n"})
        assert answer.get("result") == "ok", answer
        created.append(call)
    view = cli("media", "sessions")
    assert len(view["calls"]) == 64 and len(set(view["calls"])) == 64
    assert set(view["calls"]).issubset(created) and view["limit"] == 64 and view["limit_reached"]
    if legacy.is_file():
        old = legacy_output("media", "sessions")
        assert old["limit"] == view["limit"] and old["limit_reached"] == view["limit_reached"]
        assert len(old["calls"]) == len(set(old["calls"])) == 64 and set(old["calls"]).issubset(created)
finally:
    for call in created:
        assert exchange({"command": "delete", "call-id": call, "from-tag": call}).get("result") == "ok"
assert cli("media", "sessions")["calls"] == []
print("PASS 18: RTPengine real com 65 sessões de mídia; CLI limitou a 64 e todas foram removidas", flush=True)
if legacy.is_file():
    compare_legacy("media", "sessions")
    print("PASS 34 comparativo: comandos, saída legada, códigos em falhas e limite NG", flush=True)

if Path("/opt/luminor-cli-vm/private").is_dir():
    reference = "luminor-sbc-media-rc2@reference.service"
    optimized = "luminor-sbc-media-rc2@optimized.service"
    systemctl("start", reference, optimized)
    def instances():
        return {entry["engine"]: entry for entry in cli("media", "codecs")["instances"]}
    expected = {"standard", "luminor_optimized"}
    def local_rc2():
        return {entry["instance"]["engine"]: entry for entry in cli("media", "status", "--rc2")["media"]["rc2_observations"]}
    assert "rc2_observations" not in cli("media", "status")["media"]
    before = instances()
    assert set(before) == expected
    assert all(entry["statistics"]["sessions"] == 0 for entry in local_rc2().values())
    assert all(item["status"] == "ready" and item["startup_verified"] and item["version"] == "1.0.0-rc.2" for item in before.values()), before
    for unit, engine in [(reference, "standard"), (optimized, "luminor_optimized")]:
        systemctl("stop", unit)
        observed = instances()
        assert observed[engine]["status"] == "not_running", observed
        other = (expected - {engine}).pop()
        sampled = local_rc2()
        assert sampled[engine]["instance"]["status"] == "not_running", sampled
        assert sampled[engine]["statistics"] is None and sampled[engine]["runtime"] is None
        assert sampled[other]["statistics"]["sessions"] == 0
        assert observed[other]["status"] == "ready" and observed[other]["startup_verified"], observed
        systemctl("start", unit)
        assert all(item["status"] == "ready" for item in instances().values())
    print("PASS 11/12: Standard e Optimized verificados na CLI; parada isolada e recuperação por unidade", flush=True)
PY
    if [ -f "$lab/verify-vm-media-nat.sh" ]; then
        "$lab/verify-vm-media-nat.sh"
    fi
    "$lab/verify-vm-call.sh" "$lab/sip" userspace
    if [ -f "$lab/sip/verify-vm-parallel-audio.py" ]; then
        profile=parallel
        if [ -f "$lab/sip/sample-cli-load-window.py" ]; then profile=parallel-window; fi
        "$lab/verify-vm-call.sh" "$lab/sip" userspace "$profile"
    fi
    if [ -f "$lab/verify-kernel" ]; then
        "$lab/verify-vm-call.sh" "$lab/sip" kernel
    fi
    if [ -f "$lab/verify-g729" ]; then
        "$lab/verify-vm-call.sh" "$lab/sip" userspace g729
        if [ -d "$lab/private" ]; then
            tones=$(mktemp -d)
            cc -Wall -Wextra -O2 "$lab/sip/make-g729-tone.c" -o "$tones/make-g729-tone" -lbcg729 -lm
            "$tones/make-g729-tone" >"$tones/reference.g729"
            ffmpeg -v error -f lavfi -i 'sine=frequency=440:sample_rate=8000:duration=4' -ac 1 -f alaw "$tones/reference.alaw"
            python3 "$lab/verify-vm-rc2-metrics.py" "$ctl" "$tones"
        fi
    fi

    systemctl stop getty@tty3.service 2>/dev/null || :
    systemd-run --quiet --unit=luminor-cli-prelogin -p Type=exec \
        /sbin/agetty --issue-file /etc/luminor/sbc/issue.luminor --noclear tty3 linux
    for attempt in $(seq 1 35); do
        if grep -aq 'login:' /dev/vcs3; then break; fi
        sleep .15
    done
    grep -aq 'login:' /dev/vcs3
    grep -aq 'SESSION BORDER CONTROLLER' /dev/vcs3
    grep -aq 'Luminor Software | luminorsoftware.com.br' /dev/vcs3
    grep -aq 'Acesso restrito a pessoas autorizadas' /dev/vcs3
    if grep -aEq '192\.168\.|0\.1\.0|RTPengine|Uptime|Gerenciamento|Unknown' /dev/vcs3; then
        echo 'FAIL: dado operacional na tela anterior à autenticação' >&2
        exit 1
    fi
    systemctl stop luminor-cli-prelogin
    echo 'PASS 29.2: agetty em tty3 apresentou identidade e aviso antes da autenticação, sem dados operacionais'

    ansi_issue=/run/luminor-cli-ansi-issue
    printf '\033[94mLuminor ANSI prelogin fixture\033[0m plain-control\n' >"$ansi_issue"
    systemd-run --quiet --unit=luminor-cli-prelogin-ansi -p Type=exec \
        /sbin/agetty --issue-file "$ansi_issue" --noclear tty3 linux
    for attempt in $(seq 1 35); do
        if grep -aq 'Luminor ANSI prelogin fixture' /dev/vcs3; then break; fi
        sleep .15
    done
    python3 - <<'PY'
from pathlib import Path

screen = Path("/dev/vcsa3").read_bytes()
rows, columns = screen[:2]
assert columns == 80 and len(screen) >= 4 + 2 * rows * columns
characters, attributes = screen[4::2], screen[5::2]
colored = b"Luminor ANSI prelogin fixture"
plain = b"plain-control"
start = characters.index(colored + b" " + plain)
assert start // columns == (start + len(colored) + len(plain)) // columns
foreground = [value & 0x0F for value in attributes[start:start + len(colored)]]
reset = [value & 0x0F for value in attributes[start + len(colored) + 1:start + len(colored) + 1 + len(plain)]]
assert len(set(foreground)) == len(set(reset)) == 1 and foreground[0] != reset[0], (foreground, reset)
print(f"PASS 29.2 ANSI console Debian: atributos de primeiro plano {foreground[0]} e {reset[0]} após reset")
PY
    systemctl stop luminor-cli-prelogin-ansi
    rm -f -- "$ansi_issue"


    useradd --create-home --shell /bin/bash cli-console
    printf 'ENABLED=yes\nMODE=simple\n' >/etc/luminor/sbc/banner.conf
    chmod 0644 /etc/luminor/sbc/banner.conf
    systemctl stop getty@tty2.service 2>/dev/null || :
    LC_ALL=C.UTF-8 systemd-run --quiet --unit=luminor-cli-vt -p Type=exec \
        /sbin/agetty --autologin cli-console --noclear tty2 linux
    for attempt in $(seq 1 35); do
        if grep -aq 'SESSION BORDER CONTROLLER' /dev/vcs2; then break; fi
        sleep .15
    done
    grep -aq 'SESSION BORDER CONTROLLER' /dev/vcs2
    systemctl stop luminor-cli-vt
    echo 'PASS 29.9/2: agetty em tty2 do console virtual Debian abriu shell e apresentou o banner'
    if [ -d "$lab/contract/bin" ]; then
        sh "$lab/contract/src/docs/development/cli-v2/verify-contracts.sh" "$lab/contract/src" "$lab/contract/bin" --executor
    fi
}

if [ "${1-}" = guest ]; then
    guest
    exit
fi

[ -f /.dockerenv ]
[ "$(id -u)" -eq 0 ]
[ "$(ip -o link show | wc -l)" -eq 1 ]
[ -z "$(ip route show default)" ]
repo=$1
docs=$repo/docs/development/cli-v2
(cd "$docs/artifacts" && sha256sum --check SHA256SUMS)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
root=$work/root
mkdir -p "$root"
for dir in bin boot etc home lib lib64 opt root sbin usr var; do
    cp -a "/$dir" "$root/"
done
mkdir -p "$root/dev" "$root/proc" "$root/sys" "$root/run" "$root/tmp"
chmod 1777 "$root/tmp"
: >"$root/etc/machine-id"
printf 'luminor-cli-v2\n' >"$root/etc/luminor-cli-vm-fixture"
: >"$root/etc/resolv.conf"
install -D -m 0755 "$docs/artifacts/luminorctl-linux-amd64" "$root/opt/luminor/sbc/bin/luminorctl"
install -D -m 0755 "$docs/verify-systemd-vm.sh" "$root/opt/luminor-cli-vm/verify-systemd-vm.sh"
install -m 0755 "$docs/verify-vm-call.sh" "$root/opt/luminor-cli-vm/"
for feature in "${4-}" "${5-}" "${6-}" "${7-}" "${8-}" "${9-}" "${10-}" "${11-}"; do
    case "$feature" in
        --kernel) touch "$root/opt/luminor-cli-vm/verify-kernel" ;;
        --legacy-cli)
            printf '%s  %s\n' 73412830bd65aae29d0851dd9285a286e2f4eed674e711d53d2e427b34ea119b /legacy-proof/luminorctl-legacy | sha256sum --check --strict
            install -m 0755 /legacy-proof/luminorctl-legacy "$root/opt/luminor-cli-vm/"
            ;;
        --cdr)
            [ -n "${3-}" ]
            touch "$root/etc/luminor-cli-vm-cdr"
            ;;
        --ladder)
            [ -n "${3-}" ]
            touch "$root/etc/luminor-cli-vm-ladder"
            ;;
        --tls)
            [ -n "${3-}" ]
            dpkg-query -W opensips-tls-module opensips-tls-openssl-module opensips-tlsmgm-module
            touch "$root/etc/luminor-cli-vm-tls"
            ;;
        --nat)
            install -m 0755 "$docs/verify-vm-media-nat.sh" "$root/opt/luminor-cli-vm/"
            install -m 0644 "$docs/verify-vm-media-nat.py" "$root/opt/luminor-cli-vm/"
            ;;
        --security-wire)
            [ -n "${3-}" ]
            touch "$root/etc/luminor-cli-vm-security-wire"
            if [ -f /engine-proof/lab26.deb ]; then
                printf '%s  %s\n' 576dc1311ef56fc2ce7b499b9fd728005b2214fe49634d368db899728e70fca1 /engine-proof/lab26.deb | sha256sum --check --strict
                dpkg-deb -x /engine-proof/lab26.deb "$root/opt/luminor-cli-vm/engine-proof"
            fi
            ;;
        --parallel|--sample-window)
            install -D -m 0644 "$docs/verify-vm-parallel-audio.py" "$root/opt/luminor-cli-vm/sip/verify-vm-parallel-audio.py"
            if [ "$feature" = --sample-window ]; then
                install -m 0644 "$docs/sample-cli-load-window.py" "$root/opt/luminor-cli-vm/sip/"
            fi
            ;;
        --g729)
            install -D -m 0644 "$repo/lab/sipp/make-g729-tone.c" "$root/opt/luminor-cli-vm/sip/make-g729-tone.c"
            install -m 0644 "$repo/lab/sipp/p0-uas-g729.xml" "$root/opt/luminor-cli-vm/sip/"
            install -m 0644 "$docs/verify-vm-transcode.py" "$root/opt/luminor-cli-vm/sip/"
            install -m 0644 "$docs/verify-vm-rc2-metrics.py" "$root/opt/luminor-cli-vm/"
            touch "$root/opt/luminor-cli-vm/verify-g729"
            ;;
        '') ;;
        *) echo 'Opção da VM inválida' >&2; exit 2 ;;
    esac
done
[ "$#" -le 11 ]
install -m 0644 "$repo/lab/rtpengine_ng.py" "$root/opt/luminor-cli-vm/"
install -d -m 0755 "$root/opt/luminor-cli-vm/sip" "$root/etc/luminor/sbc"
install -m 0644 "$repo/engines/opensips/templates/p0.cfg" "$repo/lab/sipp/p0-uac.xml" "$repo/lab/sipp/p0-uas.xml" \
    "$repo/lab/sipp/extract-pcma.py" "$repo/lab/sipp/check-pcma-tones.py" "$root/opt/luminor-cli-vm/sip/"
install -D -m 0644 "$docs/banner/99-luminor-banner.sh" "$root/etc/profile.d/99-luminor-banner.sh"
install -m 0644 "$docs/banner/issue.luminor" "$root/etc/luminor/sbc/issue.luminor"
for unit in opensips.service rtpengine-daemon.service ssh.service postgresql.service postgresql@17-main.service; do
    ln -sfn /dev/null "$root/etc/systemd/system/$unit"
done
if [ -n "${2-}" ]; then
    private="$root/opt/luminor-cli-vm/private"
    install -d -m 0700 "$private"
    archive=luminor-transcoding-engine-1.0.0-rc.2-linux-x86-64-internal.tar.gz
    install -m 0600 "$2/$archive" "$2/SHA256SUMS" "$private/"
    install -m 0755 "$repo/installer/verify-transcoding-rc2.py" "$root/opt/luminor-cli-vm/"
    install -d -m 0755 "$root/usr/lib/luminor/sbc" "$root/etc/luminor/sbc"
    install -m 0755 "$repo/installer/rtpengine-runtime.py" "$repo/installer/rtpengine_rc2.py" "$repo/lab/rtpengine_ng.py" "$root/usr/lib/luminor/sbc/"
    install -m 0644 "$repo/infrastructure/systemd/luminor-sbc-media-rc2@.service" "$root/etc/systemd/system/"
    install -m 0644 "$repo/engines/rtpengine/templates/rtpengine-rc2-reference.conf" "$repo/engines/rtpengine/templates/rtpengine-rc2-optimized.conf" "$root/etc/luminor/sbc/"
fi
if [ -n "${3-}" ]; then
    contract="$root/opt/luminor-cli-vm/contract"
    source="$contract/src"
    cli_docs="$source/docs/development/cli-v2"
    mkdir -p "$contract/bin" "$source/engines" "$source/installer" "$cli_docs/artifacts"
    install -m 0755 "$3"/luminor-admin-bootstrap "$3"/luminor-management-api "$3"/luminor-node-agent "$3"/luminor-config-deploy "$contract/bin/"
    if [ -f "$root/etc/luminor-cli-vm-ladder" ]; then
        install -m 0755 "$3/luminor-sip-trace-collector" "$contract/bin/"
        install -m 0644 "$docs/verify-sip-ladder-counters.py" "$cli_docs/"
    fi
    if [ -f "$root/etc/luminor-cli-vm-cdr" ]; then
        install -m 0755 "$3/luminor-cdr-spool" "$contract/bin/"
    fi
    cp -r "$repo/engines/opensips" "$source/engines/"
    cp -r "$repo/database" "$source/"
    install -m 0755 "$repo/installer/opensips-runtime.sh" "$source/installer/"
    install -m 0755 "$docs/verify-contracts.sh" "$cli_docs/"
    install -m 0644 "$docs/verify-sip-security-policy.py" "$cli_docs/"
    install -m 0644 "$repo/lab/sip_cancel.py" "$repo/lab/rtpengine_ng.py" "$cli_docs/"
    install -m 0755 "$docs/artifacts/luminorctl-linux-amd64" "$cli_docs/artifacts/"
fi
cat >"$root/etc/systemd/system/luminor-cli-vm.service" <<'UNIT'
[Unit]
Description=Luminor CLI isolated VM verification
After=systemd-journald.service
[Service]
Type=oneshot
ExecStart=/bin/sh -c '/opt/luminor-cli-vm/verify-systemd-vm.sh guest; result=$?; echo CLI_VM_RESULT=$result; systemctl --no-block poweroff'
StandardOutput=journal+console
StandardError=journal+console
TimeoutStartSec=300
[Install]
WantedBy=multi-user.target
UNIT
mkdir -p "$root/etc/systemd/system/multi-user.target.wants"
ln -s ../luminor-cli-vm.service "$root/etc/systemd/system/multi-user.target.wants/luminor-cli-vm.service"
kernel=$(find /boot -maxdepth 1 -name 'vmlinuz-*' | sort | tail -1)
initrd=/boot/initrd.img-${kernel##*/vmlinuz-}
test -s "$kernel" && test -s "$initrd"
truncate -s 4G "$work/root.ext4"
mke2fs -q -F -t ext4 -d "$root" "$work/root.ext4"
timeout 360 qemu-system-x86_64 -machine accel=tcg -cpu max -smp 2 -m 1536 -nic none \
    -display none -serial stdio -monitor none -no-reboot -kernel "$kernel" -initrd "$initrd" \
    -drive "file=$work/root.ext4,format=raw,if=virtio" \
    -append "root=/dev/vda rw console=ttyS0 noresume quiet systemd.log_level=warning" >"$work/serial.log" 2>&1 || {
    tail -100 "$work/serial.log"
    exit 1
}
tail -100 "$work/serial.log"
grep -q 'CLI_VM_RESULT=0' "$work/serial.log"
