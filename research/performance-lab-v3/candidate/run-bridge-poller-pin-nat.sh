#!/usr/bin/env bash
# Reuse P2 NAT with the pinning code from the experimental checkout.
set -euo pipefail
umask 077
[[ $# == 5 && $EUID == 0 ]]
here=$(cd -- "$(dirname -- "$0")" && pwd)
export LUMINOR_NAT_REPO
LUMINOR_NAT_REPO=$(realpath -e -- "$1")
export LUMINOR_NAT_RUNTIME
LUMINOR_NAT_RUNTIME=$(realpath -e -- "$2")
sipp=$(realpath -e -- "$3")
nft_root=$(realpath -e -- "$4")
destination=$(realpath -e -- "$5")
[[ $destination == /mnt/e/Luminor-SBC-evidence ]]
[[ -x $sipp && -x $nft_root/usr/sbin/nft ]]
export LUMINOR_NAT_HELPER=$here/bridge-poller-pin-nat-peer.py
gen=$LUMINOR_NAT_REPO/benchmarks/capacity-cps10/generator
export PYTHONPATH=$gen
exec 9<>/dev/shm/luminor-native-profile-f.lock
flock -n 9
if pgrep -x 'qemu-system-x86|sipp|rtpengine|opensips' >/dev/null; then
    echo 'Bancada WSL ocupada.' >&2
    exit 2
fi
out=$(mktemp -d "$destination/bridge-pinned-nat.XXXXXXXX")
printf 'Evidência %s\n' "$out"
export LUMINOR_NAT_WRAPPERS
LUMINOR_NAT_WRAPPERS=$(mktemp -d /var/tmp/luminor-bridge-nat.XXXXXXXX)
wrap() {
    local name=$1 program=$2 libraries=$3
    printf '#!/usr/bin/env bash\nexport LD_LIBRARY_PATH=%q\nexec %q "$@"\n' "$libraries" "$program"         > "$LUMINOR_NAT_WRAPPERS/$name"
    chmod 0700 "$LUMINOR_NAT_WRAPPERS/$name"
}
for tool in opensips rtpengine; do
    wrap "$tool" "$LUMINOR_NAT_RUNTIME/bin/$tool" "$LUMINOR_NAT_RUNTIME/lib:$LUMINOR_NAT_RUNTIME/modules"
done
wrap sipp "$sipp" "$LUMINOR_NAT_RUNTIME/lib"
wrap nft "$nft_root/usr/sbin/nft" "$nft_root/usr/lib/x86_64-linux-gnu"
export PATH=$LUMINOR_NAT_WRAPPERS:$PATH
export LUMINOR_LAB_MODULE_DIR=$LUMINOR_NAT_RUNTIME/modules LUMINOR_LAB_EXPECT_MEDIA_MODE=USERSPACE
export LUMINOR_LAB_NFT=$LUMINOR_NAT_WRAPPERS/nft
"$LUMINOR_LAB_NFT" --version
unshare --net "$LUMINOR_LAB_NFT" list tables >/dev/null

python3 -B - "$LUMINOR_NAT_REPO/lab/run-p2-nat-isolated.sh" "$out/nat-fixture.sh" <<'PY'
from pathlib import Path
import sys

source, target = map(Path, sys.argv[1:])
lines = source.read_text()
changes = {
    'repo=$(cd -- "$(dirname -- "$0")/.." && pwd)': 'repo=$LUMINOR_NAT_REPO',
    'python3 -u "$repo/lab/run-p0-sbc.py"': 'python3 -u "$LUMINOR_NAT_HELPER" "$repo"',
    'python3 "$repo/lab/rtpengine_ng.py" list > sessions-active.json': (
        'python3 "$repo/lab/rtpengine_ng.py" list > sessions-active.json\n'
        'python3 -B "$LUMINOR_NAT_HELPER" --verify pollers-start.json active'
    ),
    'python3 "$repo/lab/rtpengine_ng.py" list > sessions-after.json': (
        'python3 "$repo/lab/rtpengine_ng.py" list > sessions-after.json\n'
        'python3 -B "$LUMINOR_NAT_HELPER" --verify pollers-start.json drained'
    ),
}
for previous, updated in changes.items():
    if lines.count(previous) != 1:
        raise ValueError("A versão do ponto de extensão da fixture P2 mudou")
    lines = lines.replace(previous, updated)
target.write_text(lines)
PY

sha256sum "$LUMINOR_NAT_REPO/lab/run-p2-nat-isolated.sh" "$out/nat-fixture.sh"     "$LUMINOR_NAT_HELPER" "$gen/experiment.py" "$sipp" "$LUMINOR_NAT_RUNTIME/bin/"{opensips,rtpengine}     "$nft_root/usr/sbin/nft" > "$out/inputs.sha256"
for cpus in 16,18 20,22; do
    printf 'NAT funcional, CPUs %s\n' "$cpus"
    trial=$out/cores-$cpus
    env LUMINOR_NAT_POLLER_CPUS="$cpus" bash "$out/nat-fixture.sh" "$trial" rtp
    (
        cd "$trial"
        sha256sum --check --strict SHA256SUMS
        cmp pollers-start.json pollers-active.json
        cmp pollers-start.json pollers-drained.json
        for capture in sbc client; do
            grep -Fx '0 packets dropped by kernel' "$capture-capture.log"
            tshark -nr "$capture.pcap" \
                -Y 'ip.addr == 192.168.56.30 && (ip.addr == 192.168.56.10 || ip.addr == 10.61.0.2)' \
                -T fields -e frame.number > "$capture-direct.txt"
            [[ ! -s $capture-direct.txt ]]
        done
    )
done
sha256sum --check --strict "$out/inputs.sha256"
