#!/usr/bin/env bash
# Install and exercise Alpha in a disposable offline systemd-nspawn guest.
set -euo pipefail
umask 077
export LC_ALL=C DEBIAN_FRONTEND=noninteractive

inputs=${1:?provide the read-only recovery input directory}
release=${2:?provide the Alpha commit}
[[ $release =~ ^[a-f0-9]{40}$ && $EUID == 0 ]]
[[ $(ps -p 1 -o comm=) == systemd && $(cat /run/systemd/container) == systemd-nspawn ]]
[[ $(. /etc/os-release; printf '%s:%s' "$ID" "$VERSION_ID") == debian:13 ]]
[[ $(dpkg --print-architecture) == amd64 ]]
[[ $(ip -o link show | wc -l) == 1 && -z $(ip route show default) && -z $(ip -6 route show default) ]]
ip -o link show dev lo >/dev/null
[[ ,$(findmnt -n -o OPTIONS -T "$inputs"), == *,ro,* ]]
[[ ,$(findmnt -n -o OPTIONS -T "$inputs/restore"), == *,ro,* ]]
[[ $(findmnt -n -o FSTYPE -T /etc/luminor/sbc) == tmpfs ]]

target=luminor-sbc-alpha.target
api=luminor-sbc-api.service
agent=luminor-sbc-agent.service
cluster=postgresql@17-main.service
config=/etc/luminor/sbc/alpha
current=/opt/luminor/sbc/alpha/current
[[ ! -e $current && ! -e $config && ! -e /usr/lib/postgresql/17/bin/postgres ]]
[[ -z $(ss -H -ltn '( sport = :8080 or sport = :5432 )') ]]
test -r "$inputs/restore/backup.dump"
test -r "$inputs/restore/initial-admin-password"
test -r "$inputs/restore/totp-key"

(cd "$inputs/packages"
 cmp -s <(printf '%s\n' *.deb | sort) <(cut -c67- SHA256SUMS | sort)
 sha256sum --check --strict --quiet SHA256SUMS)
dpkg -i "$inputs/packages/"*.deb
[[ -z $(dpkg --audit) ]]
test -x /usr/lib/luminor/sbc/opensips-runtime.sh
dpkg-query -W postgresql-17 postgresql-client-17 opensips-auth-modules luminor-sbc-config luminor-sbc-opensips-modules

install_alpha() {
    bash "$inputs/install-alpha-console.sh" "$release" "$inputs/bundle"
    [[ $(readlink "$current") == "releases/$release" ]]
    systemctl is-enabled --quiet "$target"
    check_services
}

check_services() {
    local unit attempt
    for unit in "$target" "$api" "$agent" "$cluster"; do
        systemctl is-active --quiet "$unit"
    done
    for attempt in {1..50}; do
        if curl --fail --silent --output /dev/null --max-time 1 http://127.0.0.1:8080/; then break; fi
        sleep .1
    done
    curl --fail --silent --output /dev/null --max-time 1 http://127.0.0.1:8080/
    [[ $(ss -H -ltn '( sport = :8080 )' | awk '{print $4}') == 127.0.0.1:8080 ]]
    [[ -z $(ss -H -ltn '( sport = :5432 )') ]]
}

install_alpha
python3 -B "$inputs/verify-alpha-console.py"
echo 'PASS: clean install and initial administrator'

# Replace only the database just created inside this disposable guest.
pg_admin() {
    runuser -u postgres -- env -i PATH=/usr/bin:/bin PGHOST=/var/run/postgresql PGPORT=5432 PGUSER=postgres "$@"
}

systemctl stop "$target" "$api" "$agent" "$cluster"
systemctl start "$cluster"
pg_admin dropdb luminor_alpha
pg_admin createdb luminor_alpha
pg_admin pg_restore --exit-on-error --no-owner --no-privileges --dbname=luminor_alpha \
    < "$inputs/restore/backup.dump"
revision_check=$(pg_admin psql -XAt --set=ON_ERROR_STOP=1 --dbname=luminor_alpha <<'SQL'
SELECT count(*), bool_and(encode(sha256(profile), 'hex') = profile_sha256
    AND encode(sha256(convert_to(opensips_config, 'UTF8')), 'hex') = opensips_sha256)
FROM luminor.configuration_revisions;
SQL
)
[[ $revision_check =~ ^([1-9][0-9]*)\|t$ ]]
printf 'PASS: hashes of all %s restored revisions\n' "${BASH_REMATCH[1]}"
install -m 0600 "$inputs/restore/initial-admin-password" "$config/initial-admin-password"
install -m 0600 "$inputs/restore/totp-key" "$config/totp-key"

install_alpha
cmp -s "$inputs/restore/totp-key" "$config/totp-key"
declare -A previous_invocations
for unit in "$api" "$agent" "$cluster"; do
    previous_invocations[$unit]=$(systemctl show --value -p InvocationID "$unit")
    [[ ${previous_invocations[$unit]} =~ ^[a-f0-9]{32}$ ]]
done
systemctl restart "$target"
check_services
for unit in "$api" "$agent" "$cluster"; do
    invocation=$(systemctl show --value -p InvocationID "$unit")
    [[ $invocation =~ ^[a-f0-9]{32}$ && $invocation != "${previous_invocations[$unit]}" ]]
done
python3 -B "$inputs/verify-alpha-restore-runtime.py" "$config/initial-admin-password" "$inputs/restore/recovery-proof.json"
echo 'PASS: recovered administrator and verified revision after systemd restart'
