#!/usr/bin/env bash
# Exercise the unified installer preflight in a disposable offline Debian 13 container.
set -euo pipefail
export LC_ALL=C
[[ $# == 5 ]] || { echo 'Usage: verify-p7-routing-r2-bundle-preflight.sh CURRENT_BUNDLE LEGACY_SPOOL_BUNDLE LEGACY_CONFIG_BUNDLE STORAGE EVIDENCE' >&2; exit 2; }
current=$1 legacy_spool=$2 legacy_config=$3 storage=$4 evidence=$5
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
[[ $EUID == 0 && $(ip -o link show | cut -d: -f2 | xargs) == lo ]]
mountpoint -q "$storage"
mkdir -p "$evidence"
work=$(mktemp -d /var/tmp/luminor-r2-preflight.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
python3 - "$repo" "$work" <<'PY'
import json
import sys
from pathlib import Path

repo, work = map(Path, sys.argv[1:])
profile = json.loads((repo / 'engines/opensips/templates/p1-trunks.example.json').read_text())
for name, observability in (
    ('legacy', None),
    ('default', {'level': 'standard'}),
    ('r1', {'level': 'standard', 'routing_journal_format': 'r1'}),
    ('r2', {'level': 'standard', 'routing_journal_format': 'r2'}),
):
    candidate = dict(profile)
    if observability is not None:
        candidate['observability'] = observability
    (work / f'{name}.json').write_text(json.dumps(candidate))
PY
cat >"$work/rtpengine.conf" <<'EOF'
[rtpengine]
interface = 192.168.56.20
listen-ng = 127.0.0.1:2223
port-min = 20000
port-max = 20199
EOF
dpkg-query -W >"$work/packages.before"
run_case() {
    local name=$1 bundle=$2 profile=$3 expected=$4 message=$5
    shift 5
    local digest status=0
    digest=$(sha256sum "$bundle/SHA256SUMS" | cut -d' ' -f1)
    bash "$bundle/installer/install-v0.1.sh" --offline --validate-input \
        --release-dir "$bundle" --manifest-sha256 "$digest" \
        --profile "$work/$profile.json" --media "$work/rtpengine.conf" \
        --private-ip 192.168.56.20 --node fixture-node "$@" \
        >"$evidence/$name.log" 2>&1 || status=$?
    if [[ $status != "$expected" ]] || ! grep -Fq -- "$message" "$evidence/$name.log"; then
        cat "$evidence/$name.log" >&2
        printf 'FAIL %s (status %s; expected %s)\n' "$name" "$status" "$expected" >&2
        return 1
    fi
    [[ -z $(find /var/tmp -maxdepth 1 -type d -name 'luminor-unified.*' -print -quit) ]]
    printf 'PASS %s (status %s)\n' "$name" "$status"
}
mount_args=(--observability-storage "$storage")
compatibility_error='routing provenance r2 requires a dedicated journal and compatible spool and configuration packages'
run_case legacy "$legacy_spool" legacy 0 'Release artifacts and input profile verified'
run_case legacy-sip-ladder "$legacy_spool" legacy 0 'Release artifacts and input profile verified' --sip-ladder-trunk pbx
run_case historical-default "$legacy_spool" default 0 'Release artifacts and input profile verified' "${mount_args[@]}"
run_case historical-explicit "$legacy_config" r1 0 'Release artifacts and input profile verified' "${mount_args[@]}"
run_case r2-current "$current" r2 0 'Routing provenance r2 release artifacts and input profile verified' "${mount_args[@]}"
run_case r2-old-spool "$legacy_spool" r2 1 "$compatibility_error" "${mount_args[@]}"
run_case r2-old-config "$legacy_config" r2 1 "$compatibility_error" "${mount_args[@]}"
run_case r2-no-storage "$current" r2 1 'declared observability requires --observability-storage'
run_case r2-bad-binding "$current" r2 1 'media interface does not match --private-ip' "${mount_args[@]}" --private-ip 192.168.56.21
run_case r2-bad-digest "$current" r2 1 'release manifest digest mismatch' "${mount_args[@]}" --manifest-sha256 "$(printf '%064d' 0)"
run_case w2-current "$current" r2 0 'RTCP W2 release artifacts and input profile verified' "${mount_args[@]}" --rtcp-w2-capture-id 271
duplicate="$work/duplicate-package-entry"
cp -a -- "$current" "$duplicate"
first_package=$(head -n 1 -- "$duplicate/packages/SHA256SUMS")
printf '%s\n' "$first_package" >>"$duplicate/packages/SHA256SUMS"
mapfile -t release_entries < <(cut -c67- -- "$current/SHA256SUMS")
(cd "$duplicate" && sha256sum -- "${release_entries[@]}" >SHA256SUMS)
run_case w2-duplicate-package-entry "$duplicate" r2 1 'duplicated package manifest entry' \
    "${mount_args[@]}" --rtcp-w2-capture-id 271
dpkg-query -W >"$work/packages.after"
cmp "$work/packages.before" "$work/packages.after"
printf 'PASS Debian package inventory unchanged\n'
