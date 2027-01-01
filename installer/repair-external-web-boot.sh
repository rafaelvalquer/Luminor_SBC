#!/usr/bin/env bash
# Repair the legacy HTTPS socket without changing the standard direct listener.
set -Eeuo pipefail
umask 077

fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ $# == 0 && $EUID == 0 ]] || fail 'Execute este utilitário como root, sem argumentos.'

unit=luminor-external-web.socket
firewall=luminor-access-firewall.service
path=/etc/systemd/system/$unit
old_link=/etc/systemd/system/sockets.target.wants/$unit
new_link=/etc/systemd/system/multi-user.target.wants/$unit
if [[ $(systemctl show -p LoadState --value "$unit") == not-found ]]; then
    printf '%s\n' 'Sem socket HTTPS legado. A configuração atual foi preservada.'
    exit 0
fi

[[ -f $path && ! -L $path && $(stat -c '%u:%g:%a:%h' "$path") == 0:0:644:1 &&
   $(systemctl show -p FragmentPath --value "$unit") == "$path" &&
   -z $(systemctl show -p DropInPaths --value "$unit") ]] ||
    fail 'Unidade HTTPS personalizada. Revise a configuração local antes do reparo.'
grep -Fxq "Requires=$firewall" "$path" &&
    grep -Fxq "After=$firewall network-online.target" "$path" &&
    grep -Eq '^ListenStream=.+:8080$' "$path" &&
    ! grep -Eq '^[[:space:]]*(Alias|Also)[[:space:]]*=' "$path" ||
    fail 'O socket não corresponde à configuração HTTPS legada esperada.'

exec 9>/run/lock/luminor-external-web-boot.lock
flock -n 9 || fail 'Já existe um reparo de inicialização HTTPS em andamento.'
systemctl is-active --quiet "$firewall" || fail 'O firewall de acesso precisa estar ativo antes do reparo.'

verify_order() {
    [[ ! -L $old_link && $(readlink -e -- "$new_link") == "$path" ]] || return 1
    local before
    before=$(systemctl show -p Before --value "$unit")
    [[ " $before " != *' sockets.target '* ]] || return 1
    systemd-analyze verify --man=no multi-user.target "$unit"
}

if grep -Fxq 'DefaultDependencies=no' "$path" && grep -Fxq 'WantedBy=multi-user.target' "$path"; then
    verify_order || fail 'A inicialização HTTPS já foi editada, mas a ordem do systemd precisa de revisão.'
    systemctl start "$unit"
    printf '%s\n' 'A inicialização HTTPS já está corrigida.'
    exit 0
fi
[[ $(readlink -e -- "$old_link") == "$path" && ! -e $new_link && ! -L $new_link &&
   $(grep -Fxc 'WantedBy=sockets.target' "$path") == 1 &&
   $(grep -Ec '^\[Unit\]$' "$path") == 1 ]] &&
    ! grep -Eq '^[[:space:]]*DefaultDependencies[[:space:]]*=' "$path" ||
    fail 'A instalação não corresponde ao vínculo legado habilitado em sockets.target.'

checkpoint=$(mktemp -d /root/luminor-web-boot.XXXXXXXX)
cp -p -- "$path" "$checkpoint/original.socket"
sed -e '/^\[Unit\]$/a DefaultDependencies=no\nConflicts=shutdown.target\nBefore=shutdown.target' \
    -e 's/^WantedBy=sockets.target$/WantedBy=multi-user.target/' "$path" >"$checkpoint/$unit"
systemd-analyze verify --man=no "$checkpoint/$unit"

rollback() {
    local status=$?
    trap - EXIT
    if (( status )); then
        if install -m 0644 -- "$checkpoint/original.socket" "$path" &&
            systemctl daemon-reload && systemctl reenable "$unit"; then
            printf 'Configuração original restaurada. Cópia em %s\n' "$checkpoint" >&2
        else
            printf 'Retorno automático incompleto. Cópia em %s\n' "$checkpoint" >&2
        fi
    fi
    exit "$status"
}
trap rollback EXIT
install -m 0644 -- "$checkpoint/$unit" "$path"
systemctl daemon-reload
systemctl reenable "$unit"
verify_order
systemctl start "$unit"
systemctl is-active --quiet "$firewall"
printf 'Inicialização HTTPS corrigida. Cópia anterior em %s\n' "$checkpoint"
