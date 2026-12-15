#!/usr/bin/env bash
# Run as root under the exclusive Lightsail queue.
set -euo pipefail
umask 077
[[ $# == 3 && $EUID == 0 && $(ps -p 1 -o comm=) == systemd ]]
binary=$(realpath -e -- "$1")
packages=$(realpath -e -- "$2")
out=$(realpath -m -- "$3")
mkdir -m 0700 -- "$out"
work=$(mktemp -d /var/lib/luminor-health-lab.XXXXXXXX)
ns=health-lab-${work##*.}
sip=$ns-sip.service
media=$ns-media.service
agent=$ns-agent.service
opened=
snapshot() {
    ip -j route show table main >"$out/$1.routes"
    ip -j link show >"$out/$1.links"
    ip netns list | sort >"$out/$1.netns"
    ss -H -lntu | sort >"$out/$1.listeners"
}
cleanup() {
    local code=$?
    set +e
    for unit in "$agent" "$sip" "$media"; do
        journalctl --no-pager -u "$unit" >"$out/$unit.log"
        if systemctl is-active --quiet "$unit"; then
            systemctl kill --signal=CONT "$unit"
            systemctl stop "$unit" || code=1
        fi
        systemctl reset-failed "$unit" 2>/dev/null
    done
    if [[ $opened ]]; then
        [[ -z $(ip netns pids "$ns") ]] || code=1
        ip netns del "$ns" || code=1
    fi
    rm -rf -- "$work"
    snapshot after
    for check in routes links netns listeners; do
        cmp "$out/before.$check" "$out/after.$check" || code=1
    done
    curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/ >"$out/alpha.status" || code=1
    exit "$code"
}
snapshot before
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
ip netns add "$ns"
opened=1
ip -n "$ns" link set lo up
[[ $(ip -n "$ns" -o link show | wc -l) == 1 && -z $(ip -n "$ns" route show default) &&
   -z $(ip -n "$ns" -6 route show default) ]]
chmod 0755 "$work"
[[ $(dpkg-query -W -f='${Version}' opensips) == 3.6.10-1 ]]
for package in opensips-http-modules_3.6.10-1_amd64.deb opensips-prometheus-module_3.6.10-1_amd64.deb \
    libmicrohttpd12t64_1.0.1-4_amd64.deb; do
    sha256sum "$packages/$package" >>"$out/packages.sha256"
    dpkg-deb -x "$packages/$package" "$work/exporter"
done
lib=$work/exporter/usr/lib/x86_64-linux-gnu
install -m0755 "$binary" "$work/agent"
install -m0755 /usr/bin/systemctl "$work/systemctl-real"
install -d -m0700 -o nobody -g nogroup "$work/agent-state" "$work/agent-run"
cat >"$work/systemctl-lab" <<EOF
#!/bin/bash
# The production binary still requests its fixed names. Only this service sees
# this adapter, and every reported property comes from the real lab unit.
[[ \$# == 5 && \$1 == show && \$2 == --no-pager && \$4 == -- ]] || exit 2
case \$5 in
  luminor-sbc-signaling.service) target=$sip ;;
  luminor-sbc-media.service) target=$media ;;
  *) exit 2 ;;
esac
exec "$work/systemctl-real" "\$1" "\$2" "\$3" "\$4" "\$target"
EOF
chmod 0755 "$work/systemctl-lab"
cat >"$work/opensips-base.cfg" <<'EOF'
mpath="/usr/lib/x86_64-linux-gnu/opensips/modules/"
socket=udp:127.0.0.1:5060
udp_workers=1
loadmodule "proto_udp.so"
loadmodule "signaling.so"
loadmodule "sl.so"
loadmodule "tm.so"
route { if ($rm == "OPTIONS") { send_reply(200, "OK"); } exit; }
EOF
cat >"$work/opensips-exporter.cfg" <<EOF
loadmodule "$lib/opensips/modules/httpd.so"
loadmodule "$lib/opensips/modules/prometheus.so"
modparam("httpd", "ip", "127.0.0.1")
modparam("httpd", "port", 18888)
modparam("httpd", "buf_size", 16384)
modparam("httpd", "conn_timeout", 2)
modparam("prometheus", "group_mode", 1)
modparam("prometheus", "statistics", "UAS_transactions UAC_transactions 2xx_transactions 3xx_transactions 4xx_transactions 5xx_transactions 6xx_transactions inuse_transactions received_replies local_replies")
EOF
sed -e '/^route /e cat '"$work/opensips-exporter.cfg" "$work/opensips-base.cfg" >"$work/opensips.cfg"
chmod 0644 "$work/"*.cfg
in_ns() { ip netns exec "$ns" "$@"; }
unit() {
    local name=$1
    shift
    systemd-run --quiet --collect --unit="$name" -p Type=exec \
        -p "NetworkNamespacePath=/run/netns/$ns" -p "WorkingDirectory=$work" -p TimeoutStopSec=5 "$@"
}
start_agent() {
    unit "$agent" -p User=nobody -p Group=nogroup -p NoNewPrivileges=yes \
        -p "BindReadOnlyPaths=$work/systemctl-lab:/usr/bin/systemctl" \
        -E "LUMINOR_SBC_HEALTH_STATE_DIR=$work/agent-state" -E "LUMINOR_SBC_SIP_METRICS=$1" \
        -E "LUMINOR_SBC_HEALTH_NODE=health-fixture" \
        "$work/agent" --socket "$work/agent-run/node.sock"
}
start_sip() {
    in_ns env "LD_LIBRARY_PATH=$lib" /usr/sbin/opensips -C -f "$1" >"$out/${1##*/}.check.log" 2>&1
    unit "$sip" -E "LD_LIBRARY_PATH=$lib" /usr/sbin/opensips -F -P "$work/opensips.pid" -f "$1"
}
start_media() {
    unit "$media" /usr/bin/rtpengine --config-file=none --foreground --log-stderr --table=-1 \
        --pidfile="$work/rtpengine.pid" --interface=127.0.0.1 --listen-ng=127.0.0.1:2223 \
        --port-min=20000 --port-max=20199
}
observe() {
    local name=$1
    shift
    for _ in {1..130}; do
        if curl -fsS --max-time 1 --unix-socket "$work/agent-run/node.sock" \
            http://localhost/v1/health/history >"$out/$name.json" 2>/dev/null &&
            python3 - "$out/$name.json" "$@" <<'PY'
import json
import sys
data = json.load(open(sys.argv[1]))
assert not data["stale"] and data["storage_available"]
expected = [arg.split(":") for arg in sys.argv[2:]]
assert len(data["components"]) == len(expected)
for item, wanted in zip(data["components"], expected, strict=True):
    policy = item.get("assessment") or {}
    actual = [item["process"], item["functional"], item["reason"], policy.get("state"), policy.get("phase")]
    assert actual[:len(wanted)] == wanted, actual
PY
        then return; fi 2>"$out/$name.retry"
        sleep .25
    done
    cat "$out/$name.retry"
    return 1
}
sip_ok=running:healthy:sip_metrics_ok
media_ok=running:healthy:ng_pong
stopped=stopped:unavailable:unit_not_running
start_sip "$work/opensips.cfg"
start_media
start_agent 0
observe opt-out running:unknown:functional_probe_unavailable "$media_ok"
systemctl stop "$agent"
start_agent 1
observe ready "$sip_ok" "$media_ok"
systemctl kill --signal=STOP "$media"
observe silent-ng "$sip_ok" running:unavailable:ng_probe_failed:degraded:transient
observe sustained-ng "$sip_ok" running:unavailable:ng_probe_failed:unavailable:sustained
systemctl kill --signal=CONT "$media"
observe resumed-ng "$sip_ok" "$media_ok:unavailable:recovering"
observe recovered-ng "$sip_ok" "$media_ok:healthy:confirmed"
systemctl stop "$media"
observe media-stopped "$sip_ok" "$stopped:unavailable:critical_stop"
systemctl stop "$agent"
start_agent 1
observe agent-restarted-with-incident "$sip_ok" "$stopped:unavailable:critical_stop"
start_media
observe media-restarted "$sip_ok" "$media_ok"
systemctl stop "$sip"
observe sip-stopped "$stopped" "$media_ok"
start_sip "$work/opensips-base.cfg"
observe sip-without-exporter running:unknown:sip_metrics_probe_failed:degraded:transient "$media_ok"
observe sip-exporter-sustained running:unknown:sip_metrics_probe_failed:degraded:sustained "$media_ok"
in_ns python3 - "$out/options.status" <<'PY'
import socket
import sys
from pathlib import Path
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.settimeout(2)
    request = (
        "OPTIONS sip:127.0.0.1 SIP/2.0\r\n"
        f"Via: SIP/2.0/UDP 127.0.0.1:{port};branch=z9hG4bK-health;rport\r\n"
        "Max-Forwards: 10\r\nFrom: <sip:probe@127.0.0.1>;tag=health\r\n"
        "To: <sip:127.0.0.1>\r\nCall-ID: health-probe@loopback\r\n"
        "CSeq: 1 OPTIONS\r\nContent-Length: 0\r\n\r\n"
    )
    sock.sendto(request.encode(), ("127.0.0.1", 5060))
    status = sock.recv(2048).splitlines()[0]
assert status == b"SIP/2.0 200 OK", status
Path(sys.argv[1]).write_bytes(status + b"\n")
PY
systemctl stop "$sip"
start_sip "$work/opensips.cfg"
observe recovered "$sip_ok:healthy:confirmed" "$media_ok"
python3 - "$out/ready.json" "$out/recovered.json" <<'PY'
import json
import sys
before, after = (json.load(open(path)) for path in sys.argv[1:])
for old, new in zip(before["components"], after["components"], strict=True):
    assert old["invocation_id"] != new["invocation_id"]
    assert any(event["kind"] == "unit_restarted" and event["unit"] == new["unit"]
               for event in after["history"])
PY
python3 - "$out" <<'PY'
import json
import sys
from pathlib import Path
root = Path(sys.argv[1])
def operations(name):
    data = json.loads((root / (name + ".json")).read_text())["operations"]
    assert data["node"] == "health-fixture" and data["storage_available"], data
    return data
def active(data, fragment):
    return next(row for row in data["incidents"] if fragment in row["unit"] and row["status"] == "open")
def by_id(data, incident):
    return next(row for row in data["incidents"] if row["id"] == incident["id"])
def coverage(data):
    return next(row for row in data["availability"] if row["unit"] == "luminor-sbc-media.service")
assert operations("silent-ng")["incidents"] == []
first = active(operations("sustained-ng"), "-media.")
assert first["severity"] == "critical" and first["reason"] == "ng_probe_failed"
assert by_id(operations("resumed-ng"), first)["status"] == "open"
resolved = by_id(operations("recovered-ng"), first)
assert resolved["status"] == "resolved" and resolved["latest_evidence"] == "ng_pong"
stopped = active(operations("media-stopped"), "-media.")
restarted = operations("agent-restarted-with-incident")
assert active(restarted, "-media.")["id"] == stopped["id"] != first["id"]
assert by_id(restarted, first) == resolved
assert coverage(restarted)["unknown_ms"] > coverage(operations("media-stopped"))["unknown_ms"]
assert coverage(restarted)["unavailable_ms"] == coverage(operations("media-stopped"))["unavailable_ms"]
final = operations("recovered")
assert all(row["status"] == "resolved" for row in final["incidents"]), final
assert all(coverage(final)[bucket] > 0 for bucket in ("available_ms", "unavailable_ms", "unknown_ms"))
PY
sha256sum "$binary" "$out/"*.json "$out/options.status" >"$out/SHA256SUMS"
printf '%s\n' 'PASS: incidents preserved across agent restart, with observed coverage and real engine recovery'
