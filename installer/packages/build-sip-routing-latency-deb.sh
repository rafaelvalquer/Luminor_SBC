#!/usr/bin/env bash
# Package the optional laboratory routing timer without changing engine units.
set -euo pipefail
export LC_ALL=C
umask 022

if (($# != 2)) || [[ ! $1 =~ ^[0-9][A-Za-z0-9.+~-]*$ ]]; then
    printf 'Usage: bash %s DEBIAN_VERSION NEW_OUTPUT_DIR\n' "$0" >&2
    exit 2
fi
version=$1
dpkg --validate-version "$version"
[[ $(dpkg --print-architecture) == amd64 ]] || { echo 'Build on Debian amd64' >&2; exit 1; }
[[ $(dpkg-query -W -f='${Version}' opensips) == 3.6.10-1 ]] || { echo 'Expected OpenSIPS 3.6.10-1' >&2; exit 1; }
revision=$(/usr/sbin/opensips -V | sed -n 's/^git revision: //p')
[[ $revision == 777caadd07 ]] || { echo 'Unexpected OpenSIPS source revision' >&2; exit 1; }

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
prototype=$root/lab/prototypes/routing-latency-monotonic
mkdir -- "$2"
output=$(cd -- "$2" && pwd -P)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

if [[ ${LUMINOR_OPENSIPS_SOURCE_TARBALL:-} ]]; then
    cp -- "$LUMINOR_OPENSIPS_SOURCE_TARBALL" "$work/source.tar.gz"
else
    curl -fsSL --max-time 120 https://codeload.github.com/OpenSIPS/opensips/tar.gz/refs/tags/3.6.10 \
        -o "$work/source.tar.gz"
fi
printf '%s  %s\n' 3c1efc45ba181eda6a4e65cb9fb74eb9d9b12872f29ef95ffa615b05dd83dbce "$work/source.tar.gz" |
    sha256sum --check --strict
tar -xzf "$work/source.tar.gz" -C "$work" --no-same-owner
source_tree=$work/opensips-3.6.10
printf '%s\n' "$revision" > "$source_tree/.gitrevision"
module=$source_tree/modules/luminor_monotonic
install -d -m 0755 "$module"
install -m 0644 "$prototype/Makefile" "$prototype/luminor_monotonic.c" "$module/"
if ! make -C "$source_tree" -j1 modules modules=modules/luminor_monotonic > "$output/build.log" 2>&1; then
    tail -n 40 "$output/build.log" >&2
    exit 1
fi

package=luminor-sbc-lab-sip-routing-latency
stage=$work/package
payload=/usr/lib/luminor/sbc/lab/sip-routing-latency
examples=/usr/share/luminor/sbc/lab/sip-routing-latency
doc=$stage/usr/share/doc/$package
install -d -m 0755 "$stage/DEBIAN" "$stage$payload" "$stage$examples" "$doc"
install -m 0644 "$module/luminor_monotonic.so" "$stage$payload/"
sed "s@^loadmodule \"luminor_monotonic.so\"\$@loadmodule \"$payload/luminor_monotonic.so\"@" \
    "$prototype/statistics.cfg" > "$stage$payload/statistics.cfg"
install -m 0644 "$prototype/prometheus.rules.yml" "$stage$examples/"
cat > "$doc/copyright" <<'COPYRIGHT'
Files: luminor_monotonic.so
Copyright: Luminor Software
License: GPL-2.0-or-later
 On Debian systems, the full text of the GNU General Public License version 2
 is in /usr/share/common-licenses/GPL-2.
COPYRIGHT
(
    cd -- "$stage"
    sha256sum -- "${payload#/}/luminor_monotonic.so" "${payload#/}/statistics.cfg" \
        "${examples#/}/prometheus.rules.yml"
) > "$stage$payload/SHA256SUMS"

cat > "$stage/DEBIAN/control" <<CONTROL
Package: $package
Version: $version
Architecture: amd64
Section: net
Priority: optional
Maintainer: Luminor Software <maintainer@luminor.invalid>
Depends: opensips (= 3.6.10-1), libc6 (>= 2.41)
Suggests: opensips-http-modules (= 3.6.10-1), opensips-prometheus-module (= 3.6.10-1)
Description: Optional laboratory SIP routing latency instrumentation
 Includes the monotonic clock module, opt-in statistics and Prometheus rules.
 Installation does not modify OpenSIPS configuration or start services.
CONTROL

archive=${package}_${version}_amd64.deb
dpkg-deb --root-owner-group --build "$stage" "$output/$archive"
(cd -- "$output" && sha256sum -- "$archive" > SHA256SUMS)
