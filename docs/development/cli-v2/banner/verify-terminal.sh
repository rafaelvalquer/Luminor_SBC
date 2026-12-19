#!/bin/sh
# Execute somente em contêiner Debian descartável, sem portas publicadas.
set -eu
[ -f /.dockerenv ]
[ "$(id -u)" = 0 ]
source_dir=$1
candidate=$source_dir/../artifacts/luminorctl-linux-amd64
work=$(mktemp -d)
putty_pid=
xvfb_pid=
cleanup() {
    for child in "$putty_pid" "$xvfb_pid"; do
        if [ -n "$child" ]; then kill "$child" 2>/dev/null || :; wait "$child" 2>/dev/null || :; fi
    done
    rm -rf -- "$work"
}
trap cleanup EXIT
export TERM=xterm
export LANG=C.UTF-8

install -D -m 0755 "$candidate" /opt/luminor/sbc/bin/luminorctl
install -D -m 0644 "$source_dir/99-luminor-banner.sh" /etc/profile.d/99-luminor-banner.sh
install -D -m 0644 "$source_dir/issue.luminor" /etc/luminor/sbc/issue.luminor
printf 'ENABLED=yes\nMODE=full\n' >/etc/luminor/sbc/banner.conf
ctl=/opt/luminor/sbc/bin/luminorctl

version=${LUMINOR_CLI_TEST_VERSION:-0.1.0-cli-v2}
"$ctl" --json version | grep -Fq "\"version\": \"$version\""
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
SetEnv LANG=C.UTF-8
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

write_ansi_issue() {
    printf '\033[94mLuminor ANSI prelogin fixture\033[0m\n' >/etc/luminor/sbc/issue.luminor
}

write_ansi_issue
test "$(ssh_run -T "$ssh_host" 'printf wire' 2>"$work/ssh-ansi.err")" = wire
test "$(cat "$work/ssh-ansi.err")" = '\033[94mLuminor ANSI prelogin fixture\033[0m'
printf 'PASS 29.2 ANSI OpenSSH Debian: ESC escapado como texto em stderr redirecionado\n'
install -m 0644 "$source_dir/issue.luminor" /etc/luminor/sbc/issue.luminor

if [ "${3-}" = --windows-stdio ]; then
    [ "$(ip -o link show | wc -l)" -eq 1 ]
    ip -o link show dev lo >/dev/null
    [ -z "$(ip -4 route show default)" ]
    [ -z "$(ip -6 route show default)" ]
    ssh-keygen -l -f "$4" >/dev/null
    install -o fixture -g fixture -m 0600 "$4" /home/fixture/.ssh/authorized_keys
    install -m 0644 "$work/host.pub" /run/luminor-ssh-fixture.pub
    # Bound the lifetime even if the host runner is interrupted.
    case "${5-120}" in
        120 | 900) sleep "${5-120}" ;;
        *) exit 2 ;;
    esac
    exit 0
fi


if command -v rsync >/dev/null; then
    rsync -e "ssh -i $work/key -p 22022 -o BatchMode=yes -o UserKnownHostsFile=$work/known" "$work/payload" "$ssh_host:rsync-fixture" >/dev/null
    cmp "$work/payload" /home/fixture/rsync-fixture
    printf 'PASS rsync por OpenSSH\n'
fi

if [ "${3-}" = --putty ]; then
    [ "$(ip -o link show | wc -l)" -eq 1 ]
    ip -o link show dev lo >/dev/null
    [ -z "$(ip -4 route show default)" ]
    [ -z "$(ip -6 route show default)" ]
    puttygen "$work/key" -O private -o "$work/key.ppk"
    fingerprint=$(ssh-keygen -lf "$work/host.pub" | awk '{print $2}')
    Xvfb :91 -screen 0 1000x720x24 -nolisten tcp >"$work/xvfb.log" 2>&1 &
    xvfb_pid=$!
    export DISPLAY=:91
    for attempt in $(seq 1 40); do
        if xdpyinfo >/dev/null 2>&1; then break; fi
        sleep .15
    done
    xdpyinfo >/dev/null 2>&1
    putty -version
    capture_putty() {
        putty -ssh -t -i "$work/key.ppk" -hostkey "$fingerprint" -P 22022 \
            -geometry 80x28 -title 'Luminor CLI acceptance' -sessionlog "$1" \
            "$ssh_host" >"$work/putty.out" 2>&1 &
        putty_pid=$!
        for attempt in $(seq 1 50); do
            if grep -qa 'Unknown' "$1" 2>/dev/null; then return 0; fi
            if ! kill -0 "$putty_pid" 2>/dev/null; then break; fi
            sleep .15
        done
        cat "$work/putty.out" >&2
        return 1
    }
    capture_putty "$work/putty.log"
    python3 - "$work/putty.log" <<'PY'
import sys
from pathlib import Path

session = Path(sys.argv[1]).read_bytes()
before, marker, after = session.partition(b"Acesso restrito a pessoas autorizadas.")
assert marker and b"Luminor Software | luminorsoftware.com.br" in before
assert all(item not in before for item in (b"Uptime", b"Unknown", b"Gerenciamento", b"0.1.0"))
assert b"SESSION BORDER CONTROLLER" in after and b"Unknown" in after
assert b"\x1b[94m" in after, "SGR azul não chegou ao PuTTY"
assert "█".encode() in after, "logotipo Unicode não chegou ao PuTTY"
PY
    if [ -n "${4-}" ]; then
        xwininfo -root -tree | grep -i putty
        import -window root "$4"
        test -s "$4"
    fi
    printf 'PASS PuTTY X11: SSH com host key verificada, pré-login institucional, ANSI, Unicode e Unknown após o login\n'
    kill "$putty_pid" 2>/dev/null || :
    wait "$putty_pid" 2>/dev/null || :
    putty_pid=
    write_ansi_issue
    capture_putty "$work/putty-ansi.log"
    python3 - "$work/putty-ansi.log" <<'PY'
import sys
from pathlib import Path

data = Path(sys.argv[1]).read_bytes()
before, marker, after = data.partition(b"Luminor ANSI prelogin fixture")
assert marker and b"Unknown" in after
assert before.endswith(b"| [94m") and after.startswith(b"[0m\r\n")
assert b"\x1b[94m" in after, "SGR pós-login não chegou ao PuTTY"
print("PASS 29.2 ANSI PuTTY X11: ESC removido e parâmetros SGR em texto no aviso")
PY
fi
