#!/usr/bin/env bash
# Validate a packaged routing revision through the real systemd deploy executor.
set -euo pipefail
umask 077
[[ ( $# == 4 || $# == 6 ) && $EUID == 0 ]] || {
    echo 'Usage: sudo bash lab/verify-routing-v2-systemd.sh EXTRACTED_ALPHA_BUNDLE MODULE_DEB MODULE_SHA NEW_EVIDENCE_DIR [CONFIG_DEB CONFIG_SHA]' >&2
    exit 2
}
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
bundle=$(realpath -e -- "$1")
module_package=$(realpath -e -- "$2")
module_sha=$3
out=$(realpath -m -- "$4")
pg=/usr/lib/postgresql/17/bin
browser=${LUMINOR_LAB_SYSTEMD_BROWSER:-0}
collector=${LUMINOR_LAB_SYSTEMD_METRICS_CREDENTIAL:-0}
collection=${LUMINOR_LAB_SYSTEMD_COLLECTION_METRICS:-0}
prometheus_bin=${LUMINOR_LAB_SYSTEMD_PROMETHEUS_BIN_DIR:-}
sip_exporter=${LUMINOR_LAB_SYSTEMD_SIP_EXPORTER_DEB_DIR:-}
sip_config_deb=${LUMINOR_LAB_SYSTEMD_SIP_CONFIG_DEB:-}
sip_config_sha=${LUMINOR_LAB_SYSTEMD_SIP_CONFIG_SHA:-}
sip_intake=${LUMINOR_LAB_SYSTEMD_SIP_INTAKE:-0}
[[ $sip_intake == 0 || ( $sip_intake == 1 && $sip_exporter ) ]]
if [[ $sip_exporter || $sip_config_deb || $sip_config_sha ]]; then
    [[ $collector == 1 && $# == 4 && $sip_exporter && $sip_config_deb ]]
    [[ $sip_config_sha =~ ^[[:xdigit:]]{64}$ ]]
    sip_exporter=$(realpath -e -- "$sip_exporter")
    sip_config_deb=$(realpath -e -- "$sip_config_deb")
fi
[[ $collection == 0 || ( $collection == 1 && $collector == 1 && $prometheus_bin ) ]]
prometheus_env=()
if [[ $prometheus_bin ]]; then
    [[ $collector == 1 && -x $prometheus_bin/prometheus && -x $prometheus_bin/promtool ]]
    prometheus_bin=$(realpath -e -- "$prometheus_bin")
fi
[[ $browser == 0 || ( $browser == 1 && $# == 4 && -n ${SUDO_USER:-} && $SUDO_USER != root ) ]]
signaling=luminor-sbc-signaling.service
media=luminor-sbc-media.service
agent=luminor-routing-v2-lab-agent.service
deploy=luminor-routing-v2-lab-deploy.service
units=/run/systemd/system
main_config=/etc/luminor/sbc
main_socket=/run/luminor-sbc-agent/control.sock

[[ $(ps -p 1 -o comm=) == systemd && $(dpkg --print-architecture) == amd64 ]]
[[ $(. /etc/os-release; printf '%s:%s' "$ID" "$VERSION_ID") == debian:13 ]]
[[ $module_sha =~ ^[[:xdigit:]]{64}$ ]]
[[ $(dpkg-deb -f "$module_package" Package) == luminor-sbc-opensips-modules &&
   $(dpkg-deb -f "$module_package" Architecture) == amd64 ]]
printf '%s  %s\n' "$module_sha" "$module_package" | sha256sum --check --strict
config_package=
if (( $# == 6 )); then
    config_package=$(realpath -e -- "$5")
    [[ $6 =~ ^[[:xdigit:]]{64}$ ]]
    printf '%s  %s\n' "$6" "$config_package" | sha256sum --check --strict
    [[ $(dpkg-deb -f "$config_package" Package) == luminor-sbc-config &&
       $(dpkg-deb -f "$config_package" Version) == "$(dpkg-deb -f "$module_package" Version)" &&
       $(dpkg-deb -f "$config_package" Architecture) == all ]]
fi
for tool in ip systemctl runuser curl python3 openssl tshark tcpdump sipp ffmpeg; do command -v "$tool" >/dev/null; done
if [[ $browser == 1 ]]; then command -v socat >/dev/null; fi
for tool in initdb pg_ctl createdb psql; do test -x "$pg/$tool"; done
id luminor-agent >/dev/null
getent group luminor-control >/dev/null
for tool in goose luminor-config-deploy luminor-management-api luminor-admin-bootstrap luminor-node-agent; do
    test -x "$bundle/bin/$tool"
done
(cd -- "$bundle" && sha256sum --check --strict --status SHA256SUMS)
exec 9>/run/lock/luminor-routing-v2-systemd.lock
flock -n 9
for unit in "$signaling" "$media"; do
    # Fail closed if the package unit can start against the host network.
    [[ $(systemctl show "$unit" -p LoadState --value) == loaded ]]
    [[ $(systemctl show "$unit" -p ActiveState --value) == inactive ]]
    [[ $(systemctl show "$unit" -p NetworkNamespacePath --value) == /run/netns/luminor-p3-acceptance ]]
done
[[ ! -e /run/netns/luminor-p3-acceptance ]]
for unit in "$agent" "$deploy"; do
    [[ $(systemctl show "$unit" -p LoadState --value) == not-found && ! -e $units/$unit ]]
done
# ConditionPathExists is evaluated by the manager before service mounts exist.
test -f "$main_config/opensips.cfg"
test -f "$main_config/rtpengine.conf"
test -S "$main_socket"
mkdir -m 0700 -- "$out"
# Keep PostgreSQL on disk. PrivateTmp also rules out /var/tmp for service files.
work=$(mktemp -d /var/lib/luminor-routing-v2.XXXXXXXX)
ns=${work##*/}
dropin=99-zz-$ns.conf
ns_created= pg_started= api= api_unit= bridge= engines_ready= units_written=
nsrun() { ip netns exec "$ns" "$@"; }
cleanup() {
    local status=$?
    set +e
    if [[ $bridge ]]; then kill -TERM "$bridge"; wait "$bridge"; fi
    if [[ $api ]]; then kill -TERM "$api"; wait "$api"; fi
    if [[ $api_unit ]]; then
        if [[ $(systemctl show "$api_unit" -p LoadState --value) != not-found ]]; then
            systemctl stop "$api_unit" || status=1
        fi
        for _ in {1..20}; do
            [[ $(systemctl show "$api_unit" -p LoadState --value) != not-found ]] || break
            sleep .1
        done
        [[ $(systemctl show "$api_unit" -p LoadState --value) == not-found ]] || status=1
    fi
    if [[ $engines_ready ]]; then
        systemctl stop "$signaling" "$media" "$deploy" "$agent" || status=1
        journalctl --no-pager -b -u "$deploy" > "$out/deploy-journal.txt"
    fi
    if [[ $pg_started ]]; then nsrun runuser -u postgres -- "$pg/pg_ctl" -D "$work/db" -m fast -w stop || status=1; fi
    if [[ $units_written ]]; then
        rm -f -- "$units/$agent" "$units/$deploy" "$units/$media.d/$dropin" "$units/$signaling.d/$dropin"
        systemctl daemon-reload || status=1
    fi
    if [[ $ns_created ]]; then
        if [[ $prometheus_bin ]]; then
            local pid
            for pid in $(ip netns pids "$ns"); do
                if [[ $(readlink "/proc/$pid/exe") == "$prometheus_bin/prometheus" ]]; then
                    kill -TERM "$pid"
                    status=1
                fi
            done
            for _ in {1..30}; do
                [[ -n $(ip netns pids "$ns") ]] || break
                sleep .1
            done
            [[ -z $(ip netns pids "$ns") ]] || status=1
        fi
        ip netns del "$ns" || status=1
    fi
    rm -rf -- "$work"
    sha256sum -c "$out/host-config-before.sha256" > "$out/host-config-after.txt" || status=1
    exit "$status"
}
sha256sum "$main_config/opensips.cfg" "$main_config/rtpengine.conf" > "$out/host-config-before.sha256"
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
chmod 0755 "$work"
dpkg-query -W -f='${Package} ${Version} ${Architecture}\n' opensips luminor-sbc-opensips-modules luminor-sbc-rtpengine > "$out/versions.txt"
dpkg-deb -f "$module_package" Package Version Architecture Depends >> "$out/versions.txt"
dpkg-deb -x "$module_package" "$work/module-package"
module_dir=/usr/lib/luminor/sbc/opensips/modules
candidate_modules=$work/module-package$module_dir
(cd -- "$candidate_modules" && sha256sum --check --strict module-sha256.txt) > "$out/modules.txt"
printf '%s  %s\n' "$module_sha" "$module_package" > "$out/module-package.sha256"
runtime_path=/usr/lib/luminor/sbc
module_bind=$candidate_modules:$module_dir
compiler_source=$bundle/opensips
retry_args=()
if [[ $sip_exporter ]]; then
    sip_package_copy="$work/sip-config.deb"
    install -m 0600 -- "$sip_config_deb" "$sip_package_copy"
    printf '%s  %s\n' "$sip_config_sha" "$sip_package_copy" | sha256sum --check --strict
    [[ $(dpkg-deb -f "$sip_package_copy" Package) == luminor-sbc-config &&
       $(dpkg-deb -f "$sip_package_copy" Architecture) == all ]]
    sip_config_depends=", $(dpkg-deb -f "$sip_package_copy" Depends),"
    opensips_modules_version=$(dpkg-deb -f "$module_package" Version)
    rtpengine_version=$(dpkg-query -W -f='${Version}' luminor-sbc-rtpengine)
    [[ $sip_config_depends == *", luminor-sbc-opensips-modules (= $opensips_modules_version),"* &&
       $sip_config_depends == *", luminor-sbc-rtpengine (= $rtpengine_version),"* ]] || {
        echo 'The SIP exporter config package does not pin the supplied OpenSIPS modules and installed RTPengine' >&2
        exit 2
    }
    dpkg-deb -x "$sip_package_copy" "$work/sip-config-package"
    sha256sum "$sip_package_copy" > "$out/sip-config-package.sha256"
    install -d -m 0755 "$work/sip-debs" "$work/sip-stock"
    install -m 0644 -- "$sip_exporter/"{opensips-http-modules_3.6.10-1_amd64.deb,opensips-prometheus-module_3.6.10-1_amd64.deb,libmicrohttpd12t64_1.0.1-4_amd64.deb} "$work/sip-debs/"
    (cd "$work/sip-debs" && sha256sum --check --strict <<'SUMS'
d0c8fa735627dad843da4a3881d9695d49f9e6bacf908fdf443b61d9c12f172b  opensips-http-modules_3.6.10-1_amd64.deb
a7c8a63ba378ec6da88855cac795b3b16c60a933b108d3792b9965cfee991c8a  opensips-prometheus-module_3.6.10-1_amd64.deb
e4161f63d26b4835a79b936f50b4cc90fb10b718f3b6623ac609856adde4c76b  libmicrohttpd12t64_1.0.1-4_amd64.deb
SUMS
    ) > "$out/sip-exporter-packages.txt"
    for package in "$work/sip-debs/"*.deb; do dpkg-deb -x "$package" "$work/sip-extracted"; done
    stock_modules=/usr/lib/x86_64-linux-gnu/opensips/modules
    cp -a -- "$stock_modules/." "$work/sip-stock/"
    install -m 0644 -- "$work/sip-extracted$stock_modules/"{httpd,prometheus}.so "$work/sip-stock/"
    sip_runtime="$work/sip-config-package$runtime_path/opensips-runtime.sh"
    test -x "$sip_runtime"
fi
if [[ $config_package ]]; then
    dpkg-deb -x "$config_package" "$work/config-package"
    printf '%s  %s\n' "$6" "$config_package" > "$out/config-package.sha256"
    installed_runtime=$work/config-package$runtime_path
    projected_runtime=$work/runtime
    install -d -m 0755 "$projected_runtime/opensips"
    install -m 0755 "$installed_runtime/opensips-runtime.sh" "$projected_runtime/"
    manifest=$projected_runtime/retry-caller-id-v1.sha256
    install -m 0644 "$installed_runtime/retry-caller-id-v1.sha256" "$manifest"
    mv -- "$candidate_modules" "$projected_runtime/opensips/modules"
    module_bind=$projected_runtime:$runtime_path
    compiler_source=$work/config-package/opt/luminor/sbc/lib/opensips
    retry_args=("$manifest")
fi
install -d -m 0755 "$work/bin" "$work/compiler"
install -m 0755 -- "$bundle/bin/"{goose,luminor-config-deploy,luminor-management-api,luminor-admin-bootstrap,luminor-node-agent} "$work/bin/"
cp -a -- "$compiler_source/." "$work/compiler/"
chmod -R a+rX "$work/compiler"
python3 "$repo/lab/render-p0.py" --uac 192.168.56.10 --sbc 192.168.56.20 --uas 192.168.56.30 --out "$work/config"
chmod 0755 "$work/config"
chmod 0644 "$work/config/"{opensips.cfg,rtpengine.conf}
touch "$work/config/$ns"
install -d -m 0700 -o postgres -g postgres "$work/db"
ip netns add "$ns"
ns_created=1
ip -n "$ns" link set lo up
for addr in 192.168.56.10 192.168.56.20 192.168.56.30 192.168.56.31 192.168.56.32; do
    ip -n "$ns" addr add "$addr/32" dev lo
done
[[ $(ip -n "$ns" -o link show | wc -l) == 1 && -z $(ip -n "$ns" route show default) ]]
nsrun runuser -u postgres -- "$pg/initdb" -D "$work/db" --auth-host=trust --auth-local=peer > "$out/initdb.log"
nsrun runuser -u postgres -- "$pg/pg_ctl" -D "$work/db" -o "-h 127.0.0.1 -k $work/db" -l "$work/db/postgres.log" -w start
pg_started=1
export PGHOST=127.0.0.1 PGUSER=postgres PGDATABASE=luminor_routing_v2_lab
nsrun "$pg/createdb" "$PGDATABASE"
nsrun "$work/bin/goose" -dir "$bundle/migrations" postgres 'sslmode=disable' up > "$out/migrations.log" 2>&1
nsrun "$pg/psql" -Xq -v ON_ERROR_STOP=1 <<'SQL'
CREATE ROLE routing_lab_api LOGIN;
CREATE ROLE routing_lab_deploy LOGIN;
GRANT USAGE ON SCHEMA luminor TO routing_lab_api, routing_lab_deploy;
GRANT SELECT ON luminor.users, luminor.roles, luminor.role_permissions, luminor.sessions, luminor.user_totp TO routing_lab_api;
GRANT INSERT ON luminor.sessions, luminor.audit_events TO routing_lab_api;
GRANT UPDATE (revoked_at) ON luminor.sessions TO routing_lab_api;
GRANT SELECT, INSERT ON luminor.configuration_revisions, luminor.configuration_validations,
    luminor.configuration_deployments TO routing_lab_api;
GRANT SELECT ON luminor.configuration_revisions, luminor.configuration_validations,
    luminor.configuration_deployments TO routing_lab_deploy;
GRANT UPDATE (status, finished_at) ON luminor.configuration_deployments TO routing_lab_deploy;
GRANT INSERT ON luminor.audit_events TO routing_lab_deploy;
SQL
if [[ $browser == 1 ]]; then
    read -r password
    [[ $password =~ ^[[:xdigit:]]{48}$ ]]
else
    password=$(openssl rand -hex 24)
fi
printf '%s\n' "$password" | nsrun "$work/bin/luminor-admin-bootstrap" --username admin > "$out/bootstrap.log"
if [[ $collector == 1 || ${LUMINOR_LAB_SYSTEMD_MEDIA_METRICS:-0} == 1 || ${LUMINOR_LAB_SYSTEMD_MEDIA_STREAM:-0} == 1 ]]; then
    nsrun "$pg/psql" -Xq -v ON_ERROR_STOP=1 <<'SQL'
INSERT INTO luminor.users (username, password_hash, role_name)
SELECT 'viewer', password_hash, 'viewer' FROM luminor.users WHERE username = 'admin';
SQL
fi
printf 'postgresql://routing_lab_api@127.0.0.1/%s?sslmode=disable\n' "$PGDATABASE" > "$work/api-dsn"
printf 'postgresql://routing_lab_deploy@127.0.0.1/%s?sslmode=disable\n' "$PGDATABASE" > "$work/deploy-dsn"
openssl rand -hex 32 > "$work/totp-key"

# Existing units retain their settings. These drop-ins project only laboratory files.
units_written=1
for unit in "$signaling" "$media"; do
    mkdir -p "$units/$unit.d"
    cat > "$units/$unit.d/$dropin" <<EOF
[Service]
NetworkNamespacePath=/run/netns/$ns
BindReadOnlyPaths=$work/config:$main_config
EnvironmentFile=
ExecStartPre=/usr/bin/test $main_config/$ns -ef $work/config/$ns
EOF
done
printf 'BindReadOnlyPaths=%s\n' "$module_bind" >> "$units/$signaling.d/$dropin"
# Clone the package units with unique names/socket and a private compiler projection.
sed -e '/^EnvironmentFile=/d' -e "s|^ExecStart=.*|ExecStart=$work/bin/luminor-node-agent --socket /run/$ns-agent/control.sock|" \
    -e "s|^RuntimeDirectory=.*|RuntimeDirectory=$ns-agent|" \
    "$repo/infrastructure/systemd/luminor-sbc-agent.service" > "$units/$agent"
cat >> "$units/$agent" <<EOF

[Service]
NetworkNamespacePath=/run/netns/$ns
BindReadOnlyPaths=$work/compiler:/opt/luminor/sbc/lib/opensips
BindReadOnlyPaths=$module_bind
EOF
if [[ $config_package ]]; then
    printf 'Environment=LUMINOR_LAB_RETRY_CALLER_ID=1\n' >> "$units/$agent"
fi
if [[ $sip_exporter ]]; then
    for unit in "$units/$signaling.d/$dropin" "$units/$agent"; do
        cat >> "$unit" <<EOF
Environment=LUMINOR_SBC_SIP_METRICS=1 LUMINOR_SBC_SIP_METRICS_INTAKE=$sip_intake LD_LIBRARY_PATH=$work/sip-extracted/usr/lib/x86_64-linux-gnu
BindReadOnlyPaths=$work/sip-stock:$stock_modules
BindReadOnlyPaths=$sip_runtime:$runtime_path/opensips-runtime.sh
EOF
    done
fi
sed -e "s/luminor-sbc-agent.service/$agent/g" \
    -e '/^EnvironmentFile=/d' -e "s|^LoadCredential=.*|LoadCredential=postgres-dsn:$work/deploy-dsn|" \
    -e "s|^ExecStart=.*|ExecStart=$work/bin/luminor-config-deploy|" \
    "$repo/infrastructure/systemd/luminor-sbc-deploy.service" > "$units/$deploy"
cat >> "$units/$deploy" <<EOF

[Service]
NetworkNamespacePath=/run/netns/$ns
BindPaths=$work/config:$main_config
BindReadOnlyPaths=/run/$ns-agent/control.sock:$main_socket
ExecStartPre=/usr/bin/test $main_config/$ns -ef $work/config/$ns
ExecStartPre=/usr/bin/test $main_socket -ef /run/$ns-agent/control.sock
EOF
systemctl daemon-reload
for unit in "$signaling" "$media" "$agent" "$deploy"; do
    [[ $(systemctl show "$unit" -p NetworkNamespacePath --value) == /run/netns/$ns ]]
done
engines_ready=1
systemctl start "$signaling" "$agent"
for unit in "$signaling" "$media" "$agent"; do
    pid=$(systemctl show "$unit" -p MainPID --value)
    [[ $pid != 0 && $(stat -Lc %i "/proc/$pid/ns/net") == "$(stat -Lc %i "/run/netns/$ns")" ]]
    printf '%s %s\n' "$unit" "$pid"
done > "$out/units.txt"
api_args=(--agent-socket "/run/$ns-agent/control.sock" --db-url-file "$work/api-dsn" --totp-key-file "$work/totp-key")
if [[ $browser == 1 ]]; then api_args+=(--web-root "$bundle/web"); fi
if [[ $collector == 1 ]]; then
    api_unit="$ns-api.service"
    { printf 'luminor-metrics-'; openssl rand -hex 32; } > "$work/metrics-token"
    { printf 'luminor-system-metrics-'; openssl rand -hex 32; } > "$work/system-metrics-token"
    collection_credential=()
    if [[ $collection == 1 ]]; then
        { printf 'luminor-collection-metrics-'; openssl rand -hex 32; } > "$work/collection-metrics-token"
        collection_credential=(--property="LoadCredential=collection_metrics_token:$work/collection-metrics-token")
    fi
    sip_credential=()
    if [[ $sip_exporter ]]; then
        { printf 'luminor-sip-metrics-'; openssl rand -hex 32; } > "$work/sip-metrics-token"
        sip_credential=(--property="LoadCredential=sip_metrics_token:$work/sip-metrics-token")
    fi
    systemd-run --quiet --collect --unit="$api_unit" --property=Type=exec \
        --property="NetworkNamespacePath=/run/netns/$ns" \
        --property="LoadCredential=metrics_token:$work/metrics-token" \
        --property="LoadCredential=system_metrics_token:$work/system-metrics-token" \
        "${sip_credential[@]}" "${collection_credential[@]}" \
        --property="StandardOutput=append:$out/api.log" --property=StandardError=inherit \
        "$work/bin/luminor-management-api" "${api_args[@]}"
else
    ip netns exec "$ns" "$work/bin/luminor-management-api" "${api_args[@]}" > "$out/api.log" 2>&1 &
    api=$!
fi
for _ in {1..40}; do
    if [[ $(nsrun curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/api/v1/config/deployments) == 401 ]]; then break; fi
    if [[ $api_unit ]]; then systemctl is-active --quiet "$api_unit"; else kill -0 "$api"; fi
    sleep .1
done
if [[ $browser == 1 ]]; then
    socket=$work/browser.sock
    ip netns exec "$ns" socat "UNIX-LISTEN:$socket,mode=0600,user=$SUDO_USER,fork" TCP4:127.0.0.1:8080 \
        > "$out/browser-bridge.log" 2>&1 &
    bridge=$!
    for _ in {1..40}; do
        [[ ! -S $socket ]] || break
        kill -0 "$bridge"
        sleep .1
    done
    [[ -S $socket ]]
    printf 'BROWSER_SOCKET %s\n' "$socket"
fi
if [[ $prometheus_bin ]]; then
    prometheus_env=("LUMINOR_LAB_SYSTEMD_PROMETHEUS_BIN_DIR=$prometheus_bin" "LUMINOR_LAB_PROMETHEUS_WORK=$work")
fi
{ printf '%s\n' "$password"; if [[ $collector == 1 ]]; then cat "$work/metrics-token" "$work/system-metrics-token"; fi;
  if [[ $sip_exporter ]]; then cat "$work/sip-metrics-token"; fi
  if [[ $collection == 1 ]]; then cat "$work/collection-metrics-token"; fi; } | \
    nsrun env "${prometheus_env[@]}" "LUMINOR_LAB_SYSTEMD_COLLECTION_METRICS=$collection" python3 "$repo/lab/check-routing-v2-deploy.py" \
    "$bundle/fixtures/p1-trunks.example.json" "$work/config/opensips.cfg" "$deploy" "$out" "${retry_args[@]}"
if [[ $browser == 1 ]]; then
    read -r -t 30 browser_result
    [[ $browser_result == PASS ]]
fi
