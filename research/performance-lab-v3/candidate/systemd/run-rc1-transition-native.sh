#!/usr/bin/env bash
# Regressão RC.1 em systemd nativo, em overlay e namespaces descartáveis.
set -euo pipefail
umask 077

[[ ( $# == 3 || $# == 5 ) && $EUID == 0 ]] ||
    { echo "Uso: $0 ROOTFS FIXTURE NOVA_EVIDENCIA [CONSOLE SONDA]" >&2; exit 2; }
root=$(realpath -e -- "$1")
input=$(realpath -e -- "$2")
out=$(realpath -m -- "$3")
[[ $root =~ ^/var/tmp/luminor-native-perf\.[A-Za-z0-9_-]+/rootfs$ && -f $root/.luminor-profile-f-root ]]
[[ $input =~ ^/var/tmp/luminor-rc1-systemd-input\.[A-Za-z0-9_-]+$ && -f $input/rc1-c1640 ]]
[[ $out =~ ^/var/tmp/luminor-rc1-native-transition\.[A-Za-z0-9_-]+$ && ! -e $out && ! -L $3 ]]
[[ $(stat -f -c %T /sys/fs/cgroup) == cgroup2fs && -x $root/usr/lib/systemd/systemd ]]
[[ $(dpkg-deb -f "$input/rc1-lab.deb" Package) == luminor-sbc-rc1-native-lab ]]
(cd "$input"; sha256sum --strict --check --quiet fixture-qualification.sha256)
(cd "$input/runtime"; sha256sum --strict --check --quiet SHA256SUMS)
console=
probe=
external=${LUMINOR_NATIVE_EXTERNAL_OBSERVATIONS:-}
c1640_preflight=0
wire_canary=0
clock_canary=0
load_c1640=0
if [[ -f $input/native-load-c1640 ]]; then
    [[ $# == 5 && -f $input/native-c1640-reference.json && -n $external ]]
    load_c1640=1
fi
if [[ -f $input/native-c1640-reference.json ]]; then
    [[ ( $# == 3 || $load_c1640 == 1 ) && -x $input/bin/sipp ]]
    c1640_preflight=$((1 - load_c1640))
fi
if [[ -f $input/native-wire-canary ]]; then
    [[ ( $# == 3 || $load_c1640 == 1 ) && $c1640_preflight == 0 && -x $input/bin/sipp ]]
    wire_canary=1
fi
if [[ -f $input/native-clock-canary ]]; then
    [[ $wire_canary == 1 ]]
    clock_canary=1
fi
if [[ -n $external ]]; then
    [[ $clock_canary == 1 && $external == /* && -f $external && ! -L $external ]]
fi
if [[ $load_c1640 == 1 ]]; then
    [[ $clock_canary == 1 ]]
fi
if [[ $# == 5 ]]; then
    console=$(realpath -e -- "$4")
    probe=$(realpath -e -- "$5")
    [[ -x $input/bin/sipp && -x $root/usr/local/bin/p4-console-browser && -x $root/usr/bin/chromium ]]
    sha256sum --strict --check --status <<SUMS
730d9afb395c02f83683cfe6d17c73f2b9c9aa613b85e52ff078c50c86300420  $console/dist/index.html
fa036d113b896dcc5408173202093ad82231ee836c484d51e75e8404dd4fb5bc  $console/dist/assets/index-BIaElfw-.css
4e12a4100f60c116e1b83c5b7b82a77438772969e70f1ca6d5a76bb0ee37f46b  $console/dist/assets/index-CHMLrh4i.js
66a5c412c28b7fe15902da5cb5d7dd503d1c8604d0afe46797fe31aa7dc1a6e0  $console/node_modules/playwright/package.json
f13ca92d0fbdda1050224cdfb500ace0d0f5d4e9cff39c9af4d2e8631fc5c52e  $probe
a90de365fd307adf57a57f648d1a0b631e1b1891d8d32baf1d7160bc8ae7c005  $root/usr/local/bin/p4-console-browser
SUMS
fi

exec 9<>/dev/shm/luminor-native-profile-f.lock
flock -n 9
if pgrep -x 'qemu-system-x86|sipp|rtpengine|opensips' >/dev/null; then
    echo 'Bancada ocupada' >&2
    exit 2
fi
mkdir -m 0700 -- "$out"
mkdir -m 0700 -- "$out"/{root,work}
mkdir -m 0755 -- "$out/upper"
mkdir -m 0711 -- "$out/proof"
printf 'Evidência %s\n' "$out"
delegated=$(mktemp -d /sys/fs/cgroup/luminor-rc1-native.XXXXXXXX)
monitor=
cleanup() {
    if [[ -n $monitor ]]; then
        kill -TERM "$monitor" 2>/dev/null || true
        wait "$monitor" || true
        cp -- "$external" "$out/proof/native-external-host-observations.tsv" ||
            printf 'Falha ao preservar observação externa.\n' >&2
    fi
    if grep -qx 'populated 1' "$delegated/cgroup.events"; then
        printf '1\n' > "$delegated/cgroup.kill"
        for ((attempt=0; attempt<50; attempt++)); do
            grep -qx 'populated 0' "$delegated/cgroup.events" && break
            sleep .1
        done
    fi
    find "$delegated" -depth -type d -exec rmdir -- {} \;
    [[ ! -e $delegated ]]
}
trap cleanup EXIT
cpus=16,18,20,22
postgres_cpu=4
capture_cpu=14
parent_cpus="$postgres_cpu,$capture_cpu,$cpus"
if [[ $wire_canary == 1 ]]; then
    parent_cpus="$postgres_cpu,10,12,$capture_cpu,$cpus"
fi
if [[ $clock_canary == 1 ]]; then
    parent_cpus="$postgres_cpu,8,10,12,$capture_cpu,$cpus"
fi
console_canary=0
if [[ -n $console ]]; then
    console_canary=1
    parent_cpus="$postgres_cpu,6,$capture_cpu,$cpus"
    if [[ $load_c1640 == 1 ]]; then parent_cpus="$postgres_cpu,6,8,10,12,$capture_cpu,$cpus"; fi
fi
sipp_canary=0
if [[ -x $input/bin/sipp ]]; then
    sipp_canary=$((1 - c1640_preflight))
    parent_cpus+=,24,26,28,30
fi
printf '%s\n' "$parent_cpus" > "$delegated/cpuset.cpus"
[[ $(<"$delegated/cpuset.cpus.effective") == "$parent_cpus" ]]
python3 -B - "$cpus" "$out/host-context.json" <<'HOST'
import json
import os
from pathlib import Path
import sys

names = ("pid", "net", "mnt", "uts", "ipc", "cgroup")
Path(sys.argv[2]).write_text(json.dumps({
    "host_namespaces": {name: os.readlink(f"/proc/self/ns/{name}") for name in names},
    "sbc_cpus": [int(cpu) for cpu in sys.argv[1].split(",")],
}, sort_keys=True) + "\n")
HOST
chmod 0444 "$out/host-context.json"
if [[ -n $external ]]; then
    here=$(cd -- "$(dirname -- "$0")" && pwd -P)
    : > "$out/proof/native-host-observations.tsv"
    (
        for attempt in {1..100}; do
            [[ ! -s $out/trial-net ]] || break
            sleep .1
        done
        [[ -s $out/trial-net ]]
        export LUMINOR_NATIVE_OBSERVED_NET
        LUMINOR_NATIVE_OBSERVED_NET=$(<"$out/trial-net")
        exec taskset -c 2 bash "$here/../sample-native-lab.sh"
    ) > "$out/proof/native-host-observations.tsv" 2> "$out/host-observer.log" &
    monitor=$!
fi
sha256sum -- "$0" "$input/rc1-lab.deb" "$input/native-admission.py" "$input/fixture-qualification.sha256" \
    > "$out/inputs.sha256"
if [[ $console_canary == 1 ]]; then
    sha256sum -- "$console"/dist/index.html "$console"/dist/assets/* "$console/node_modules/playwright/package.json" \
        "$probe" "$root/usr/local/bin/p4-console-browser" "$root/usr/bin/chromium" \
        "$root/usr/lib/chromium/chromium" > "$out/console-inputs.sha256"
fi

# Os supervisores ficam fora do cgroup para o PID 1 poder ativar os controllers.
limit=400
if [[ $load_c1640 == 1 ]]; then limit=2200; fi
timeout --kill-after=10s "${limit}s" \
    unshare --fork --kill-child --mount --propagation private --pid --net --uts --ipc \
    /bin/bash -ec '
        printf "0\n" > "$1/cgroup.procs"
        shift
        exec unshare --cgroup -- /bin/bash -se -- "$@"
    ' rc1-native "$delegated" "$root" "$input" "$out" "$cpus" "$postgres_cpu" "$capture_cpu" "$sipp_canary" \
    "$console_canary" "$console" "$probe" "$c1640_preflight" "$wire_canary" "$clock_canary" "$external" "$load_c1640" \
    > "$out/init.log" 2>&1 <<'NAMESPACE'
set -eu
lower=$1
fixture=$2
out=$3
cpus=$4
postgres_cpu=$5
capture_cpu=$6
sipp_canary=$7
console_canary=$8
console=$9
probe=${10}
c1640_preflight=${11}
wire_canary=${12}
clock_canary=${13}
external=${14}
load_c1640=${15}
root=$out/root
mount -t overlay overlay -o "lowerdir=$lower,upperdir=$out/upper,workdir=$out/work" "$root"
for path in run tmp dev sys; do
    mount -t tmpfs -o nosuid,nodev,mode=0755,size=128m tmpfs "$root/$path"
done
chmod 1777 "$root/tmp"
mount -o remount,nosuid,dev "$root/dev"
for dev in null zero random urandom full tty; do
    touch "$root/dev/$dev"
    mount --bind "/dev/$dev" "$root/dev/$dev"
done
mkdir -m 0755 "$root/dev/pts" "$root/sys/fs" "$root/sys/fs/cgroup"
mkdir -m 1777 "$root/dev/shm"
mount -t devpts -o newinstance,ptmxmode=0666,mode=0620 devpts "$root/dev/pts"
ln -s pts/ptmx "$root/dev/ptmx"
ln -s /proc/self/fd "$root/dev/fd"
mount -t proc -o nosuid,nodev,noexec proc "$root/proc"
mount -t cgroup2 -o nosuid,nodev,noexec cgroup2 "$root/sys/fs/cgroup"
if [[ $wire_canary == 1 ]]; then
    for cpu in 8 10 12 14 16 18 20 22 24 26 28 30; do
        topology="/sys/devices/system/cpu/cpu$cpu/topology/thread_siblings_list"
        install -D -m 0444 "$topology" "$root$topology"
    done
fi

install -d "$root/run/luminor-rc1-native" "$root/opt/luminor-rc1" "$root/proof"
guard="$root/run/luminor-rc1-native/host-context.json"
touch "$guard"
mount --bind "$out/host-context.json" "$guard"
mount -o remount,bind,ro "$guard"
mount --bind "$fixture" "$root/opt/luminor-rc1"
mount -o remount,bind,ro "$root/opt/luminor-rc1"
mount --bind "$out/proof" "$root/proof"
if [[ $console_canary == 1 ]]; then
    install -d -m 0755 "$root/web" "$root/modules" "$root/browser" "$root/browser/probe"
    touch "$root/browser/probe/p4_console_probe.cjs"
    mount --bind "$console/dist" "$root/web"
    mount -o remount,bind,ro "$root/web"
    mount --bind "$console/node_modules" "$root/modules"
    mount -o remount,bind,ro "$root/modules"
    mount --bind "$probe" "$root/browser/probe/p4_console_probe.cjs"
    mount -o remount,bind,ro "$root/browser/probe/p4_console_probe.cjs"
fi
[[ $(ip -o link show | awk -F ': ' '{print $2}') == lo ]]
if [[ -n $external ]]; then
    observations="$root/run/luminor-observations"
    mkdir "$observations"
    touch "$observations/internal.tsv" "$observations/external.tsv"
    mount --bind "$out/proof/native-host-observations.tsv" "$observations/internal.tsv"
    mount -o remount,bind,ro "$observations/internal.tsv"
    mount --bind "$external" "$observations/external.tsv"
    mount -o remount,bind,ro "$observations/external.tsv"
    readlink /proc/self/ns/net > "$out/trial-net"
fi
ip link set lo up
hostname luminor-rc1-native
printf 'luminor-rc1-native\n' > "$root/etc/hostname"

install -d "$root/run/systemd/system" "$root/run/systemd/system/system.slice.d"
exercise_timeout=300
exercise_cpus=$cpus
exercise_slice=system.slice
if [[ $load_c1640 == 1 ]]; then
    exercise_timeout=2050
    exercise_cpus="$capture_cpu,$cpus"
    exercise_slice=luminoraux.slice
fi
cat > "$root/run/systemd/system/system.slice.d/rc1-sbc-cpus.conf" <<SLICE
[Slice]
AllowedCPUs=$cpus
SLICE
cat > "$root/run/systemd/system/luminor-rc1-native.target" <<'TARGET'
[Unit]
Description=Luminor native RC.1 disposable fixture
DefaultDependencies=no
Requires=luminor-rc1-native-exercise.service
After=luminor-rc1-native-exercise.service
TARGET
cat > "$root/run/systemd/system/luminor-rc1-native-exercise.service" <<UNIT
[Unit]
Description=Luminor native RC.1 sandbox exercise
DefaultDependencies=no
Requires=systemd-journald.service
After=systemd-journald.service

[Service]
Type=oneshot
Slice=$exercise_slice
AllowedCPUs=$exercise_cpus
CPUAffinity=$cpus
Environment=LUMINOR_LAB_RC1_TARGET=native
Environment=LUMINOR_LAB_RC1_POSTGRES_CPU=$postgres_cpu
Environment=LUMINOR_LAB_RC1_CAPTURE_CPU=$capture_cpu
Environment=LUMINOR_LAB_RC1_SIPP_CANARY=$sipp_canary
Environment=LUMINOR_LAB_RC1_C1640_PREFLIGHT=$c1640_preflight
Environment=LUMINOR_LAB_RC1_WIRE_CANARY=$wire_canary
Environment=LUMINOR_LAB_RC1_CLOCK_CANARY=$clock_canary
Environment=LUMINOR_LAB_RC1_LOAD_C1640=$load_c1640
Environment=LUMINOR_LAB_RC1_CONSOLE_CANARY=$console_canary
StandardOutput=append:/proof/native-exercise.log
StandardError=append:/proof/native-exercise.log
ExecStartPre=/usr/bin/systemctl set-property --runtime init.scope AllowedCPUs=$cpus
ExecStart=/bin/bash /opt/luminor-rc1/exercise.sh
ExecStopPost=/usr/bin/systemctl --no-block exit
TimeoutStartSec=$exercise_timeout
UNIT
# Propaga montagens de credenciais entre unidades no sandbox. O unshare
# tornou todas as montagens privadas antes de criar a raiz do laboratório.
mount --make-rshared "$root"
exec chroot "$root" /usr/bin/env -i container=luminor-lab \
    PATH=/usr/sbin:/usr/bin:/sbin:/bin SYSTEMD_LOG_TARGET=journal \
    /usr/bin/taskset -c "$cpus" /usr/lib/systemd/systemd --system --unit=luminor-rc1-native.target
NAMESPACE

grep -Fx 'PASS package installed, selected and removed' "$out/proof/package-result.txt"
grep -Fx "PASS_RC1_NATIVE_ADMISSION cpu=$cpus" "$out/proof/installed-native-admission.log"
auxiliary_cpu_audit() {
    awk -F '\t' -v expected_cpu="$1" '
        $1 == "startup" && $2 != "worker" {startup = $2; pid = $3; start_cpu = $5; starts++}
        $1 == "drained" && $2 != "worker" {drained = $2; final_pid = $3; final_cpu = $5; drains++}
        END {exit !(starts == 1 && drains == 1 && startup == drained && pid == final_pid &&
                   start_cpu == expected_cpu && final_cpu == expected_cpu)}
    ' "$2"
}
auxiliary_cpu_audit "$postgres_cpu" "$out/proof/postgres-cpu.tsv"
grep -Fxq postgres_socket_released "$out/proof/postgres-cpu.tsv"
printf 'PASS_RC1_POSTGRES_ISOLATED cpu=%s\n' "$postgres_cpu"
auxiliary_cpu_audit "$capture_cpu" "$out/proof/capture-cpu.tsv"
grep -Eq '^[1-9][0-9]* packets captured$' "$out/proof/capture.log"
grep -Fxq '0 packets dropped by kernel' "$out/proof/capture.log"
printf 'PASS_RC1_CAPTURE_ISOLATED cpu=%s\n' "$capture_cpu"
if [[ $sipp_canary == 1 && $load_c1640 == 0 ]]; then
    here=$(cd -- "$(dirname -- "$0")" && pwd -P)
    python3 -B "$here/native_sipp_canary.py" "$out/proof/rc1-mixed.pcap" \
        "$out/proof/sipp/signaling.json" | tee "$out/proof/sipp/media.json"
fi
if [[ $console_canary == 1 ]]; then
    test -s "$out/proof/console.json"
    printf 'PASS_RC1_CONSOLE_ISOLATED cpu=6\n'
fi
if [[ $c1640_preflight == 1 ]]; then
    python3 -B - "$out/proof/c1640-preflight/readiness.json" <<'VERIFY_C1640'
import json
from pathlib import Path
import sys

proof = json.loads(Path(sys.argv[1]).read_text())
assert proof["status"] == "PASS_INSTALLED_C1640_UAS_STARTUP_ONLY"
assert proof["uas_started"] == 4 and proof["uac_started"] == 0
print(proof["status"])
VERIFY_C1640
fi
if [[ $wire_canary == 1 ]]; then
    test -s "$out/proof/wire-canary.json"
    (cd "$out/proof/wire"; sha256sum --strict --check manifest.sha256)
    printf 'PASS_RC1_WIRE_CANARY\n'
fi
if [[ $clock_canary == 1 ]]; then
    test -s "$out/proof/clock-control/protocol-report.json"
    printf 'PASS_RC1_MONOTONIC_CONTROL_CANARY\n'
fi
if [[ $load_c1640 == 1 ]]; then
    test -s "$out/proof/c1640-load/measurement.json"
    test -s "$out/proof/rtp-samples/report.json"
    printf 'CAPTURED_C1640_PENDING_INDEPENDENT_REPLAY\n'
fi
