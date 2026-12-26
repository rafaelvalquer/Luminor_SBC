#!/usr/bin/env bash
# Run under the lab suite lock on a disposable Debian host or guest.
set -euo pipefail
umask 022
unset PYTHONOPTIMIZE
if [[ ( $# != 4 && $# != 5 ) || $EUID != 0 ]]; then
    echo "Usage as root: $0 CONFIG_DEB VERIFY_PY ARCHIVE SHA256SUMS [NEW_KERNEL_EVIDENCE_DIR]" >&2
    exit 2
fi
package=$(realpath -- "$1")
verify=$(realpath -- "$2")
asset=$(realpath -- "$3")
sums=$(realpath -- "$4")
kernel_out=
if [[ $# == 5 ]]; then
    kernel_out=$(realpath -m -- "$5")
    test -w /proc/rtpengine/control
    test ! -e /proc/rtpengine/43
    test ! -e /proc/rtpengine/44
    mkdir -- "$kernel_out"
fi
ns=luminor-rc2-acceptance
name=luminor-sbc-media-rc2@
unit=/run/systemd/system/${name}.service
drop=${unit}.d
ref=${name}reference.service
opt=${name}optimized.service
for path in "$unit" "$drop" "/run/netns/$ns" "/run/systemd/system/$ref.d" "/run/systemd/system/$opt.d"; do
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
capture=
agent=
foreign_agent=
kernel_dropins=()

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
    if [[ $capture ]]; then
        kill -INT "$capture" 2>/dev/null
        wait "$capture"
    fi
    if [[ $agent ]]; then
        kill -TERM "$agent" 2>/dev/null
        wait "$agent" || result=1
    fi
    if [[ $foreign_agent ]]; then
        kill -TERM "$foreign_agent" 2>/dev/null
        wait "$foreign_agent" || result=1
    fi
    if (( unit_installed )); then
        if (( result )); then
            systemctl status "$ref" "$opt" --no-pager
            journalctl -b -u "$ref" -u "$opt" -n 45 --no-pager
        fi
        systemctl stop "$ref" "$opt" || result=1
        systemctl reset-failed "$ref" "$opt" 2>/dev/null || true
        rm -- "$unit"
        for flavor in "${kernel_dropins[@]}"; do
            rm -f -- "$flavor/acceptance-kernel.conf"
            rmdir -- "$flavor" || result=1
        done
        if (( drop_created )); then
            rm -- "$drop/acceptance.conf"
            rmdir -- "$drop"
        fi
        systemctl daemon-reload || result=1
    fi
    if (( ns_created )); then
        if pids=$(ip netns pids "$ns") && [[ -z $pids ]]; then
            ip netns del "$ns" || result=1
        else
            printf 'Namespace %s retained for diagnosis, processes: %s\n' "$ns" "$pids" >&2
            result=1
        fi
    fi
    if [[ $kernel_out ]]; then
        test ! -e /proc/rtpengine/43 && test ! -e /proc/rtpengine/44 || result=1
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
if [[ $kernel_out ]]; then
    for addr in 192.0.2.10 192.0.2.30; do
        ip -n "$ns" addr add "$addr/32" dev lo
    done
    binary=/usr/lib/luminor/sbc/rtpengine/rtpengine
    for spec in 43:reference:30000:30099 44:optimized:30100:30199; do
        IFS=: read -r id variant low high <<< "$spec"
        chain=luminor_rc2_$variant
        opts=(--config-file=none --table="$id" --nftables-chain="$chain"
              --nftables-base-chain=INPUT --nftables-family=ip)
        ip netns exec "$ns" "$binary" "${opts[@]}" --nftables-start
        ip netns exec "$ns" iptables-nft -D INPUT -p udp -j "$chain"
        ip netns exec "$ns" iptables-nft -A INPUT -p udp --dport "$low:$high" -j "$chain"
        ip netns exec "$ns" "$binary" "${opts[@]}" --nftables-status
        flavor=/run/systemd/system/${name}${variant}.service.d
        mkdir -- "$flavor"
        kernel_dropins+=("$flavor")
        cat > "$flavor/acceptance-kernel.conf" <<KERNEL
[Service]
Environment=LUMINOR_MEDIA_MODE=KERNEL LUMINOR_MEDIA_KERNEL_TABLE=$id LUMINOR_MEDIA_NFT_CHAIN=$chain
SupplementaryGroups=rtpengine
CapabilityBoundingSet=CAP_NET_ADMIN
AmbientCapabilities=CAP_NET_ADMIN
KERNEL
    done
    ip netns exec "$ns" nft -a list ruleset > "$kernel_out/rules-before.txt"
fi
systemd-analyze verify "$unit"
systemctl daemon-reload
systemctl start "$ref" "$opt"

start_agent() {
    ip netns exec "$ns" env "LUMINOR_SBC_HEALTH_STATE_DIR=${health_state:-}" \
        setpriv --reuid=65534 --regid=65534 --clear-groups --no-new-privs \
        "$1" --socket "$work/agent/control.sock" >> "$work/node-agent.log" 2>&1 &
    agent=$!
    for ((attempt=0; attempt<30; attempt++)); do
        if [[ -S $work/agent/control.sock ]]; then break; fi
        kill -0 "$agent"
        sleep 0.1
    done
    test -S "$work/agent/control.sock"
}
if [[ -n ${LUMINOR_LAB_RC2_AGENT:-} ]]; then
    install -m 0755 "$LUMINOR_LAB_RC2_AGENT" "$work/node-agent"
    install -d -m 0700 -o 65534 -g 65534 "$work/agent"
    if [[ -n ${LUMINOR_LAB_RC2_PREVIOUS_AGENT:-} ]]; then
        health_state=$work/agent/health
        install -d -m 0700 -o 65534 -g 65534 "$health_state"
        install -m 0755 "$LUMINOR_LAB_RC2_PREVIOUS_AGENT" "$work/node-agent-previous"
    fi
    start_agent "$work/node-agent"
fi

check() {
    local service=$1 pid uid invocation status
    systemctl is-active --quiet "$service"
    test "$(systemctl show -P DynamicUser "$service")" = yes
    test "$(systemctl show -P NoNewPrivileges "$service")" = yes
    pid=$(systemctl show -P MainPID "$service")
    test "$pid" -gt 1
    uid=$(awk '/^Uid:/ { print $3 }' "/proc/$pid/status")
    test "$uid" -gt 0
    test "$(stat -Lc %i "/proc/$pid/ns/net")" = "$(stat -Lc %i "/run/netns/$ns")"
    invocation=$(systemctl show -P InvocationID "$service")
    status=$(systemctl show -P StatusText "$service")
    python3 -E -B - "$service" "$pid" "$invocation" "$status" "$installed_lib" <<'PY'
import json
import os
from pathlib import Path
import sys

service, pid, invocation, status, lib = sys.argv[1:]
sys.path.insert(0, lib)
from rtpengine_rc2 import INSTANCES, effective_arguments, ng_socket_inode, start_ticks

variant = service.split("@", 1)[1].removesuffix(".service")
instance = INSTANCES[variant]
proc = Path("/proc") / pid
assert 0 < len(status.encode()) <= 512
evidence = json.loads(status)
assert evidence["instance"] == variant and evidence["pid"] == int(pid)
assert evidence["invocation_id"] == invocation and evidence["ng_port"] == instance.ng_port
assert evidence["port_min"] == instance.rtp_min and evidence["port_max"] == instance.rtp_min + 99
assert evidence["start_ticks"] == start_ticks(proc)
assert evidence["network_namespace"] == os.readlink(proc / "ns/net")
assert evidence["table"] == effective_arguments(proc, instance, None)[1]
assert ng_socket_inode(proc, instance.ng_port)
PY
    echo "$service MainPID=$pid UID=$uid"
    journalctl -b "_SYSTEMD_INVOCATION_ID=$invocation" --no-pager -o cat |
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

report_instances() {
    if [[ ! $agent ]]; then return; fi
    local socket=$1
    shift
    curl -fsS --unix-socket "$socket" 'http://localhost/v1/media/transcoding/instances' |
        python3 -c 'import json,sys
report = json.load(sys.stdin)
instances = report["instances"]
assert [x["engine"] for x in instances] == ["standard", "luminor_optimized"], report
assert [x["status"] for x in instances] == sys.argv[1:], report
assert all(x["startup_verified"] == (x["status"] == "ready") for x in instances), report
print(json.dumps(report))' "$@"
}

observe_history() {
    [[ -n ${health_state:-} ]] || return 0
    local label=$1
    shift
    for ((attempt=0; attempt<70; attempt++)); do
        if curl -fsS --max-time 1 --unix-socket "$work/agent/control.sock" \
            'http://localhost/v1/health/history' > "$work/$label.json" 2>/dev/null &&
            python3 - "$work/$label.json" "$@" 2>"$work/$label.retry" <<'PY'
import json
import sys
data = json.load(open(sys.argv[1]))
assert not data["stale"] and data["storage_available"]
if sys.argv[2] == "previous":
    assert "transcoding" not in data
    assert any(event["reason"] == "agent_resumed" for event in data["history"])
else:
    section = data["transcoding"]
    assert section["storage_available"]
    assert [(row["process"], row["functional"], row["reason"]) for row in section["components"]] == [
        tuple(value.split(":")) for value in sys.argv[2:]
    ]
PY
        then cat "$work/$label.json"; return; fi
        sleep .25
    done
    cat "$work/$label.retry" "$work/$label.json" "$work/node-agent.log" >&2
    return 1
}

stop_agent() {
    kill -TERM "$agent"
    wait "$agent"
    agent=
}

healthy=running:healthy:rc2_ready
stopped=stopped:unavailable:rc2_not_running
check "$ref"
check "$opt"
ref_pid=$(systemctl show -P MainPID "$ref")
opt_pid=$(systemctl show -P MainPID "$opt")
test "$(stat -c %u "/proc/$ref_pid")" != "$(stat -c %u "/proc/$opt_pid")"
ng 22230
ng 22231
report_instances "$work/agent/control.sock" ready ready
observe_history first-ready "$healthy" "$healthy"
if [[ $agent ]]; then
    setpriv --reuid=65534 --regid=65534 --clear-groups --no-new-privs \
        "$work/node-agent" --socket "$work/agent/foreign.sock" > "$work/foreign-agent.log" 2>&1 &
    foreign_agent=$!
    for ((attempt=0; attempt<30; attempt++)); do
        if [[ -S $work/agent/foreign.sock ]]; then break; fi
        kill -0 "$foreign_agent"
        sleep 0.1
    done
    report_instances "$work/agent/foreign.sock" network_namespace_mismatch network_namespace_mismatch
    kill -TERM "$foreign_agent"
    wait "$foreign_agent"
    foreign_agent=
fi
if [[ $kernel_out ]]; then
    probe=$(realpath -e -- "$(dirname -- "$0")/verify-rc2-kernel-flows.py")
    ip netns exec "$ns" tcpdump -Z root -i lo -U -w "$kernel_out/dual-rtp.pcap" \
        'udp and (portrange 30000-30199)' > "$kernel_out/tcpdump.log" 2>&1 &
    capture=$!
    for ((attempt=0; attempt<30; attempt++)); do
        if grep -Fq 'listening on lo' "$kernel_out/tcpdump.log"; then break; fi
        kill -0 "$capture"
        sleep 0.1
    done
    grep -Fq 'listening on lo' "$kernel_out/tcpdump.log"
    ip netns exec "$ns" python3 -B "$probe" "$installed_lib" "$kernel_out" | tee "$kernel_out/streams.json"
    kill -INT "$capture"
    wait "$capture"
    capture=
    ip netns exec "$ns" nft -a list ruleset > "$kernel_out/rules-after.txt"
    diff -u <(sed -E 's/ packets [0-9]+ bytes [0-9]+/ packets N bytes N/g' "$kernel_out/rules-before.txt") \
        <(sed -E 's/ packets [0-9]+ bytes [0-9]+/ packets N bytes N/g' "$kernel_out/rules-after.txt")
fi
systemctl stop "$opt"
if ng 22231; then exit 1; else test "$?" -eq 3; fi
ng 22230
report_instances "$work/agent/control.sock" ready not_running
observe_history optimized-stopped "$healthy" "$stopped"
systemctl start "$opt"
check "$opt"
report_instances "$work/agent/control.sock" ready ready
observe_history before-rollback "$healthy" "$healthy"
if [[ -n ${health_state:-} ]]; then
    stop_agent
    sha256sum "$health_state/health-rc2-checkpoint.json" > "$work/rc2-before-rollback.sha256"
    start_agent "$work/node-agent-previous"
    observe_history rollback previous
    sha256sum -c "$work/rc2-before-rollback.sha256"
    stop_agent
    systemctl restart "$opt"
    start_agent "$work/node-agent"
    observe_history after-rollback "$healthy" "$healthy"
    python3 - "$work/first-ready.json" "$work/before-rollback.json" "$work/after-rollback.json" <<'PY'
import json
import sys
first, before, after = (json.load(open(path))["transcoding"] for path in sys.argv[1:])
assert after["history"][:len(before["history"])] == before["history"]
assert any(event["reason"] == "agent_resumed" for event in after["history"][len(before["history"]):])
restarts = [event for event in after["history"] if event["kind"] == "unit_restarted"]
assert len(restarts) == 2 and all(event["unit"].endswith("@optimized.service") for event in restarts)
assert first["components"][0]["invocation_id"] == after["components"][0]["invocation_id"]
assert len({item["components"][1]["invocation_id"] for item in (first, before, after)}) == 3
print("PASS: RC.2 history and both Optimized restarts survived agent rollback")
PY
fi
systemctl stop "$ref"
if ng 22230; then exit 1; else test "$?" -eq 3; fi
ng 22231
report_instances "$work/agent/control.sock" not_running ready
observe_history reference-stopped "$stopped" "$healthy"
echo 'PASS: two systemd instances with independent NG startup and stop'
