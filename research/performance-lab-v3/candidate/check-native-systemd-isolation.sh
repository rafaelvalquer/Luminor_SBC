#!/usr/bin/env bash
# Qualifica systemd PID 1 em uma bancada WSL descartável, sem iniciar o SBC.
set -euo pipefail
umask 077

if [[ $EUID != 0 || $# -lt 2 || $# -gt 3 ]]; then
    echo "Uso: sudo bash $0 ROOTFS LISTA_DE_CPUS [reject-net|reject-cpuset|reject-writable]" >&2
    exit 2
fi
root=$(realpath -e -- "$1")
cpu=$2
scenario=${3:-positive}
case "$scenario" in
    positive|reject-net|reject-cpuset|reject-writable) ;;
    *) exit 2 ;;
esac
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
[[ $root =~ ^/var/tmp/luminor-native-perf\.[A-Za-z0-9_-]+/rootfs$ ]]
[[ -f $root/.luminor-profile-f-root && -x $root/usr/lib/systemd/systemd ]]
[[ $cpu =~ ^[0-9]{1,3}(-[0-9]{1,3})?(,[0-9]{1,3}(-[0-9]{1,3})?)*$ ]]
[[ $(stat -f -c %T /sys/fs/cgroup) == cgroup2fs ]]

exec 9<>/dev/shm/luminor-native-profile-f.lock
flock -n 9
if pgrep -x 'qemu-system-x86|sipp|rtpengine|opensips' >/dev/null; then
    echo "Bancada ocupada" >&2
    exit 2
fi

delegated=$(mktemp -d /sys/fs/cgroup/luminor-systemd-probe.XXXXXXXX)
cleanup() {
    if [[ $(awk '$1 == "populated" {print $2}' "$delegated/cgroup.events") == 1 ]]; then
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
printf '%s\n' "$cpu" > "$delegated/cpuset.cpus"
[[ $(<"$delegated/cpuset.cpus.effective") == "$cpu" ]]
evidence=$(mktemp -d /var/tmp/luminor-systemd-proof.XXXXXXXX)
printf 'Evidência %s\n' "$evidence"
python3 -B - "$cpu" "$evidence/host-context.json" <<'HOST'
import json
import os
from pathlib import Path
import sys

names = ("pid", "net", "mnt", "uts", "ipc", "cgroup")
cpus = []
for part in sys.argv[1].split(","):
    limits = part.split("-", 1)
    cpus.extend(range(int(limits[0]), int(limits[-1]) + 1))
context = {"host_namespaces": {name: os.readlink(f"/proc/self/ns/{name}") for name in names},
           "sbc_cpus": cpus}
Path(sys.argv[2]).write_text(json.dumps(context, sort_keys=True) + "\n")
HOST
host_pid_ns=$(readlink /proc/self/ns/pid)
host_net_ns=$(readlink /proc/self/ns/net)
host_mount_ns=$(readlink /proc/self/ns/mnt)
host_cgroup_ns=$(readlink /proc/self/ns/cgroup)
host_uts_ns=$(readlink /proc/self/ns/uts)
# Mantenha timeout e o pai do namespace fora do cgroup delegado. O systemd
# precisa esvaziar a raiz do próprio cgroup para habilitar os controladores.
timeout --kill-after=5s 40s \
    unshare --fork --kill-child --mount --propagation private --pid --net --uts --ipc \
    /bin/bash -ec '
        printf "0\n" > "$1/cgroup.procs"
        shift
        exec unshare --cgroup -- /bin/bash -se -- "$@"
    ' luminor-systemd-probe "$delegated" "$root" "$cpu" "$host_pid_ns" "$host_net_ns" \
    "$host_mount_ns" "$host_cgroup_ns" "$host_uts_ns" "$evidence" "$here" "$scenario" <<'NAMESPACE'
set -eu
root=$1
cpu=$2
mount --bind "$root" "$root"
mount -o remount,bind,ro "$root"
[[ $(findmnt -n -o VFS-OPTIONS --mountpoint "$root") == ro,* ]]
for path in run tmp dev sys; do
    mount -t tmpfs -o nosuid,nodev,mode=0755,size=16m tmpfs "$root/$path"
done
chmod 1777 "$root/tmp"
# Expõe somente os pseudodispositivos necessários ao init.
mount -o remount,nosuid,dev "$root/dev"
for dev in null zero random urandom full tty; do
    touch "$root/dev/$dev"
    mount --bind "/dev/$dev" "$root/dev/$dev"
done
mkdir -m 0755 "$root/dev/shm" "$root/sys/fs" "$root/sys/fs/cgroup"
mkdir "$root/run/evidence"
mount --bind "$8" "$root/run/evidence"
ln -s /proc/self/fd "$root/dev/fd"
mount -t proc -o nosuid,nodev,noexec proc "$root/proc"
mount -t cgroup2 -o nosuid,nodev,noexec cgroup2 "$root/sys/fs/cgroup"
[[ $(readlink "$root/proc/1/ns/pid") != "$3" ]]
[[ $(readlink "$root/proc/1/ns/net") != "$4" ]]
[[ $(readlink "$root/proc/1/ns/mnt") != "$5" ]]
[[ $(readlink "$root/proc/1/ns/cgroup") != "$6" ]]
[[ $(readlink "$root/proc/1/ns/uts") != "$7" ]]
[[ $(cat "$root/proc/1/cgroup") == "0::/" ]]
[[ $(ip -o link show | awk -F ': ' '{print $2}') == lo ]]
ip link set lo up
hostname luminor-systemd-probe
printf 'luminor-systemd-probe\n' > "$root/run/hostname"
mount --bind "$root/run/hostname" "$root/etc/hostname"
mount -o remount,bind,ro "$root/etc/hostname"

install -d -m 0755 "$root/run/luminor-rc1-native"
install -m 0444 "$9/check_rc1_native_admission.py" "$root/run/check_rc1_native_admission.py"
context="$8/host-context.json"
# Exercita entradas adversas no mesmo preflight que protege a unidade.
if [[ ${10} == reject-net || ${10} == reject-cpuset ]]; then
    python3 -B - "$context" "${10}" <<'CASE'
import json
import os
from pathlib import Path
import sys

path = Path(sys.argv[1])
context = json.loads(path.read_bytes())
if sys.argv[2] == "reject-net":
    context["host_namespaces"]["net"] = os.readlink("/proc/self/ns/net")
else:
    context["sbc_cpus"] = [999]
path.write_text(json.dumps(context, sort_keys=True) + "\n")
CASE
fi
guard_file="$root/run/luminor-rc1-native/host-context.json"
touch "$guard_file"
mount --bind "$context" "$guard_file"
if [[ ${10} != reject-writable ]]; then
    mount -o remount,bind,ro "$guard_file"
fi

install -d "$root/run/systemd/system"
cat > "$root/run/systemd/system/luminor-probe.target" <<'TARGET'
[Unit]
Description=Luminor isolated init verification
DefaultDependencies=no
Requires=luminor-probe.service
After=luminor-probe.service
TARGET
cat > "$root/run/systemd/system/luminor-probe.service" <<UNIT
[Unit]
Description=Luminor isolated PID and CPU verification
DefaultDependencies=no

[Service]
Type=oneshot
CPUAffinity=$cpu
AllowedCPUs=$cpu
StandardOutput=append:/run/evidence/probe.log
StandardError=append:/run/evidence/probe.log
ExecStartPre=/usr/bin/python3 -IB /run/check_rc1_native_admission.py
ExecStart=/usr/bin/bash -x /run/probe.sh $cpu
ExecStopPost=/usr/bin/systemctl --no-block exit
UNIT
cat > "$root/run/probe.sh" <<'PROBE'
set -eu
[[ $(cat /proc/1/comm) == systemd ]]
[[ $(hostname) == luminor-systemd-probe ]]
[[ $(ip -o link show | awk -F ': ' '{print $2}') == lo ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
[[ $(awk '$1 == "Cpus_allowed_list:" {print $2}' /proc/self/status) == "$1" ]]
[[ $(cat /proc/self/cgroup) == '0::/system.slice/luminor-probe.service' ]]
[[ $(cat /sys/fs/cgroup/system.slice/luminor-probe.service/cpuset.cpus.effective) == "$1" ]]
[[ -r /proc/cmdline ]]
status=0
systemd-analyze condition 'ConditionKernelCommandLine=luminor.rc1_fixture=1' || status=$?
[[ $status == 1 ]]
printf 'PASS_NATIVE_ISOLATED_SYSTEMD cpu=%s\n' "$1"
PROBE
exec chroot "$root" /usr/bin/env -i container=luminor-lab \
    PATH=/usr/sbin:/usr/bin:/sbin:/bin SYSTEMD_LOG_TARGET=console \
    /usr/lib/systemd/systemd --system --unit=luminor-probe.target
NAMESPACE
log="$evidence/probe.log"
case "$scenario" in
    positive)
        grep -Fx "PASS_RC1_NATIVE_ADMISSION cpu=$cpu" "$log"
        grep -Fx "PASS_NATIVE_ISOLATED_SYSTEMD cpu=$cpu" "$log"
        exit 0
        ;;
    reject-net) reason='namespace net coincide com o host' ;;
    reject-cpuset) reason='cpuset ou afinidade divergente no PID 1' ;;
    reject-writable) reason='descritor do host fora de montagem somente leitura' ;;
esac
grep -Fx "Pré-admissão RC.1 recusada: $reason" "$log"
if grep -Eq '^PASS_(RC1_NATIVE_ADMISSION|NATIVE_ISOLATED_SYSTEMD)' "$log"; then
    exit 1
fi
