#!/usr/bin/env bash
# Install the P3 standalone signaling and media package on Debian.
set -euo pipefail
umask 077

die() {
    printf 'FAIL %s\n' "$*" >&2
    exit 1
}

usage() {
    printf '%s\n' \
        'Usage: sudo bash installer/install.sh --package FILE --sha256 HEX --config-dir DIR --private-ip IP' \
        '       [--public-ip IP] [--hostname NAME] [--profile standalone] [--non-interactive] [--start]'
}

package='' checksum='' input='' private_ip='' public_ip='' hostname='' start=0
while (($#)); do
    case "$1" in
        --help|-h) usage; exit 0 ;;
        --non-interactive) shift ;;
        --start) start=1; shift ;;
        --package|--sha256|--config-dir|--private-ip|--public-ip|--hostname|--profile)
            (($# >= 2)) || die "missing value for $1"
            case "$1" in
                --package) package=$2 ;;
                --sha256) checksum=$2 ;;
                --config-dir) input=$2 ;;
                --private-ip) private_ip=$2 ;;
                --public-ip) public_ip=$2 ;;
                --hostname) hostname=$2 ;;
                --profile) [[ $2 == standalone ]] || die "unsupported profile: $2" ;;
            esac
            shift 2
            ;;
        *) usage >&2; die "unknown argument: $1" ;;
    esac
done

((EUID == 0)) || die 'run the installer as root'
[[ -f $package && -n $input && -f $input/opensips.cfg && -f $input/rtpengine.conf && -n $private_ip ]] ||
    die 'package, both engine configuration files and --private-ip are required'
[[ $checksum =~ ^[[:xdigit:]]{64}$ ]] || die 'supply the expected SHA-256 from a trusted source'

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
target=/etc/luminor/sbc
exec 9>/run/lock/luminor-sbc-installer.lock
flock -n 9 || die 'another Luminor installation is in progress'

work=$(mktemp -d /run/luminor-install.XXXXXXXX)
staged_config=''
cleanup() {
    rm -f -- "$work/package.deb"
    rm -rf -- "$work/config-package"
    rmdir -- "$work"
    if [[ -n $staged_config && -d $staged_config ]]; then
        rm -f -- "$staged_config/opensips.cfg" "$staged_config/rtpengine.conf"
        rmdir -- "$staged_config"
    fi
}
trap cleanup EXIT
install -m 0600 -- "$package" "$work/package.deb"
printf '%s  %s\n' "${checksum,,}" "$work/package.deb" | sha256sum --check --status ||
    die 'package checksum does not match'
[[ $(dpkg-deb -f "$work/package.deb" Package) == luminor-sbc-config ]] ||
    die 'expected a luminor-sbc-config package'
version=$(dpkg-deb -f "$work/package.deb" Version)
[[ -n $version ]] || die 'package version could not be determined'
installed=$(dpkg-query -W -f='${db:Status-Abbrev}:${Version}' luminor-sbc-config 2>/dev/null || true)
if [[ $installed == 'ii :'* && $installed != "ii :$version" ]]; then
    die 'a different package version is installed; use the upgrade workflow'
fi

if [[ -e $target || -L $target ]]; then
    [[ -d $target && ! -L $target ]] || die 'configuration path is not a regular directory'
    cmp -s -- "$input/opensips.cfg" "$target/opensips.cfg" &&
        cmp -s -- "$input/rtpengine.conf" "$target/rtpengine.conf" ||
        die 'existing configuration differs; refusing to replace it'
else
    preflight=(--private-ip "$private_ip")
    if [[ -n $public_ip ]]; then preflight+=(--public-ip "$public_ip"); fi
    if [[ -n $hostname ]]; then preflight+=(--hostname "$hostname"); fi
    bash "$root/preflight.sh" "${preflight[@]}"
fi

for dependency in systemd opensips luminor-sbc-opensips-modules luminor-sbc-rtpengine rtpengine-daemon python3 iproute2; do
    state=$(dpkg-query -W -f='${db:Status-Abbrev}' "$dependency" 2>/dev/null || true)
    [[ $state == 'ii ' ]] || die "install the required Debian package first: $dependency"
done
depends=$(dpkg-deb -f "$work/package.deb" Depends)
IFS=, read -r -a dependencies <<< "$depends"
for engine in luminor-sbc-opensips-modules luminor-sbc-rtpengine; do
    engine_pin=''
    dependency_name="^[[:space:]]*$engine([[:space:]]|[:(|]|$)"
    exact_pin="^[[:space:]]*$engine[[:space:]]*\(=[[:space:]]*([0-9][A-Za-z0-9.+:~-]*)\)[[:space:]]*$"
    for dependency in "${dependencies[@]}"; do
        [[ $dependency =~ $dependency_name ]] || continue
        if [[ -n $engine_pin || ! $dependency =~ $exact_pin ]]; then
            die "expected one exact dependency pin for $engine"
        fi
        engine_pin=${BASH_REMATCH[1]}
    done
    [[ -n $engine_pin ]] && dpkg --validate-version "$engine_pin" ||
        die "expected one exact dependency pin for $engine"
    actual_version=$(dpkg-query -W -f='${Version}' "$engine")
    dpkg --compare-versions "$actual_version" eq "$engine_pin" ||
        die "install $engine version $engine_pin (found $actual_version)"
done
ng_modules=$(dpkg-query -W -f='${X-Luminor-B2B-NG-Identity}' luminor-sbc-opensips-modules)
ng_config=$(dpkg-deb -f "$work/package.deb" X-Luminor-B2B-NG-Identity)
ng_manifest=b2b-ng-context-identity-v1.sha256
ng_env=$target/ng-context-identity.env
ng_mode=0
if [[ $ng_modules == v1 && $ng_config == v1 ]]; then
    ng_mode=1
    dpkg-deb -x "$work/package.deb" "$work/config-package"
    runtime=$work/config-package/usr/lib/luminor/sbc
    modules=/usr/lib/luminor/sbc/opensips/modules
    [[ -f $runtime/$ng_manifest && ! -L $runtime/$ng_manifest &&
       -f $runtime/opensips-runtime.sh && ! -L $runtime/opensips-runtime.sh ]] &&
        (cd "$modules" && sha256sum -- tm.so b2b_entities.so b2b_logic.so rtp_relay.so rtpengine.so) |
        cmp -s -- "$runtime/$ng_manifest" - || die 'B2B NG identity manifest differs from installed modules'
    LUMINOR_B2B_NG_CONTEXT_IDENTITY=1 bash "$runtime/opensips-runtime.sh" --check-ng-identity-artifact "$input/opensips.cfg" ||
        die 'B2B NG identity configuration artifact mismatch'
    if [[ ! -e $ng_env && -e /opt/luminor/sbc/alpha/current ]]; then
        die 'B2B NG identity requires a coordinated Alpha transition'
    fi
elif [[ $ng_modules || $ng_config ]] ||
     dpkg-deb -c "$work/package.deb" | grep -F "/$ng_manifest" >/dev/null; then
    die 'B2B NG identity requires matching v1 module and configuration capabilities'
elif [[ -e /usr/lib/luminor/sbc/$ng_manifest || -L /usr/lib/luminor/sbc/$ng_manifest ]]; then
    die 'existing B2B NG identity requires a coordinated package transition'
elif grep -Eq '^# luminor-requires: b2b-ng-context-identity|^[[:space:]]*modparam[[:space:]]*\([[:space:]]*[^,]+,[[:space:]]*"b2b_ng_context_identity"' "$input/opensips.cfg"; then
    die 'B2B NG identity artifact requires v1 packages'
fi
if [[ -e $ng_env || -L $ng_env ]]; then
    [[ $ng_mode == 1 && -f $ng_env && ! -L $ng_env &&
       $(stat -c '%u:%g:%a:%h' -- "$ng_env") == 0:0:600:1 ]] &&
        printf '%s\n' 'LUMINOR_B2B_NG_CONTEXT_IDENTITY=1' | cmp -s -- "$ng_env" - ||
        die 'existing B2B NG identity selection differs'
fi
if [[ $installed == "ii :$version" ]]; then
    installed_ng=$(dpkg-query -W -f='${X-Luminor-B2B-NG-Identity}' luminor-sbc-config)
    [[ $installed_ng == "$ng_config" ]] || die 'installed configuration capability differs from requested package'
    if ((ng_mode)); then
        installed_runtime=/usr/lib/luminor/sbc
        for artifact in opensips-runtime.sh "$ng_manifest"; do
            expected_mode=644
            [[ $artifact != opensips-runtime.sh ]] || expected_mode=755
            [[ -f $installed_runtime/$artifact && ! -L $installed_runtime/$artifact &&
               $(stat -c '%u:%g:%a:%h' -- "$installed_runtime/$artifact") == "0:0:$expected_mode:1" ]] &&
                cmp -s -- "$runtime/$artifact" "$installed_runtime/$artifact" ||
                die "installed B2B NG identity artifact differs from requested package: $artifact"
        done
    fi
fi
opensips_version=$(dpkg-query -W -f='${Version}' opensips)
dpkg --compare-versions "$opensips_version" ge 3.6 &&
    dpkg --compare-versions "$opensips_version" lt '3.7~' ||
    die 'OpenSIPS 3.6 LTS is required'

if [[ $installed != "ii :$version" ]]; then
    dpkg -i "$work/package.deb"
    systemctl daemon-reload
fi
if [[ ! -d $target ]]; then
    mkdir -p -m 0755 -- /etc/luminor
    staged_config=$(mktemp -d /etc/luminor/.sbc.XXXXXXXX)
    install -m 0644 -- "$input/opensips.cfg" "$staged_config/opensips.cfg"
    install -m 0644 -- "$input/rtpengine.conf" "$staged_config/rtpengine.conf"
    chmod 0755 "$staged_config"
    mv --no-clobber -T -- "$staged_config" "$target"
    [[ ! -d $staged_config ]] || die 'configuration path appeared during installation'
    staged_config=''
fi
if ((ng_mode)); then
    if [[ ! -e $ng_env ]]; then
        temporary=$(mktemp -- "$target/.ng-identity.XXXXXXXX")
        printf '%s\n' 'LUMINOR_B2B_NG_CONTEXT_IDENTITY=1' >"$temporary"
        mv -T --no-copy --update=none-fail -- "$temporary" "$ng_env"
    fi
    directory=/etc/systemd/system/luminor-sbc-signaling.service.d
    install -d -m 0755 "$directory"
    printf '[Service]\nEnvironmentFile=%s\n' "$ng_env" >"$directory/ng-context-identity.conf"
    chmod 0644 "$directory/ng-context-identity.conf"
    systemctl daemon-reload
fi
if ((start)); then
    systemctl start luminor-sbc-signaling.service
    systemctl is-active --quiet luminor-sbc-media.service
    systemctl is-active --quiet luminor-sbc-signaling.service
    printf 'Signaling and media units are active\n'
else
    printf 'Engine configuration installed. Start the units with --start when ready.\n'
fi
