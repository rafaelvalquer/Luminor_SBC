#!/bin/sh
# Este fragmento é carregado pelo perfil de login após ativação explícita.
case $- in
    *i*) ;;
    *) return 0 ;;
esac
case $0 in
    -*) ;;
    *)
        [ -n "${BASH_VERSION-}" ] && shopt -q login_shell || return 0
        ;;
esac
[ -t 0 ] && [ -t 1 ] || return 0
[ -z "${SSH_ORIGINAL_COMMAND-}" ] || return 0
[ -x /opt/luminor/sbc/bin/luminorctl ] || return 0
/opt/luminor/sbc/bin/luminorctl banner --login 2>/dev/null || :
