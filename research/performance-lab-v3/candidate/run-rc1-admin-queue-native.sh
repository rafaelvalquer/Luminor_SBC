#!/usr/bin/env bash
# Build and exercise the RC.1 administrative queue in a disposable Debian overlay.
set -euo pipefail
umask 077

if [[ $# != 4 || $EUID != 0 ]]; then
    echo "Uso: $0 ROOTFS RUNTIME MI_DATAGRAM_SO PERFIL_JSON" >&2
    exit 2
fi
root=$(realpath -e -- "$1")
runtime=$(realpath -e -- "$2")
mi=$(realpath -e -- "$3")
profile=$(realpath -e -- "$4")
[[ $root =~ ^/var/tmp/luminor-native-perf\.[A-Za-z0-9_-]+/rootfs$ && -f $root/.luminor-profile-f-root ]]
[[ -f $mi && -f $profile && -x $runtime/bin/opensips ]]
repo=$(cd -- "$(dirname -- "$0")/../../.." && pwd)
cd -- "$repo"
exec 9<>/dev/shm/luminor-native-profile-f.lock
flock -n 9 || { echo "Bancada ocupada" >&2; exit 2; }
for process in qemu-system-x86 opensips rtpengine sipp; do
    if pgrep -x "$process" >/dev/null; then
        echo "Bancada ocupada por $process" >&2
        exit 2
    fi
done
out=$(mktemp -d /var/tmp/luminor-rc1-admin-queue.XXXXXXXX)
printf 'Evidência %s\n' "$out"
export GOPROXY=off
for tool in management-api node-agent admin-bootstrap; do
    go build -p 2 -o "$out/$tool" "./apps/$tool"
done
go test -p 2 -c -o "$out/queue-test" ./internal/configuration
install -m 0644 -- "$profile" "$out/profile-input.json"
install -m 0644 -- "$mi" "$out/mi_datagram.so"
sha256sum -- "$out"/{management-api,node-agent,admin-bootstrap,queue-test,profile-input.json,mi_datagram.so} > "$out/inputs.sha256"
mkdir -m 0755 "$out"/{upper,work,rootfs}
unshare --mount --propagation private --net -- bash -s -- "$repo" "$root" "$out" "$runtime" <<'GUEST' | tee "$out/http-results.log"
set -euo pipefail
repo=$1
seed=$2
case=$3
runtime=$4
root=$case/rootfs
mount -t overlay overlay -o "lowerdir=$seed,upperdir=$case/upper,workdir=$case/work" "$root"
mkdir -p "$root"/{repo,runtime,evidence}
mount --bind "$repo" "$root/repo"
mount -o remount,bind,ro "$root/repo"
mount --bind "$runtime" "$root/runtime"
mount -o remount,bind,ro "$root/runtime"
mount --bind "$case" "$root/evidence"
mount -t tmpfs -o mode=1777,size=384m tmpfs "$root/tmp"
mount -t proc proc "$root/proc"
ip link set lo up
mkdir -p "$root/opt/luminor/sbc/lib" "$root/opt/luminor-rc1" "$root/usr/lib/luminor/sbc/opensips"
ln -s /repo/engines/opensips "$root/opt/luminor/sbc/lib/opensips"
ln -s /runtime/bin/opensips "$root/usr/lib/luminor/sbc/opensips/opensips"
ln -s /runtime/modules "$root/usr/lib/luminor/sbc/opensips/modules"
tr -d '\r' < "$repo/installer/opensips-runtime.sh" > "$root/usr/lib/luminor/sbc/opensips-runtime.sh"
chmod 0755 "$root/usr/lib/luminor/sbc/opensips-runtime.sh"
chroot "$root" /bin/bash -ec 'cd /usr/lib/luminor/sbc/opensips; sha256sum -- opensips modules/tm.so modules/b2b_entities.so modules/b2b_logic.so modules/rtp_relay.so modules/rtpengine.so' \
    > "$root/usr/lib/luminor/sbc/opensips-runtime-v1.sha256"
cp "$root/usr/lib/luminor/sbc/opensips-runtime-v1.sha256" "$root/usr/lib/luminor/sbc/opensips/runtime-sha256.txt"
chroot "$root" /bin/bash /repo/research/performance-lab-v3/candidate/verify-rc1-admin-queue.sh
GUEST
