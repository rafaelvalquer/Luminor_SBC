#!/usr/bin/env bash
# Verify the installed W2 producers, collectors and revision validator in a disposable guest.
set -euo pipefail
[[ $# == 3 && $EUID == 0 && $(cat /proc/1/comm) == systemd && $(ls /sys/class/net) == lo ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
storage=$(realpath -e -- "$1")
mountpoint -q -- "$storage"
profile=$(realpath -e -- "$2")
capture_id=$3
[[ $capture_id =~ ^[1-9][0-9]{0,9}$ ]] && ((capture_id <= 2147483647))
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
capture=luminor-sbc-rtcp-capture.service
admission=luminor-sbc-rtcp-admission.service
signaling=luminor-sbc-signaling.service
queue=/var/lib/luminor-rtcp-capture
for unit in "$capture" "$admission" "$signaling" luminor-sbc-media.service luminor-sbc-cdr-spool.service; do
    systemctl is-active --quiet "$unit"
done
grep -Fqx "    subscribe_event(\"E_LUMINOR_RTCP_WINDOW\", \"flatstore:$storage/rtcp-window/events.log\");" \
    /run/luminor-sbc-signaling/opensips.cfg
[[ $(stat -c '%U:%G:%a' /run/luminor-rtcp-ingress/hep.sock) == luminor_cdr_writer:luminor-rtcp-hep:660 ]]
[[ $(systemctl show -p User --value luminor-sbc-media.service) == luminor-rtpengine-hep ]]
before_pid=$(systemctl show -p MainPID --value "$signaling")
[[ $before_pid =~ ^[1-9][0-9]*$ ]]
curl -fsS -o /dev/null -w 'Console HTTP %{http_code}\n' --max-time 3 http://127.0.0.1:8080/
agent=/run/luminor-sbc-agent/control.sock
digest=$(sha256sum /etc/luminor/sbc/opensips.cfg | cut -d' ' -f1)
curl --unix-socket "$agent" -fsS --max-time 5 --data-binary @"$profile" \
    -H "X-Luminor-Artifact-SHA256: $digest" http://localhost/v1/config/validate
printf '\n'

reports() {
    runuser -u postgres -- psql -XAtq -v ON_ERROR_STOP=1 -d luminor_alpha \
        -c "SELECT count(*) FROM luminor.call_media_rtcp_observation WHERE capture_id = $capture_id"
}
pending() { find "$queue" -maxdepth 1 -type f -name '*.cdr' -printf . | wc -c; }

before=$(reports)
[[ $(pending) == 0 ]]
systemctl stop "$admission"
trap 'systemctl start "$admission"' EXIT
python3 -B "$repo/lab/check-p7-media-concurrent-fixture.py" --rtcp-quality --rtcp-source-switch --rtcp-window-reinvite
for _ in {1..30}; do
    if [[ $(pending) == 28 ]]; then break; fi
    sleep .1
done
[[ $(pending) == 28 && $(reports) == "$before" ]]
[[ $(systemctl show -p MainPID --value "$signaling") == "$before_pid" ]]
systemctl restart "$capture"
systemctl is-active --quiet "$admission"
for _ in {1..50}; do
    if [[ $(pending) == 0 ]]; then break; fi
    sleep .2
done
after=$(reports)
[[ $(pending) == 0 && $((after - before)) == 20 ]]
printf 'RTCP W2 with installed services: queued=28 PostgreSQL=%s pending=0 signaling_pid=%s\n' "$((after - before))" "$before_pid"
trap - EXIT
