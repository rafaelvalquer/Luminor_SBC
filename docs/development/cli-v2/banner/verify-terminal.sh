#!/bin/sh
# Execute somente em contêiner Debian descartável, sem portas publicadas.
set -eu
[ -f /.dockerenv ]
[ "$(id -u)" = 0 ]
source_dir=$1
candidate=$source_dir/../artifacts/luminorctl-linux-amd64
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
export TERM=xterm
export LANG=C.UTF-8

install -D -m 0755 "$candidate" /opt/luminor/sbc/bin/luminorctl
install -D -m 0644 "$source_dir/99-luminor-banner.sh" /etc/profile.d/99-luminor-banner.sh
install -D -m 0644 "$source_dir/issue.luminor" /etc/luminor/sbc/issue.luminor
printf 'ENABLED=yes\nMODE=full\n' >/etc/luminor/sbc/banner.conf
ctl=/opt/luminor/sbc/bin/luminorctl

"$ctl" --json version | grep -q '"version": "0.1.0-cli-v2"'
"$ctl" banner --mode logo --ascii --no-color >"$work/logo"
grep -q 'SESSION BORDER CONTROLLER' "$work/logo"
! grep -q "$(printf '\033')" "$work/logo"
! grep -q 'Node' "$work/logo"
test -z "$("$ctl" banner --login)"
printf 'exit\n' | script -q -e -c 'bash --login -i' /dev/null >"$work/console"
grep -q 'SESSION BORDER CONTROLLER' "$work/console"
grep -q 'Unknown' "$work/console"
grep -q "$(printf '\033')\[94m" "$work/console"
grep -q '█' "$work/console"
NO_COLOR=1 TERM=dumb script -q -e -c "$ctl banner --mode simple --ascii" /dev/null >"$work/limited"
! grep -q "$(printf '\033')" "$work/limited"
! grep -q '█' "$work/limited"
printf 'ENABLED=no\n' >/etc/luminor/sbc/banner.conf
printf 'exit\n' | script -q -e -c 'bash --login -i' /dev/null >"$work/disabled"
! grep -q 'SESSION BORDER CONTROLLER' "$work/disabled"
printf 'ENABLED=yes\nMODE=full\n' >/etc/luminor/sbc/banner.conf
printf 'PASS CLI e perfil Debian em pseudo-TTY\n'

if [ "${2-}" != --ssh ]; then exit 0; fi
test -x /usr/sbin/sshd
mkdir -p /run/sshd
useradd --create-home --shell /bin/bash fixture
passwd -d fixture >/dev/null
ssh-keygen -q -N '' -t ed25519 -f "$work/key"
ssh-keygen -q -N '' -t ed25519 -f "$work/host"
install -D -o fixture -g fixture -m 0600 "$work/key.pub" /home/fixture/.ssh/authorized_keys
chown fixture:fixture /home/fixture/.ssh
cat >"$work/sshd_config" <<CONFIG
Port 22022
ListenAddress 127.0.0.1
HostKey $work/host
PidFile $work/sshd.pid
PasswordAuthentication no
KbdInteractiveAuthentication no
UsePAM no
PermitRootLogin no
AllowUsers fixture
Banner /etc/luminor/sbc/issue.luminor
Subsystem sftp internal-sftp
CONFIG
/usr/sbin/sshd -t -f "$work/sshd_config"
/usr/sbin/sshd -f "$work/sshd_config"
ssh_host=fixture@127.0.0.1
ssh_run() {
    ssh -i "$work/key" -p 22022 -o BatchMode=yes -o UserKnownHostsFile="$work/known" -o StrictHostKeyChecking=accept-new "$@"
}
printf 'exit\n' | ssh_run -tt "$ssh_host" >"$work/ssh-tty" 2>"$work/ssh-tty.err"
grep -q 'SESSION BORDER CONTROLLER' "$work/ssh-tty"
grep -q 'Acesso restrito' "$work/ssh-tty.err"
! grep -q 'Gerenciamento' "$work/ssh-tty.err"
test "$(ssh_run -T "$ssh_host" 'printf wire' 2>/dev/null)" = wire
test "$(ssh_run -tt "$ssh_host" 'printf wire' 2>/dev/null | tr -d '\r')" = wire
printf 'fixture payload\n' >"$work/payload"
scp -q -O -i "$work/key" -P 22022 -o UserKnownHostsFile="$work/known" "$work/payload" "$ssh_host:scp-fixture"
scp -q -i "$work/key" -P 22022 -o UserKnownHostsFile="$work/known" "$work/payload" "$ssh_host:sftp-fixture"
printf 'get sftp-fixture %s/download\n' "$work" | sftp -q -i "$work/key" -P 22022 -o BatchMode=yes -o UserKnownHostsFile="$work/known" -b - "$ssh_host" >/dev/null
cmp "$work/payload" "$work/download"
cmp "$work/payload" /home/fixture/scp-fixture
printf 'PASS OpenSSH interativo e não interativo, SCP legado e SFTP\n'

if command -v rsync >/dev/null; then
    rsync -e "ssh -i $work/key -p 22022 -o BatchMode=yes -o UserKnownHostsFile=$work/known" "$work/payload" "$ssh_host:rsync-fixture" >/dev/null
    cmp "$work/payload" /home/fixture/rsync-fixture
    printf 'PASS rsync por OpenSSH\n'
fi
