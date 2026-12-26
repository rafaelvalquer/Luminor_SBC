# Sourced by the disposable P7 guest checks after installation.
ng_modules=$(dpkg-query -W -f='${db:Status-Status}:${X-Luminor-B2B-NG-Identity}' luminor-sbc-opensips-modules)
ng_config=$(dpkg-query -W -f='${db:Status-Status}:${X-Luminor-B2B-NG-Identity}' luminor-sbc-config)
[[ $ng_modules == "$ng_config" ]]
ng_selection=0
ng_compile=()
ng_env=/etc/luminor/sbc/ng-context-identity.env
ng_manifest=/usr/lib/luminor/sbc/b2b-ng-context-identity-v1.sha256
case "$ng_modules" in
    installed:v1)
        [[ -f $ng_env && ! -L $ng_env && $(stat -c '%u:%g:%a:%h' "$ng_env") == 0:0:600:1 ]]
        printf '%s\n' 'LUMINOR_B2B_NG_CONTEXT_IDENTITY=1' | cmp -s - "$ng_env"
        ! grep -Eq '^[[:space:]]*delete-delay[[:space:]]*=' /etc/luminor/sbc/rtpengine.conf
        LUMINOR_B2B_NG_CONTEXT_IDENTITY=1 /usr/lib/luminor/sbc/opensips-runtime.sh --check-ng-identity-artifact /etc/luminor/sbc/opensips.cfg
        ng_selection=1
        ng_compile=(--ng-context-identity)
        ;;
    installed:) [[ ! -e $ng_env && ! -L $ng_env && ! -e $ng_manifest && ! -L $ng_manifest ]] ;;
    *) exit 69 ;;
esac

w2_selection=0
w2_env=/etc/luminor/sbc/rtcp-w2.env
case $(dpkg-query -W -f='${X-Luminor-RTCP-W2-Activation}' luminor-sbc-config) in
    '') ;;
    paired-codec-defer-v1)
        [[ -f $w2_env && ! -L $w2_env && $(stat -c '%u:%g:%a:%h' "$w2_env") == 0:0:600:1 ]]
        grep -Fxq 'LUMINOR_RTCP_W2_DEFERRED=1' "$w2_env"
        w2_selection=1
        ;;
    *) exit 69 ;;
esac
