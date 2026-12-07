#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C
umask 022

if (($# != 2)); then
    printf 'Usage: bash %s DEBIAN_VERSION NEW_OUTPUT_DIR\n' "$0" >&2
    exit 2
fi
version=$1
if [[ ! $version =~ ^[0-9][A-Za-z0-9.+~-]*$ ]]; then
    printf 'Invalid package version\n' >&2
    exit 2
fi

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
mkdir -- "$2"
output=$(cd -- "$2" && pwd -P)
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
chmod 0755 "$stage"

install -d -m 0755 "$stage/DEBIAN"
install -Dm0755 "$root/installer/preflight.sh" "$stage/usr/lib/luminor/sbc/preflight.sh"
install -Dm0755 "$root/installer/opensips-runtime.sh" "$stage/usr/lib/luminor/sbc/opensips-runtime.sh"
compiler="$stage/opt/luminor/sbc/lib/opensips"
install -Dm0755 "$root/engines/opensips/compile-trunks.py" "$compiler/compile-trunks.py"
for module in routing_numbers_v2.py routing_plan_v2.py routing_v2_egress_policies.py render_routing_numbers_v2.py simulate_routing_numbers_v2.py; do
    install -Dm0644 "$root/engines/opensips/$module" "$compiler/$module"
done
install -Dm0644 "$root/engines/opensips/templates/p0.cfg" "$compiler/templates/p0.cfg"
install -Dm0644 "$root/lab/rtpengine_ng.py" "$stage/usr/lib/luminor/sbc/rtpengine_ng.py"
install -Dm0644 "$root/installer/rtpengine-runtime.py" "$stage/usr/lib/luminor/sbc/rtpengine-runtime.py"
install -Dm0644 "$root/infrastructure/nftables/render-firewall.py" "$stage/usr/lib/luminor/sbc/render-firewall.py"
for component in media signaling; do
    unit=luminor-sbc-$component.service
    install -Dm0644 "$root/infrastructure/systemd/$unit" "$stage/usr/lib/systemd/system/$unit"
done
examples="$stage/usr/share/luminor/sbc/examples"
install -Dm0644 "$root/engines/opensips/templates/p0.cfg" "$examples/opensips.cfg"
install -Dm0644 "$root/engines/rtpengine/templates/p0.conf" "$examples/rtpengine.conf"
install -Dm0644 "$root/infrastructure/systemd/kernel-media.conf" "$examples/kernel-media.conf"

cat > "$stage/DEBIAN/control" <<CONTROL
Package: luminor-sbc-config
Version: $version
Architecture: all
Section: net
Priority: optional
Maintainer: Luminor Software <maintainer@luminor.invalid>
Depends: systemd, luminor-sbc-opensips-modules (= $version), luminor-sbc-rtpengine (= $version), python3, sed, iproute2, util-linux
Suggests: nftables
Description: Luminor SBC engine configuration and service units
 Optional standalone units, baseline configuration examples and preflight tooling.
CONTROL

package="luminor-sbc-config_${version}_all.deb"
dpkg-deb --root-owner-group --build "$stage" "$output/$package"
(
    cd -- "$output"
    sha256sum -- "$package" > SHA256SUMS
)
