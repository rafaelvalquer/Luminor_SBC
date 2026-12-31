#!/usr/bin/env bash
# Inventory the pinned bundle offline, using dpkg-deb and the Go toolchain.
set -Eeuo pipefail
umask 077
export LC_ALL=C

[[ $# == 3 && $2 =~ ^[0-9a-f]{64}$ ]] || {
    echo 'Usage: inventory-unified-bundle.sh BUNDLE MANIFEST_SHA256 NEW_OUTPUT_DIR' >&2
    exit 2
}
command -v go >/dev/null || { echo 'Go toolchain is required for binary build metadata' >&2; exit 1; }
bundle=$(realpath -e -- "$1")
digest=$2
out=$(realpath -m -- "$3")
support_dir=installer/support-ssh
(
    cd "$bundle"
    printf '%s  SHA256SUMS\n' "$digest" | sha256sum --strict --quiet -c -
    sha256sum --strict --quiet -c SHA256SUMS
    if grep -Fxq "$support_dir/SHA256SUMS" <(cut -c67- SHA256SUMS); then
        grep -Fxq "$support_dir/install-host.sh" <(cut -c67- SHA256SUMS)
        cut -c67- "$support_dir/SHA256SUMS" | sort | cmp - <(
            printf '%s\n' authority.pem luminor-support-ssh luminor-support-sshd pam_luminor_support.so sshd_config.example
        )
        for artifact in "$support_dir"/{SHA256SUMS,luminor-support-ssh,pam_luminor_support.so,luminor-support-sshd,sshd_config.example,authority.pem,install-host.sh}; do
            [[ -f $artifact && ! -L $artifact ]]
        done
        (cd "$support_dir" && sha256sum --strict --quiet -c SHA256SUMS)
    elif [[ -e $support_dir || -L $support_dir ]]; then
        echo 'Support SSH files must be authenticated by the bundle manifest' >&2
        exit 1
    fi
    cd packages
    sha256sum --strict --quiet -c SHA256SUMS
    awk '{print $2}' SHA256SUMS | sort | cmp - <(printf '%s\n' *.deb)
)
mkdir -- "$out"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

printf '%s\n' "$digest" >"$out/bundle-manifest.sha256"
mkdir "$out/debian" "$out/go"
tar -xzf "$bundle/alpha.tar.gz" --no-same-owner -C "$work" ./COMMIT ./bin
install -m 0600 -- "$work/COMMIT" "$out/alpha-revision.txt"
tar -tzf "$bundle/alpha.tar.gz" >"$work/alpha-members"
if grep -Fxq './sbom/console-npm.cdx.json' "$work/alpha-members"; then
    tar -xzf "$bundle/alpha.tar.gz" --no-same-owner -C "$work" ./sbom/console-npm.cdx.json
    [[ -f $work/sbom/console-npm.cdx.json && ! -L $work/sbom/console-npm.cdx.json ]]
    install -D -m 0600 -- "$work/sbom/console-npm.cdx.json" "$out/sbom/console-npm.cdx.json"
fi
shopt -s nullglob
alpha_bins=("$work/bin/"*)
(("${#alpha_bins[@]}" > 0))
for binary in "${alpha_bins[@]}"; do
    [[ -f $binary && ! -L $binary ]]
    go version -m "$binary" | sed '1s|^.*/||' >"$out/go/${binary##*/}.txt"
done

if [[ -f $bundle/$support_dir/SHA256SUMS ]]; then
    mkdir "$out/support-ssh"
    (
        cd "$bundle/$support_dir"
        go version -m luminor-support-ssh >"$out/support-ssh/luminor-support-ssh.go.txt"
        readelf -h -d -n pam_luminor_support.so >"$out/support-ssh/pam_luminor_support.elf.txt"
        openssl x509 -in authority.pem -noout -fingerprint -sha256 >"$out/support-ssh/authority.fingerprint.txt"
    )
fi

for deb in "$bundle/packages/"*.deb; do
    package=$(dpkg-deb -f "$deb" Package)
    [[ $package =~ ^[a-z0-9][a-z0-9+.-]+$ ]]
    record=$out/debian/$package
    mkdir "$record"
    (cd "$bundle/packages" && sha256sum -- "${deb##*/}") >"$record/package.sha256"
    dpkg-deb -f "$deb" Package Version Architecture Source Depends Pre-Depends Recommends Suggests >"$record/control.txt"
    dpkg-deb -x "$deb" "$work/$package"
    tree=$work/$package
    if [[ -d $tree/usr/share/doc ]]; then
        (
            cd "$tree"
            find usr/share/doc -type f \( -name copyright -o -iname 'LICENSE*' -o -iname 'COPYING*' \) -print0 |
                sort -z | xargs -r -0 -I '{}' cp --parents -- '{}' "$record/"
        )
    fi
    case $package in
        openssh-server|openssh-sftp-server)
            doc=$tree/usr/share/doc/$package
            if [[ -L $doc && $(readlink -- "$doc") == openssh-client ]]; then
                printf '%s\n' openssh-client >"$record/shared-doc-package.txt"
            fi
            ;;
    esac
    if [[ -d $tree/opt/luminor/sbc/bin ]]; then
        for binary in "$tree/opt/luminor/sbc/bin/"*; do
            [[ -f $binary && ! -L $binary ]]
            go version -m "$binary" | sed '1s|^.*/||' >"$record/${binary##*/}.go.txt"
        done
    fi
done
(
    cd "$out"
    find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum >SHA256SUMS
    sha256sum --strict --quiet -c SHA256SUMS
)
