#!/usr/bin/env bash
set -euo pipefail
umask 022
fixture=/opt/luminor-rc1
[[ $(cat /proc/1/comm) == systemd && " $(cat /proc/cmdline) " == *' luminor.rc1_fixture=1 '* ]]
[[ $(ip -o link show | awk -F ': ' '{print $2}') == lo ]]
ip link set lo up
for addr in 10 20 30 101 102 103 151 152 153; do ip addr add "192.168.56.$addr/32" dev lo; done
for role in sip media; do
    case $role in sip) uid=65532 ;; media) uid=65533 ;; esac
    ! getent passwd "$uid" > /dev/null
    ! getent group "$uid" > /dev/null
    groupadd --gid "$uid" "luminor-rc1-$role"
    useradd --uid "$uid" --gid "$uid" --no-create-home --shell /usr/sbin/nologin "luminor-rc1-$role"
done
install -d -m 0755 /var/lib/luminor-rc1-lab
ln -s "$fixture/generations" /var/lib/luminor-rc1-lab/generations
install -d -o 65532 -g 65532 -m 0755 /proof/cdr
for unit in luminor-rc1-lab-sip.service luminor-rc1-lab-media@.service; do
    install -m 0644 "$fixture/$unit" "/run/systemd/system/$unit"
done
systemctl daemon-reload
systemd-analyze verify /run/systemd/system/luminor-rc1-lab-sip.service /run/systemd/system/luminor-rc1-lab-media@.service
set +e
python3 -B "$fixture/exercise.py"
status=$?
journalctl --no-pager -b -u 'luminor-rc1-lab-*' > /proof/sbc-journal.log
sync
exit "$status"
