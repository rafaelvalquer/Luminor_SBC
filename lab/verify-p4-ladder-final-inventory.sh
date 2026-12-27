#!/usr/bin/env bash
# Check the package versions exported by the powered-off Ladder package-cycle guest.
set -euo pipefail
export LC_ALL=C
[[ $# == 2 ]] || { echo 'Usage: verify-p4-ladder-final-inventory.sh PHASE_DIR PACKAGE_INPUTS' >&2; exit 2; }
phase=$(realpath -e -- "$1")
inputs=$(realpath -e -- "$2")
evidence=$phase/evidence
[[ $(cat "$evidence/capture.status") == 0 ]]
grep -Fxq 'P4_LADDER_PACKAGE_CYCLE=PASS' "$evidence/capture.log"
grep -Fxq 'P8_W2_CAPTURE_COMPLETE=PASS' "$evidence/capture.log"
grep -Fq 'P8_W2_CAPTURE_STATUS=0' "$phase/serial.log"
grep -Eq 'reboot: Power down|Powering off' "$phase/serial.log"
(cd "$inputs" && sha256sum --check --strict --quiet SHA256SUMS)

work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
gzip -dc "$evidence/dpkg-status.gz" >"$work/status"
apt-get -o "Dir::State::status=$work/status" -o "Dir::State::lists=$work/no-lists" \
    -o Dir::Cache::pkgcache="" -o Dir::Cache::srcpkgcache="" -o Debug::NoLocking=true \
    --simulate check >"$evidence/final-apt-check.log" 2>&1
dpkg-query --admindir="$work" -W -f='${db:Status-Abbrev}\t${Package}\t${Version}\t${Architecture}\n' |
    awk -F '\t' 'substr($1,2,1)=="i"' | cut -f2-4 | sort >"$evidence/final-paired-inventory.tsv"

pattern='^luminor-sbc-(config|opensips-modules|rtpengine|sip-trace)\t'
for package in "$inputs/candidate/"*.deb; do
    dpkg-deb --show --showformat='${Package}\t${Version}\t${Architecture}\n' "$package"
done | sort >"$evidence/expected-paired-upgrade.tsv"
awk -v pattern="$pattern" '$0 ~ pattern' "$evidence/final-paired-inventory.tsv" |
    cmp "$evidence/expected-paired-upgrade.tsv" -
test -z "$(comm -23 <(awk -v pattern="$pattern" '$0 !~ pattern' "$evidence/distributed-debian.tsv" | sort) \
    "$evidence/final-paired-inventory.tsv")"
printf 'P4_LADDER_FINAL_INVENTORY=PASS\n'
