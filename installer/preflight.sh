#!/usr/bin/env bash
# Read-only checks for a clean Luminor standalone installation.
set -uo pipefail
export LC_ALL=C

usage() {
    printf 'Usage: bash %s --private-ip IPv4 [--public-ip IPv4] [--hostname FQDN]\n' "$0"
}

failures=0
fail() {
    printf 'FAIL %s\n' "$*" >&2
    failures=$((failures + 1))
}

valid_ipv4() {
    local octet
    local -a octets
    [[ $1 =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || return 1
    IFS=. read -r -a octets <<< "$1"
    for octet in "${octets[@]}"; do
        [[ $octet == 0 || $octet != 0* ]] && ((10#$octet <= 255)) || return 1
    done
    [[ $1 != 0.* && $1 != 127.* && ${octets[0]} -lt 224 ]]
}

private_ip='' public_ip='' hostname=''
while (($#)); do
    case "$1" in
        --help|-h) usage; exit 0 ;;
        --private-ip|--public-ip|--hostname)
            if (($# < 2)); then usage >&2; exit 2; fi
            case "$1" in
                --private-ip) private_ip=$2 ;;
                --public-ip) public_ip=$2 ;;
                --hostname) hostname=$2 ;;
            esac
            shift 2
            ;;
        *) usage >&2; exit 2 ;;
    esac
done

if ! valid_ipv4 "$private_ip"; then
    printf 'FAIL --private-ip requires a unicast IPv4 address\n' >&2
    exit 2
fi
if [[ -n $public_ip ]] && ! valid_ipv4 "$public_ip"; then
    printf 'FAIL --public-ip requires a unicast IPv4 address\n' >&2
    exit 2
fi
if [[ -n $hostname ]]; then
    if [[ ${#hostname} -gt 253 ||
          ! $hostname =~ ^([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$ ]]; then
        printf 'FAIL --hostname requires a fully qualified DNS name\n' >&2
        exit 2
    fi
fi

if [[ $(uname -s) != Linux || ! -r /etc/os-release ]]; then
    printf 'FAIL Debian 13 amd64 is required\n' >&2
    exit 1
fi
ID='' VERSION_ID='' PRETTY_NAME=''
# shellcheck disable=SC1091
source /etc/os-release
printf 'OS %s\n' "$PRETTY_NAME"
[[ $ID == debian && $VERSION_ID == 13 ]] || fail 'Debian 13 is required'
[[ $(uname -m) == x86_64 ]] || fail 'amd64 is required'
[[ $(cat /proc/1/comm 2>/dev/null) == systemd ]] || fail 'systemd must be PID 1'

cpus=$(nproc)
memory_mib=$(awk '/^MemTotal:/ {print int($2 / 1024)}' /proc/meminfo)
free_mib=$(df -Pm -- /opt | awk 'NR == 2 {print $4}')
printf 'Resources vCPU=%s RAM_MiB=%s free_MiB_at_/opt=%s\n' "$cpus" "$memory_mib" "$free_mib"
((cpus >= 2)) || fail 'at least 2 vCPU are required'
((memory_mib >= 3800)) || fail 'at least 3800 MiB of usable RAM are required'
((free_mib >= 10240)) || fail 'at least 10 GiB must be free on the filesystem hosting /opt'
df -h -- /opt /var

printf 'Network addresses\n'
if addresses=$(ip -o -4 address show); then
    printf '%s\n' "$addresses"
    if ! awk -v requested="$private_ip" '$3 == "inet" {split($4, a, "/"); if (a[1] == requested) found=1}
                                         END {exit !found}' <<< "$addresses"; then
        fail "bind address $private_ip is not assigned to an interface"
    fi
else
    fail 'could not inspect interfaces'
fi

printf 'Advertised IP %s\n' "${public_ip:-$private_ip}"
if ! repository_ip=$(timeout 10s getent ahostsv4 deb.debian.org | awk 'NR == 1 {print $1}') ||
   [[ -z $repository_ip ]] || ! ip -4 route get "$repository_ip"; then
    fail 'could not resolve or find a route to the Debian repository'
fi
if [[ -n $hostname ]] && ! timeout 10s getent ahostsv4 "$hostname" >/dev/null; then
    printf 'WARN hostname %s does not currently resolve from this host\n' "$hostname"
fi

if listeners=$(ss -H -lntu); then
    conflicts=$(awk '
        { port = $5; sub(/^.*:/, "", port) }
        $1 == "tcp" && port ~ /^(80|443|5060|5061|5432)$/ { print; next }
        $1 == "udp" && (port == 2223 || port == 5060 || (port + 0 >= 10000 && port + 0 <= 39999)) { print }
    ' <<< "$listeners")
    if [[ -n $conflicts ]]; then
        printf '%s\n' "$conflicts" >&2
        fail 'one or more ports reserved for standalone installation are already in use'
    fi
else
    fail 'could not inspect TCP and UDP listeners'
fi

if [[ -d /etc/luminor/sbc ]]; then
    fail 'existing configuration found; use the upgrade or reinstall path'
fi

if ((failures)); then
    printf 'Preflight incomplete: %s issue(s)\n' "$failures" >&2
    exit 1
fi
printf 'Preflight checks passed for the standalone installation inputs\n'
