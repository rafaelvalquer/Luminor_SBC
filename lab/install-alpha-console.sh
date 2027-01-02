#!/usr/bin/env bash
# Run as root while the caller holds ~/luminor-lab/aws-suite.lock.
set -euo pipefail
umask 077

# luminor-capability: management-preflight-v1
# luminor-capability: first-access-https-v2
validate_management=0
if [[ ${1:-} == --validate-management ]]; then
    [[ $# == 1 ]]
    validate_management=1
else
    release=${1:?informe o commit Git completo}
    source=$(realpath "${2:?informe o diretório do bundle verificado}")
    [[ $release =~ ^[0-9a-f]{40}$ ]]
fi
[[ $EUID == 0 ]]
[[ $(uname -m) == x86_64 ]]
root=/opt/luminor/sbc/alpha
config=/etc/luminor/sbc/alpha
state=/var/lib/luminor-sbc-alpha
destination=$root/releases/${release:-}
cluster=postgresql@17-main.service
api=luminor-sbc-api.service
agent=luminor-sbc-agent.service
target=luminor-sbc-alpha.target
deploy=luminor-sbc-deploy.service
recover=luminor-sbc-deploy-recover@.service
deploy_role=luminor_alpha_deploy
deploy_dsn=/etc/luminor/sbc/deploy-postgres-dsn
socket=/var/run/postgresql
db=luminor_alpha
role=luminor_alpha_api

if ((!validate_management)); then
    exec 8>/run/lock/luminor-sbc-alpha-install.lock
    flock -n 8 || { echo 'Outra instalacao Alpha esta em andamento.' >&2; exit 69; }
fi
management_env=$config/management.env
management_address=${LUMINOR_ALPHA_MANAGEMENT_ADDRESS:-}
if [[ -e $management_env || -L $management_env ]]; then
    [[ -f $management_env && ! -L $management_env &&
       $(stat -c '%u:%g:%a:%h' "$management_env") == 0:0:600:1 ]] || exit 69
    mapfile -t management_values <"$management_env"
    if [[ ${management_values[0]:-} != LUMINOR_ALPHA_MANAGEMENT_ADDRESS=* ]] ||
       ((${#management_values[@]} > 2)) ||
       { ((${#management_values[@]} == 2)) &&
         [[ ${management_values[1]} != LUMINOR_ALPHA_ACTIVATION_SOURCE=* ]]; }; then
        echo 'Configuração da interface de gestão inválida.' >&2
        exit 69
    fi
    retained_address=${management_values[0]#*=}
    if [[ ${management_address:-$retained_address} != "$retained_address" ]]; then
        echo 'Reconfigure o endereço de gestão e a confiança TLS em uma janela de manutenção.' >&2
        exit 69
    fi
    management_address=$retained_address
fi
previous=$(readlink "$root/current" || :)
if [[ $previous && $management_address && ! -f $management_env ]]; then
    echo 'Configure a interface HTTPS durante a instalação. A troca Alpha preserva os listeners existentes.' >&2
    exit 69
fi
discover_management=0
if [[ ! $management_address && ! $previous &&
      ! -e $management_env && ! -e $config/db-url && ! ${LUMINOR_ALPHA_EXPECT_CURRENT+x} ]]; then
    discover_management=1
fi
if [[ $management_address ]] || ((discover_management)); then
    management=$(python3 - "$management_address" "$discover_management" <<'PY'
import ipaddress
import json
import subprocess
import sys

address, discover = sys.argv[1:]
private = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def is_private(address):
    return any(address in network for network in private)


def is_public(address):
    return address.is_global and not address.is_multicast and not address.is_reserved


interfaces = json.loads(subprocess.check_output(["ip", "-j", "-4", "address", "show", "up"]))
assigned = {
    ipaddress.IPv4Address(details["local"])
    for interface in interfaces
    for details in interface.get("addr_info", [])
    if details.get("family") == "inet" and details.get("scope") == "global"
}
if discover == "1":
    public = {ip for ip in assigned if is_public(ip)}
    if not public:
        sys.exit(0)
    if len(public) != 1:
        sys.exit("Há vários IPv4 públicos. Informe LUMINOR_ALPHA_MANAGEMENT_ADDRESS.")
    address = str(public.pop())
try:
    listener = ipaddress.IPv4Address(address)
except ipaddress.AddressValueError:
    sys.exit("Informe um IPv4 para LUMINOR_ALPHA_MANAGEMENT_ADDRESS.")
if not (is_public(listener) or is_private(listener)) or listener not in assigned:
    sys.exit("O IPv4 de gestão precisa estar atribuído a uma interface ativa.")
print(listener)
PY
    )
    if [[ $management ]]; then
        management_address=$management
    fi
fi
if ((validate_management)); then exit 0; fi
if [[ ${LUMINOR_ALPHA_EXPECT_CURRENT+x} ]]; then
    if [[ ! $LUMINOR_ALPHA_EXPECT_CURRENT =~ ^releases/[0-9a-f]{40}$ ||
          $previous != "$LUMINOR_ALPHA_EXPECT_CURRENT" ]]; then
        echo 'A revisão Alpha ativa mudou antes da atualização.' >&2
        exit 69
    fi
    deployment_lock=/etc/luminor/sbc/opensips.cfg.deployment-lock
    if [[ -e $deployment_lock || -L $deployment_lock ]]; then
        [[ -f $deployment_lock && ! -L $deployment_lock &&
           $(stat -c '%u:%g:%a:%h' "$deployment_lock") == 0:0:600:1 ]] || exit 69
    fi
    exec 7<>"$deployment_lock"
    flock -n 7 || { echo 'Há uma publicação local em andamento.' >&2; exit 69; }
fi

(cd "$source" && sha256sum --strict --check --quiet SHA256SUMS)
[[ $(cat "$source/COMMIT") == "$release" ]]
management_dropin=/etc/systemd/system/$api.d/management.conf
legacy_credential='LoadCredential=initial_activation_code:/etc/luminor/sbc/alpha/initial-activation-code'
password_only=0
if [[ -f $source/installer/first-access-https-v2 ]]; then
    grep -Fxq 'first-access-https-v2' "$source/installer/first-access-https-v2"
    grep -Eq '^[0-9a-f]{64}  installer/first-access-https-v2$' "$source/SHA256SUMS"
    password_only=1
fi
if [[ $management_address && (-e $management_dropin || -L $management_dropin) ]]; then
    [[ -f $management_dropin && ! -L $management_dropin &&
       $(stat -c '%u:%g:%a:%h' "$management_dropin") == 0:0:644:1 ]] || exit 69
fi
credential_transition=
if [[ $management_address && -f $management_dropin ]]; then
    if grep -Fxq "$legacy_credential" "$management_dropin"; then
        if ((password_only)); then credential_transition=remove; fi
    elif ((!password_only)); then
        credential_transition=restore
    fi
fi
if [[ $management_address ]] && ((!password_only)); then
    legacy_code=$config/initial-activation-code
    if [[ ! -f $management_dropin || ! -f $legacy_code || -L $legacy_code ||
          $(stat -c '%u:%g:%a:%h' "$legacy_code") != 0:0:600:1 ||
          ${management_values[1]:-} != LUMINOR_ALPHA_ACTIVATION_SOURCE=?* ]]; then
        echo 'O Alpha anterior requer configuração legada de primeiro acesso. Use um pacote compatível com HTTPS sem código.' >&2
        exit 69
    fi
fi
for path in bin/goose bin/luminor-admin-bootstrap bin/luminor-management-api bin/luminor-node-agent \
    web/index.html opensips/compile-trunks.py opensips/templates/p0.cfg fixtures/p1-trunks.example.json \
    "units/$api" "units/$agent"; do
    test -f "$source/$path"
done
test -d "$source/migrations"
test -z "$(find "$source" ! -type d ! -type f -print -quit)"
(
    cd "$source"
    diff -q <(find migrations -type f -print | LC_ALL=C sort) \
        <(cut -c67- SHA256SUMS | sed -n '/^migrations\//p' | LC_ALL=C sort)
    if [[ -f migrate-alpha.sh || -f migrations/00023_packet_capture_permissions.sql ]]; then
        test -f migrate-alpha.sh
        [[ $(grep -Fxc migrate-alpha.sh <(cut -c67- SHA256SUMS)) == 1 ]]
    fi
)
if [[ ${LUMINOR_ALPHA_EXPECT_CURRENT+x} ]]; then
    active=$root/$previous
    [[ $(cat "$active/COMMIT") == "${previous##*/}" ]]
    (cd "$active" && sha256sum --strict --check --quiet SHA256SUMS)
    if ! diff -q \
        <(grep -E '^[0-9a-f]{64}  (migrations/|units/|sysusers/|migrate-alpha\.sh$|frontend\.env$)' "$active/SHA256SUMS" | LC_ALL=C sort) \
        <(grep -E '^[0-9a-f]{64}  (migrations/|units/|sysusers/|migrate-alpha\.sh$|frontend\.env$)' "$source/SHA256SUMS" | LC_ALL=C sort) >/dev/null; then
        echo 'A atualização isolada requer migrações, unidades e layout Alpha idênticos.' >&2
        exit 69
    fi
fi
if [[ -e $source/frontend.env ]]; then
    cmp -s "$source/frontend.env" <(printf '%s\n' \
        'LUMINOR_SBC_WEB_ROOT=/opt/luminor/sbc/alpha/current/web-console-v2')
    (
        cd "$source"
        diff -q <(find web-console-v2 -type f -print | LC_ALL=C sort) \
            <(cut -c67- SHA256SUMS | sed -n '/^web-console-v2\//p' | LC_ALL=C sort)
        for path in frontend.env web-console-v2/index.html bin/luminorctl bin/luminor-config-deploy \
            units/luminor-sbc-deploy.service units/luminor-sbc-deploy-recover@.service; do
            test -f "$path"
            grep -Fxq "$path" <(cut -c67- SHA256SUMS)
        done
    )
fi
deploy_available=0
if [[ -f $source/bin/luminor-config-deploy ]]; then
    deploy_units=0
    for unit in "$deploy" "$recover"; do
        if [[ -f $source/units/$unit || -f /usr/lib/systemd/system/$unit ||
              -f /etc/systemd/system/$unit ]]; then
            deploy_units=$((deploy_units + 1))
        fi
    done
    if ((deploy_units == 2)); then
        deploy_available=1
    elif ((deploy_units == 1)); then
        echo 'Instale as duas unidades de deploy e recuperação para completar a configuração do Alpha.' >&2
        exit 69
    else
        echo 'Bundle antigo sem unidades de deploy. A publicação requer o pacote de configuração atualizado.' >&2
    fi
fi
if ((!deploy_available)) && [[ -e /etc/systemd/system/$deploy.d/alpha.conf ||
    -L /etc/systemd/system/$deploy.d/alpha.conf ||
    -e /etc/systemd/system/$recover.d/alpha.conf ||
    -L /etc/systemd/system/$recover.d/alpha.conf ]]; then
    echo 'O Alpha instalado usa deploy. O bundle selecionado precisa manter binário e unidades de deploy.' >&2
    exit 69
fi

launcher=/usr/lib/luminor/sbc/opensips-runtime.sh
engine_dir=/usr/lib/luminor/sbc/opensips
launcher_manifest=/usr/lib/luminor/sbc/opensips-runtime-v1.sha256
ng_identity_manifest=/usr/lib/luminor/sbc/b2b-ng-context-identity-v1.sha256
ng_identity_env=/etc/luminor/sbc/ng-context-identity.env
ng_identity_modules=$(dpkg-query -W -f='${X-Luminor-B2B-NG-Identity}' luminor-sbc-opensips-modules 2>/dev/null || true)
ng_identity_config=$(dpkg-query -W -f='${X-Luminor-B2B-NG-Identity}' luminor-sbc-config 2>/dev/null || true)
ng_identity_runtime=0
registrant=0
shared_postgres=${LUMINOR_ALPHA_SHARED_POSTGRES:-0}
[[ $shared_postgres == 0 || ( $shared_postgres == 1 && ! $previous ) ]] || exit 69
registrant_dir=/etc/luminor/sbc
registrant_profile=$registrant_dir/registrant-profile.json
registrant_marker=$registrant_dir/registrant.enabled
registrant_bindings=$registrant_dir/registrant-bindings.json
if [[ -e $registrant_marker || -L $registrant_marker ]]; then
    if [[ ! -f $registrant_marker || -L $registrant_marker ||
          $(stat -c '%u:%g:%a:%h' "$registrant_marker") != 0:0:644:1 ||
          ! -f $registrant_bindings || -L $registrant_bindings ||
          $(stat -c '%u:%g:%a:%h' "$registrant_bindings") != 0:0:644:1 ]] ||
       ! printf 'registrant-unix-v1\n' | cmp -s -- "$registrant_marker" -; then
        echo 'Seleção gerenciada de REGISTER incompleta ou inválida.' >&2
        exit 69
    fi
    if [[ -e $registrant_profile || -L $registrant_profile ]]; then
        [[ -f $registrant_profile && ! -L $registrant_profile &&
           $(stat -c '%u:%g:%a:%h' "$registrant_profile") == 0:0:600:1 ]] || exit 69
    fi
    if ! python3 -B "$source/opensips/compile-trunks.py" --help | grep -- '--registrant-bindings' >/dev/null; then
        echo 'O Alpha selecionado não suporta o contrato REGISTER instalado.' >&2
        exit 69
    fi
    registrant=1
    shared_postgres=1
elif [[ -e $registrant_profile || -L $registrant_profile || -e $registrant_bindings || -L $registrant_bindings ]]; then
    echo 'Seleção gerenciada de REGISTER incompleta.' >&2
    exit 69
fi
if [[ $ng_identity_modules == v1 && $ng_identity_config == v1 && -f $ng_identity_manifest && ! -L $ng_identity_manifest ]]; then
    ng_identity_runtime=1
    if ! python3 -B "$source/opensips/compile-trunks.py" --help | grep -- '--ng-context-identity' >/dev/null; then
        echo 'O Alpha selecionado não suporta a identidade NG instalada.' >&2
        exit 69
    fi
    if [[ -e $ng_identity_env || -L $ng_identity_env ]]; then
        [[ -f $ng_identity_env && ! -L $ng_identity_env && $(stat -c '%u:%g:%a:%h' -- "$ng_identity_env") == 0:0:600:1 ]] &&
            printf '%s\n' 'LUMINOR_B2B_NG_CONTEXT_IDENTITY=1' | cmp -s -- "$ng_identity_env" - || exit 69
    elif [[ ${LUMINOR_B2B_NG_CONTEXT_IDENTITY:-0} != 1 ]]; then
        echo 'Conclua a transição coordenada de identidade NG antes de atualizar o Alpha.' >&2
        exit 69
    fi
elif [[ $ng_identity_modules || $ng_identity_config || -e $ng_identity_manifest || -L $ng_identity_manifest ||
        -e $ng_identity_env || -L $ng_identity_env ]]; then
    echo 'Conclua a instalação conjunta dos pacotes de identidade NG.' >&2
    exit 69
fi
package_query_status=0
package_info=$(dpkg-query -W -f='${db:Status-Status}\t${X-Luminor-OpenSIPS-Runtime}\n' \
    luminor-sbc-opensips-modules 2>/dev/null) || package_query_status=$?
if (( package_query_status > 1 )); then
    echo 'Não foi possível consultar os pacotes OpenSIPS instalados.' >&2
    exit 69
fi
IFS=$'\t' read -r modules_status runtime_kind <<<"$package_info"
if [[ -e /usr/lib/luminor/sbc/b2b-fixed-opus-v3.sha256 ]] &&
   ! python3 -B "$source/opensips/compile-trunks.py" --help | grep -Fq -- '--negotiated-v3'; then
    echo 'O Alpha selecionado precisa do compilador Opus W2 v3.' >&2
    exit 69
fi
if [[ -e /usr/lib/luminor/sbc/b2b-fixed-g722-v5.sha256 ]] &&
   ! python3 -B "$source/opensips/compile-trunks.py" --help | grep -Fq -- '--negotiated-v5'; then
    echo 'O Alpha selecionado precisa do compilador G.722 W2 v5.' >&2
    exit 69
fi
paired_runtime=0
validate_signaling_launcher() {
    local validator_user=nobody assignment raw_environment
    if ((registrant)); then
        local -a signaling_environment=() validation_environment=()
        raw_environment=$(systemctl show -P Environment luminor-sbc-signaling.service) || return
        read -r -a signaling_environment <<<"$raw_environment"
        for assignment in "${signaling_environment[@]}"; do
            case $assignment in
                LUMINOR_W2_STANDARD_AFFINITY=*|LUMINOR_RTCP_W2_DEFERRED=*|\
                LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL=*|LUMINOR_OBSERVABILITY_STORAGE=*|\
                LUMINOR_SIP_LADDER_BIND_CONTEXT=*|LUMINOR_SBC_SIP_METRICS=*|LUMINOR_SBC_SIP_METRICS_INTAKE=*)
                    validation_environment+=("$assignment") ;;
            esac
        done
        runuser -u opensips -- env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C.UTF-8 \
            "${validation_environment[@]}" \
            "$launcher" --check /etc/luminor/sbc/opensips.cfg
        return
    fi
    if id luminor-agent >/dev/null 2>&1; then validator_user=luminor-agent; fi
    runuser -u "$validator_user" -- "$launcher" --check /usr/share/luminor/sbc/examples/opensips.cfg
}
if [[ -n $runtime_kind || -e $launcher_manifest || -L $launcher_manifest ||
      -e $engine_dir/runtime-sha256.txt || -L $engine_dir/runtime-sha256.txt ||
      -e $engine_dir/opensips || -L $engine_dir/opensips ]] ||
   grep -Fqx 'paired_release=1' "$launcher" 2>/dev/null; then
    if [[ $modules_status != installed || $runtime_kind != ordered-media-shutdown-v1 ||
          $(dpkg-query -W -f='${db:Status-Status}' luminor-sbc-config 2>/dev/null) != installed ||
          ! -f $launcher || -L $launcher || $(stat -c '%u:%g:%a' -- "$launcher") != 0:0:755 ]] ||
       ! grep -Fqx 'paired_release=1' "$launcher"; then
        echo 'Conclua a instalação conjunta dos pacotes OpenSIPS e configuração antes de atualizar o Alpha.' >&2
        exit 69
    fi
    if ! launcher_digest=$(dpkg-query --control-show luminor-sbc-config md5sums |
        awk -v path="${launcher#/}" '$2 == path { print $1 }') ||
       [[ ! $launcher_digest =~ ^[0-9a-f]{32}$ ]] ||
       ! printf '%s  %s\n' "$launcher_digest" "$launcher" | md5sum --check --strict --status; then
        echo 'O launcher OpenSIPS instalado diverge do pacote de configuração.' >&2
        exit 69
    fi
    validate_signaling_launcher
    paired_runtime=1
fi
if ((ng_identity_runtime && !paired_runtime)); then
    if [[ ! -f $launcher || -L $launcher || $(stat -c '%u:%g:%a' -- "$launcher") != 0:0:755 ]] ||
       ! launcher_digest=$(dpkg-query --control-show luminor-sbc-config md5sums |
           awk '$2 == "usr/lib/luminor/sbc/opensips-runtime.sh" {print $1}') ||
       [[ ! $launcher_digest =~ ^[a-f0-9]{32}$ ]] ||
       ! printf '%s  %s\n' "$launcher_digest" "$launcher" | md5sum --check --strict --status; then
        echo 'O launcher OpenSIPS instalado diverge do pacote de configuração de identidade NG.' >&2
        exit 69
    fi
    validate_signaling_launcher
fi

if ! command -v pg_lsclusters >/dev/null || [[ ! -d /etc/postgresql/17/main ]]; then
    if [[ ${LUMINOR_ALPHA_EXPECT_CURRENT+x} ]]; then
        echo 'A atualização isolada do Alpha exige PostgreSQL já instalado.' >&2
        exit 69
    fi
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends postgresql-17 postgresql-client-17
fi
if ! cluster_port=$(pg_lsclusters --no-header | awk '$1==17 && $2=="main" { print $3 }'); then
    printf 'Falha ao consultar a porta configurada do cluster PostgreSQL 17/main.\n' >&2
    exit 1
fi
if [[ $cluster_port != 5432 ]]; then
    printf 'O console Alpha requer PostgreSQL 17/main na porta 5432. Porta detectada: %s.\n' \
        "${cluster_port:-cluster ausente}" >&2
    exit 1
fi

if [[ ${LUMINOR_ALPHA_EXPECT_CURRENT+x} ]] && ! systemctl is-active --quiet "$cluster"; then
    echo 'A atualização isolada requer o PostgreSQL em execução.' >&2
    exit 69
fi
install -d -m 0755 "$root" "$root/releases"
install -d -m 0700 "$config" "$state" "$state/backups"
if [[ ! -e $destination ]]; then
    incoming=$(mktemp -d "$root/releases/.incoming.XXXXXXXX")
    cp -R -- "$source/." "$incoming/"
    (cd "$incoming" && sha256sum --strict --check --quiet SHA256SUMS)
    chmod -R a+rX,go-w "$incoming"
    chmod 0755 "$incoming"
    mv -T "$incoming" "$destination"
else
    cmp "$source/SHA256SUMS" "$destination/SHA256SUMS"
    (cd "$destination" && sha256sum --strict --check --quiet SHA256SUMS)
fi
find "$destination/bin" -maxdepth 1 -type f -exec chmod 0755 -- {} +
if [[ -f $destination/opensips/opensips-runtime.sh ]]; then
    chmod 0755 "$destination/opensips/opensips-runtime.sh"
fi

select_release() {
    local temporary=$root/.current.$$
    ln -s "$1" "$temporary"
    mv -Tf "$temporary" "$root/current"
}

route_before=$(ip route show default)
links_before=$(ip -o link show)
engine_units=(luminor-sbc-signaling.service luminor-sbc-media.service)
if [[ $(systemctl show -P LoadState luminor-sbc-media-standard.service) == loaded ]]; then
    engine_units+=(luminor-sbc-media-standard.service)
fi
engines_before=$(systemctl show "${engine_units[@]}" -p ActiveState -p MainPID)
for path in /etc/luminor/sbc/opensips.cfg /etc/luminor/sbc/rtpengine.conf /etc/luminor/sbc/rtpengine-standard.conf; do
    [[ ! -f $path ]] || sha256sum "$path"
done >"$state/engine-config-before.sha256"

pg_root() { runuser -u postgres -- env PGHOST="$socket" PGPORT=5432 "$@"; }
psql() { pg_root psql -X --no-psqlrc --set=ON_ERROR_STOP=1 "$@"; }
if [[ ! ${LUMINOR_ALPHA_EXPECT_CURRENT+x} ]]; then systemctl start "$cluster"; fi
if ((registrant)) && [[ $(psql -At -c "SELECT count(*) FROM pg_database
    WHERE datname = 'luminor_registrant' AND pg_get_userbyid(datdba) = 'postgres'
    AND shobj_description(oid, 'pg_database') = 'luminor-sbc registrant-unix-v1'") != 1 ]]; then
    echo 'Não foi possível confirmar a base PostgreSQL gerenciada do REGISTER.' >&2
    exit 69
fi
if [[ ${LUMINOR_ALPHA_EXPECT_CURRENT+x} ]]; then
    if [[ $(psql -At --dbname="$db" -c "SELECT count(*) FROM luminor.configuration_deployments
        WHERE status IN ('pending', 'applying', 'recovery_required')") != 0 ]]; then
        echo 'Resolva a publicação Alpha pendente antes da atualização.' >&2
        exit 69
    fi
    expected_versions=$(find "$source/migrations" -maxdepth 1 -type f -name '*.sql' -printf '%f\n' |
        LC_ALL=C awk -F_ '$1 ~ /^[0-9]+$/ && $1 > 0 { print $1+0; next } { exit 1 }' | sort -n)
    applied_versions=$(psql -At --dbname="$db" -c 'SELECT version_id FROM (
        SELECT DISTINCT ON (version_id) version_id, is_applied
        FROM public.goose_db_version WHERE version_id > 0 ORDER BY version_id, id DESC
    ) ledger WHERE is_applied ORDER BY version_id')
    if [[ ! $expected_versions || $expected_versions != "$applied_versions" ]]; then
        echo 'O PostgreSQL precisa ter todas as migrações Alpha já aplicadas.' >&2
        exit 69
    fi
fi
if [[ -n $(psql -At -c "SELECT datname FROM pg_database
    WHERE datname NOT IN ('postgres', 'template0', 'template1', 'luminor_alpha')
      AND NOT ($registrant = 1 AND datname = 'luminor_registrant')
    LIMIT 1") ]]; then
    echo 'Use um cluster PostgreSQL 17/main dedicado ao console Alpha.' >&2
    exit 1
fi

ng_identity_smoke() (
    workspace=$(mktemp -d) || exit 1
    trap 'rm -f -- "$workspace/profile.json" "$workspace/opensips.cfg"; rmdir -- "$workspace"' EXIT
    artifact=$workspace/opensips.cfg
    profile=$source/fixtures/p1-trunks.example.json
    compiler_env=/etc/luminor/sbc/observability-compiler.env
    # Keep the smoke profile compatible with the Agent's media observation mode.
    if ((registrant)); then
        local active_digest profile_hex
        active_digest=$(sha256sum -- /etc/luminor/sbc/opensips.cfg | cut -d' ' -f1) || exit 1
        [[ $active_digest =~ ^[0-9a-f]{64}$ ]] || exit 1
        profile_hex=$(psql -At --dbname="$db" -c "SELECT
              CASE WHEN r.opensips_sha256 = '$active_digest' THEN encode(r.profile, 'hex') ELSE 'mismatch' END
            FROM luminor.configuration_deployments d
            JOIN luminor.configuration_revisions r ON r.id = d.revision_id
            WHERE d.status = 'applied' ORDER BY d.id DESC LIMIT 1") || exit 1
        if [[ $profile_hex == mismatch ]]; then
            echo 'A revisão aplicada diverge do artefato SIP usado pelo REGISTER.' >&2
            exit 1
        elif [[ $profile_hex ]]; then
            printf '%s\n' "$profile_hex" | python3 -B -c \
                'import sys; sys.stdout.buffer.write(bytes.fromhex(sys.stdin.read()))' >"$workspace/profile.json" || exit 1
            profile=$workspace/profile.json
        elif [[ -f $registrant_profile ]]; then
            profile=$registrant_profile
        else
            echo 'Publique uma revisão compatível com o REGISTER para validar a atualização Alpha.' >&2
            exit 1
        fi
    elif [[ -f $compiler_env ]] &&
        grep -q '^LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL=.' "$compiler_env"; then
        python3 -B - "$profile" >"$workspace/profile.json" <<'PY' || exit 1
import json
import sys

with open(sys.argv[1], encoding="utf-8") as fixture:
    profile = json.load(fixture)
profile["observability"] = {"level": "standard"}
json.dump(profile, sys.stdout)
PY
        profile=$workspace/profile.json
    fi
    curl -fsS --max-time 5 --unix-socket /run/luminor-sbc-agent/control.sock \
        --data-binary @"$profile" http://localhost/v1/config/compile >"$artifact" || exit 1
    if ((registrant)); then
        grep -Fqx '# luminor-requires: registrant-unix-v1' "$artifact" || exit 1
    fi
    if ((ng_identity_runtime)); then
        "$launcher" --check-ng-identity-artifact "$artifact"
    fi
)
administrative_units=("$target" "$api" "$agent")
if ((!registrant)); then administrative_units+=("$cluster"); fi
cluster_dropin=/etc/systemd/system/$cluster.d/luminor-alpha.conf
cluster_pid=$(systemctl show -P MainPID "$cluster")
shared_cluster_ready() {
    ((!registrant)) ||
        [[ $cluster_pid =~ ^[1-9][0-9]*$ &&
           $(systemctl show -P MainPID "$cluster") == "$cluster_pid" &&
           " $(systemctl show -P PartOf "$cluster") " != *" $target "* ]]
}
was_active=0
previous_ng_verified=0
if systemctl is-active --quiet "$api"; then
    was_active=1
    if ((ng_identity_runtime || registrant)) && [[ $previous =~ ^releases/[0-9a-f]{40}$ ]] && ng_identity_smoke; then
        previous_ng_verified=1
    fi
fi
if [[ ${LUMINOR_ALPHA_EXPECT_CURRENT+x} ]] &&
   ((!was_active || ((ng_identity_runtime || registrant) && !previous_ng_verified))); then
    echo 'A revisão Alpha ativa não passou na checagem de saúde para retorno.' >&2
    exit 69
fi
management_backup=
restore_api() {
    local status=$?
    if ((status != 0)) && [[ $management_backup ]]; then
        if ! mv -Tf -- "$management_backup" "$management_dropin" || ! systemctl daemon-reload; then
            systemctl stop "${administrative_units[@]}" || :
            echo 'Falha ao recuperar o perfil HTTPS anterior.' >&2
            exit "$status"
        fi
    fi
    if ((status != 0 && (ng_identity_runtime || registrant))); then
        systemctl stop "${administrative_units[@]}" || :
        if ((previous_ng_verified)) && select_release "$previous" &&
            systemctl daemon-reload && systemctl start "$target" && ng_identity_smoke &&
            shared_cluster_ready; then
            echo 'Alpha anterior recuperado com identidade NG verificada.' >&2
        else
            systemctl stop "${administrative_units[@]}" || :
            systemctl disable "$target" || :
            echo 'Alpha/Agent interrompidos: não foi comprovada a compatibilidade da recuperação com identidade NG.' >&2
        fi
        echo 'Verifique a compatibilidade do schema e o backup antes de recuperar os dados.' >&2
    elif [[ $status != 0 && -n $previous ]]; then
        select_release "$previous"
        systemctl stop "${administrative_units[@]}" || :
        if [[ $was_active == 1 ]]; then systemctl start "$target" || :; fi
        echo 'Verifique a compatibilidade do schema e o backup antes de recuperar os dados.' >&2
    fi
    exit "$status"
}
setting=/etc/postgresql/17/main/conf.d/luminor-alpha.conf
alpha_connections=16
shared_connections=100
postgres_connections=$alpha_connections
# REGISTER opens database connections from separate OpenSIPS workers.
if ((shared_postgres)); then postgres_connections=$shared_connections; fi
pending=$(mktemp)
cat >"$pending" <<PGCONF
listen_addresses = ''
max_connections = $postgres_connections
shared_buffers = 32MB
work_mem = 1MB
maintenance_work_mem = 16MB
max_parallel_workers = 0
jit = off
PGCONF
if ((registrant)) && ! cmp -s "$pending" "$setting"; then
    # An administrative update must not resize or restart a running REGISTER cluster.
    sed -i "s/^max_connections = $shared_connections$/max_connections = $alpha_connections/" "$pending"
    if ! cmp -s "$pending" "$setting"; then
        rm -f -- "$pending"
        echo 'O cluster do REGISTER requer configuração PostgreSQL estável durante a atualização Alpha.' >&2
        exit 69
    fi
fi
if ((registrant)) && [[ " $(systemctl show -P PartOf "$cluster") " == *" $target "* ]]; then
    if [[ ! -f $cluster_dropin || -L $cluster_dropin ||
          $(stat -c '%u:%g:%a:%h' "$cluster_dropin") != 0:0:644:1 ]] ||
       ! printf '[Unit]\nPartOf=%s\n' "$target" | cmp -s -- "$cluster_dropin" -; then
        echo 'O PostgreSQL do REGISTER ainda depende da parada do Alpha.' >&2
        exit 69
    fi
    detached=$(mktemp "${cluster_dropin%/*}/.luminor-alpha.XXXXXXXX")
    printf '[Unit]\n' >"$detached"
    chmod 0644 "$detached"
    mv -Tf -- "$detached" "$cluster_dropin"
    systemctl daemon-reload
fi
shared_cluster_ready || { echo 'Não foi possível preservar o PostgreSQL do REGISTER.' >&2; exit 69; }
trap restore_api EXIT
if [[ -n $previous ]]; then
    systemctl stop "${administrative_units[@]}"
fi
if ((registrant)); then
    if ! cmp -s "$pending" "$setting" || ! shared_cluster_ready; then
        rm -f -- "$pending"
        echo 'A configuração ou o processo PostgreSQL do REGISTER mudou durante a atualização Alpha.' >&2
        exit 69
    fi
elif ! cmp -s "$pending" "$setting"; then
    install -m 0644 "$pending" "$setting"
    systemctl restart "$cluster"
else
    systemctl start "$cluster"
fi
rm -f "$pending"
[[ -z $(psql -At -c 'show listen_addresses') ]]

if ! getent group luminor-control >/dev/null; then groupadd --system luminor-control; fi
if ! id luminor-agent >/dev/null 2>&1; then
    useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin --gid luminor-control luminor-agent
fi
if ! id "$role" >/dev/null 2>&1; then
    useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$role"
fi
psql -q <<'SQL'
SELECT 'CREATE ROLE luminor_alpha_api LOGIN'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'luminor_alpha_api') \gexec
SELECT 'CREATE DATABASE luminor_alpha'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'luminor_alpha') \gexec
REVOKE CONNECT, TEMP ON DATABASE luminor_alpha FROM PUBLIC;
GRANT CONNECT ON DATABASE luminor_alpha TO luminor_alpha_api;
SQL

if [[ -n $previous && $previous != "releases/$release" ]] ||
   [[ -z $previous && -f $destination/migrate-alpha.sh &&
      $(psql -At --dbname="$db" -c "SELECT to_regclass('public.goose_db_version') IS NOT NULL") == t ]]; then
    backup_origin=${previous##*/}
    backup=$(mktemp "$state/backups/$(date -u +%Y%m%dT%H%M%SZ)-${backup_origin:-pre-schema23}.XXXXXXXX")
    if ! pg_root pg_dump --format=custom --dbname="$db" >"$backup"; then
        rm -f "$backup"
        exit 1
    fi
fi

schema_dsn="host=$socket port=5432 dbname=$db user=postgres sslmode=disable"
if [[ ${LUMINOR_ALPHA_EXPECT_CURRENT+x} ]]; then
    printf 'Migrações Alpha conferidas no PostgreSQL.\n'
elif [[ -f $destination/migrate-alpha.sh ]]; then
    runuser -u postgres -- bash "$destination/migrate-alpha.sh" \
        "$destination/bin/goose" "$destination/migrations" "$schema_dsn"
else
    runuser -u postgres -- "$destination/bin/goose" -dir "$destination/migrations" postgres "$schema_dsn" up
fi
psql -q --dbname="$db" <<'SQL'
GRANT USAGE ON SCHEMA luminor TO luminor_alpha_api;
GRANT SELECT ON luminor.users, luminor.roles, luminor.role_permissions, luminor.sessions, luminor.user_totp TO luminor_alpha_api;
GRANT INSERT ON luminor.sessions, luminor.audit_events, luminor.user_totp TO luminor_alpha_api;
GRANT INSERT (username, password_hash, role_name) ON luminor.users TO luminor_alpha_api;
GRANT UPDATE (revoked_at) ON luminor.sessions TO luminor_alpha_api;
GRANT UPDATE ON luminor.user_totp TO luminor_alpha_api;
GRANT SELECT, INSERT ON luminor.configuration_revisions, luminor.configuration_validations, luminor.configuration_deployments TO luminor_alpha_api;
GRANT SELECT ON luminor.sip_trace, luminor.sip_trace_expired, luminor.cdr_milestone,
    luminor.call_routing_attempt, luminor.routing_admission TO luminor_alpha_api;
GRANT SELECT (node,boot,logical_call) ON luminor.commercial_session TO luminor_alpha_api;
GRANT SELECT (trace_id,id,observed_us,leg,direction,attempt,method,cseq,status,diagnostic_transport,diagnostic_sip_bytes)
    ON luminor.sip_trace_message TO luminor_alpha_api;
SQL
if [[ -f $destination/migrations/00024_initial_password.sql ]]; then
    psql -q --dbname="$db" -c 'GRANT EXECUTE ON FUNCTION luminor.complete_initial_password(bytea, text, bytea)
        TO luminor_alpha_api'
elif [[ $management_address ]]; then
    echo 'O pacote não suporta a ativação inicial com gestão HTTPS.' >&2
    exit 69
fi

create_if_absent() {
    local path=$1
    shift
    [[ ! -e $path ]] || return 0
    local temporary
    temporary=$(mktemp "$config/.credential.XXXXXXXX")
    "$@" >"$temporary"
    mv -T "$temporary" "$path"
}
create_if_absent "$config/db-url" printf '%s\n' "host=$socket port=5432 dbname=$db user=$role sslmode=disable"
create_if_absent "$config/totp-key" openssl rand -hex 32
if [[ $management_address ]]; then
    if [[ ! -e $config/management-cert.pem && ! -e $config/management-key.pem ]]; then
        tls_tmp=$(mktemp -d "$config/.management-tls.XXXXXXXX")
        if ! openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 365 -subj '/CN=Luminor SBC' \
            -addext "subjectAltName=IP:$management_address" -addext 'extendedKeyUsage=serverAuth' \
            -addext 'basicConstraints=critical,CA:FALSE' \
            -keyout "$tls_tmp/key.pem" -out "$tls_tmp/cert.pem" 2>"$tls_tmp/openssl.log"; then
            rm -f "$tls_tmp/"{cert.pem,key.pem,openssl.log}
            rmdir "$tls_tmp"
            echo 'Falha ao gerar o certificado HTTPS de gestão.' >&2
            exit 69
        fi
        install -m 0600 "$tls_tmp/key.pem" "$config/management-key.pem"
        install -m 0644 "$tls_tmp/cert.pem" "$config/management-cert.pem"
        rm -f "$tls_tmp/"{cert.pem,key.pem,openssl.log}
        rmdir "$tls_tmp"
    fi
    for tls_file in management-key.pem management-cert.pem; do
        tls_mode=600
        if [[ $tls_file == management-cert.pem ]]; then tls_mode=644; fi
        [[ -f $config/$tls_file && ! -L $config/$tls_file &&
           $(stat -c '%u:%g:%a:%h' "$config/$tls_file") == "0:0:$tls_mode:1" ]] || exit 69
    done
    create_if_absent "$management_env" printf '%s\n' "LUMINOR_ALPHA_MANAGEMENT_ADDRESS=$management_address"
fi
if [[ $(psql -At --dbname="$db" -c 'SELECT count(*) FROM luminor.users') == 0 ]]; then
    bootstrap="$destination/bin/luminor-admin-bootstrap"
    create_if_absent "$config/initial-admin-password" openssl rand -hex 32
    if [[ $management_address ]]; then
        # Retain the historical backup format. The HTTPS bootstrap has its own policy.
        pg_root env PGDATABASE="$db" PGUSER=postgres "$bootstrap" --username admin --require-password-change
    else
        pg_root env PGDATABASE="$db" PGUSER=postgres "$bootstrap" --username admin <"$config/initial-admin-password"
    fi
fi
runuser -u "$role" -- psql -XAt -h "$socket" -p 5432 -d "$db" \
    -c 'SELECT count(*) >= 1 FROM luminor.users' | grep -qx t

# The deploy service runs as root because applying a revision can restart signaling.
# Map only that local OS identity to a dedicated, restricted database role.
if ((deploy_available)); then
    deploy_managed=1
    deploy_connection="host=$socket port=5432 dbname=$db user=$deploy_role sslmode=disable"
    if [[ -e $deploy_dsn || -L $deploy_dsn ]]; then
        [[ -f $deploy_dsn && ! -L $deploy_dsn &&
           $(stat -c '%u:%g:%a' -- "$deploy_dsn") == 0:0:600 ]]
        if ! printf '%s\n' "$deploy_connection" | cmp -s - "$deploy_dsn"; then
            deploy_managed=0
            echo 'Credencial de deploy personalizada preservada; valide sua conectividade e permissões antes da publicação.' >&2
        fi
    fi
    if ((deploy_managed)); then
        (
        psql -q <<'SQL'
SELECT 'CREATE ROLE luminor_alpha_deploy LOGIN'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'luminor_alpha_deploy') \gexec
SQL
        [[ $(psql -At -c "SELECT NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls) AND rolcanlogin AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid OR roleid = r.oid) FROM pg_roles r WHERE rolname = 'luminor_alpha_deploy'") == t ]]
        psql -q -c 'GRANT CONNECT ON DATABASE luminor_alpha TO luminor_alpha_deploy'
        psql -q --dbname="$db" <<'SQL'
GRANT USAGE ON SCHEMA luminor TO luminor_alpha_deploy;
GRANT SELECT ON luminor.configuration_revisions, luminor.configuration_validations, luminor.configuration_deployments TO luminor_alpha_deploy;
GRANT UPDATE (status, finished_at) ON luminor.configuration_deployments TO luminor_alpha_deploy;
GRANT INSERT (actor_id, event_type, configuration_revision_id) ON luminor.audit_events TO luminor_alpha_deploy;
SQL
        hba=$(psql -At -c 'show hba_file')
        ident=$(psql -At -c 'show ident_file')
        for path in "$hba" "$ident"; do
            [[ -f $path && ! -L $path && $(realpath "$path") == "$path" ]]
        done
        [[ $hba == /etc/postgresql/17/main/pg_hba.conf &&
           $ident == /etc/postgresql/17/main/pg_ident.conf ]]
        hba_rule='local luminor_alpha luminor_alpha_deploy peer map=luminor_alpha_deploy'
        ident_rule='luminor_alpha_deploy root luminor_alpha_deploy'
        mapping_count=$(psql -At -c "SELECT count(*) FROM pg_ident_file_mappings WHERE map_name = 'luminor_alpha_deploy'")
        [[ $(psql -At -c "SELECT count(*) = 0 FROM pg_ident_file_mappings WHERE map_name = 'luminor_alpha_deploy' AND (sys_name <> 'root' OR pg_username <> 'luminor_alpha_deploy')") == t && $mapping_count -le 1 ]]
        backup_dir=$(mktemp -d "$config/.deploy-pg.XXXXXXXX")
        cp -p -- "$hba" "$ident" "$backup_dir/"
        restore_auth() {
            local status=$?
            if ((status != 0)); then
                if ! { cp -p -- "$backup_dir/pg_hba.conf" "$hba" &&
                    cp -p -- "$backup_dir/pg_ident.conf" "$ident" &&
                    systemctl reload "$cluster"; }; then
                    echo "Falha ao restaurar autenticação PostgreSQL; backup preservado em $backup_dir." >&2
                    exit 69
                fi
            fi
            rm -f -- "$backup_dir/pg_hba.conf" "$backup_dir/pg_ident.conf"
            rmdir -- "$backup_dir"
            exit "$status"
        }
        trap restore_auth EXIT
        if ((mapping_count == 0)); then
            pending=$(mktemp "$(dirname "$ident")/.luminor-ident.XXXXXXXX")
            { cat -- "$ident"; printf '\n%s\n' "$ident_rule"; } >"$pending"
            chmod --reference="$ident" "$pending"
            chown --reference="$ident" "$pending"
            mv -Tf -- "$pending" "$ident"
        fi
        if [[ $(head -n 1 -- "$hba") != "$hba_rule" ]]; then
            pending=$(mktemp "$(dirname "$hba")/.luminor-hba.XXXXXXXX")
            { printf '%s\n' "$hba_rule"; awk -v rule="$hba_rule" '$0 != rule' "$hba"; } >"$pending"
            chmod --reference="$hba" "$pending"
            chown --reference="$hba" "$pending"
            mv -Tf -- "$pending" "$hba"
        fi
        [[ $(psql -At -c 'SELECT count(*) = 0 FROM pg_hba_file_rules WHERE error IS NOT NULL') == t ]]
        [[ $(psql -At -c 'SELECT count(*) = 0 FROM pg_ident_file_mappings WHERE error IS NOT NULL') == t ]]
        [[ $(psql -At -c "SELECT count(*) = 1 AND bool_and(sys_name = 'root' AND pg_username = 'luminor_alpha_deploy') FROM pg_ident_file_mappings WHERE map_name = 'luminor_alpha_deploy'") == t ]]
        systemctl reload "$cluster"
        for attempt in {1..20}; do
            if /usr/bin/psql -XAt -w -h "$socket" -p 5432 -U "$deploy_role" -d "$db" \
                -c 'SELECT current_user' 2>/dev/null | grep -Fxq "$deploy_role"; then break; fi
            sleep .1
        done
        /usr/bin/psql -XAt -w -h "$socket" -p 5432 -U "$deploy_role" -d "$db" \
            -c 'SELECT current_user' | grep -Fxq "$deploy_role"
        create_if_absent "$deploy_dsn" printf '%s\n' "$deploy_connection"
        )
    fi
fi

if [[ ! ${LUMINOR_ALPHA_EXPECT_CURRENT+x} ]]; then
cat >/etc/systemd/system/"$target" <<'UNIT'
[Unit]
Description=Luminor SBC console Alpha de laboratório
Requires=luminor-sbc-api.service
After=luminor-sbc-api.service

[Install]
WantedBy=multi-user.target
UNIT

for unit in "$api" "$agent"; do
    install -m 0644 "$source/units/$unit" "/etc/systemd/system/$unit"
    install -d -m 0755 "/etc/systemd/system/$unit.d"
done
if ((deploy_available)); then
    # Older unit definitions require this file even without custom settings.
    if [[ ! -e /etc/luminor/sbc/agent.env && ! -L /etc/luminor/sbc/agent.env ]]; then
        create_if_absent /etc/luminor/sbc/agent.env printf '%s' ''
    fi
    for unit in "$deploy" "$recover"; do
        # Keep locally supplied base units, but allow new Alpha bundles to
        # provide the units on systems without a configuration package.
        if [[ ! -f /etc/systemd/system/$unit && ! -f /usr/lib/systemd/system/$unit ]]; then
            install -m 0644 "$source/units/$unit" "/etc/systemd/system/$unit"
        fi
        install -d -m 0755 "/etc/systemd/system/$unit.d"
        {
            printf '[Service]\nExecStart=\n'
            printf 'ExecStart=/opt/luminor/sbc/alpha/current/bin/luminor-config-deploy'
            if [[ $unit == "$recover" ]]; then printf ' recover %%i'; fi
            printf '\n'
        } >"/etc/systemd/system/$unit.d/alpha.conf"
        chmod 0644 "/etc/systemd/system/$unit.d/alpha.conf"
    done
fi
install -d -m 0755 "/etc/systemd/system/$cluster.d"

printf '[Unit]\n' >"$cluster_dropin"
if ((!shared_postgres)); then printf 'PartOf=%s\n' "$target" >>"$cluster_dropin"; fi

cat >/etc/systemd/system/"$agent.d"/alpha.conf <<'UNIT'
[Unit]
PartOf=luminor-sbc-alpha.target

[Service]
ExecStart=
ExecStart=/opt/luminor/sbc/alpha/current/bin/luminor-node-agent
Environment=GOMAXPROCS=2 GOMEMLIMIT=48MiB
BindReadOnlyPaths=/opt/luminor/sbc/alpha/current/opensips:/opt/luminor/sbc/lib/opensips
UNIT
if (( ! paired_runtime && ! ng_identity_runtime )); then
    printf 'BindReadOnlyPaths=-/opt/luminor/sbc/alpha/current/opensips/opensips-runtime.sh:%s\n' "$launcher" \
        >>"/etc/systemd/system/$agent.d/alpha.conf"
fi

if ((ng_identity_runtime)); then
    if [[ ! -e $ng_identity_env ]]; then
        (
            temporary=$(mktemp -- /etc/luminor/sbc/.ng-identity.XXXXXXXX)
            trap 'rm -f -- "$temporary"' EXIT
            printf '%s\n' 'LUMINOR_B2B_NG_CONTEXT_IDENTITY=1' >"$temporary"
            chown 0:0 -- "$temporary"
            mv -T --no-copy --update=none-fail -- "$temporary" "$ng_identity_env"
        )
    fi
    for unit in "$agent" "$deploy" "$recover" luminor-sbc-signaling.service; do
        directory=/etc/systemd/system/$unit.d
        install -d -m 0755 "$directory"
        printf '[Service]\nEnvironmentFile=%s\n' "$ng_identity_env" >"$directory/ng-context-identity.conf"
        chmod 0644 "$directory/ng-context-identity.conf"
    done
fi

cat >/etc/systemd/system/"$api.d"/alpha.conf <<'UNIT'
[Unit]
Requires=postgresql@17-main.service luminor-sbc-agent.service
After=postgresql@17-main.service luminor-sbc-agent.service
PartOf=luminor-sbc-alpha.target

[Service]
DynamicUser=no
User=luminor_alpha_api
LoadCredential=
LoadCredential=db_url:/etc/luminor/sbc/alpha/db-url
LoadCredential=totp_key:/etc/luminor/sbc/alpha/totp-key
ExecStart=
Environment=LUMINOR_SBC_WEB_ROOT=/opt/luminor/sbc/alpha/current/web
EnvironmentFile=-/opt/luminor/sbc/alpha/current/frontend.env
ExecStart=/opt/luminor/sbc/alpha/current/bin/luminor-management-api --web-root ${LUMINOR_SBC_WEB_ROOT}
Environment=GOMAXPROCS=2 GOMEMLIMIT=96MiB
UNIT
chmod 0644 "/etc/systemd/system/$target" "/etc/systemd/system/$api.d/alpha.conf" \
    "/etc/systemd/system/$agent.d/alpha.conf" "/etc/systemd/system/$cluster.d/luminor-alpha.conf"
fi

if [[ $credential_transition ]]; then
    temporary=$(mktemp "${management_dropin%/*}/.management.XXXXXXXX")
    backup=$(mktemp "${management_dropin%/*}/.previous.XXXXXXXX")
    cp -p -- "$management_dropin" "$backup"
    management_backup=$backup
    if [[ $credential_transition == remove ]]; then
        awk -v credential="$legacy_credential" '$0 != credential' "$management_dropin" >"$temporary"
    else
        cat "$management_dropin" >"$temporary"
        printf '\n[Service]\n%s\n' "$legacy_credential" >>"$temporary"
    fi
    chmod 0644 "$temporary"
    mv -Tf -- "$temporary" "$management_dropin"
elif [[ $management_address && ! -e $management_dropin && ! -L $management_dropin ]]; then
    install -d -m 0755 -- "${management_dropin%/*}"
    temporary=$(mktemp "${management_dropin%/*}/.management.XXXXXXXX")
    cat >"$temporary" <<'UNIT'
[Unit]
Wants=network-online.target
After=network-online.target

[Service]
EnvironmentFile=/etc/luminor/sbc/alpha/management.env
LoadCredential=management_cert:/etc/luminor/sbc/alpha/management-cert.pem
LoadCredential=management_key:/etc/luminor/sbc/alpha/management-key.pem
UNIT
    chmod 0644 "$temporary"
    mv -Tf "$temporary" "$management_dropin"
fi
select_release "releases/$release"
systemctl daemon-reload
systemd-analyze verify "$agent" "$api" "$target"
if ((deploy_available)); then systemd-analyze verify "$deploy" luminor-sbc-deploy-recover@1.service; fi
systemctl stop "$agent"
if [[ ! ${LUMINOR_ALPHA_EXPECT_CURRENT+x} ]]; then systemctl enable "$target"; fi
systemctl start "$api" "$target"
alpha_ready=0
for attempt in {1..30}; do
    if curl --fail --silent --max-time 2 http://127.0.0.1:8080/ | grep 'Luminor SBC' >/dev/null; then
        alpha_ready=1
        break
    fi
    sleep 1
done
if ((!alpha_ready)); then
    echo 'O Console Alpha não apresentou a interface esperada após a ativação.' >&2
    exit 69
fi
curl --fail --silent --output /dev/null --write-out 'HTTP localhost 8080: %{http_code}\n' \
    --max-time 3 http://127.0.0.1:8080/
listeners=$(ss -Hltn '( sport = :8080 )' | awk '{print $4}' | LC_ALL=C sort)
if [[ $management_address ]]; then
    expected_listeners=$(printf '%s\n' 127.0.0.1:8080 "$management_address:8080" | LC_ALL=C sort)
    [[ $listeners == "$expected_listeners" ]]
    curl --fail --silent --show-error --output /dev/null --write-out 'HTTPS gestão 8080: %{http_code}\n' \
        --cacert "$config/management-cert.pem" --max-time 3 "https://$management_address:8080/"
    printf '%s\n' "Console de gestão: https://$management_address:8080" \
        "Certificado público: $config/management-cert.pem"
    if [[ $(psql -At --dbname="$db" -c 'SELECT count(*) FROM luminor.users WHERE password_change_required') != 0 ]]; then
        printf '%s\n' 'Entre como admin com a senha inicial e troque-a imediatamente.'
    fi
else
    [[ $listeners == 127.0.0.1:8080 ]]
    printf '%s\n' 'Console local: http://127.0.0.1:8080/'
fi
if ((ng_identity_runtime || registrant)); then
    ng_identity_smoke
fi
[[ -z $(ss -Hltn '( sport = :5432 )') ]]
[[ $(ip route show default) == "$route_before" ]]
[[ $(ip -o link show) == "$links_before" ]]
[[ $(systemctl show "${engine_units[@]}" -p ActiveState -p MainPID) == "$engines_before" ]]
shared_cluster_ready
if [[ -s $state/engine-config-before.sha256 ]]; then sha256sum -c "$state/engine-config-before.sha256"; fi
systemctl is-active "$target" "$api" "$agent" "$cluster"
if [[ ! ${LUMINOR_ALPHA_EXPECT_CURRENT+x} ]]; then systemctl is-enabled "$target"; fi
printf 'Release instalada: %s\n' "$release"
trap - EXIT
if [[ $management_backup ]]; then rm -f -- "$management_backup"; fi
