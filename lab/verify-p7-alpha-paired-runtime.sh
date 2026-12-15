#!/usr/bin/env bash
# Install, roll back and update the real Alpha console beside isolated paired engines.
set -Eeuo pipefail
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
umask 077

if (($# != 2 || EUID != 0)) ||
    [[ $(systemd-detect-virt --vm) != qemu || $(ps -p 1 -o comm=) != systemd ||
       $(ip -o link show | wc -l) != 1 || -n $(ip route show table all default) ||
       -n $(ip -6 route show table all default) ]]; then
    echo 'Usage on a disposable Debian QEMU guest without a network card: verify-p7-alpha-paired-runtime.sh INPUT_DIR NEW_EVIDENCE_DIR' >&2
    exit 2
fi
[[ $(. /etc/os-release; printf '%s:%s' "$ID" "$VERSION_ID") == debian:13 ]]
[[ $(dpkg --print-architecture) == amd64 && $(dpkg-query -W -f='${Version}' opensips) == 3.6.10-1 ]]

inputs=$(realpath -e -- "$1")
out=$(realpath -m -- "$2")
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
config=/etc/luminor/sbc
root=/opt/luminor/sbc/alpha
runtime=/usr/lib/luminor/sbc/opensips-runtime.sh
core=/usr/lib/luminor/sbc/opensips/opensips
media=luminor-sbc-media.service
sip=luminor-sbc-signaling.service
agent=luminor-sbc-agent.service
api=luminor-sbc-api.service
cluster=postgresql@17-main.service
target=luminor-sbc-alpha.target
ns=luminor-alpha-paired
failure_dropin=/etc/systemd/system/$api.d/99-proof-failure.conf
credentials_dropin=/etc/systemd/system/$api.d/zz-proof-api-credentials.conf
credential_bridge=${LUMINOR_LAB_ALPHA_QEMU_CREDENTIAL_BRIDGE:-0}
[[ $credential_bridge == 0 || $credential_bridge == 1 ]]
baseline=$(<"$inputs/bundles/baseline/COMMIT")
update=$(<"$inputs/bundles/update/COMMIT")

[[ $baseline =~ ^[0-9a-f]{40}$ && $update =~ ^[0-9a-f]{40}$ && $baseline != "$update" ]]
[[ ! -e $root && ! -e $config && ! -e /run/netns/$ns ]]
for unit in "$sip" "$media" "$agent" "$api" "$target"; do
    [[ $(systemctl show "$unit" -p LoadState --value) == not-found &&
       ! -e /etc/systemd/system/$unit.d ]]
done
mkdir -- "$out"
cleanup() {
    journalctl -u "$sip" -u "$media" -u "$agent" -u "$api" -u "$cluster" --no-pager \
        > "$out/systemd.log" || true
    rm -f -- "$failure_dropin" "$credentials_dropin"
    systemctl stop "$target" "$api" "$agent" "$cluster" "$sip" "$media" || true
    if [[ -e /run/netns/$ns ]]; then ip netns del "$ns"; fi
}
trap cleanup EXIT
trap 'printf "FAIL: line %s\n" "$LINENO" >&2' ERR

(
    cd -- "$inputs/packages"
    cmp <(printf '%s\n' config.deb modules.deb rtpengine.deb | sort) \
        <(cut -c 67- SHA256SUMS | sort)
    sha256sum --check --strict SHA256SUMS
) > "$out/package-checksums.txt"
for phase in baseline update; do
    (
        cd -- "$inputs/bundles/$phase"
        sha256sum --check --strict --quiet SHA256SUMS
    )
    [[ -f $inputs/bundles/$phase/opensips/opensips-runtime.sh ]]
done

snapshot_network() {
    ip -o link show
    ip address show
    ip route show table all
    ip -6 route show table all
}
snapshot_engines() {
    systemctl show "$media" "$sip" -p MainPID -p ActiveState
    sha256sum "$config/"{opensips.cfg,rtpengine.conf} "$runtime" "$core"
}

snapshot_network > "$out/network-before.txt"
ip netns add "$ns"
ip -n "$ns" link set lo up
for address in 192.168.56.10 192.168.56.20 192.168.56.30; do ip -n "$ns" addr add "$address/32" dev lo; done
for unit in "$sip" "$media"; do
    dir=/etc/systemd/system/$unit.d
    mkdir -p "$dir"
    printf '[Service]\nNetworkNamespacePath=/run/netns/%s\nRestart=no\n' "$ns" > "$dir/proof.conf"
done
dpkg -i "$inputs/packages/"{rtpengine,modules,config}.deb > "$out/engine-install.log" 2>&1
[[ -z $(dpkg --audit) ]]
install -d -m 0755 "$config"
install -m 0644 /usr/share/luminor/sbc/examples/{opensips.cfg,rtpengine.conf} "$config/"
systemctl daemon-reload
systemctl start "$sip"
for _ in {1..60}; do
    sip_pid=$(systemctl show "$sip" -p MainPID --value)
    if ((sip_pid > 0)) && [[ $(readlink "/proc/$sip_pid/exe" 2>/dev/null) == "$core" ]] &&
        ip netns exec "$ns" ss -H -lun 'sport = :5060' | grep -q '192.168.56.20:5060'; then break; fi
    sleep .2
done
[[ "/proc/$sip_pid/exe" -ef $core ]]
systemctl is-active --quiet "$sip"
systemctl is-active --quiet "$media"
snapshot_engines > "$out/engines-before.txt"

install_alpha() {
    local phase=$1 log=$2 release=$baseline
    if [[ $phase == update ]]; then release=$update; fi
    bash "$repo/lab/install-alpha-console.sh" "$release" "$inputs/bundles/$phase" > "$out/$log-install.log" 2>&1
}

check_alpha() {
    local expected=$1 phase=$2 pid
    local release=$root/releases/$expected
    [[ $(readlink "$root/current") == "releases/$expected" ]]
    curl --fail --silent --retry 4 --retry-delay 1 --retry-connrefused --max-time 3 \
        --output /dev/null http://127.0.0.1:8080/
    for unit in "$target" "$api" "$agent" "$cluster"; do systemctl is-active --quiet "$unit"; done
    [[ $(ss -Hltn '( sport = :8080 )' | awk '{print $4}') == 127.0.0.1:8080 ]]
    [[ -z $(ss -Hltn '( sport = :5432 )') ]]
    pid=$(systemctl show "$agent" -p MainPID --value)
    [[ "/proc/$pid/exe" -ef "$release/bin/luminor-node-agent" ]]
    [[ $(stat -Lc '%d:%i' "$runtime") == "$(nsenter -t "$pid" -m -- stat -Lc '%d:%i' "$runtime")" ]]
    [[ $(stat -Lc '%d:%i' "$release/opensips/compile-trunks.py") == \
        "$(nsenter -t "$pid" -m -- stat -Lc '%d:%i' /opt/luminor/sbc/lib/opensips/compile-trunks.py)" ]]
    {
        printf 'release=%s\n' "$expected"
        printf 'launcher='
        nsenter -t "$pid" -m -- sha256sum "$runtime"
        printf 'engine='
        readlink "/proc/$sip_pid/exe"
    } > "$out/$phase-identities.txt"
    python3 -B "$repo/lab/verify-alpha-console.py" > "$out/$phase-api.log" 2>&1
    snapshot_engines | cmp "$out/engines-before.txt" -
    snapshot_network | cmp "$out/network-before.txt" -
}
revision_count() {
    runuser -u postgres -- psql -XAt -d luminor_alpha -c 'select count(*) from luminor.configuration_revisions'
}

if ((credential_bridge)); then
    # Some offline QEMU clones fail to mount systemd LoadCredential paths.
    # Deliver the same local files to the same API UID without changing the installer.
    install -d -m 0755 "/etc/systemd/system/$api.d"
    cat > "$credentials_dropin" <<'UNIT'
[Service]
LoadCredential=
RuntimeDirectory=luminor-alpha-proof-credentials
RuntimeDirectoryMode=0700
ExecStartPre=+/usr/bin/install -m 0600 -o luminor_alpha_api -g luminor_alpha_api /etc/luminor/sbc/alpha/db-url /run/luminor-alpha-proof-credentials/db-url
ExecStartPre=+/usr/bin/install -m 0600 -o luminor_alpha_api -g luminor_alpha_api /etc/luminor/sbc/alpha/totp-key /run/luminor-alpha-proof-credentials/totp-key
ExecStart=
ExecStart=/opt/luminor/sbc/alpha/current/bin/luminor-management-api --db-url-file /run/luminor-alpha-proof-credentials/db-url --totp-key-file /run/luminor-alpha-proof-credentials/totp-key --web-root /opt/luminor/sbc/alpha/current/web
UNIT
fi
printf 'qemu_api_credential_bridge=%s\n' "$credential_bridge" > "$out/credential-mode.txt"

install_alpha baseline baseline
check_alpha "$baseline" baseline
baseline_revision_count=$(revision_count)
[[ $baseline_revision_count -ge 1 ]]
credential_digest=$(sha256sum "$config/alpha/"{initial-admin-password,totp-key})

# The packaged API process can start only while the previous release is selected.
# This forces the installer failure after selecting the candidate in this guest.
printf '[Service]\nExecStartPre=/usr/bin/readlink %s\nExecStartPre=/usr/bin/test %s -ef %s\n' \
    "$root/current" "$root/current" "$root/releases/$baseline" > "$failure_dropin"
status=0
install_alpha update failed-upgrade || status=$?
((status != 0))
grep -Fq 'Verifique a compatibilidade do schema' "$out/failed-upgrade-install.log"
[[ -d $root/releases/$update ]]
journalctl -u "$api" --no-pager --output=cat > "$out/failed-upgrade-journal.txt"
grep -Fxq "releases/$update" "$out/failed-upgrade-journal.txt"
check_alpha "$baseline" automatic-rollback
[[ $(revision_count) == "$baseline_revision_count" ]]
[[ $(sha256sum "$config/alpha/"{initial-admin-password,totp-key}) == "$credential_digest" ]]
find /var/lib/luminor-sbc-alpha/backups -type f -name "*-$baseline.*" -size +0c -print \
    > "$out/backup-files.txt"
[[ -s $out/backup-files.txt ]]
rm -- "$failure_dropin"

install_alpha update successful-upgrade
check_alpha "$update" successful-upgrade
[[ $(revision_count) -gt "$baseline_revision_count" ]]
[[ $(sha256sum "$config/alpha/"{initial-admin-password,totp-key}) == "$credential_digest" ]]

ip netns exec "$ns" bash "$repo/lab/sipp/verify-published-call.sh" "$out/call" 192.168.56.20 \
    > "$out/sip.log" 2>&1
ip netns exec "$ns" python3 -B "$repo/lab/rtpengine_ng.py" list |
    tee "$out/remaining-sessions.json" | python3 -c 'import json,sys; assert json.load(sys.stdin)["calls"] == []'
snapshot_engines | cmp "$out/engines-before.txt" -
snapshot_network | cmp "$out/network-before.txt" -
printf '%s\n' 'P7 ALPHA PAIRED RUNTIME SYSTEMD PASS' | tee "$out/status.txt"
