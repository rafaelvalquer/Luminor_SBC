#!/usr/bin/env bash
# Reuse P2 NAT with the pinning code from the experimental checkout.
set -euo pipefail
umask 077
[[ ( $# == 5 || $# == 6 ) && $EUID == 0 ]]
mode=${6:-}
[[ -z $mode || $mode == --dual || $mode == --dual-rport || $mode == --sdes-nat ]]
export LUMINOR_NAT_DUAL=0 LUMINOR_NAT_RPORT=0
if [[ $mode == --dual || $mode == --dual-rport ]]; then LUMINOR_NAT_DUAL=1; fi
if [[ $mode == --dual-rport ]]; then LUMINOR_NAT_RPORT=1; fi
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
export PYTHONPATH=$gen:$LUMINOR_NAT_REPO/research/performance-lab-v3/multi-instance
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
if [[ $mode == --sdes-nat ]]; then
    /usr/bin/python3 -c 'import pylibsrtp'
    wrap python3 /usr/bin/python3 ""
    tls_modules=$(realpath -e -- "${LUMINOR_NAT_TLS_MODULES:?diretório com módulos TLS 3.6.10}")
    export LUMINOR_LAB_MODULE_DIR=$LUMINOR_NAT_WRAPPERS/modules
    mkdir -- "$LUMINOR_LAB_MODULE_DIR"
    cp -- "$LUMINOR_NAT_RUNTIME/modules/"*.so "$LUMINOR_LAB_MODULE_DIR/"
    for name in proto_tls tls_mgm tls_openssl; do
        [[ ! -e $LUMINOR_LAB_MODULE_DIR/$name.so ]]
        cp -- "$tls_modules/$name.so" "$LUMINOR_LAB_MODULE_DIR/"
    done
    sha256sum "$LUMINOR_LAB_MODULE_DIR/"{proto_tls,tls_mgm,tls_openssl}.so > "$out/tls-modules.sha256"
fi
"$LUMINOR_LAB_NFT" --version
unshare --net "$LUMINOR_LAB_NFT" list tables >/dev/null

python3 -B - "$LUMINOR_NAT_REPO/lab/run-p2-nat-isolated.sh" "$out/nat-fixture.sh" "$here/bridge-poller-pin-nat-dual-body.sh" <<'PY'
import os
from pathlib import Path
import sys

source, target, dual_body = map(Path, sys.argv[1:])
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
if os.environ["LUMINOR_NAT_DUAL"] == "1":
    prefix, separator, _ = lines.partition("render_options=()")
    if not separator:
        raise ValueError("A fixture P2 mudou o limite do provisionamento NAT")
    sip_port = 5060 if os.environ["LUMINOR_NAT_RPORT"] == "1" else 5064
    changes = {
        "gateway=192.168.56.10": "gateway=192.168.56.10\ngateway_b=192.168.56.11",
        '"${router_net[@]}" ip addr add "$gateway/24" dev nat-wan': (
            '"${router_net[@]}" ip addr add "$gateway/24" dev nat-wan\n'
            '"${router_net[@]}" ip addr add "$gateway_b/32" dev nat-wan'
        ),
        "udp dport { 5060, 20000-20199 }": "udp dport { 5060, 32000-36999 }",
        "udp sport 21010 snat to $gateway:41010": "udp sport 21010 snat to $gateway_b:41010",
        "        type nat hook postrouting priority srcnat; policy accept;": (
            "        type nat hook postrouting priority srcnat; policy accept;\n"
            f'        oifname "nat-wan" ip saddr $uac ip daddr $sbc udp sport 5064 snat to $gateway_b:{sip_port}'
        ),
    }
    for previous, updated in changes.items():
        if prefix.count(previous) != 1:
            raise ValueError("A versão do ponto de extensão NAT mudou")
        prefix = prefix.replace(previous, updated)
    lines = prefix + dual_body.read_text()
target.write_text(lines, newline="\n")
PY

sha256sum "$LUMINOR_NAT_REPO/lab/run-p2-nat-isolated.sh" "$out/nat-fixture.sh"     "$LUMINOR_NAT_HELPER" "$gen/experiment.py" "$sipp" "$LUMINOR_NAT_RUNTIME/bin/"{opensips,rtpengine}     "$nft_root/usr/sbin/nft" > "$out/inputs.sha256"
validate_wire() (
    cd "$1"
    sha256sum --check --strict SHA256SUMS
    for capture in sbc client; do
        grep -Fx '0 packets dropped by kernel' "$capture-capture.log"
        tshark -nr "$capture.pcap" \
            -Y '(ip.addr == 192.168.56.30 || ip.addr == 192.168.56.31) && (ip.addr == 192.168.56.10 || ip.addr == 192.168.56.11 || ip.addr == 10.61.0.2)' \
            -T fields -e frame.number > "$capture-direct.txt"
        [[ ! -s $capture-direct.txt ]]
    done
)
if [[ $LUMINOR_NAT_DUAL == 1 ]]; then
    sha256sum "$here/bridge-poller-pin-nat-dual-body.sh" >> "$out/inputs.sha256"
    trial=$out/dual
    bash "$out/nat-fixture.sh" "$trial" rtp
    validate_wire "$trial"
    for port in 22250 22251; do
        cmp "$trial/pollers-$port-start.json" "$trial/pollers-$port-active.json"
        cmp "$trial/pollers-$port-start.json" "$trial/pollers-$port-drained.json"
    done
elif [[ $mode == --sdes-nat ]]; then
    trial=$out/sdes-reverse-change
    env LUMINOR_NAT_POLLER_CPUS=16,18 LUMINOR_LAB_SDES_REINVITE=reverse-change \
        bash "$out/nat-fixture.sh" "$trial" sdes-both
    validate_wire "$trial"
    cmp "$trial/pollers-start.json" "$trial/pollers-active.json"
    cmp "$trial/pollers-start.json" "$trial/pollers-drained.json"
    sha256sum --check --strict "$out/tls-modules.sha256"
else
    for cpus in 16,18 20,22; do
        printf 'NAT funcional, CPUs %s\n' "$cpus"
        trial=$out/cores-$cpus
        env LUMINOR_NAT_POLLER_CPUS="$cpus" bash "$out/nat-fixture.sh" "$trial" rtp
        validate_wire "$trial"
        cmp "$trial/pollers-start.json" "$trial/pollers-active.json"
        cmp "$trial/pollers-start.json" "$trial/pollers-drained.json"
    done
fi
sha256sum --check --strict "$out/inputs.sha256"
