#!/usr/bin/env bash
# Run in a disposable --network none container, with NET_ADMIN and NET_RAW.
set -euo pipefail
umask 077
[[ $# -le 1 && $EUID == 0 && -f /.dockerenv && $(ip -o link show | wc -l) == 1 ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
repo=$(cd "$(dirname "$0")/.." && pwd)
root=$(mktemp -d /dev/shm/luminor-ladder.XXXXXX)
runtime=${1:-}
scenario=${LUMINOR_LADDER_SCENARIO:-failover}
case $scenario in failover|bye-481|absent|reinvite|disabled) ;; *) exit 2 ;; esac
if [[ ${LUMINOR_LADDER_PASSIVE:-0} == 1 ]]; then
    [[ $scenario != absent ]]
    ss -Hlun 'sport = :9060' | grep -q '127.0.0.1:9060'
fi
sip_bin=$(command -v opensips)
media_bin=$(command -v rtpengine)
moddir="$root/modules"
mkdir "$moddir"
chmod 0755 "$moddir"
for f in /usr/lib/x86_64-linux-gnu/opensips/modules/*.so; do ln -s "$f" "$moddir/"; done
if [[ -n $runtime ]]; then
    for f in "$runtime"/modules/*.so; do ln -sfn "$f" "$moddir/"; done
    sip_bin="$runtime/bin/opensips"
    media_bin="$runtime/bin/rtpengine"
    export LD_LIBRARY_PATH="$runtime/lib"
fi
export PYTHONDONTWRITEBYTECODE=1
sip= media=
addresses=()
cleanup() {
    for pid in "$sip" "$media"; do
        if [[ -n $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
    for ip in "${addresses[@]}"; do ip addr del "$ip/32" dev lo || true; done
    rm -rf -- "$root"
}
trap cleanup EXIT
ip link set lo up
for ip in 192.168.56.{10,20,30,31}; do
    ip addr add "$ip/32" dev lo
    addresses+=("$ip")
done
python3 "$repo/lab/check-sip-ladder-native.py" profile "$repo" "$root/profile.json" "$scenario"
evi_socket=$root/evi.sock
if [[ ${LUMINOR_LADDER_EXTERNAL_CDR:-0} == 1 ]]; then
    evi_socket=/run/luminor-ladder-e2e/evi.sock
    [[ -S $evi_socket ]]
fi
declared=${LUMINOR_LADDER_DECLARED_PROFILE:-0}
provenance=${LUMINOR_LADDER_ROUTING_PROVENANCE:-0}
if [[ $provenance == 1 ]]; then
    [[ $declared == 0 && ( $scenario == failover || $scenario == reinvite ) ]]
fi
journal_copy=${LUMINOR_LADDER_JOURNAL_COPY_DIR:-}
if [[ -n $journal_copy ]]; then
    journal_copy=$(realpath -e -- "$journal_copy")
    [[ ( ( $declared == 1 && $scenario == failover ) || $provenance == 1 ) && -d $journal_copy && $journal_copy == /run/* ]]
fi
if [[ $declared == 1 ]]; then
    case $scenario in disabled|failover) ;; *) exit 2 ;; esac
    python3 - "$root/profile.json" "$scenario" <<'PY'
import json
from pathlib import Path
import sys

path = Path(sys.argv[1])
profile = json.loads(path.read_bytes())
profile["observability"] = ({"level": "essential"} if sys.argv[2] == "disabled" else
                            {"level": "standard", "sip_ladder_trunks": ["pbx"]})
path.write_text(json.dumps(profile), encoding="utf-8")
PY
    LUMINOR_OBSERVABILITY_NODE=fixture-node LUMINOR_OBSERVABILITY_GENERATION="$(openssl rand -hex 16)" \
        LUMINOR_OBSERVABILITY_CDR_SOCKET="$evi_socket" LUMINOR_OBSERVABILITY_CDR_JOURNAL="$root/journal" \
        LUMINOR_OBSERVABILITY_ROUTING_JOURNAL="$root/routing" \
        python3 "$repo/engines/opensips/compile-trunks.py" "$root/profile.json" --out "$root/sip.cfg"
else
    binding=()
    if [[ ${LUMINOR_MEDIA_ATTEMPT_BINDING:-0} == 1 ]]; then
        [[ $scenario == reinvite ]]
        binding=(--media-attempt-binding)
    fi
    ladder=()
    if [[ $scenario != disabled ]]; then ladder=(--sip-ladder-trunk pbx); fi
    routing=()
    if [[ $provenance == 1 ]]; then
        routing=(--routing-trace --routing-trace-journal "$root/routing" --routing-trace-provenance)
    fi
    python3 "$repo/engines/opensips/compile-trunks.py" "$root/profile.json" --out "$root/sip.cfg" \
        --cdr-node fixture-node --cdr-generation "$(openssl rand -hex 16)" "${ladder[@]}" \
        --cdr-socket "$evi_socket" --cdr-journal "$root/journal" "${binding[@]}" "${routing[@]}"
    if (( ${#binding[@]} )); then
        sed -i -e '1i log_level=3' \
            -e '/^loadmodule "rtp_relay.so"$/a modparam("rtp_relay", "test_media_attempt_log", 1)' "$root/sip.cfg"
    fi
fi
if [[ $provenance == 1 ]]; then
    guard_status=0
    bash "$repo/installer/opensips-runtime.sh" --check "$root/sip.cfg" >"$root/legacy-guard.log" 2>&1 || guard_status=$?
    [[ $guard_status == 69 ]]
    grep -Fq 'Unsupported Luminor OpenSIPS capability' "$root/legacy-guard.log"
    printf 'routing_provenance_legacy_launcher=REFUSED status=69\n'
    if [[ -n $journal_copy ]]; then
        install -m 0600 "$root/legacy-guard.log" "$journal_copy/"
    fi
fi
sed -i "1i mpath=\"$moddir/\"" "$root/sip.cfg"
chown opensips:opensips "$root" "$root/sip.cfg"
as_opensips=(setpriv --reuid=opensips --regid=opensips --clear-groups)
"${as_opensips[@]}" "$sip_bin" -C -f "$root/sip.cfg"
"$media_bin" --config-file=none --foreground --log-stderr --table=-1 --interface=192.168.56.20 \
    --listen-ng=127.0.0.1:2223 --port-min=20000 --port-max=20199 --delete-delay=0 >"$root/media.log" 2>&1 &
media=$!
python3 "$repo/lab/rtpengine_ng.py" --wait 8 ping >/dev/null
"${as_opensips[@]}" "$sip_bin" -F -f "$root/sip.cfg" >"$root/sip.log" 2>&1 &
sip=$!
for _ in {1..80}; do
    if ss -Hlun 'sport = :5060' | grep -q '192.168.56.20:5060'; then break; fi
    if ! kill -0 "$sip"; then tail -n 15 "$root/sip.log"; exit 1; fi
    sleep .1
done
ss -Hlun 'sport = :5060' | grep -q '192.168.56.20:5060'
if ! python3 "$repo/lab/check-sip-ladder-native.py" capture "$repo" "$root/journal" "$scenario"; then
    tail -n 30 "$root/sip.log" >&2
    tail -n 30 "$root/media.log" >&2
    exit 1
fi
python3 "$repo/lab/rtpengine_ng.py" list | python3 -c 'import json,sys; assert not json.load(sys.stdin)["calls"]'
if [[ ${LUMINOR_MEDIA_ATTEMPT_BINDING:-0} == 1 ]]; then
    [[ $(grep -c 'P7_MEDIA_BIND' "$root/sip.log") == 1 ]]
    grep -q 'P7_MEDIA_BIND .* attempt=1 ng_sha256=' "$root/sip.log"
    printf 'reinvite_media_bindings=1 initial_attempt_only=1 remaining_sessions=0\n'
fi
if [[ $declared == 1 ]]; then
    if [[ $scenario == disabled ]]; then
        [[ ! -e $root/routing ]]
        printf 'observability=essential routing_attempts=0\n'
    else
        awk -F\| '$1 != "r1" || ($5 == 1 && $NF != 0) || ($5 == 2 && $NF != 503) { exit 1 }
            { seen[$5]++ } END { if (NR != 2 || seen[1] != 1 || seen[2] != 1) exit 1 }' "$root/routing"
        if [[ -n $journal_copy ]]; then
            install -m 0600 "$root/journal" "$root/routing" "$journal_copy/"
        fi
        printf 'observability=standard routing_attempts=2\n'
    fi
fi
if [[ $provenance == 1 ]]; then
    profile_sha=$(sha256sum "$root/profile.json" | cut -d' ' -f1)
    attempts=1
    if [[ $scenario == failover ]]; then attempts=2; fi
    awk -F\| -v expected="$attempts" -v profile="$profile_sha" '
        NF != 18 || $1 != "r2" || $18 != profile || ($5 == 1 && ($16 != 0 || $17 != "operator_a")) ||
            ($5 == 2 && ($16 != 503 || $17 != "operator_b")) || $5 < 1 || $5 > expected { exit 1 }
        { seen[$5]++ }
        END { if (NR != expected || seen[1] != 1 || (expected == 2 && seen[2] != 1)) exit 1 }
    ' "$root/routing"
    if [[ -n $journal_copy ]]; then
        install -m 0600 "$root/journal" "$root/routing" "$journal_copy/"
        printf '%s\n' "$profile_sha" >"$journal_copy/profile.sha256"
    fi
    printf 'routing_provenance=r2 attempts=%s profile_sha256=%s\n' "$attempts" "$profile_sha"
fi
