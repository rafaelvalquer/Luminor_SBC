#!/usr/bin/env bash
# Validate the TLS package inventory in a disposable Debian container without a network.
set -euo pipefail
umask 077
export LC_ALL=C
[[ $# == 3 ]] || {
    echo 'Usage: verify-p4-tls-bundle-preflight.sh BASE_W2_BUNDLE TLS_W2_BUNDLE NEW_EVIDENCE_DIR' >&2
    exit 2
}
[[ $EUID == 0 && -f /.dockerenv && $(ls /sys/class/net) == lo ]]
mountpoint -q /proof-storage
base=$(realpath -e -- "$1")
tls=$(realpath -e -- "$2")
evidence=$(realpath -m -- "$3")
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
mkdir -- "$evidence"
work=$(mktemp -d /var/tmp/luminor-tls-preflight.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
ip addr add 192.168.56.20/32 dev lo
mkdir "$work/pki"
bash "$repo/lab/generate-tls-lab-pki.sh" "$work/pki" P4-Preflight-CA sbc >"$evidence/pki.log" 2>&1
python3 - "$work" "$repo/engines/opensips/templates/p1-trunks.example.json" <<'PY'
import json
import sys
from pathlib import Path

work, template = map(Path, sys.argv[1:])
profile = json.loads(template.read_text())
profile["observability"] = {"level": "standard", "sip_ladder_trunks": ["pbx"]}
(work / "udp.json").write_text(json.dumps(profile))
for trunk in profile["trunks"]:
    trunk["transport"] = "tcp"
(work / "tcp.json").write_text(json.dumps(profile))
for trunk in profile["trunks"]:
    trunk.update(transport="tls", port=5061)
pki = work / "pki"
profile["tls"] = {
    "certificate": str(pki / "sbc.pem"),
    "private_key": str(pki / "sbc-key.pem"),
    "ingress_ca": str(pki / "ca.pem"),
    "egress_ca": str(pki / "ca.pem"),
}
(work / "tls.json").write_text(json.dumps(profile))
PY
cat >"$work/rtpengine.conf" <<'CONF'
[rtpengine]
interface = 192.168.56.20
listen-ng = 127.0.0.1:2223
port-min = 20000
port-max = 20199
codec-direction-limits = 2,2,1,1
CONF

refresh_manifest() (
    cd "$1"
    (cd packages && sha256sum -- *.deb >SHA256SUMS)
    sha256sum -- packages/SHA256SUMS >"$work/package-entry"
    sed -i '/  packages\/SHA256SUMS$/d' SHA256SUMS
    cat "$work/package-entry" >>SHA256SUMS
)
cp -a "$tls" "$work/partial"
missing=("$work/partial/packages/"opensips-tlsmgm-module_*.deb)
[[ ${#missing[@]} == 1 && -f ${missing[0]} ]]
mv -- "${missing[0]}" "$work/tlsmgm.deb"
refresh_manifest "$work/partial"
mutate_package() {
    local name=$1 tree=$work/$1.package
    cp -a "$tls" "$work/$name"
    local deb=("$work/$name/packages/"opensips-tlsmgm-module_*.deb)
    [[ ${#deb[@]} == 1 && -f ${deb[0]} ]]
    dpkg-deb -R "${deb[0]}" "$tree"
    case "$name" in
        mismatch) sed -i 's/^Version: .*/Version: 3.6.0~fixture1/' "$tree/DEBIAN/control" ;;
        wrong-arch) sed -i -e 's/^Architecture: .*/Architecture: all/' -e '/^Multi-Arch:/d' "$tree/DEBIAN/control" ;;
        missing-module) mv -- "$tree/usr/lib/x86_64-linux-gnu/opensips/modules/tls_mgm.so" "$work/tls_mgm.so" ;;
    esac
    dpkg-deb --build "$tree" "${deb[0]}" >"$evidence/fixture-$name.log"
    refresh_manifest "$work/$name"
}
mutate_package mismatch
mutate_package wrong-arch
mutate_package missing-module

dpkg-query -W >"$evidence/packages.before"
run_case() {
    local name=$1 bundle=$2 profile=$3 expected=$4 message=$5 digest status=0
    digest=$(sha256sum "$bundle/SHA256SUMS")
    bash "$bundle/installer/install-v0.1.sh" --offline --validate-input \
        --release-dir "$bundle" --manifest-sha256 "${digest%% *}" \
        --profile "$work/$profile.json" --media "$work/rtpengine.conf" \
        --private-ip 192.168.56.20 --node fixture-node --observability-storage /proof-storage \
        --rtcp-w2-capture-id 271 --rtcp-w2-deferred >"$evidence/$name.log" 2>&1 || status=$?
    if [[ $status != "$expected" ]] || ! grep -Fq -- "$message" "$evidence/$name.log"; then
        cat "$evidence/$name.log" >&2
        return 1
    fi
    printf '%s\t%s\n' "$name" "$status"
}
run_case base-udp "$base" udp 0 'input verified'
run_case base-tcp "$base" tcp 0 'input verified'
run_case base-tls "$base" tls 1 'TLS profile requires the OpenSIPS TLS package set in the release'
run_case full-udp "$tls" udp 0 'input verified'
run_case full-tls "$tls" tls 0 'input verified'
run_case partial-tls "$work/partial" tls 1 'OpenSIPS TLS packages must be supplied as a complete set'
run_case mismatch-tls "$work/mismatch" tls 1 'must match the amd64 core version'
run_case wrong-arch-tls "$work/wrong-arch" tls 1 'must match the amd64 core version'
run_case missing-module-tls "$work/missing-module" tls 1 'lacks its runtime module'
dpkg-query -W >"$evidence/packages.after"
cmp -- "$evidence/packages.before" "$evidence/packages.after"
