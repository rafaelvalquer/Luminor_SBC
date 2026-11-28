param(
    [Parameter(Mandatory)]
    [ValidatePattern('^[a-zA-Z0-9_][a-zA-Z0-9_.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*$')]
    [string]$Target
)

$ErrorActionPreference = 'Stop'
$ssh = Get-Command ssh -CommandType Application
$preflight = @'
set -eu
. /etc/os-release
failures=0
check_minimum() {
    printf '%s: %s (minimo %s)\n' "$1" "$2" "$3"
    if [ "$2" -lt "$3" ]; then failures=$((failures + 1)); fi
}
printf 'Sistema: %s\n' "$PRETTY_NAME"
arch=$(uname -m)
printf 'Arquitetura: %s\n' "$arch"
if [ "$ID" != debian ] || [ "$VERSION_ID" != 13 ] || [ "$arch" != x86_64 ]; then
    printf 'Alvo esperado: Debian 13 x86_64\n' >&2
    failures=$((failures + 1))
fi
check_minimum 'vCPU disponivel' "$(nproc)" 2
# A VM de 4 GiB reserva parte da memoria para o kernel.
check_minimum 'RAM utilizavel (MiB)' "$(awk '/^MemTotal:/ {print int($2/1024)}' /proc/meminfo)" 3800
df -h /
printf 'Kernel: '
uname -r
printf '\nInterfaces\n'
ip -brief address
printf '\nListeners\n'
ss -lntu
printf '\nPacotes observados\n'
dpkg-query -W opensips opensips-rtpengine-module rtpengine-daemon sip-tester ffmpeg tshark 2>/dev/null || true
if [ "$failures" -gt 0 ]; then exit 1; fi
'@

$preflight.Replace("`r", '') | & $ssh.Source -o BatchMode=yes -o ConnectTimeout=10 -- $Target 'tr -d "\r" | bash -s'
exit $LASTEXITCODE
