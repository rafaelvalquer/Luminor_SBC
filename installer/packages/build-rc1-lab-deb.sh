#!/usr/bin/env bash
# Build the controller and units for the disposable Debian 13 fixture.
set -euo pipefail
umask 022
export LC_ALL=C

if (( $# < 2 || $# > 3 )) || [[ ${1:-} != *+rc1lab* ]]; then
    echo "Uso: bash $0 VERSAO_COM_SUFIXO_+rc1lab NOVO_DIRETORIO [native]" >&2
    exit 2
fi
version=$1
dpkg --validate-version "$version"
[[ $version =~ ^[0-9][A-Za-z0-9.+~-]*$ ]]
output=$(realpath -m -- "$2")
[[ ! -e $output && ! -L $2 ]]
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
cd -- "$repo"
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
chmod 0755 "$stage"
name=luminor-sbc-rc1-lab
prefix=/usr/lib/luminor-rc1-lab
conflict=luminor-sbc-rc1-native-lab
target=${3:-vm}
[[ $target == vm || $target == native ]]
if [[ $target == native ]]; then
    name=luminor-sbc-rc1-native-lab
    conflict=luminor-sbc-rc1-lab
fi
candidate=research/performance-lab-v3/candidate/systemd
multi=research/performance-lab-v3/multi-instance
generator=benchmarks/capacity-cps10/generator
install -d "$stage/DEBIAN" "$stage/$prefix/repo" "$stage/usr/lib/systemd/system"
for path in "$multi"/{rc1_systemd,rc1_admission,rc1_revision,rc1_transition,rc1_drain,capacity_config,plan,bridge_config,bridge_capture,bridge_daemon_failure,bridge_lifecycle,bridge_lifecycle_wire}.py \
    "$generator"/{ng,system_sampler}.py lab/opensips_statistics.py; do
    install -D -m 0644 "$path" "$stage/$prefix/repo/$path"
done
controller="$prefix/repo/$multi/rc1_systemd.py"
admission="$prefix/repo/$multi/rc1_native_admission.py"
ldflags="-X main.rc1Controller=$controller"
if [[ $target == native ]]; then
    install -m 0644 "$multi/rc1_native_admission.py" "$stage/$admission"
    sed -i 's/^NATIVE_LAB = False$/NATIVE_LAB = True/' "$stage/$controller"
    grep -qx 'NATIVE_LAB = True' "$stage/$controller"
    ldflags+=" -X main.rc1NativeAdmission=$admission"
fi
CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags "$ldflags" \
    -o "$stage/$prefix/config-deploy" ./apps/config-deploy
units=(luminor-rc1-lab-sip.service luminor-rc1-lab-media@.service)
if [[ $target == native ]]; then
    units+=(luminor-rc1-lab-cdr.service)
fi
for unit in "${units[@]}"; do
    unit_out="$stage/usr/lib/systemd/system/$unit"
    sed "s|/opt/luminor-rc1/repo/$multi/rc1_systemd.py|$controller|" "$candidate/$unit" > "$unit_out"
    if [[ $target == native ]]; then
        sed -i \
            -e 's|^ConditionKernelCommandLine=luminor.rc1_fixture=1|ConditionPathExists=/run/luminor-rc1-native/host-context.json|' \
            -e "s|^ExecStart=|ExecStartPre=+/usr/bin/python3 -IB $admission\nExecStart=|" \
            -e 's/disposable VM/disposable native laboratory/' "$unit_out"
        grep -Fxq "ExecStartPre=+/usr/bin/python3 -IB $admission" "$unit_out"
    fi
done
cat > "$stage/DEBIAN/control" <<EOF
Package: $name
Version: $version
Architecture: amd64
Section: admin
Priority: optional
Maintainer: Luminor SBC
Depends: python3 (>= 3.13), systemd (>= 257), iproute2, util-linux
Conflicts: $conflict
Description: Luminor SBC RC.1 controller for the disposable Debian lab
 Uses the separately qualified G.729 fixture runtime and sealed revisions.
EOF
cat > "$stage/DEBIAN/prerm" <<'EOF'
#!/bin/sh
set -eu

if [ -e /var/lib/luminor-rc1-lab/managed-by-postgres ]; then
    echo 'Encerre a operação RC.1 e drene os serviços antes de remover o pacote.' >&2
    exit 1
fi
if [ "$(cat /proc/1/comm 2>/dev/null)" = systemd ]; then
    for unit in luminor-rc1-lab-sip.service \
        luminor-rc1-lab-media@50.service luminor-rc1-lab-media@51.service \
        luminor-rc1-lab-media@52.service luminor-rc1-lab-media@53.service luminor-rc1-lab-cdr.service; do
        if [ "$unit" = luminor-rc1-lab-cdr.service ] && [ ! -f "/usr/lib/systemd/system/$unit" ]; then
            continue
        fi
        state=$(systemctl show -p ActiveState --value "$unit")
        job=$(systemctl show -p Job --value "$unit")
        if [ "$state" != inactive ] || { [ -n "$job" ] && [ "$job" != 0 ]; }; then
            echo "A unidade $unit ainda está em uso." >&2
            exit 1
        fi
    done
fi
EOF
chmod 0755 "$stage/DEBIAN/prerm"
doc="$stage/usr/share/doc/$name"
install -d "$doc"
cat > "$doc/copyright" <<'EOF'
Source: https://github.com/rafaelvalquer/Luminor_SBC
This local lab build contains the repository's controller and its Go dependencies.
Consult the repository and dependency terms before distributing the archive.
The separately staged OpenSIPS, RTPengine and G.729 runtime are outside this archive.
EOF
(
    cd -- "$stage"
    find usr -type f ! -path "usr/lib/luminor-rc1-lab/payload.sha256" -print0 | sort -z | xargs -0 sha256sum
) > "$stage/$prefix/payload.sha256"

mkdir -- "$output"
archive="${name}_${version}_amd64.deb"
dpkg-deb --root-owner-group --build "$stage" "$output/$archive"
(cd -- "$output" && sha256sum -- "$archive" > SHA256SUMS)
