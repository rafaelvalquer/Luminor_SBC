#!/usr/bin/env bash
# Regressão RC.1 em systemd nativo, em overlay e namespaces descartáveis.
set -euo pipefail
umask 077

[[ $# == 3 && $EUID == 0 ]] || { echo "Uso: $0 ROOTFS FIXTURE NOVA_EVIDENCIA" >&2; exit 2; }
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
cleanup() {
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
sipp_canary=0
if [[ -x $input/bin/sipp ]]; then
    sipp_canary=1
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
sha256sum -- "$0" "$input/rc1-lab.deb" "$input/native-admission.py" "$input/fixture-qualification.sha256" \
    > "$out/inputs.sha256"

# Os supervisores ficam fora do cgroup para o PID 1 poder ativar os controllers.
timeout --kill-after=10s 400s \
    unshare --fork --kill-child --mount --propagation private --pid --net --uts --ipc \
    /bin/bash -ec '
        printf "0\n" > "$1/cgroup.procs"
        shift
        exec unshare --cgroup -- /bin/bash -se -- "$@"
    ' rc1-native "$delegated" "$root" "$input" "$out" "$cpus" "$postgres_cpu" "$capture_cpu" "$sipp_canary" > "$out/init.log" 2>&1 <<'NAMESPACE'
set -eu
lower=$1
fixture=$2
out=$3
cpus=$4
postgres_cpu=$5
capture_cpu=$6
sipp_canary=$7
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

install -d "$root/run/luminor-rc1-native" "$root/opt/luminor-rc1" "$root/proof"
guard="$root/run/luminor-rc1-native/host-context.json"
touch "$guard"
mount --bind "$out/host-context.json" "$guard"
mount -o remount,bind,ro "$guard"
mount --bind "$fixture" "$root/opt/luminor-rc1"
mount -o remount,bind,ro "$root/opt/luminor-rc1"
mount --bind "$out/proof" "$root/proof"
[[ $(ip -o link show | awk -F ': ' '{print $2}') == lo ]]
ip link set lo up
hostname luminor-rc1-native
printf 'luminor-rc1-native\n' > "$root/etc/hostname"

install -d "$root/run/systemd/system" "$root/run/systemd/system/system.slice.d"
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
AllowedCPUs=$cpus
Environment=LUMINOR_LAB_RC1_TARGET=native
Environment=LUMINOR_LAB_RC1_POSTGRES_CPU=$postgres_cpu
Environment=LUMINOR_LAB_RC1_CAPTURE_CPU=$capture_cpu
Environment=LUMINOR_LAB_RC1_SIPP_CANARY=$sipp_canary
StandardOutput=append:/proof/native-exercise.log
StandardError=append:/proof/native-exercise.log
ExecStartPre=/usr/bin/systemctl set-property --runtime init.scope AllowedCPUs=$cpus
ExecStart=/bin/bash /opt/luminor-rc1/exercise.sh
ExecStopPost=/usr/bin/systemctl --no-block exit
TimeoutStartSec=300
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
if [[ $sipp_canary == 1 ]]; then
    here=$(cd -- "$(dirname -- "$0")" && pwd -P)
    python3 -B "$here/native_sipp_canary.py" "$out/proof/rc1-mixed.pcap" \
        "$out/proof/sipp/signaling.json" | tee "$out/proof/sipp/media.json"
fi
