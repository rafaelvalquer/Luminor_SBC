#!/usr/bin/env bash
# Qualifica systemd PID 1 em uma bancada WSL descartável, sem iniciar o SBC.
set -euo pipefail
umask 077

if [[ $EUID != 0 || $# != 2 ]]; then
    echo "Uso: sudo bash $0 ROOTFS CPU" >&2
    exit 2
fi
root=$(realpath -e -- "$1")
cpu=$2
[[ $root =~ ^/var/tmp/luminor-native-perf\.[A-Za-z0-9_-]+/rootfs$ ]]
[[ -f $root/.luminor-profile-f-root && -x $root/usr/lib/systemd/systemd ]]
[[ $cpu =~ ^[0-9]{1,3}$ && -d /sys/devices/system/cpu/cpu$cpu ]]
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
    "$host_mount_ns" "$host_cgroup_ns" "$host_uts_ns" "$evidence" <<'NAMESPACE'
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
grep -Fx "PASS_NATIVE_ISOLATED_SYSTEMD cpu=$cpu" "$evidence/probe.log"
