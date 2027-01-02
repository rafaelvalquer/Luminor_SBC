#!/usr/bin/env bash
set -euo pipefail
umask 022
fixture=/opt/luminor-rc1
package=luminor-sbc-rc1-lab
installed=/usr/lib/luminor-rc1-lab
native_admission="$installed/repo/research/performance-lab-v3/multi-instance/rc1_native_admission.py"
target=${LUMINOR_LAB_RC1_TARGET:-vm}
units=(luminor-rc1-lab-sip.service luminor-rc1-lab-media@.service)
live_units=(luminor-rc1-lab-sip.service luminor-rc1-lab-media@{50,51,52,53}.service)
deploy_executable="$fixture/bin/config-deploy"
case "$target" in
    vm) [[ $(cat /proc/1/comm) == systemd && " $(cat /proc/cmdline) " == *' luminor.rc1_fixture=1 '* ]] ;;
    native)
        package=luminor-sbc-rc1-native-lab
        [[ -f $fixture/rc1-lab.deb && -f $fixture/admin-fixture ]]
        python3 -IB "$fixture/native-admission.py"
        ;;
    *) exit 2 ;;
esac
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
unit_dir=/run/systemd/system
if [[ -f $fixture/rc1-lab.deb ]]; then
    [[ -f $fixture/admin-fixture ]]
    if dpkg-query -s "$package" >/dev/null 2>&1; then
        echo 'A VM deve iniciar sem o pacote RC.1' >&2
        exit 1
    fi
    (
        cd -- "$fixture"
        sha256sum --check --strict rc1-lab.deb.sha256
    )
    [[ $(dpkg-deb -f "$fixture/rc1-lab.deb" Package) == "$package" ]]
    [[ $(dpkg-deb -f "$fixture/rc1-lab.deb" Architecture) == amd64 ]]
    [[ ! -e $fixture/repo/research/performance-lab-v3/multi-instance/rc1_systemd.py ]]
    dpkg -i "$fixture/rc1-lab.deb" > /proof/package-install.log 2>&1
    (cd /; sha256sum --check --strict "$installed/payload.sha256") > /proof/package-payload.log
    if [[ $target == native ]]; then
        cmp -- "$native_admission" "$fixture/native-admission.py"
        python3 -IB "$native_admission" > /proof/installed-native-admission.log
    fi
    dpkg-query -W -f='${Package} ${Version}\n' "$package" > /proof/package-version.txt
    unit_dir=/usr/lib/systemd/system
    deploy_executable="$installed/config-deploy"
else
    for unit in "${units[@]}"; do
        install -m 0644 "$fixture/$unit" "$unit_dir/$unit"
    done
fi
systemctl daemon-reload
systemd-analyze verify "$unit_dir/${units[0]}" "$unit_dir/${units[1]}"
if [[ $unit_dir == /usr/lib/systemd/system ]]; then
    for unit in "${live_units[@]}"; do
        [[ $(systemctl show -p ActiveState --value "$unit") == inactive ]]
        fragment=$(systemctl show -p FragmentPath --value "$unit")
        expected=$unit
        if [[ $unit == *@* ]]; then expected=${unit%@*}@.service; fi
        [[ $(realpath -e -- "$fragment") == "$unit_dir/$expected" ]]
        exec_start=$(systemctl show -p ExecStart --value "$unit")
        [[ $exec_start == *" $installed/repo/research/performance-lab-v3/multi-instance/rc1_systemd.py "* ]]
        printf '%s %s inactive\n' "$unit" "$fragment"
    done > /proof/package-units.log
fi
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
        for bin in management-api node-agent admin-bootstrap queue-test; do
            ln -s "$fixture/bin/$bin" "/evidence/$bin"
        done
        ln -s "$deploy_executable" /evidence/config-deploy
        ln -s "$fixture/profile-input.json" /evidence/profile-input.json
        ln -s /runtime/mi_datagram.so /evidence/mi_datagram.so
        LUMINOR_LAB_RC1_SYSTEMD=1 LUMINOR_LAB_RC1_TARGET="$target" \
            LUMINOR_LAB_RC1_PACKAGE="$package" bash /repo/research/performance-lab-v3/candidate/verify-rc1-admin-queue.sh
    )
else
    ln -s "$fixture/generations" /var/lib/luminor-rc1-lab/generations
    python3 -B "$fixture/exercise.py"
fi
status=$?
set -e
journalctl --no-pager -b -u 'luminor-rc1-lab-*' > /proof/sbc-journal.log
if [[ $status == 0 && $unit_dir == /usr/lib/systemd/system ]]; then
    for unit in "${live_units[@]}"; do
        [[ $(systemctl show -p ActiveState --value "$unit") == inactive ]]
    done
    dpkg --purge "$package" > /proof/package-remove.log 2>&1
    systemctl daemon-reload
    if dpkg-query -s "$package" >/dev/null 2>&1; then
        echo 'O pacote RC.1 permaneceu no inventário dpkg' >&2
        exit 1
    fi
    [[ ! -e $deploy_executable ]]
    for unit in "${live_units[@]}"; do
        [[ $(systemctl show -p LoadState --value "$unit") == not-found ]]
    done
    if [[ $target == native ]]; then
        [[ $(systemctl show -p LoadState --value luminor-rc1-lab-cdr.service) == not-found ]]
    fi
    printf '%s\n' 'PASS package installed, selected and removed' > /proof/package-result.txt
fi
sync
exit "$status"
