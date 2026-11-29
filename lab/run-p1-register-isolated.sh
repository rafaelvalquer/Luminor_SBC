#!/usr/bin/env bash
# Run the REGISTER acceptance test with a dedicated PostgreSQL cluster.
set -euo pipefail
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
out=${1:?use a new evidence directory}
out=$(realpath -m -- "$out")
if [[ ${2:-} != --inside ]]; then
    exec unshare --net -- "$BASH" "$0" "$out" --inside
fi
if [[ $(readlink /proc/self/ns/net) == "$(readlink /proc/1/ns/net)" ]] ||
   [[ $(ip -o link show | wc -l) != 1 ]]; then
    echo 'Lab requires a new namespace containing only loopback' >&2
    exit 1
fi
cd -- "$repo"
d=$out
mkdir -m 0711 -- "$d"
python3 lab/render-p0.py --uac 192.168.56.10 --sbc 192.168.56.20 --uas 192.168.56.30 --out "$d/config"
python3 engines/opensips/compile-trunks.py engines/opensips/templates/p1-trunks.example.json --register --out "$d/registrant.cfg"
mv "$d/registrant.cfg" "$d/config/opensips.cfg"
ip link set lo up
for i in 10 20 30; do ip addr add "192.168.56.$i/32" dev lo; done
pg=/usr/lib/postgresql/17/bin
install -d -m 700 -o postgres -g postgres "$d/db"
runuser -u postgres -- "$pg/initdb" -D "$d/db" --auth-local=peer --auth-host=trust >"$d/initdb.log"
runuser -u postgres -- "$pg/pg_ctl" -D "$d/db" -o "-h 127.0.0.1 -k $d/db" -l "$d/db/postgres.log" -w start
engine= peer=
cleanup() {
 for pid in "$engine" "$peer"; do if [[ -n $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi; done
 runuser -u postgres -- "$pg/pg_ctl" -D "$d/db" -m fast -w stop
}
trap cleanup EXIT
psql -X -h 127.0.0.1 -U postgres -v ON_ERROR_STOP=1 -c 'CREATE ROLE luminor_registrant LOGIN' -c 'CREATE DATABASE luminor_registrant'
psql -X -h 127.0.0.1 -U postgres -d luminor_registrant -v ON_ERROR_STOP=1 -f /usr/share/opensips/postgres/standard-create.sql -f /usr/share/opensips/postgres/registrant-create.sql -c 'GRANT SELECT ON version, registrant TO luminor_registrant'
export LUMINOR_REG_REGISTRAR=sip:192.168.56.30:5060 LUMINOR_REG_AOR=sip:pbx@registrar.lab LUMINOR_REG_CONTACT=sip:pbx@192.168.56.20:5060 LUMINOR_REG_USERNAME=pbx LUMINOR_REG_EXPIRY=60
export LUMINOR_REGISTER_TEST_PASSWORD=$(openssl rand -hex 20)
for kind in invalid valid; do
 args=()
 export LUMINOR_REG_PASSWORD=$LUMINOR_REGISTER_TEST_PASSWORD
 if [[ $kind == invalid ]]; then args=(--expect-rejection); LUMINOR_REG_PASSWORD+=-bad; fi
 psql -X -h 127.0.0.1 -U postgres -d luminor_registrant -f engines/opensips/upsert-registrant.sql >"$d/$kind-provision.log"
 unset LUMINOR_REG_PASSWORD
 python3 -u lab/sipp/check-p1-register.py "${args[@]}" >"$d/$kind-register.log" 2>&1 &
 peer=$!
 for i in $(seq 1 20); do grep -q READY "$d/$kind-register.log" && break; kill -0 "$peer"; sleep .25; done
 python3 -u lab/run-p0-sbc.py --config-dir "$d/config" --module-dir /usr/lib/x86_64-linux-gnu/opensips/modules --logs "$d/$kind-engines" >"$d/$kind-launcher.log" 2>&1 &
 engine=$!
 for i in $(seq 1 60); do grep -q 'Listeners available' "$d/$kind-launcher.log" && break; if ! kill -0 "$engine"; then cat "$d/$kind-launcher.log"; tail -n 30 "$d/$kind-engines/"*.log; exit 1; fi; sleep .25; done
 if ! wait "$peer"; then cat "$d/$kind-register.log"; tail -n 30 "$d/$kind-engines/opensips.log"; exit 1; fi
 peer=
 cat "$d/$kind-register.log"
 kill -TERM "$engine"; wait "$engine"; engine=
done
