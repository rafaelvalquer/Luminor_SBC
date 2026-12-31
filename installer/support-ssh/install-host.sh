#!/usr/bin/env bash
# Stage and verify the SSH policy before publishing it on a clean SBC.
set -Eeuo pipefail
umask 077
export LC_ALL=C

die() { printf 'SSH support: %s\n' "$*" >&2; exit 1; }
[[ $# == 5 ]] || die 'usage: install-host.sh check|install ARTIFACT_DIR MANAGEMENT_IPV4 ALLOWED_IPV4_CIDR start|reload'
mode=$1
artifacts=$2
management=$3
allowed=$4
action=$5
[[ $mode == check || $mode == install ]] || die 'invalid mode'
[[ $action == start || $action == reload ]] || die 'invalid activation mode'
[[ $EUID == 0 ]] || die 'root is required'

network=$(python3 - "$management" "$allowed" <<'PY'
import ipaddress
import sys

try:
    management = ipaddress.IPv4Address(sys.argv[1])
    source = ipaddress.IPv4Network(sys.argv[2])
    if source.prefixlen == 0 or management.is_unspecified or management.is_loopback or management.is_multicast:
        raise ValueError
    if source.prefixlen == 32 and (source.network_address.is_unspecified or source.network_address.is_multicast):
        raise ValueError
except ValueError:
    sys.exit("SSH support requires a management IPv4 address and an explicit canonical IPv4 source or CIDR other than /0")

outside = ipaddress.IPv4Address(int(source.network_address) ^ (1 << 31))
peer = source.network_address + (source.num_addresses > 2)
other_destination = ipaddress.IPv4Address("192.0.2.254")
if other_destination == management:
    other_destination = ipaddress.IPv4Address("198.51.100.254")
print(source, peer, outside, other_destination)
PY
) || die 'invalid management address or source network'
read -r allowed peer outside other_destination <<< "$network"

host_address_present() {
    ip -j -4 address show | python3 -c '
import json, sys
match = sys.argv[1]
entries = [interface for interface in json.load(sys.stdin) if "UP" in interface["flags"]
           and any(address["local"] == match for address in interface.get("addr_info", []))]
sys.exit(len(entries) != 1)
' "$management"
}

secure_path() {
    local path=$1 type=$2 permissions
    [[ ! -L $path ]] || return 1
    if [[ $type == dir ]]; then [[ -d $path ]] || return 1; else [[ -f $path ]] || return 1; fi
    permissions=$(stat -c '%u:%g:%a' -- "$path") || return 1
    [[ $permissions =~ ^0:0:([0-7]{2,3})$ ]] || return 1
    (( (8#${BASH_REMATCH[1]} & 0022) == 0 ))
}

# Fail before APT if an available network tool can already check the bind.
if command -v ip >/dev/null; then
    host_address_present || die 'management IPv4 must be assigned to one active interface'
fi
if [[ $mode == check ]]; then
    if [[ $action == reload ]]; then
        systemctl is-active --quiet ssh.service || die 'the existing SSH service is inactive'
        ! systemctl is-active --quiet ssh.socket || die 'socket-activated SSH requires an explicit migration'
        /usr/sbin/sshd -t || die 'the existing SSH configuration is invalid'
    fi
    exit 0
fi

host_address_present || die 'management IPv4 must be assigned to one active interface'
! systemctl is-active --quiet ssh.socket || die 'socket-activated SSH requires an explicit migration'
if [[ $action == reload ]]; then
    systemctl is-active --quiet ssh.service || die 'the existing SSH service is inactive'
else
    ! systemctl is-active --quiet ssh.service || die 'SSH unexpectedly started before policy validation'
fi

config=/etc/ssh/sshd_config
trust=/etc/luminor/support-ssh
libexec=/usr/local/libexec
for path in /etc/ssh /etc/pam.d /etc/luminor /usr/local; do
    secure_path "$path" dir || die "unsafe directory: $path"
done
secure_path "$config" file || die 'unsafe SSH configuration file'
secure_path /etc/ssh/ssh_host_ed25519_key.pub file || die 'missing or unsafe OpenSSH Ed25519 host public key'
if [[ -e /etc/default/ssh ]]; then
    secure_path /etc/default/ssh file || die 'unsafe SSH defaults file'
    while IFS= read -r setting || [[ $setting ]]; do
        if [[ $setting =~ ^[[:space:]]*(#|$) ]]; then continue; fi
        case $setting in
            SSHD_OPTS=|SSHD_OPTS='""'|SSHD_OPTS="''") ;;
            *) die 'custom SSH startup options require an explicit migration' ;;
        esac
    done </etc/default/ssh
fi
[[ -z $(systemctl show -P DropInPaths ssh.service) ]] || die 'SSH service overrides require an explicit migration'
if grep -Fqx '# Managed by Luminor SBC support installation' "$config"; then
    die 'existing support SSH policy requires an explicit migration'
fi

stage=$(mktemp -d /etc/ssh/.luminor-support.XXXXXXXX)
config_published=0
activation_attempted=0
declare -a created_files=() created_dirs=()
cleanup() {
    local result=$? path
    trap - EXIT
    if ((result != 0)); then
        if ((config_published)); then
            if ! mv -Tf -- "$stage/original" "$config"; then
                printf 'SSH support: restore %s/original through the recovery console\n' "$stage" >&2
                exit 1
            fi
            if ((activation_attempted)); then
                if [[ $action == reload ]]; then
                    /usr/sbin/sshd -t && systemctl reload ssh.service ||
                        printf 'SSH support: recovery console required to reload the restored configuration\n' >&2
                else
                    systemctl stop ssh.service && systemctl disable ssh.service ||
                        printf 'SSH support: recovery console required to stop and disable the new SSH service\n' >&2
                fi
            fi
        fi
        for path in "${created_files[@]}"; do rm -f -- "$path"; done
        for path in "${created_dirs[@]}"; do rmdir -- "$path" || true; done
    fi
    rm -f -- "$stage/"{candidate,original}
    rmdir -- "$stage"
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' HUP INT TERM

ensure_dir() {
    local path=$1 mode=$2
    if [[ -e $path || -L $path ]]; then
        secure_path "$path" dir || die "unsafe directory: $path"
    else
        install -d -m "$mode" -o root -g root -- "$path"
        created_dirs+=("$path")
    fi
}

install_managed() {
    local source=$1 destination=$2 permissions=$3
    if [[ -e $destination || -L $destination ]]; then
        secure_path "$destination" file && cmp -s -- "$source" "$destination" ||
            die "unexpected existing file: $destination"
    else
        install -m "$permissions" -o root -g root -- "$source" "$destination"
        created_files+=("$destination")
    fi
}

# Debian generates these keys during package configuration. Preserve them and the existing revocations.
ensure_dir /run/sshd 0755
ensure_dir "$libexec" 0755
ensure_dir "$trust" 0700
install_managed "$artifacts/luminor-support-ssh" "$libexec/luminor-support-ssh" 0755
install_managed "$artifacts/pam_luminor_support.so" "$libexec/pam_luminor_support.so" 0644
install_managed "$artifacts/luminor-support-sshd" /etc/pam.d/luminor-support-sshd 0644
install_managed "$artifacts/authority.pem" "$trust/authority.pem" 0644
if [[ -e $trust/revoked || -L $trust/revoked ]]; then
    secure_path "$trust/revoked" file || die 'unsafe revocation list'
else
    install -m 0600 -o root -g root /dev/null "$trust/revoked"
    created_files+=("$trust/revoked")
fi

cp --preserve=mode,ownership -- "$config" "$stage/original"
{
    if [[ $action == start ]]; then printf 'ListenAddress %s:22\n' "$management"; fi
    cat -- "$config"
    printf '\n# Managed by Luminor SBC support installation\n'
    sed "s|^Match User root Address 192\.0\.2\.0/24$|Match User root Address $allowed LocalAddress $management LocalPort 22|" \
        "$artifacts/sshd_config.example"
} >"$stage/candidate"
chmod --reference="$config" "$stage/candidate"
chown --reference="$config" "$stage/candidate"

/usr/sbin/sshd -t -f "$stage/candidate" || die 'candidate SSH configuration failed validation'
effective() {
    /usr/sbin/sshd -T -f "$1" -C "user=$2,host=luminor,addr=$3,laddr=$4,lport=22"
}
accept=$(effective "$stage/candidate" root "$peer" "$management")
for setting in 'usepam yes' 'permitrootlogin yes' 'passwordauthentication no' 'pubkeyauthentication no' \
    'kbdinteractiveauthentication yes' 'authenticationmethods keyboard-interactive:pam' \
    'pamservicename luminor-support-sshd'; do
    grep -Fqx -- "$setting" <<< "$accept" || die "effective support SSH option differs: $setting"
done
grace=$(sed -n 's/^logingracetime //p' <<< "$accept")
[[ $grace =~ ^[0-9]+$ ]] && ((grace == 0 || grace >= 90)) ||
    die 'SSH LoginGraceTime cannot accommodate the support challenge'
for probe in "$outside $management" "$peer $other_destination" "::1 $management"; do
    read -r address destination <<< "$probe"
    denied=$(effective "$stage/candidate" root "$address" "$destination")
    grep -Fqx 'permitrootlogin no' <<< "$denied" || die 'root is permitted outside the management policy'
done

operator=${SUDO_USER:-nobody}
if [[ $operator == root ]] || ! getent passwd "$operator" >/dev/null; then operator=nobody; fi
before=$(effective "$stage/original" "$operator" "$peer" "$management")
after=$(effective "$stage/candidate" "$operator" "$peer" "$management")
if [[ $action == start ]]; then
    [[ $(sed -n 's/^listenaddress //p' <<< "$accept") == "$management:22" ]] ||
        die 'a new SSH service must listen exclusively on its management address'
    before=$(sed '/^listenaddress /d' <<< "$before")
    after=$(sed '/^listenaddress /d' <<< "$after")
fi
[[ $before == "$after" ]] || die 'the support policy changed conventional operator authentication'
cmp -s -- "$config" "$stage/original" || die 'SSH configuration changed during validation'
mv -Tf -- "$stage/candidate" "$config"
config_published=1
activation_attempted=1
systemctl "$action" ssh.service
systemctl is-active --quiet ssh.service
if [[ $action == start ]]; then systemctl enable ssh.service; fi
printf 'SSH support activated on the management interface.\n'
