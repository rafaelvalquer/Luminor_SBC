#!/usr/bin/env bash
# Run the native exporter, real Node Agent and Management API in a disposable namespace.
set -euo pipefail
umask 077

sip_url=http://127.0.0.1:8080/api/v1/sip/metrics
media_url=http://127.0.0.1:8080/api/v1/media/metrics
auth_header() { printf 'header = "Authorization: Bearer %s"\n' "$(< "$CREDENTIALS_DIRECTORY/sip_metrics_token")"; }
http_status() { curl --max-time 3 -sS -o /dev/null -w '%{http_code}' "$@"; }

if [[ ${LUMINOR_SIP_METRICS_PROBE:-} == after-call ]]; then
    [[ $(http_status "$sip_url") == 401 ]]
    [[ $(http_status --config <(auth_header) "$media_url") == 401 ]]
    curl --max-time 3 -fsS http://127.0.0.1:18888/metrics -o "$LUMINOR_SIP_METRICS_OUT/sip-native.prom"
    curl --max-time 3 -fsS --config <(auth_header) "$sip_url" -o "$LUMINOR_SIP_METRICS_OUT/sip-api.prom"
    for metric in UAS UAC 2xx; do
        case "$metric" in
            UAS) series=uas_transactions_total ;;
            UAC) series=uac_transactions_total ;;
            2xx) series=transactions_2xx_total ;;
        esac
        expected=$(awk -v name="opensips_tm_${metric}_transactions" '$1 == name {print $2}' "$LUMINOR_SIP_METRICS_OUT/sip-native.prom")
        actual=$(awk -v name="luminor_sbc_sip_tm_$series" '$1 == name {print $2}' "$LUMINOR_SIP_METRICS_OUT/sip-api.prom")
        [[ $expected =~ ^[1-9][0-9]*$ && $actual == "$expected" ]]
    done
    printf 'PASS: API preserved native TM UAS, UAC and 2xx counters and rejected access outside SIP scrape\n'
    exit
fi

[[ $# == 4 ]] || {
    echo 'Usage: unshare --net lab/verify-sip-metrics-api.sh NODE_AGENT MANAGEMENT_API OPENSIPS_MODULES NEW_OUTPUT_DIR' >&2
    exit 2
}
if [[ ! -f /.dockerenv ]]; then [[ ! /proc/self/ns/net -ef /proc/1/ns/net ]]; fi
[[ $(ip -o link show | wc -l) == 1 && -z $(ip route show default) && -z $(ip -6 route show default) ]]
agent_bin=$(realpath -e -- "$1")
api_bin=$(realpath -e -- "$2")
modules=$(realpath -e -- "$3")
out=$(realpath -m -- "$4")
[[ -x $agent_bin && -x $api_bin ]]
mkdir -m 0700 -- "$out"
ip link set lo up
work=$(mktemp -d /tmp/luminor-sip-api.XXXXXXXX)
export CREDENTIALS_DIRECTORY="$work"
agent= api= prometheus=
cleanup() {
    local status=$?
    if [[ $prometheus ]]; then kill -TERM "$prometheus" 2>/dev/null || :; wait "$prometheus" || status=1; fi
    if [[ $api ]]; then kill -TERM "$api" 2>/dev/null || :; wait "$api" || status=1; fi
    if [[ $agent ]]; then kill -TERM "$agent" 2>/dev/null || :; wait "$agent" || status=1; fi
    rm -f -- "$work/sip_metrics_token" "$work/totp-key" "$work/api-db" "$work/agent.sock"
    [[ $work == /tmp/luminor-sip-api.* ]] && rm -rf -- "$work" || status=1
    exit "$status"
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
{ printf 'luminor-sip-metrics-'; openssl rand -hex 32; } > "$work/sip_metrics_token"
openssl rand -hex 32 > "$work/totp-key"
# The service credential needs no user session or PostgreSQL connection.
printf 'host=%s/unavailable dbname=lab user=lab sslmode=disable\n' "$work" > "$work/api-db"
LUMINOR_SBC_SIP_METRICS=1 "$agent_bin" --socket "$work/agent.sock" > "$out/agent.log" 2>&1 &
agent=$!
"$api_bin" --db-url-file "$work/api-db" --totp-key-file "$work/totp-key" --agent-socket "$work/agent.sock" > "$out/api.log" 2>&1 &
api=$!
for _ in {1..40}; do
    kill -0 "$api" "$agent"
    if [[ $(http_status "$sip_url" 2>/dev/null) == 401 && -S $work/agent.sock ]]; then break; fi
    sleep .1
done
[[ $(http_status --config <(auth_header) "$sip_url") == 503 ]]
printf 'PASS: API reported 503 while the native exporter was stopped\n'

script=$(realpath -e -- "$0")
if [[ ${LUMINOR_MEDIA_TEST_ROTATION:-0} == 1 ]]; then
    [[ $(http_status "$sip_url") == 401 ]]
    [[ $(http_status --config <(auth_header) "$media_url") == 401 ]]
    cat >"$work/prometheus.yml" <<EOF
global:
  scrape_interval: 1s
  scrape_timeout: 800ms
scrape_configs:
  - job_name: luminor-sip
    metrics_path: /api/v1/sip/metrics
    authorization:
      credentials_file: $work/sip_metrics_token
    static_configs:
      - targets: ["127.0.0.1:8080"]
EOF
    GOMAXPROCS=1 GOMEMLIMIT=64MiB "${LUMINOR_PROMETHEUS_BINARY:-prometheus}" \
        --config.file="$work/prometheus.yml" --storage.tsdb.path="$work/tsdb" \
        --web.listen-address=127.0.0.1:19090 >"$out/prometheus.log" 2>&1 &
    prometheus=$!
    LUMINOR_MEDIA_OBSERVATIONS=1 LUMINOR_MEDIA_TEST_PROMETHEUS=1 \
        bash "$(dirname -- "$script")/verify-p7-media-concurrent.sh" "$out" "$modules"
    exit
fi
LUMINOR_SIP_METRICS_PROBE=after-call LUMINOR_SIP_METRICS_OUT="$out" \
    python3 -B "$(dirname -- "$script")/verify-opensips-native-prometheus.py" "$out/verified" "$modules" \
    --after-call-command "$script"
cat "$out/verified/after-call-command.log"
