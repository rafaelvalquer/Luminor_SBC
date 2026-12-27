#!/usr/bin/env bash
# Shared staging for the disposable Timeline and SIP Ladder fixtures.

stage_console_fixture_engines() {
    console_engine_args=()
    case ${LUMINOR_CONSOLE_W2:-0} in
        0)
            dpkg-deb -x /proof/luminor-sbc-opensips-modules_0.1.0-lab18.1_amd64.deb /
            cp /usr/lib/luminor/sbc/opensips/modules/*.so /usr/lib/x86_64-linux-gnu/opensips/modules/
            dpkg-deb -x /proof/luminor-sbc-rtpengine_0.1.0-lab18.1_amd64.deb /
            ln -s /usr/lib/luminor/sbc/rtpengine/rtpengine /usr/local/bin/rtpengine
            return
            ;;
        1) ;;
        *) echo 'LUMINOR_CONSOLE_W2 must be 0 or 1.' >&2; return 2 ;;
    esac

    local -a sip_debs=(/proof/luminor-sbc-opensips-modules_*+w2deferred1_amd64.deb)
    local -a media_debs=(/proof/luminor-sbc-rtpengine_*+w2deferred1_amd64.deb)
    local sip=${sip_debs[0]} media=${media_debs[0]} version deb runtime sip_root media_root
    if [[ ${#sip_debs[@]} != 1 || ${#media_debs[@]} != 1 || ! -f $sip || ! -f $media ]]; then
        echo 'The Console W2 fixture requires exactly one deferred module package and one matching RTPengine package.' >&2
        return 2
    fi
    for deb in "$sip" "$media"; do
        if ! awk -v name="${deb##*/}" '
            $2 == name || $2 == "*" name { count++ }
            END { exit(count != 1) }
        ' /proof/binaries.sha256; then
            echo "Missing or ambiguous fixture manifest entry: ${deb##*/}" >&2
            return 2
        fi
    done
    version=$(dpkg-deb -f "$sip" Version)
    if [[ $version != *+w2deferred1 || $(dpkg-deb -f "$media" Version) != "$version" ||
        $(dpkg-deb -f "$sip" Package) != luminor-sbc-opensips-modules ||
        $(dpkg-deb -f "$media" Package) != luminor-sbc-rtpengine ]]; then
        echo 'The Console W2 fixture packages do not form a matching pair.' >&2
        return 2
    fi

    runtime=$(mktemp -d /run/luminor-console-w2.XXXXXX)
    chmod 0755 "$runtime"
    dpkg-deb -x "$sip" "$runtime"
    dpkg-deb -x "$media" "$runtime"
    sip_root=$runtime/usr/lib/luminor/sbc/opensips
    media_root=$runtime/usr/lib/luminor/sbc/rtpengine
    (cd "$sip_root" && sha256sum --check --strict --quiet runtime-sha256.txt)
    (cd "$media_root" && sha256sum --check --strict --quiet SHA256SUMS)
    mkdir "$runtime/bin"
    ln -s "$sip_root/opensips" "$runtime/bin/opensips"
    ln -s "$media_root/rtpengine" "$runtime/bin/rtpengine"
    ln -s "$sip_root/modules" "$runtime/modules"
    console_engine_args=("$runtime")
    printf 'console_fixture_engines=w2-deferred version=%s\n' "$version"
}
