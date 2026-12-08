#!/usr/bin/env bash
# Run under the lab suite lock on a disposable Debian host or guest.
set -euo pipefail
umask 022
if [[ $# != 4 || $EUID != 0 ]]; then
    echo "Usage as root: $0 CONFIG_DEB VERIFY_PY ARCHIVE SHA256SUMS" >&2
    exit 2
fi
package=$(realpath -- "$1")
verify=$(realpath -- "$2")
asset=$(realpath -- "$3")
sums=$(realpath -- "$4")
ns=luminor-rc2-acceptance
name=luminor-sbc-media-rc2@
unit=/run/systemd/system/${name}.service
drop=${unit}.d
ref=${name}reference.service
opt=${name}optimized.service
for path in "$unit" "$drop" "/run/netns/$ns"; do
    if [[ -e "$path" || -L "$path" ]]; then
        echo "Acceptance resource already exists: $path" >&2
        exit 1
    fi
done
for service in "$ref" "$opt"; do
    test "$(systemctl show -P LoadState "$service")" = not-found
done
work=$(mktemp -d /var/opt/luminor-rc2.XXXXXX)
chmod 0755 "$work"
unit_installed=0
ns_created=0
drop_created=0

snapshot() {
    ip -brief address show
    ip route show table main
    ip -6 route show table main | sed -E 's/ expires [0-9]+sec//g'
    ss -H -lntu | awk '{ print $1, $5 }' | sort
    nft -s list ruleset
}

cleanup() {
    local result=$?
    trap - EXIT
    set +e
    if (( unit_installed )); then
        if (( result )); then
            systemctl status "$ref" "$opt" --no-pager
            journalctl -b -u "$ref" -u "$opt" -n 45 --no-pager
        fi
        systemctl stop "$ref" "$opt" || result=1
        systemctl reset-failed "$ref" "$opt" 2>/dev/null || true
        rm -- "$unit"
        if (( drop_created )); then
            rm -- "$drop/acceptance.conf"
            rmdir -- "$drop"
        fi
        systemctl daemon-reload || result=1
    fi
    if (( ns_created )); then
        test -z "$(ip netns pids "$ns")" || result=1
        ip netns del "$ns" || result=1
    fi
    snapshot > "$work/after" || result=1
    diff -u "$work/before" "$work/after" || result=1
    rm -rf -- "$work"
    if (( result == 0 )); then
        echo 'PASS: namespaces, host routes, interfaces, listening sockets and firewall restored'
    fi
    exit "$result"
}

snapshot > "$work/before"
trap cleanup EXIT
trap 'exit 1' INT TERM
mkdir "$work/opt" "$work/config"
dpkg-deb -x "$package" "$work/pkg"
installed_lib="$work/pkg/usr/lib/luminor/sbc"
if [[ -d /usr/lib/luminor/sbc/rtpengine ]]; then
    cp -a /usr/lib/luminor/sbc/rtpengine "$installed_lib/"
fi
cp "$work/pkg/usr/share/luminor/sbc/examples"/rtpengine-rc2-*.conf "$work/config/"
unshare --mount --propagation private bash -euc '
    mount --bind "$1" /opt
    python3 -B "$2" --install "$3" "$4"
' install "$work/opt" "$verify" "$asset" "$sums"

ip netns add "$ns"
ns_created=1
ip -n "$ns" link set lo up
test -z "$(ip -n "$ns" route show default)"
test -z "$(ip -n "$ns" -6 route show default)"
install -m 0644 "$work/pkg/usr/lib/systemd/system/${name}.service" "$unit"
unit_installed=1
mkdir "$drop"
drop_created=1
cat > "$drop/acceptance.conf" <<EOF
[Unit]
ConditionPathExists=
[Service]
BindReadOnlyPaths=$installed_lib:/usr/lib/luminor/sbc
BindReadOnlyPaths=$work/config:/etc/luminor/sbc
BindReadOnlyPaths=$work/opt:/opt
NetworkNamespacePath=/run/netns/$ns
MemoryMax=225M
EOF
systemd-analyze verify "$unit"
systemctl daemon-reload
systemctl start "$ref" "$opt"

check() {
    local service=$1 pid uid
    systemctl is-active --quiet "$service"
    test "$(systemctl show -P DynamicUser "$service")" = yes
    test "$(systemctl show -P NoNewPrivileges "$service")" = yes
    pid=$(systemctl show -P MainPID "$service")
    test "$pid" -gt 1
    uid=$(awk '/^Uid:/ { print $3 }' "/proc/$pid/status")
    test "$uid" -gt 0
    test "$(stat -Lc %i "/proc/$pid/ns/net")" = "$(stat -Lc %i "/run/netns/$ns")"
    echo "$service MainPID=$pid UID=$uid"
    journalctl -b "_SYSTEMD_INVOCATION_ID=$(systemctl show -P InvocationID "$service")" --no-pager -o cat |
        grep -F '"sha256":'
}

ng() {
    ip netns exec "$ns" python3 -B - "$installed_lib" "$1" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from rtpengine_ng import exchange
try:
    response = exchange({"command": "ping"}, port=int(sys.argv[2]))
except ConnectionRefusedError:
    raise SystemExit(3)
if response.get("result") != "pong":
    raise SystemExit(4)
PY
}

check "$ref"
check "$opt"
ref_pid=$(systemctl show -P MainPID "$ref")
opt_pid=$(systemctl show -P MainPID "$opt")
test "$(stat -c %u "/proc/$ref_pid")" != "$(stat -c %u "/proc/$opt_pid")"
ng 22230
ng 22231
systemctl stop "$opt"
if ng 22231; then exit 1; else test "$?" -eq 3; fi
ng 22230
systemctl start "$opt"
check "$opt"
systemctl stop "$ref"
if ng 22230; then exit 1; else test "$?" -eq 3; fi
ng 22231
echo 'PASS: two systemd instances with independent NG startup and stop'
