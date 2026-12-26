#!/bin/bash
# Observação diagnóstica do canal NG no contêiner isolado.
set -Eeuo pipefail
umask 077
out=${1:?informe a saída da observação}
shift
[[ $# -gt 0 && $(ip -o link show | awk -F': ' '{print $2}') == lo ]]
for family in -4 -6; do
    [[ -z $(ip "$family" route show table all default) ]]
done
mkdir -- "$out"
ss -V > "$out/ss.version"
readlink /proc/self/ns/net /proc/self/ns/pid > "$out/namespaces"
capture_user=()
if [[ -n ${LUMINOR_NG_TCPDUMP_USER:-} ]]; then
    capture_user=(-Z "$LUMINOR_NG_TCPDUMP_USER")
fi
tcpdump "${capture_user[@]}" -i lo -n -s 0 -B 4096 -U -c 50000 -w "$out/ng.pcap" 'udp port 2223' \
    > "$out/tcpdump.log" 2>&1 &
capture=$!
monitor=
cleanup() {
    if [[ -n $monitor ]]; then
        kill "$monitor" 2>/dev/null || true
        wait "$monitor" 2>/dev/null || true
    fi
    kill -INT "$capture" 2>/dev/null || true
    wait "$capture" 2>/dev/null || true
}
trap cleanup EXIT
for ((attempt=0; attempt<50; attempt++)); do
    kill -0 "$capture"
    if grep -q 'listening on lo' "$out/tcpdump.log"; then
        break
    fi
    sleep 0.1
done
grep -q 'listening on lo' "$out/tcpdump.log"
(
    while true; do
        read -r uptime _ < /proc/uptime
        printf '\nmonotonic_uptime=%s utc=%s\n' "$uptime" "$(date -u +%FT%T.%NZ)"
        sockets=$(ss -HuanmepO '( sport = :2223 or dport = :2223 )')
        printf '%s\n' "$sockets"
        while read -r pid; do
            stat_path=/proc/$pid/stat
            if stat_line=$(cat -- "$stat_path" 2>&1); then
                printf '%s\n' "$stat_line"
            elif [[ ! -d /proc/$pid ]]; then
                printf 'process_exit_during_sample pid=%s\n' "$pid"
            else
                printf '%s\n' "$stat_line" >&2
                exit 1
            fi
        done < <(printf '%s\n' "$sockets" | grep -oE 'pid=[0-9]+' | cut -d= -f2 | sort -nu)
        grep '^Udp:' /proc/net/snmp
        sleep 0.25
    done
) > "$out/socket-samples.log" 2> "$out/socket-samples.stderr" &
monitor=$!
status=0
"$@" || status=$?
kill -0 "$capture" && kill -0 "$monitor" || exit 1
cleanup
trap - EXIT
grep -q '^0 packets dropped by kernel$' "$out/tcpdump.log"
[[ ! -s $out/socket-samples.stderr ]]
(cd "$out" && sha256sum namespaces ss.version ng.pcap tcpdump.log socket-samples.log > manifest.sha256)
exit "$status"
