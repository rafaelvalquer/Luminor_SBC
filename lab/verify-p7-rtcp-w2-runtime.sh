#!/usr/bin/env bash
# Exercise the W2 signaling launcher using the packaged OpenSIPS modules.
set -euo pipefail
umask 077
[[ $# == 1 && $EUID == 0 && $(ip -o link show | cut -d: -f2 | xargs) == lo ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
if [[ ! -f /.dockerenv ]]; then
    [[ ! /proc/self/ns/net -ef /proc/1/ns/net && ! /proc/self/ns/mnt -ef /proc/1/ns/mnt ]]
fi
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
package=$(realpath -e -- "$1")
[[ $(dpkg-deb -f "$package" X-Luminor-RTCP-Windows) == w2 ]]
work=$(mktemp -d /var/tmp/luminor-w2-runtime.XXXXXXXX)
mount --make-rprivate /
cleanup() {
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
for stream in cdr routing rtcp-window; do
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
export LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL="$work/storage/rtcp-window/events.log"
python3 -B "$repo/lab/check-p7-media-concurrent-fixture.py" --profile "$work/profile.json"
python3 -B "$repo/engines/opensips/compile-trunks.py" "$work/profile.json" --media-observations --out "$work/probe.cfg"
runtime="$repo/installer/opensips-runtime.sh"
bash "$runtime" --check "$work/probe.cfg"
if LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL="$work/storage/../storage/rtcp-window/events.log" bash "$runtime" --check "$work/probe.cfg"; then exit 1; fi
cp "$work/probe.cfg" "$work/ambiguous.cfg"
printf '%s\n' 'modparam("rtp_relay", "media_rtcp_windows", 1)' >>"$work/ambiguous.cfg"
if bash "$runtime" --check "$work/ambiguous.cfg"; then exit 1; fi
cp "$work/probe.cfg" "$work/deferred.cfg"
sed -i '/^loadmodule "rtp_relay.so"$/a modparam("rtp_relay",\n    "codec_deferred_reoffers", 1)' "$work/deferred.cfg"
if bash "$runtime" --check "$work/deferred.cfg" >"$work/deferred.log" 2>&1; then exit 1; fi
grep -F 'RTCP W2 requires codec_deferred_reoffers to be disabled' "$work/deferred.log"
{
    printf '%s\n' '# luminor-requires: rc2-media-draft-v1'
    cat "$work/probe.cfg"
} >"$work/rc2.cfg"
if bash "$runtime" --check-w2-artifact "$work/rc2.cfg" >"$work/rc2.log" 2>&1; then exit 1; fi
grep -F 'RTCP W2 does not support RC.2 media drafts' "$work/rc2.log"
(
    flock --exclusive --nonblock 8
    code=0
    bash "$runtime" --activate "$work/probe.cfg" "$work/locked.cfg" || code=$?
    [[ $code == 69 && ! -e $work/locked.cfg ]]
) 8<"$LUMINOR_OBSERVABILITY_WRITER_LOCK"
printf '%s\n' 'PASS writer lock excludes runtime rendering during maintenance'
for condition in clean foreign partial missing; do
    case $condition in
        foreign) chown root "$LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL" ;;
        partial)
            chown opensips "$LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL"
            printf 'partial line' >"$LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL"
            ;;
        missing) umount "$work/storage" ;;
    esac
    runtime_cfg="$work/runtime-$condition.cfg"
    timeout 5 bash "$runtime" --activate "$work/probe.cfg" "$runtime_cfg" >"$work/$condition.log" 2>&1 &
    service=$!
    listening=0
    for _ in {1..30}; do
        if ss -Hlun 'sport = :5060' | grep -Fq '192.168.56.20:5060'; then
            listening=1
            break
        fi
        if ! kill -0 "$service" 2>/dev/null; then break; fi
        sleep .1
    done
    code=0
    wait "$service" || code=$?
    if [[ $code != 124 || $listening != 1 || ! -s $runtime_cfg ]]; then
        cat "$work/$condition.log" >&2
        exit 1
    fi
    if [[ $condition == clean ]]; then
        grep -Fx 'modparam("rtp_relay", "media_rtcp_windows", 2)' "$runtime_cfg"
        grep -Fx "    subscribe_event(\"E_LUMINOR_RTCP_WINDOW\", \"flatstore:$LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL\");" "$runtime_cfg"
    else
        if grep -Eq 'E_LUMINOR_RTCP_WINDOW|media_rtcp_windows' "$runtime_cfg"; then exit 1; fi
        grep -F 'window publication disabled' "$work/$condition.log"
    fi
    printf 'PASS real OpenSIPS activation: %s\n' "$condition"
done
