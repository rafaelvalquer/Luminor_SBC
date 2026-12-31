#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
export LC_ALL=C

if [[ $# != 3 || ! ${2:-} =~ ^[0-9a-f]{64}$ ]]; then
    printf 'Usage: %s BUNDLE_DIR MANIFEST_SHA256 NEW_ARCHIVE.tar.gz\n' "$0" >&2
    exit 2
fi

bundle=$(realpath -e -- "$1")
digest=$2
[[ ! -e $3 && ! -L $3 ]]
archive=$(realpath -m -- "$3")
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
[[ -d $bundle && $archive == *.tar.gz && ! -e $archive && ! -L $archive ]]
[[ -d $(dirname -- "$archive") && $archive != "$bundle/"* ]]

stage=$(mktemp -d -- "$(dirname -- "$archive")/.luminor-release.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
mkdir -- "$stage/content" "$stage/content/recovery"
cp -a -- "$bundle" "$stage/content/bundle"
cd "$stage/content"
[[ -z $(find bundle ! -type d ! -type f -print -quit) ]]
(
    cd bundle
    printf '%s  SHA256SUMS\n' "$digest" | sha256sum --strict --quiet -c -
    sha256sum --strict --quiet -c SHA256SUMS
    (cd packages && sha256sum --strict --quiet -c SHA256SUMS)
    support_dir=installer/support-ssh
    if grep -Fxq "$support_dir/SHA256SUMS" <(cut -c67- SHA256SUMS); then
        grep -Fxq "$support_dir/install-host.sh" <(cut -c67- SHA256SUMS)
        cut -c67- "$support_dir/SHA256SUMS" | sort | cmp - <(
            printf '%s\n' authority.pem luminor-support-ssh luminor-support-sshd pam_luminor_support.so sshd_config.example
        )
        (cd "$support_dir" && sha256sum --strict --quiet -c SHA256SUMS)
    fi
    if ! cmp -s -- "$repo/installer/install-v0.1.sh" installer/install-v0.1.sh; then
        printf 'Installer does not match the release source\n' >&2
        exit 1
    fi
    {
        printf '%s\n' SHA256SUMS installer/install-v0.1.sh
        cut -c67- SHA256SUMS
        awk '{print "packages/" $2}' packages/SHA256SUMS
        if grep -Fxq "$support_dir/SHA256SUMS" <(cut -c67- SHA256SUMS); then
            awk -v dir="$support_dir" '{print dir "/" $2}' "$support_dir/SHA256SUMS"
        fi
    } | tr '\n' '\0' | sort -z | cmp - <(find . -type f -printf '%P\0' | sort -z)
)

helpers=(
    capture-unified-observability.py
    observability-restore-recovery.py
    restore-unified-observability.py
    restore-unified-clean-debian.sh
)
for helper in "${helpers[@]}"; do
    install -m 0644 -- "$repo/lab/$helper" recovery/
done
(cd recovery && sha256sum -- "${helpers[@]}" >SHA256SUMS)
sha256sum -- bundle/SHA256SUMS bundle/installer/install-v0.1.sh recovery/SHA256SUMS >SHA256SUMS

tar --sort=name --owner=0 --group=0 --numeric-owner --mtime='@0' -cf - \
    SHA256SUMS bundle recovery | gzip -n >"$stage/archive.tar.gz"
gzip -t -- "$stage/archive.tar.gz"
ln -T -- "$stage/archive.tar.gz" "$archive"
sha256sum -- "$archive"
