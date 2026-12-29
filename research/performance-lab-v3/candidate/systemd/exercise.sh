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
install -d -o 65532 -g 65532 -m 0755 /proof/cdr
for unit in luminor-rc1-lab-sip.service luminor-rc1-lab-media@.service; do
    install -m 0644 "$fixture/$unit" "/run/systemd/system/$unit"
done
systemctl daemon-reload
systemd-analyze verify /run/systemd/system/luminor-rc1-lab-sip.service /run/systemd/system/luminor-rc1-lab-media@.service
set +e
if [[ -f $fixture/admin-fixture ]]; then
    (
        set -e
        mkdir -p /repo /runtime /evidence /opt/luminor/sbc/lib /usr/lib/luminor/sbc/opensips
        mount --bind "$fixture/repo" /repo
        mount --bind "$fixture/runtime" /runtime
        mount --bind /proof /evidence
        ln -s /repo/engines/opensips /opt/luminor/sbc/lib/opensips
        ln -s /runtime/bin/opensips /usr/lib/luminor/sbc/opensips/opensips
        ln -s /runtime/modules /usr/lib/luminor/sbc/opensips/modules
        tr -d '\r' < /repo/installer/opensips-runtime.sh > /usr/lib/luminor/sbc/opensips-runtime.sh
        chmod 0755 /usr/lib/luminor/sbc/opensips-runtime.sh
        (cd /usr/lib/luminor/sbc/opensips; sha256sum -- opensips modules/tm.so modules/b2b_entities.so \
            modules/b2b_logic.so modules/rtp_relay.so modules/rtpengine.so) > /usr/lib/luminor/sbc/opensips-runtime-v1.sha256
        cp /usr/lib/luminor/sbc/opensips-runtime-v1.sha256 /usr/lib/luminor/sbc/opensips/runtime-sha256.txt
        for bin in management-api node-agent admin-bootstrap queue-test config-deploy; do
            ln -s "$fixture/bin/$bin" "/evidence/$bin"
        done
        ln -s "$fixture/profile-input.json" /evidence/profile-input.json
        ln -s /runtime/mi_datagram.so /evidence/mi_datagram.so
        LUMINOR_LAB_RC1_SYSTEMD=1 bash /repo/research/performance-lab-v3/candidate/verify-rc1-admin-queue.sh
    )
else
    ln -s "$fixture/generations" /var/lib/luminor-rc1-lab/generations
    python3 -B "$fixture/exercise.py"
fi
status=$?
journalctl --no-pager -b -u 'luminor-rc1-lab-*' > /proof/sbc-journal.log
sync
exit "$status"
