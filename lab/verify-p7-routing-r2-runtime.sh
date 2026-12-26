#!/usr/bin/env bash
# Exercise a real OpenSIPS launcher in a disposable, network-isolated container.
set -euo pipefail
umask 077
[[ ( $# == 2 || $# == 3 ) && $EUID == 0 && -f /.dockerenv && $(ip -o link show | cut -d: -f2 | xargs) == lo ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
[[ ! -e /opt/luminor/sbc/bin/luminor-cdr-spool ]]
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
package=$(realpath -e -- "$1")
work=$(mktemp -d /var/tmp/luminor-routing-r2-runtime.XXXXXXXX)
reader_pid=
mount --make-rprivate /
cleanup() {
    if [[ $reader_pid ]]; then kill "$reader_pid" 2>/dev/null || true; wait "$reader_pid" || true; fi
    if [[ -e $work/group ]]; then umount /etc/group 2>/dev/null || true; fi
    umount "$work/storage" /run/lock 2>/dev/null || true
    rm -rf -- "$work"
}
trap cleanup EXIT
chmod 0755 "$work"
mkdir "$work/storage"
mount -t tmpfs -o size=4m,mode=0755 tmpfs "$work/storage"
mount -t tmpfs -o size=4m,mode=0755 tmpfs /run/lock
dpkg-deb -x "$package" "$work/package"
if ! getent group luminor-sbc-evi >/dev/null; then
    cp /etc/group "$work/group"
    gid=59000
    while getent group "$gid" >/dev/null; do ((gid+=1)); done
    printf 'luminor-sbc-evi:x:%s:\n' "$gid" >>"$work/group"
    chmod 0644 "$work/group"
    mount --bind "$work/group" /etc/group
fi
ip link set lo up
ip address add 192.168.56.20/32 dev lo
for stream in cdr routing; do
    install -d -m 0750 -o opensips -g luminor-sbc-evi "$work/storage/$stream"
    install -m 0640 -o opensips -g luminor-sbc-evi /dev/null "$work/storage/$stream/events.log"
done
install -m 0640 -o root -g opensips /dev/null /run/lock/luminor-sbc-journal-writer.lock
export LUMINOR_PATCHED_MODULE_DIR="$work/package/usr/lib/luminor/sbc/opensips/modules"
export LUMINOR_MODULES_MANIFEST="$LUMINOR_PATCHED_MODULE_DIR/module-sha256.txt"
export LUMINOR_OBSERVABILITY_STORAGE="$work/storage"
export LUMINOR_OBSERVABILITY_WRITER_LOCK=/run/lock/luminor-sbc-journal-writer.lock
export LUMINOR_OBSERVABILITY_NODE=fixture-node
export LUMINOR_OBSERVABILITY_GENERATION=0123456789abcdef0123456789abcdef
export LUMINOR_OBSERVABILITY_CDR_SOCKET=/run/evi.sock
export LUMINOR_OBSERVABILITY_CDR_JOURNAL="$work/storage/cdr/events.log"
export LUMINOR_OBSERVABILITY_ROUTING_JOURNAL="$work/storage/routing/events.log"
runtime="$repo/installer/opensips-runtime.sh"
engine_dir="$work/package/usr/lib/luminor/sbc/opensips"
ng_identity=$(dpkg-deb -f "$package" X-Luminor-B2B-NG-Identity)
[[ ! $ng_identity || $ng_identity == v1 ]]
ng_flags=()
if [[ -f $engine_dir/runtime-sha256.txt || $ng_identity == v1 ]]; then
    [[ $# == 3 && ! -e /usr/lib/luminor/sbc/opensips ]]
    config_package=$(realpath -e -- "$3")
    [[ $(dpkg-deb -f "$config_package" X-Luminor-B2B-NG-Identity) == "$ng_identity" ]]
    dpkg-deb -x "$config_package" "$work/config-package"
    install -d -m0755 /usr/lib/luminor/sbc
    cp -a -- "$engine_dir" /usr/lib/luminor/sbc/opensips
    if [[ $ng_identity == v1 ]]; then
        runtime="$work/config-package/usr/lib/luminor/sbc/opensips-runtime.sh"
    fi
    install -m0755 "$runtime" "$work/opensips-runtime.sh"
    if [[ -f $engine_dir/runtime-sha256.txt ]]; then
        install -m0644 "$work/config-package/usr/lib/luminor/sbc/opensips-runtime-v1.sha256" "$work/opensips-runtime-v1.sha256"
    fi
    if [[ $ng_identity == v1 ]]; then
        install -m0644 "$work/config-package/usr/lib/luminor/sbc/b2b-ng-context-identity-v1.sha256" "$work/b2b-ng-context-identity-v1.sha256"
        install -m0644 "$work/config-package/usr/lib/luminor/sbc/retry-caller-id-v1.sha256" "$work/retry-caller-id-v1.sha256"
        export LUMINOR_B2B_NG_CONTEXT_IDENTITY=1
        ng_flags=(--ng-context-identity)
    fi
    runtime="$work/opensips-runtime.sh"
    export LUMINOR_PATCHED_MODULE_DIR=/usr/lib/luminor/sbc/opensips/modules
    export LUMINOR_MODULES_MANIFEST="$LUMINOR_PATCHED_MODULE_DIR/module-sha256.txt"
fi
python3 -B - "$repo" "$work" <<'PY'
import json
from pathlib import Path
import sys
repo, work = map(Path, sys.argv[1:])
profile = json.loads((repo / "engines/opensips/templates/p1-trunks.example.json").read_bytes())
profile["observability"] = {"level": "standard", "routing_journal_format": "r2", "routing_admission": True}
(work / "profile.json").write_text(json.dumps(profile), encoding="utf-8")
PY
python3 -B "$repo/engines/opensips/compile-trunks.py" "$work/profile.json" --out "$work/probe.cfg" "${ng_flags[@]}"
bash "$runtime" --check "$work/probe.cfg" >"$work/check.log" 2>&1
echo 'PASS r2 preflight without reader'

reject() {
    local config=$1 mode=$2 code=0
    if [[ $mode == --check ]]; then
        bash "$runtime" "$mode" "$config" >"$work/reject.log" 2>&1 || code=$?
    else
        bash "$runtime" "$mode" "$config" "$work/rejected.cfg" >"$work/reject.log" 2>&1 || code=$?
    fi
    [[ $code == 69 && ! -e $work/rejected.cfg ]] || { cat "$work/reject.log" >&2; return 1; }
}
reject "$work/probe.cfg" --prepare
reject "$work/probe.cfg" --start
sed '/^# luminor-requires: routing-provenance-v2$/d' "$work/probe.cfg" >"$work/unmarked.cfg"
reject "$work/unmarked.cfg" --check
sed 's/"r2|/"r1|/' "$work/probe.cfg" >"$work/wrong-version.cfg"
reject "$work/wrong-version.cfg" --check
sed 's/    subscribe_event("E_LUMINOR_ROUTING_ATTEMPT"/    subscribe_event( "E_LUMINOR_ROUTING_ATTEMPT"/' "$work/probe.cfg" >"$work/uncanonical.cfg"
reject "$work/uncanonical.cfg" --check
sed '/subscribe_event("E_LUMINOR_ROUTING_ADMISSION"/s|/routing/events.log|/routing/other.log|' \
    "$work/probe.cfg" >"$work/wrong-admission-path.cfg"
reject "$work/wrong-admission-path.cfg" --check
sed 's/|$var(trace_egress)|/|$var(trace_host)|/' "$work/probe.cfg" >"$work/wrong-fields.cfg"
reject "$work/wrong-fields.cfg" --check
echo 'PASS unmarked, invalid signature and unguarded-start controls'

if [[ $# -ge 2 ]]; then
    # Run the real reader against the same journal. PostgreSQL is absent in
    # this fixture, as journal capability is independent of database delivery.
    install -Dm0755 "$(realpath -e -- "$2")" /opt/luminor/sbc/bin/luminor-cdr-spool
    install -d -m0700 "$work/reader-state" "$work/reader-routing" "$work/reader-admission" "$work/reader-evi"
    [[ ! -e /run/luminor-cdr-metrics ]]
    install -d -m0700 /run/luminor-cdr-metrics
    printf 'host=%s/missing-db dbname=fixture user=postgres sslmode=disable\n' "$work" >"$work/reader.dsn"
    /opt/luminor/sbc/bin/luminor-cdr-spool --node fixture-node --state-dir "$work/reader-state" \
        --admission-socket "$work/reader-admission/events.sock" --evi-socket "$work/reader-evi/events.sock" \
        --evi-journal "$LUMINOR_OBSERVABILITY_CDR_JOURNAL" --routing-journal "$LUMINOR_OBSERVABILITY_ROUTING_JOURNAL" \
        --routing-state-dir "$work/reader-routing" --evi-uid "$(id -u opensips)" \
        --evi-gid "$(getent group luminor-sbc-evi | cut -d: -f3)" \
        --metrics-socket /run/luminor-cdr-metrics/metrics.sock --db-url-file "$work/reader.dsn" >"$work/reader.log" 2>&1 &
    reader_pid=$!
    for _ in {1..50}; do
        if /opt/luminor/sbc/bin/luminor-cdr-spool verify-active-routing-r2 "$LUMINOR_OBSERVABILITY_ROUTING_JOURNAL" 2>/dev/null; then break; fi
        sleep .1
    done
    /opt/luminor/sbc/bin/luminor-cdr-spool verify-active-routing-r2 "$LUMINOR_OBSERVABILITY_ROUTING_JOURNAL" || { cat "$work/reader.log" >&2; exit 1; }
    code=0
    timeout 8 bash "$runtime" --activate "$work/probe.cfg" "$work/runtime-capable.cfg" >"$work/capable.log" 2>&1 || code=$?
    [[ $code == 124 ]]
    grep -Fxq "    subscribe_event(\"E_LUMINOR_ROUTING_ATTEMPT\", \"flatstore:$LUMINOR_OBSERVABILITY_ROUTING_JOURNAL\");" "$work/runtime-capable.cfg"
    grep -Fxq "    subscribe_event(\"E_LUMINOR_ROUTING_ADMISSION\", \"flatstore:$LUMINOR_OBSERVABILITY_ROUTING_JOURNAL\");" "$work/runtime-capable.cfg"
    ! grep -Fq 'r2 publication disabled' "$work/capable.log"
    kill "$reader_pid"
    wait "$reader_pid"
    reader_pid=
    rm -- /opt/luminor/sbc/bin/luminor-cdr-spool
    echo 'PASS guarded activation with real r2 reader'
fi

# A legacy reader's missing executable is a real capability failure. Neither
# this fixture nor the launcher substitutes a dummy capable reader.
for condition in absent-reader absent-lock wrong-path dirty-tail dirty-tail-media missing-mount; do
    source_cfg="$work/probe.cfg"
    case $condition in
        absent-lock) unset LUMINOR_OBSERVABILITY_WRITER_LOCK ;;
        wrong-path)
            export LUMINOR_OBSERVABILITY_WRITER_LOCK=/run/lock/luminor-sbc-journal-writer.lock
            source_cfg="$work/wrong-path.cfg"
            sed "s|flatstore:$work/storage/routing/events.log|flatstore:$work/other.log|" "$work/probe.cfg" >"$source_cfg"
            ;;
        dirty-tail) printf 'partial' >"$LUMINOR_OBSERVABILITY_ROUTING_JOURNAL" ;;
        dirty-tail-media)
            source_cfg="$work/probe-media.cfg"
            python3 -B "$repo/engines/opensips/compile-trunks.py" "$work/profile.json" --rc2-draft --media-observations --out "$source_cfg" "${ng_flags[@]}"
            grep -Fq 'subscribe_event("E_LUMINOR_MEDIA_OBSERVATION"' "$source_cfg"
            ;;
        missing-mount) umount "$work/storage" ;;
    esac
    runtime_cfg="$work/runtime-$condition.cfg"
    timeout 11 bash "$runtime" --activate "$source_cfg" "$runtime_cfg" >"$work/$condition.log" 2>&1 &
    service=$!
    listening=0
    for _ in {1..90}; do
        if ss -Hlun 'sport = :5060' | grep -Fq '192.168.56.20:5060'; then listening=1; break; fi
        if ! kill -0 "$service" 2>/dev/null; then break; fi
        sleep .1
    done
    code=0
    wait "$service" || code=$?
    if [[ $code != 124 || $listening != 1 || ! -s $runtime_cfg ]]; then cat "$work/$condition.log" >&2; exit 1; fi
    grep -Fq 'Routing provenance r2 journal or active reader unavailable; r2 publication disabled' "$work/$condition.log"
    if grep -Eq 'subscribe_event\("E_LUMINOR_ROUTING_(ATTEMPT|ADMISSION)"' "$runtime_cfg"; then
        echo "Routing journal subscription survived degraded activation: $condition" >&2
        exit 1
    fi
    if [[ $condition == dirty-tail-media ]]; then
        if grep -Fq 'subscribe_event("E_LUMINOR_MEDIA_OBSERVATION"' "$runtime_cfg"; then
            echo 'Media observation subscription survived an unusable journal' >&2
            exit 1
        fi
        [[ $(cat "$LUMINOR_OBSERVABILITY_ROUTING_JOURNAL") == partial ]]
    fi
    grep -Fq 'subscribe_event("E_LUMINOR_P7_CDR"' "$runtime_cfg"
    if [[ $condition != missing-mount ]]; then
        grep -Fxq "    subscribe_event(\"E_LUMINOR_CDR_JOURNAL\", \"flatstore:$LUMINOR_OBSERVABILITY_CDR_JOURNAL\");" "$runtime_cfg"
    fi
    printf 'PASS real OpenSIPS activation without r2 publication: %s\n' "$condition"
done
