#!/usr/bin/env bash
# Construct and validate a runtime config with the patched modules searched first.
set -euo pipefail
umask 077

mode=${1:-}
config=${2:-}
destination=${3:-}
registrant_preflight=0
case "$mode" in
    --check-registrant-artifact)
        (( $# == 2 )) || exit 2
        registrant_preflight=1
        mode=--check ;;
    --check|--check-w2-artifact|--check-ng-identity-artifact|--check-setup-retention-artifact|--check-opus-v3-artifact|--check-g722-v5-artifact|--check-ladder-b2-artifact|--check-routing-r3-artifact|--check-routing-r4-artifact|--check-media-m3-artifact|--check-media-m3-offline-artifact|--check-media-mf1-artifact|--check-media-mf1-offline-artifact)
        (( $# == 2 )) || exit 2 ;;
    --prepare|--start|--activate) (( $# == 3 )) || exit 2 ;;
    *) echo 'Usage: opensips-runtime.sh --check CONFIG | --check-*-artifact CONFIG | --prepare CONFIG OUTPUT | --start CONFIG OUTPUT | --activate CONFIG OUTPUT' >&2; exit 2 ;;
esac

registrant_marker=/etc/luminor/sbc/registrant.enabled
registrant_enabled=0
if [[ -e $registrant_marker || -L $registrant_marker ]]; then
    if [[ ! -f $registrant_marker || -L $registrant_marker ||
          $(stat -c '%u:%g:%a:%h' -- "$registrant_marker") != 0:0:644:1 ]] ||
       ! printf 'registrant-unix-v1\n' | cmp -s -- "$registrant_marker" -; then
        echo 'Invalid local SIP registrant selection' >&2
        exit 69
    fi
    registrant_enabled=1
fi
if ! registrant_artifact=$(LC_ALL=C awk '
    BEGIN {
        marker = "# luminor-requires: registrant-unix-v1"
        canonical[marker] = 0
        canonical["loadmodule \"db_postgres.so\""] = 0
        canonical["loadmodule \"uac_auth.so\""] = 0
        canonical["loadmodule \"uac_registrant.so\""] = 0
        canonical["modparam(\"uac_registrant\", \"db_url\", \"postgres://luminor_registrant@%2Fvar%2Frun%2Fpostgresql/luminor_registrant\")"] = 0
        canonical["modparam(\"uac_registrant\", \"timer_interval\", 10)"] = 0
        modules = "(^|[^[:alnum:]_])(db_postgres|uac_auth|uac_registrant)([^[:alnum:]_]|$)"
    }
    $0 in canonical { canonical[$0]++; next }
    /^[[:space:]]*#[[:space:]]*luminor-requires:[[:space:]]*registrant/ { invalid = 1 }
    /^[[:space:]]*#/ { next }
    /^[[:space:]]*(mpath|include_file|import_file)([^[:alnum:]_]|$)/ { noncanonical = 1 }
    /^[[:space:]]*loadmodule([^[:alnum:]_]|$)/ {
        if ($0 ~ modules) invalid = 1
        if ($0 !~ /^[[:space:]]*loadmodule[[:space:]]+"[A-Za-z0-9_-]+\.so"[[:space:]]*(#.*)?$/) noncanonical = 1
    }
    /^[[:space:]]*modparam([^[:alnum:]_]|$)/ {
        if ($0 ~ modules) invalid = 1
        if ($0 !~ /^[[:space:]]*modparam[[:space:]]*\([[:space:]]*"[A-Za-z0-9_-]+"[[:space:]]*,.*\)[[:space:]]*(#.*)?$/) noncanonical = 1
    }
    END {
        required = canonical[marker]
        if (invalid || required > 1 || (required && noncanonical)) exit 1
        for (line in canonical)
            if (canonical[line] != required) exit 1
        print required
    }
' "$config"); then
    echo 'Invalid SIP registrant artifact contract' >&2
    exit 69
fi
if ((registrant_preflight)); then
    if [[ $registrant_artifact != 1 ]]; then
        echo 'SIP registrant preflight requires a registrant-unix-v1 artifact' >&2
        exit 69
    fi
elif [[ $mode == --check || $mode == --prepare || $mode == --start || $mode == --activate ]]; then
    if [[ $registrant_artifact != "$registrant_enabled" ]]; then
        echo 'SIP registrant artifact differs from the local selection' >&2
        exit 69
    fi
fi

registrant_force_log=0
if [[ ${LUMINOR_REGISTRANT_ADMIN:-0} == 1 ]]; then
    log_count=$(grep -Ec '^[[:space:]]*log_level([^[:alnum:]_]|$)' "$config" || :)
    safe_log_count=$(grep -Ec '^[[:space:]]*log_level[[:space:]]*=[[:space:]]*[0-2][[:space:]]*$' "$config" || :)
    if (( ! registrant_enabled || ! registrant_artifact || log_count > 1 || log_count != safe_log_count )) ||
       grep -Eq '^[[:space:]]*debug_mode([^[:alnum:]_]|$)|mi_fifo[.]so|modparam[[:space:]]*[(][[:space:]]*"mi_fifo"' "$config"; then
        echo 'REGISTER administration requires a qualified SIP artifact with debug logging disabled' >&2
        exit 69
    fi
    if ((log_count == 0)); then registrant_force_log=1; fi
fi

ladder_collector_can_receive_context() {
    local pid= marker_pid= capability= extra= attempt
    local expected=$1
    local marker=/run/luminor-sbc-sip-trace/listener-context
    if [[ $expected == b2 ]]; then marker+=-v2; fi
    for attempt in {1..15}; do
        pid=$(systemctl show --property=MainPID --value luminor-sbc-sip-trace.service 2>/dev/null) || return 1
        if [[ $expected == b2 && $pid == 0 ]]; then return 0; fi
        if [[ $pid =~ ^[1-9][0-9]*$ && -f $marker && ! -L $marker ]] &&
           read -r capability marker_pid extra < "$marker" &&
           [[ $capability == "$expected" && $pid == "$marker_pid" && -z $extra ]]; then
            return 0
        fi
        if ((attempt < 15)); then sleep .1; fi
    done
    # During an outage the installed pair still needs to emit the enriched format.
    # A live process with no matching readiness marker can be an older collector.
    [[ $pid == 0 ]]
}

ladder_v2_context() {
    LC_ALL=C awk -v correlation="$1" '
        function valid_ip(value, octets, j) {
            if (split(value, octets, /[.]/) != 4 || octets[1]+0 == 0 || octets[1]+0 >= 224) return 0
            for (j = 1; j <= 4; j++)
                if (octets[j] !~ /^(0|[1-9][0-9]?[0-9]?)$/ || octets[j]+0 > 255) return 0
            return 1
        }
        function add(protocol, ip, port, endpoint) {
            if (!valid_ip(ip) || port !~ /^[1-9][0-9]+$/ || length(port) > 5 || port+0 < 1024 || port+0 > 65535) {
                invalid = 1
                return
            }
            endpoint = protocol ip "/" port
            if (seen[endpoint]++) return
            endpoints = endpoints (endpoints == "" ? "" : ",") endpoint
            count++
        }
        $0 ~ correlation { correlations++ }
        $0 == "# luminor-requires: ladder-bind-context-b2" { markers++ }
        /^[[:space:]]*trace[(]"luminor_ladder", "b", "sip", , , [$]var[(]ladder_correlation[)][)];$/ { emissions++ }
        /^[[:space:]]*(include_file|import_file)([^[:alnum:]_]|$)/ { invalid = 1 }
        $0 == "socket=hep_udp:127.0.0.1:9061" { hep++; next }
        $0 == "socket=udp:127.0.0.1:15060" { next }
        /^[[:space:]]*socket[[:space:]]*=/ {
            if (split($1, socket, ":") != 3 || socket[1] !~ /^socket=(udp|tcp|tls)$/ || ++listeners > 32) {
                invalid = 1
                next
            }
            protocol = socket[1] == "socket=udp" ? "u" : (socket[1] == "socket=tcp" ? "t" : "s")
            add(protocol, socket[2], socket[3])
            if (NF == 3 && $2 == "as" && split($3, alias, ":") == 2) add(protocol, alias[1], alias[2])
            else if (NF != 1) invalid = 1
        }
        END {
            if (invalid || markers != 1 || correlations != 1 || emissions != 1 || hep != 1 || count < 1 || count > 64) exit 1
            print "b2:" endpoints
        }
    ' "$config"
}

# Bracket expressions keep the literal characters intact in awk -v assignments.
ladder_correlation='^[[:space:]]*pv_printf[(][$]var[(]ladder_correlation[)], "[A-Za-z0-9_.-]+:[$]shv[(]cdr_generation[)]:[$]var[(]ladder_call[)]"[)];$'

ladder_v2_installed() {
    [[ $(/opt/luminor/sbc/bin/luminor-sip-trace-collector listener-context-version-v2 2>/dev/null) == b2 ]]
}

if [[ $mode == --check-ladder-b2-artifact ]]; then
    if ladder_v2_installed && ladder_v2_context "$ladder_correlation" >/dev/null &&
       ladder_collector_can_receive_context b2; then
        printf 'b2\n'
        exit 0
    fi
    echo 'SIP Ladder b2 requires a compatible runtime and collector' >&2
    exit 69
fi

ng_identity_manifest=$(dirname -- "$0")/b2b-ng-context-identity-v1.sha256
ng_identity=${LUMINOR_B2B_NG_CONTEXT_IDENTITY-}
case "$ng_identity" in ''|0|1) ;; *) echo 'LUMINOR_B2B_NG_CONTEXT_IDENTITY must be 0 or 1' >&2; exit 69 ;; esac
if [[ -e $ng_identity_manifest || -L $ng_identity_manifest ]]; then
    if [[ ! -f $ng_identity_manifest || -L $ng_identity_manifest ||
          $(stat -c '%u:%g:%a:%h' -- "$ng_identity_manifest") != 0:0:644:1 || $ng_identity == 0 ]]; then
        echo 'Invalid B2B NG identity package manifest or selection' >&2; exit 69
    fi
    if [[ -z $ng_identity && ( $mode == --start || $mode == --activate ) ]]; then
        echo 'B2B NG identity runtime requires explicit service selection' >&2; exit 69
    fi
    ng_identity=1
elif [[ $ng_identity == 1 || $mode == --check-ng-identity-artifact ]]; then
    echo 'B2B NG identity requires the approved modules/configuration pair' >&2; exit 69
fi
if ! LC_ALL=C awk -v required="${ng_identity:-0}" '
    $0 == "# luminor-requires: b2b-ng-context-identity-v1" { markers++ }
    /^[[:space:]]*#/ { next }
    /^[[:space:]]*modparam([^[:alnum:]_]|$)/ && !/\)[[:space:]]*(#.*)?$/ { multiline=1 }
    /^[[:space:]]*modparam[[:space:]]*\([[:space:]]*"[^"]+"[[:space:]]*,[[:space:]]*"b2b_ng_context_identity"[[:space:]]*,/ {
        params++
        if ($0 == "modparam(\"rtp_relay\", \"b2b_ng_context_identity\", 1)") canonical++
    }
    /^[[:space:]]*(mpath|include_file|import_file)([^[:alnum:]_]|$)/ { imports=1 }
    /^[[:space:]]*loadmodule([^[:alnum:]_]|$)/ &&
        !/^[[:space:]]*loadmodule[[:space:]]+"[A-Za-z0-9_-]+\.so"[[:space:]]*(#.*)?$/ { modules=1 }
    END {
        if (required == 1) { if (markers != 1 || params != 1 || canonical != 1 || imports || modules || multiline) exit 69 }
        else if (markers || params) exit 69
    }
' "$config"; then
    echo 'B2B NG identity artifact does not match the installed capability' >&2; exit 69
fi
if [[ $mode == --check-ng-identity-artifact ]]; then exit 0; fi

deferred_pair_release=0
release_manifest=$(dirname -- "$0")/opensips-runtime-v1.sha256
if ! setup_retention=$(LC_ALL=C awk '
    $0 == "# luminor-requires: b2b-setup-retention-v1" { markers++ }
    /^[[:space:]]*#/ { next }
    /^[[:space:]]*modparam[[:space:]]*\([[:space:]]*"b2b_logic"[[:space:]]*,[[:space:]]*"setup_retention"[[:space:]]*,/ {
        params++
        if ($0 == "modparam(\"b2b_logic\", \"setup_retention\", 1)") canonical++
    }
    /^[[:space:]]*modparam[[:space:]]*\([[:space:]]*"b2b_logic"[[:space:]]*,[[:space:]]*"cleanup_period"[[:space:]]*,/ {
        cleaners++
        if ($0 == "modparam(\"b2b_logic\", \"cleanup_period\", 1)") canonical_cleaners++
    }
    END {
        if (!markers && !params) exit
        if (markers != 1 || params != 1 || canonical != 1 || cleaners != 1 || canonical_cleaners != 1) exit 69
        print "1"
    }
' "$config"); then
    echo 'B2B setup retention requires the capability marker and canonical timer parameters' >&2
    exit 69
fi
if [[ $setup_retention == 1 ]]; then
    setup_retention_manifest=$(dirname -- "$0")/b2b-setup-retention-v1.sha256
    if [[ $deferred_pair_release != 1 || ! -f $setup_retention_manifest || -L $setup_retention_manifest ||
          $(stat -c '%u:%g:%a:%h' -- "$setup_retention_manifest") != 0:0:644:1 ]] ||
       ! cmp -s -- "$setup_retention_manifest" "$release_manifest"; then
        echo 'B2B setup retention requires the approved OpenSIPS runtime pair' >&2
        exit 69
    fi
fi

if [[ $mode == --check-setup-retention-artifact ]]; then
    if [[ $setup_retention == 1 ]]; then
        bash "$(dirname -- "$0")/verify-w2-deferred-runtime.sh"
    fi
    exit 0
fi

cdr_format=v1
if grep -Fqx '# luminor-requires: cdr-journal-frame-v2' -- "$config"; then cdr_format=v2; fi

# The optional r2 writer is compiled as a canonical, single-line emitter and
# subscription. Validate that contract before rendering or starting the daemon.
# Legacy artifacts keep their existing path, but an r2 emitter without its
# marker is always refused.
if ! routing_journal_spec=$(LC_ALL=C awk '
    BEGIN {
        marker = "# luminor-requires: routing-provenance-v2"
        evaluation_marker = "# luminor-requires: routing-evaluation-v3"
        admission_marker = "# luminor-requires: routing-admission-a1"
        admission_subscription = "    subscribe_event(\042E_LUMINOR_ROUTING_ADMISSION\042, \042flatstore:"
        row_prefix = "    pv_printf($avp(trace_attempt_row), \"r2|"
        evaluation_prefix = "        pv_printf($avp(trace_attempt_row), \"r3|"
        evaluation_tail = "|$b2b_logic.ctx(trace_exclusions)|$b2b_logic.ctx(trace_admissions)\");"
        row_body = "|$shv(cdr_generation)|$var(cdr_call)|$var(cdr_attempt)|$var(cdr_sec)|$var(cdr_usec)|$b2b_logic.ctx(trace_ingress)|$b2b_logic.ctx(trace_route)|$b2b_logic.ctx(trace_group)|$b2b_logic.ctx(trace_strategy)|$var(trace_host)|$var(trace_port)|$var(trace_profile)|$var(trace_engine)|$var(trace_retry_code)|$var(trace_egress)|"
        subscription = "    subscribe_event(\"E_LUMINOR_ROUTING_ATTEMPT\", \"flatstore:"
        raise = "    raise_event(\"E_LUMINOR_ROUTING_ATTEMPT\", , $avp(trace_attempt_row));"
    }
    $0 == marker { markers++ }
    $0 == evaluation_marker { evaluation_markers++ }
    $0 == admission_marker { admission_markers++ }
    /^[[:space:]]*subscribe_event[[:space:]]*\([[:space:]]*"E_LUMINOR_ROUTING_ADMISSION"[[:space:]]*,/ {
        admission_subscriptions++
        admission_line = $0
    }
    index($0, "r2|") && (index($0, "trace_attempt_row") || index($0, "E_LUMINOR_ROUTING_ATTEMPT")) {
        emitters++
        split($0, fields, "|")
        node = fields[2]
        hash = substr(fields[18], 1, 64)
        if (node ~ /^[A-Za-z0-9][A-Za-z0-9_.-]*$/ && length(node) <= 64 &&
            length(hash) == 64 && hash ~ /^[a-f0-9]+$/) {
            if ($0 == row_prefix node row_body hash "\");") canonical_emitters++
            if ($0 == "    " row_prefix node row_body hash "\");") nested_emitters++
        }
    }
    index($0, "r3|") && (index($0, "trace_attempt_row") || index($0, "E_LUMINOR_ROUTING_ATTEMPT")) {
        evaluation_emitters++
        split($0, fields, "|")
        evaluation_node = fields[2]
        evaluation_hash = fields[18]
        if ($0 == evaluation_prefix evaluation_node row_body evaluation_hash evaluation_tail)
            canonical_evaluation_emitters++
    }
    index($0, "E_LUMINOR_ROUTING_ATTEMPT") {
        if ($0 == raise) raises++
        else if (index($0, subscription) == 1) {
            candidate = substr($0, length(subscription) + 1)
            path = substr(candidate, 1, length(candidate) - 3)
            if ($0 == subscription path "\");" && path ~ /^\/([A-Za-z0-9_.-]+\/)*[A-Za-z0-9_.-]+$/ &&
                path !~ /\/\.\.?($|\/)/ && length(path) + 8 < 4096) {
                subscriptions++
                parts = split(path, components, "/")
                for (i = 1; i < parts; i++) if (length(components[i]) > 255) conflict=1
                if (length(components[parts]) + 8 > 255) conflict=1
            }
            else conflict=1
        } else conflict=1
    }
    /^[[:space:]]*#/ { next }
    /(^|[^[:alnum:]_])(include_file|import_file)([^[:alnum:]_]|$)/ { imports=1 }
    END {
        if (admission_markers && (admission_markers != 1 || markers != 1 || admission_subscriptions != 1 ||
            admission_line != admission_subscription path "\042);"))
            exit 69
        if (markers == 0 && emitters == 0 && evaluation_markers == 0 && evaluation_emitters == 0) exit 0
        if (markers != 1 || emitters != 1 || raises != 1 || subscriptions != 1 || conflict || imports)
            exit 69
        if (evaluation_markers || evaluation_emitters) {
            if (evaluation_markers != 1 || evaluation_emitters != 1 || canonical_evaluation_emitters != 1 ||
                nested_emitters != 1 || evaluation_node != node || evaluation_hash != hash)
                exit 69
            print "r3 " path
        } else {
            if (canonical_emitters != 1) exit 69
            print "r2 " path
        }
    }
' "$config"); then
    echo 'Routing provenance or evaluation requires canonical marked journal emitters and subscriptions' >&2
    exit 69
fi
routing_format=r2
routing_r2_path=
if [[ $routing_journal_spec ]]; then
    routing_format=${routing_journal_spec%% *}
    routing_r2_path=${routing_journal_spec#* }
fi
if [[ $mode == --check-routing-r3-artifact ]]; then
    [[ $routing_r2_path && $routing_format == r3 ]] || exit 69
    printf '%s\n' r3
    exit 0
fi
if [[ $routing_r2_path && $mode != --check && $mode != --check-w2-artifact &&
      $mode != --check-routing-r4-artifact &&
      $mode != --check-opus-v3-artifact && $mode != --check-g722-v5-artifact &&
      $mode != --check-media-*-artifact && $mode != --activate ]]; then
    echo 'Routing provenance r2 requires guarded signaling activation' >&2
    exit 69
fi

media_codec_parameter='modparam("rtp_relay", "media_audio_codec", 1)'
media_refusal_parameter='modparam("rtp_relay", "media_offer_refusal", 1)'
media_observation_journal() {
    LC_ALL=C awk -v requirement="# luminor-requires: $1" -v name="\"$2\"" -v parameter="$3" '
    BEGIN {
        media = "    subscribe_event(\042E_LUMINOR_MEDIA_OBSERVATION\042, \042flatstore:"
        routing = "    subscribe_event(\042E_LUMINOR_ROUTING_ATTEMPT\042, \042flatstore:"
    }
    $0 == requirement { markers++ }
    /^[[:space:]]*#/ { next }
    /(^|[^[:alnum:]_])(include_file|import_file)([^[:alnum:]_]|$)/ { imports=1 }
    index($0, name) { directives++; if ($0 != parameter) invalid=1 }
    $0 == "modparam(\042rtp_relay\042, \042media_observations\042, 1)" { observations++ }
    /^[[:space:]]*subscribe_event([^[:alnum:]_]|$)/ && /"E_LUMINOR_MEDIA_OBSERVATION"/ &&
        index($0, media) != 1 { invalid=1 }
    /^[[:space:]]*subscribe_event([^[:alnum:]_]|$)/ && /"E_LUMINOR_ROUTING_ATTEMPT"/ &&
        index($0, routing) != 1 { invalid=1 }
    index($0, media) == 1 {
        media_count++
        path = substr($0, length(media) + 1, length($0) - length(media) - 3)
        if ($0 != media path "\042);" ||
            path !~ /^\/([A-Za-z0-9_.-]+\/)*routing\/events\.log$/ || path ~ /\/\.\.?($|\/)/)
            invalid=1
    }
    index($0, routing) == 1 { routing_count++; routing_line=$0 }
    END {
        if (!markers && !directives) exit 0
        if (invalid || imports || markers != 1 || directives != 1 || observations != 1 ||
            media_count != 1 || routing_count != 1 || routing_line != routing path "\042);")
            exit 69
        print path
    }
' "$config"
}
if ! media_codec_journal=$(media_observation_journal media-observation-m3 media_audio_codec "$media_codec_parameter") ||
   ! media_refusal_journal=$(media_observation_journal media-offer-refusal-mf1 media_offer_refusal "$media_refusal_parameter"); then
    echo 'Media observation requires one canonical parameter per capability and a shared media and routing journal' >&2
    exit 69
fi
if [[ ( $media_codec_journal || $media_refusal_journal ) && $mode != --check && $mode != --check-w2-artifact &&
      $mode != --check-routing-r4-artifact &&
      $mode != --check-opus-v3-artifact && $mode != --check-g722-v5-artifact &&
      $mode != --check-media-*-artifact && $mode != --activate ]]; then
    echo 'Media observation requires guarded signaling activation' >&2
    exit 69
fi

writer_lock=
if [[ $mode == --activate && ${LUMINOR_OBSERVABILITY_WRITER_LOCK:-} ]]; then
    writer_lock=$LUMINOR_OBSERVABILITY_WRITER_LOCK
    if [[ $writer_lock != /run/lock/luminor-sbc-journal-writer.lock || ! -f $writer_lock || -L $writer_lock ||
          $(stat -c '%u:%G:%a:%h' -- "$writer_lock") != 0:opensips:640:1 ]]; then
        echo 'Invalid observability writer lock' >&2
        exit 69
    fi
    # Keep maintenance out of the mount and journal inspection, as well as the writer.
    exec {writer_guard}<"$writer_lock"
    /usr/bin/flock --shared --nonblock --conflict-exit-code 69 "$writer_guard"
fi

w2_journal=${LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL:-}
w2_storage=
fixed_codec_deferred_release=0
standard_affinity_release=0
standard_affinity=${LUMINOR_W2_STANDARD_AFFINITY-0}
case "$standard_affinity" in
    0|1) ;;
    *) echo 'LUMINOR_W2_STANDARD_AFFINITY must be 0 or 1' >&2; exit 69 ;;
esac
w2_deferred=${LUMINOR_RTCP_W2_DEFERRED:-0}
case "$w2_deferred" in
    0) ;;
    1)
        if [[ ! $w2_journal || $deferred_pair_release != 1 ]]; then
            echo 'RTCP W2 deferred reoffers require the paired launcher and a W2 journal' >&2
            exit 69
        fi
        ;;
    *) echo 'LUMINOR_RTCP_W2_DEFERRED must be 0 or 1' >&2; exit 69 ;;
esac
standard_affinity_artifact() {
    LC_ALL=C awk -v selected="$standard_affinity" '
        $0 == "# luminor-requires: w2-standard-affinity-v1" { markers++ }
        /^[[:space:]]*modparam[[:space:]]*[(][^,]*,[[:space:]]*"codec_standard_set"/ {
            selectors++
            if ($0 == "modparam(\"rtp_relay\", \"codec_standard_set\", 43)") expected++
        }
        /^[[:space:]]*if[[:space:]]*[(].*rtp_relay_select_b2b_standard[[:space:]]*[(]/ { requests++ }
        /^[[:space:]]*if[[:space:]]*[(].*[{] [$]b2b_logic[.]ctx[(]media_relay_mode[)] = "standard"; [}]$/ {
            standard_policy++
        }
        /^[[:space:]]*modparam[[:space:]]*[(][^,]*,[[:space:]]*"rtpengine_sock"/ {
            sockets++
            if ($0 == "modparam(\"rtpengine\", \"rtpengine_sock\", \"udp:127.0.0.1:2223\")") w2++
            if ($0 == "modparam(\"rtpengine\", \"rtpengine_sock\", \"43 == udp:127.0.0.1:2224\")") standard++
        }
        END {
            if (!selected) exit (markers || selectors || requests || standard_policy)
            exit !(markers == 1 && selectors == 1 && expected == 1 && requests <= 1 &&
                requests == standard_policy + 0 &&
                sockets == 2 && w2 == 1 && standard == 1)
        }
    ' "$config"
}
if ! standard_affinity_artifact; then
    echo 'The OpenSIPS artifact does not match the selected Standard/W2 media affinity' >&2
    exit 69
fi
if ! routing_affinity_path=$(LC_ALL=C awk -v selected="$standard_affinity" '
    BEGIN {
        prefix = "    subscribe_event(\042E_LUMINOR_ROUTING_ATTEMPT\042, \042flatstore:"
        frame = "        pv_printf($var(trace_affinity_row), \042r4|$avp(trace_attempt_row)|$b2b_logic.ctx(media_relay_mode)\042);"
        replace = "        $avp(trace_attempt_row) := $var(trace_affinity_row);"
    }
    $0 == "# luminor-requires: routing-relay-affinity-v1" { markers++ }
    index($0, "pv_printf($var(trace_affinity_row)") { emitters++; if ($0 == frame) canonical++ }
    index($0, "$var(trace_affinity_row);") { replacements++; if ($0 == replace) canonical_replace++ }
    /^[[:space:]]*subscribe_event[[:space:]]*[(][[:space:]]*"E_LUMINOR_ROUTING_ATTEMPT"/ {
        subscriptions++
        if (index($0, prefix) == 1) {
            path = substr($0, length(prefix) + 1, length($0) - length(prefix) - 3)
            if ($0 != prefix path "\042);" || path !~ /^\/([A-Za-z0-9_.-]+\/)*routing\/events[.]log$/ ||
                path ~ /\/\.\.?($|\/)/ || length(path) >= 4096) invalid=1
        }
    }
    END {
        if (!markers && !emitters && !replacements) exit 0
        if (!selected || markers != 1 || emitters != 1 || canonical != 1 ||
            replacements != 1 || canonical_replace != 1 || subscriptions != 1 || !path || invalid)
            exit 69
        print path
    }
' "$config"); then
    echo 'Routing relay affinity requires the canonical dual journal emitter' >&2
    exit 69
fi
if [[ $standard_affinity == 1 ]]; then
    if [[ $standard_affinity_release != 1 || $w2_deferred != 1 || $fixed_codec_deferred_release != 5 || $ng_identity != 1 ]]; then
        echo 'Standard/W2 affinity requires the approved pair, W2 capture and B2B NG identity' >&2
        exit 69
    fi
    if [[ ( $mode == --activate || $mode == --start ) ]] &&
       { ! systemctl is-active --quiet luminor-sbc-media.service ||
         ! systemctl is-active --quiet luminor-sbc-media-standard.service; }; then
        echo 'Standard/W2 affinity requires both ready media services' >&2
        exit 69
    fi
fi
opus_requirements=$(LC_ALL=C awk '$0 == "# luminor-requires: fixed-transcode-opus-v3" { count++ } END { print count+0 }' "$config")
if [[ $opus_requirements != 0 || $mode == --check-opus-v3-artifact ]]; then
    opus_manifest=$(dirname -- "$0")/b2b-fixed-opus-v3.sha256
    if [[ $opus_requirements != 1 || $w2_deferred != 1 || $fixed_codec_deferred_release != [345] ||
          ! -f $opus_manifest || -L $opus_manifest ||
          $(stat -c '%u:%g:%a:%h' -- "$opus_manifest") != 0:0:644:1 ]] ||
       ! cmp -s -- "$opus_manifest" "$release_manifest"; then
        echo 'Fixed Opus transcoding requires an approved Opus-capable W2 pair and its activation' >&2
        exit 69
    fi
    if [[ $mode == --check-opus-v3-artifact ]]; then
        bash "$(dirname -- "$0")/verify-w2-deferred-runtime.sh"
        exit 0
    fi
fi
g722_requirements=$(LC_ALL=C awk '$0 == "# luminor-requires: fixed-transcode-g722-v5" { count++ } END { print count+0 }' "$config")
if [[ $g722_requirements != 0 || $mode == --check-g722-v5-artifact ]]; then
    g722_manifest=$(dirname -- "$0")/b2b-fixed-g722-v5.sha256
    if [[ $g722_requirements != 1 || $w2_deferred != 1 || $fixed_codec_deferred_release != 5 ||
          ! -f $g722_manifest || -L $g722_manifest ||
          $(stat -c '%u:%g:%a:%h' -- "$g722_manifest") != 0:0:644:1 ]] ||
       ! cmp -s -- "$g722_manifest" "$release_manifest"; then
        echo 'Fixed G.722 transcoding requires the approved negotiated-v5 W2 pair and its activation' >&2
        exit 69
    fi
fi
if [[ $w2_deferred == 1 && $fixed_codec_deferred_release != [12345] ]] &&
    LC_ALL=C grep -Eq \
    '^# luminor-requires: fixed-transcode-policy-v1$|^[[:space:]]*b2b_reject_policy_answer\(\);[[:space:]]*$' -- "$config"; then
    echo 'Fixed transcoding profiles require support in RTCP W2 deferred reoffers' >&2
    exit 78
fi
if [[ $w2_journal ]]; then
    if [[ ! $w2_journal =~ ^(/[A-Za-z0-9_.-]+)+/rtcp-window/events\.log$ ||
          $w2_journal =~ /\.\.?/ || ( $mode != --check && $mode != --check-w2-artifact && $mode != --check-g722-v5-artifact &&
          $mode != --check-routing-r4-artifact &&
          $mode != --check-media-*-artifact && $mode != --activate ) ]]; then
        echo 'RTCP W2 requires a canonical journal path and guarded signaling activation' >&2
        exit 69
    fi
    w2_storage=${w2_journal%/rtcp-window/events.log}
    if [[ $routing_affinity_path && $routing_affinity_path != "$w2_storage/routing/events.log" ]]; then
        echo 'Routing relay affinity requires the provisioned W2 routing journal' >&2
        exit 69
    fi
    if [[ $mode == --activate && ( ! $writer_lock || $w2_storage != "${LUMINOR_OBSERVABILITY_STORAGE:-}" ) ]]; then
        echo 'RTCP W2 requires the signaling writer lock and the provisioned mount' >&2
        exit 69
    fi
fi

render_w2() {
    local enabled=$1
    if [[ ! $w2_journal ]]; then
        cat -- "$config"
        return
    fi
    LC_ALL=C awk -v enabled="$enabled" -v journal="$w2_journal" -v storage="$w2_storage" \
        -v combined="$w2_deferred" -v codec_release="$fixed_codec_deferred_release" '
        BEGIN {
            reliable = combined && (codec_release >= 2 && codec_release <= 5)
            observations = "modparam(\"rtp_relay\", \"media_observations\", 1)"
            media = "    subscribe_event(\"E_LUMINOR_MEDIA_OBSERVATION\", \"flatstore:" storage "/routing/events.log\");"
        }
        /^[[:space:]]*(include_file|import_file)([^[:alnum:]_]|$)/ { conflict=1 }
        /"codec_deferred_reoffers"/ &&
            $0 != "modparam(\"rtp_relay\", \"codec_deferred_reoffers\", 0)" { deferred=1 }
        combined && /(^|[^[:alnum:]_])(codec_transactions|codec_deferred_reoffers|codec_recovery_reoffers|codec_reliable_reoffers)([^[:alnum:]_]|$)/ { codec_conflict=1 }
        reliable && /(^|[^[:alnum:]_])(passthru_prack|codec_transition_reoffers)([^[:alnum:]_]|$)/ { codec_conflict=1 }
        /"media_rtcp_windows"|"E_LUMINOR_RTCP_WINDOW"/ { conflict=1 }
        $0 == "# luminor-requires: rc2-media-draft-v1" { rc2=1 }
        { print }
        reliable && /^[[:space:]]*loadmodule[[:space:]]+"b2b_entities\.so"[[:space:]]*(#.*)?$/ {
            entities++
            if (enabled) print "modparam(\"b2b_entities\", \"passthru_prack\", 1)"
        }
        $0 == observations {
            parameters++
            if (enabled) {
                print "modparam(\"rtp_relay\", \"media_rtcp_windows\", 2)"
                if (combined) {
                    print "modparam(\"rtp_relay\", \"codec_transactions\", 1)"
                    print "modparam(\"rtp_relay\", \"codec_deferred_reoffers\", 1)"
                    if (reliable) print "modparam(\"rtp_relay\", \"codec_reliable_reoffers\", 1)"
                }
            }
        }
        $0 == media {
            subscriptions++
            if (enabled) print "    subscribe_event(\"E_LUMINOR_RTCP_WINDOW\", \"flatstore:" journal "\");"
        }
        END {
            if (rc2) {
                print "RTCP W2 does not support RC.2 media drafts" > "/dev/stderr"
                exit 69
            }
            if (codec_conflict) {
                print "RTCP W2 deferred reoffers require launcher-owned codec parameters" > "/dev/stderr"
                exit 69
            }
            if (deferred) {
                print "RTCP W2 requires codec_deferred_reoffers to be disabled" > "/dev/stderr"
                exit 69
            }
            if (conflict || parameters != 1 || subscriptions != 1 || (reliable && entities != 1)) {
                print "RTCP W2 requires an unambiguous media observation configuration" > "/dev/stderr"
                exit 69
            }
        }
    ' "$config"
}

if ((deferred_pair_release)); then
    # The approved modules must resolve through the launcher-owned search paths.
    if ! LC_ALL=C awk '
        /^[[:space:]]*#/ { next }
        /^[[:space:]]*(mpath|include_file|import_file)([^[:alnum:]_]|$)/ { exit 1 }
        /^[[:space:]]*loadmodule([^[:alnum:]_]|$)/ &&
            !/^[[:space:]]*loadmodule[[:space:]]+"[A-Za-z0-9_-]+\.so"[[:space:]]*(#.*)?$/ { exit 1 }
    ' "$config"; then
        echo 'RTCP W2 deferred runtime requires launcher-owned module paths and canonical loadmodule directives' >&2
        exit 69
    fi
fi

if [[ $mode == --check-w2-artifact || $mode == --check-routing-r4-artifact ]]; then
    [[ $w2_journal ]] || { echo 'RTCP W2 preflight requires the journal path' >&2; exit 69; }
    render_w2 1 >/dev/null
    if [[ $mode == --check-routing-r4-artifact ]]; then
        [[ $routing_affinity_path ]] || exit 69
        bash "$(dirname -- "$0")/verify-w2-deferred-runtime.sh"
        printf '%s\n' r4
    fi
    exit 0
fi

if [[ $mode == --check-g722-v5-artifact ]]; then
    bash "$(dirname -- "$0")/verify-w2-deferred-runtime.sh"
    render_w2 1 >/dev/null
    printf '%s\n' g722-v5
    exit 0
fi

if ((deferred_pair_release)); then
    bash "$(dirname -- "$0")/verify-w2-deferred-runtime.sh"
fi
if [[ $routing_affinity_path && $mode == --check ]] &&
   [[ $(timeout 1 /opt/luminor/sbc/bin/luminor-cdr-spool routing-relay-affinity-format 2>/dev/null) != r4 ]]; then
    echo 'Routing relay affinity requires the installed r4-capable spool' >&2
    exit 69
fi

engine_root=/usr/lib/luminor/sbc/opensips
patched=${LUMINOR_PATCHED_MODULE_DIR:-$engine_root/modules}
sip_inventory=${LUMINOR_SIP_INVENTORY-0}
case "$sip_inventory" in
    0) ;;
    1)
        inventory_manifest=$engine_root/sip-inventory-v1.sha256
        if [[ $patched != "$engine_root/modules" || ! -f $inventory_manifest || -L $inventory_manifest ]] ||
           ! (cd -- "$patched" && sha256sum -- b2b_entities.so b2b_logic.so mi_datagram.so) | cmp -s -- "$inventory_manifest" -; then
            echo 'SIP inventory requires the paired read-only signaling modules' >&2
            exit 69
        fi
        if grep -Eq '^[[:space:]]*loadmodule[[:space:]]+"([^"]*/)?mi_datagram[.]so"' "$config"; then
            echo 'The SIP inventory launcher owns the Unix datagram module' >&2
            exit 69
        fi
        if [[ $mode == --activate || $mode == --start ]]; then
            socket_dir=/run/luminor-sip-inventory
            if [[ ! -d $socket_dir || -L $socket_dir ||
                  $(stat -c '%U:%G:%a' -- "$socket_dir") != opensips:luminor-sip-inventory:2710 ]]; then
                echo 'SIP inventory requires the dedicated local socket directory' >&2
                exit 69
            fi
        fi
        ;;
    *) echo 'LUMINOR_SIP_INVENTORY must be 0 or 1' >&2; exit 69 ;;
esac
opensips=/usr/sbin/opensips
if [[ $ng_identity == 1 ]] && { [[ $patched != "$engine_root/modules" ]] ||
    ! (cd -- "$patched" && sha256sum -- tm.so b2b_entities.so b2b_logic.so rtp_relay.so rtpengine.so) |
        cmp -s -- "$ng_identity_manifest" -; }; then
    echo 'B2B NG identity requires the exact OpenSIPS modules matched to this configuration package' >&2
    exit 69
fi
engine_manifest=$engine_root/runtime-sha256.txt
paired_release=0
if [[ $paired_release == 1 || -e $release_manifest || -L $release_manifest ||
      -e $engine_manifest || -L $engine_manifest ||
      -e $engine_root/opensips || -L $engine_root/opensips ]]; then
    if [[ $patched != "$engine_root/modules" || ! -f $release_manifest || ! -f $engine_manifest ||
          ! -f $engine_root/opensips || ! -x $engine_root/opensips ]] ||
       ! cmp -s -- "$release_manifest" "$engine_manifest" ||
       ! (cd -- "$engine_root" && sha256sum -- opensips modules/tm.so modules/b2b_entities.so \
           modules/b2b_logic.so modules/rtp_relay.so modules/rtpengine.so) | cmp -s -- "$release_manifest" -; then
        echo 'Ordered media shutdown requires the exact OpenSIPS core and modules matched to this configuration package' >&2
        exit 69
    fi
    opensips=$engine_root/opensips
fi
manifest=${LUMINOR_MODULES_MANIFEST:-}
if [[ -z $manifest ]]; then
    manifest=$patched/module-sha256.txt
    if [[ ! -e $manifest ]]; then
        manifest=/usr/share/doc/luminor-sbc-opensips-modules/module-sha256.txt
    fi
fi
stock=/usr/lib/x86_64-linux-gnu/opensips/modules
if [[ $registrant_artifact == 1 ]]; then
    for module in db_postgres.so uac_auth.so uac_registrant.so; do
        if [[ ! -f $stock/$module || ! -r $stock/$module ||
              -e $patched/$module || -L $patched/$module ]]; then
            echo 'SIP registrant requires the packaged OpenSIPS PostgreSQL and UAC modules' >&2
            exit 69
        fi
    done
fi
metrics=${LUMINOR_SBC_SIP_METRICS:-0}
intake=${LUMINOR_SBC_SIP_METRICS_INTAKE:-0}
case "$metrics" in
    0|1) ;;
    *)
        echo 'LUMINOR_SBC_SIP_METRICS must be 0 or 1' >&2
        exit 69
        ;;
esac
if [[ $intake != 0 && ! ( $intake == 1 && $metrics == 1 ) ]]; then
    echo 'SIP intake statistics require LUMINOR_SBC_SIP_METRICS=1 and LUMINOR_SBC_SIP_METRICS_INTAKE=1' >&2
    exit 69
fi
if [[ $metrics == 1 ]]; then
    # Compiler artifacts use one canonical directive per line. Reject imports
    # and ambiguous module directives instead of interpreting another grammar.
    if ! media_metrics=$(LC_ALL=C awk '
        /^[[:space:]]*(include_file|import_file)([^[:alnum:]_]|$)/ { exit 1 }
        /^[[:space:]]*loadmodule([^[:alnum:]_]|$)/ {
            if ($0 !~ /^[[:space:]]*loadmodule[[:space:]]+"[A-Za-z0-9_./-]+\.so"[[:space:]]*(#.*)?$/)
                exit 1
            split($0, quoted, "\"")
            sub(/^.*\//, "", quoted[2])
            if (quoted[2] ~ /^(httpd|prometheus|pi_http|mi_[[:alnum:]_]+)\.so$/)
                exit 1
        }
        /^[[:space:]]*modparam[[:space:]]*\([[:space:]]*"rtp_relay"[[:space:]]*,[[:space:]]*"media_observations"[[:space:]]*,/ {
            media_directives++
            if ($0 == "modparam(\"rtp_relay\", \"media_observations\", 1)")
                media_enabled++
        }
        END { print (media_directives == 1 && media_enabled == 1) ? 1 : 0 }
    ' "$config"); then
        echo 'SIP metrics requires a self-contained OpenSIPS artifact without HTTP or MI module directives' >&2
        exit 69
    fi
    [[ -r $stock/httpd.so && -r $stock/prometheus.so ]] || {
        echo 'The official OpenSIPS HTTP and Prometheus modules are required for SIP metrics' >&2
        exit 69
    }
fi
[[ $patched =~ ^/[A-Za-z0-9_./-]+$ ]] || exit 69
[[ -r $patched/tm.so && -r $patched/rtp_relay.so && -r $patched/b2b_logic.so ]] || {
    echo 'The Luminor OpenSIPS modules are required' >&2
    exit 69
}
(cd -- "$patched" && sha256sum --check --strict --status -- "$manifest") || {
    echo 'The Luminor OpenSIPS module checksum did not match' >&2
    exit 69
}

media_format_installed() {
    local format=$1 header=$2 query=$3
    [[ $patched == "$engine_root/modules" &&
       $(dpkg-query -W -f "\${db:Status-Status}:\${$header}" luminor-sbc-opensips-modules 2>/dev/null) == "installed:$format" &&
       $(timeout 1 /opt/luminor/sbc/bin/luminor-cdr-spool "$query" 2>/dev/null) == "$format" ]]
}

media_codec_installed=0
media_refusal_installed=0
if [[ $media_codec_journal ]] && media_format_installed m3 X-Luminor-Media-Observation media-observation-format; then
    media_codec_installed=1
fi
if [[ $media_refusal_journal ]] && media_format_installed mf1 X-Luminor-Media-Offer-Refusal media-offer-refusal-format; then
    media_refusal_installed=1
fi

case "$mode" in
    --check-media-m3-artifact|--check-media-m3-offline-artifact)
        (( media_codec_installed )) || exit 69
        if [[ $mode == --check-media-m3-artifact ]]; then
            /opt/luminor/sbc/bin/luminor-cdr-spool verify-active-media-m3 "$media_codec_journal" || exit 69
        fi
        printf '%s\n' m3
        exit 0 ;;
    --check-media-mf1-artifact|--check-media-mf1-offline-artifact)
        (( media_refusal_installed )) || exit 69
        if [[ $mode == --check-media-mf1-artifact ]]; then
            /opt/luminor/sbc/bin/luminor-cdr-spool verify-active-media-mf1 "$media_refusal_journal" || exit 69
        fi
        printf '%s\n' mf1
        exit 0 ;;
esac
if [[ $mode == --check && ( ( $media_codec_journal && $media_codec_installed == 0 ) ||
                            ( $media_refusal_journal && $media_refusal_installed == 0 ) ) ]]; then
    echo 'Media observation requires compatible OpenSIPS modules and spool' >&2
    exit 69
fi

write_artifact() {
    if [[ $mode != --activate ]]; then
        render_w2 1
        return
    fi

    # Keep the guard and OpenSIPS in the same mount namespace. A missing
    # mount can expose identically named directories on the root device.
    local storage=${LUMINOR_OBSERVABILITY_STORAGE:-} mount_device= drop_cdr=1 drop_routing=1 cdr_file routing_file w2_enabled=0 drop_routing_r2=0
    local drop_media_codec=0 drop_media_refusal=0 drop_routing_affinity=0
    local cdr_probe= routing_probe= codec_probe= refusal_probe= affinity_probe= reader_deadline=$((SECONDS + 3))
    [[ $storage =~ ^(/[A-Za-z0-9_.-]+)+$ ]] || {
        echo 'Observability activation requires a configured local journal mount' >&2
        return 69
    }
    if mountpoint -q -- "$storage" && [[ $(realpath -e -- "$storage" 2>/dev/null) == "$storage" ]] &&
       mount_device=$(stat -c %d -- "$storage" 2>/dev/null) &&
       [[ $mount_device != "$(stat -c %d /)" && $mount_device != "$(stat -c %d /var/lib)" ]]; then
        cdr_file=$storage/cdr/events.log
        if journal_is_usable "$cdr_file" "$mount_device"; then
            if [[ $cdr_format == v1 ]]; then
                if legacy_journal_boundary "$cdr_file"; then
                    drop_cdr=0
                else
                    echo 'CDR journal tail requires recovery or rotation before the legacy writer can append' >&2
                fi
            elif [[ $writer_lock ]] &&
                grep -Fqx "    subscribe_event(\"E_LUMINOR_CDR_JOURNAL\", \"flatstore:$cdr_file\");" -- "$config"; then
                wait_for_observability_reader verify-active-journal-v2 "$cdr_file" "$reader_deadline" &
                cdr_probe=$!
            fi
        fi
        routing_file=$storage/routing/events.log
        if journal_is_usable "$routing_file" "$mount_device"; then
            if [[ ! $routing_r2_path && ! $routing_affinity_path ]] ||
                { [[ $(stat -c '%U:%G' -- "$routing_file") == opensips:luminor-sbc-evi &&
                     $(stat -c '%U:%G:%a:%d' -- "$storage/routing") == "opensips:luminor-sbc-evi:750:$mount_device" ]] &&
                  legacy_journal_boundary "$routing_file"; }; then
                drop_routing=0
            fi
        fi
        if [[ $w2_journal ]] && journal_is_usable "$w2_journal" "$mount_device" &&
           [[ $(stat -c '%U:%G' -- "$w2_journal") == opensips:luminor-sbc-evi &&
              $(stat -c '%U:%G:%a' -- "$w2_storage/rtcp-window") == opensips:luminor-sbc-evi:750 ]] &&
           legacy_journal_boundary "$w2_journal"; then
            w2_enabled=1
        fi
    fi
    if [[ $w2_journal ]] && (( ! w2_enabled )); then
        echo 'RTCP W2 journal unavailable or incomplete; window publication disabled for this start' >&2
    fi
    # Each format needs its own proof. Use the same startup window so one
    # unavailable format cannot delay SIP readiness or prevent another probe.
    if (( ! drop_routing )) && [[ $writer_lock ]]; then
        if [[ $routing_r2_path == "$routing_file" ]]; then
            wait_for_observability_reader "verify-active-routing-$routing_format" "$routing_r2_path" "$reader_deadline" &
            routing_probe=$!
        fi
        if [[ $routing_affinity_path == "$routing_file" ]]; then
            wait_for_observability_reader verify-active-routing-r4 "$routing_affinity_path" "$reader_deadline" &
            affinity_probe=$!
        fi
        if (( media_codec_installed )) && [[ $media_codec_journal == "$routing_file" ]]; then
            wait_for_observability_reader verify-active-media-m3 "$media_codec_journal" "$reader_deadline" &
            codec_probe=$!
        fi
        if (( media_refusal_installed )) && [[ $media_refusal_journal == "$routing_file" ]]; then
            wait_for_observability_reader verify-active-media-mf1 "$media_refusal_journal" "$reader_deadline" &
            refusal_probe=$!
        fi
    fi
    if [[ $cdr_probe ]] && wait "$cdr_probe"; then
        drop_cdr=0
    elif [[ $cdr_format == v2 ]] && (( drop_cdr )); then
        echo 'CDR v2 writer could not confirm reader capability, journal identity or an append boundary' >&2
    fi
    if [[ $routing_r2_path ]] && { [[ ! $routing_probe ]] || ! wait "$routing_probe"; }; then
        drop_routing_r2=1
        if [[ $routing_format == r3 ]]; then
            echo 'Routing evaluation r3 journal or active reader unavailable; routing publication disabled for this start' >&2
        else
            echo 'Routing provenance r2 journal or active reader unavailable; r2 publication disabled for this start' >&2
        fi
    fi
    if [[ $routing_affinity_path ]] && { [[ ! $affinity_probe ]] || ! wait "$affinity_probe"; }; then
        drop_routing_affinity=1
        echo 'Routing relay affinity r4 reader unavailable; routing attempt publication disabled for this start' >&2
    fi
    if [[ $media_codec_journal ]] && { [[ ! $codec_probe ]] || ! wait "$codec_probe"; }; then
        drop_media_codec=1
        echo 'Media codec m3 journal or active reader unavailable; retaining legacy media observations' >&2
    fi
    if [[ $media_refusal_journal ]] && { [[ ! $refusal_probe ]] || ! wait "$refusal_probe"; }; then
        drop_media_refusal=1
        echo 'Media refusal mf1 journal or active reader unavailable; refusal publication disabled for this start' >&2
    fi
    if (( ! drop_cdr && ! drop_routing && ! drop_routing_r2 && ! drop_routing_affinity &&
          ! drop_media_codec && ! drop_media_refusal )) && [[ ! $w2_journal ]] &&
       ! grep -Fq 'E_LUMINOR_MEDIA_OBSERVATION' -- "$config"; then
        cat -- "$config"
        return
    fi
    render_w2 "$w2_enabled" | LC_ALL=C awk -v storage="$storage" -v drop_cdr="$drop_cdr" -v drop_routing="$drop_routing" -v cdr_format="$cdr_format" \
        -v drop_routing_r2="$drop_routing_r2" -v routing_r2_path="$routing_r2_path" \
        -v drop_routing_affinity="$drop_routing_affinity" \
        -v drop_media_codec="$drop_media_codec" -v codec_parameter="$media_codec_parameter" \
        -v drop_media_refusal="$drop_media_refusal" -v refusal_parameter="$media_refusal_parameter" '
        BEGIN {
            cdr = "    subscribe_event(\"E_LUMINOR_CDR_JOURNAL\", \"flatstore:" storage "/cdr/events.log\");"
            routing = "    subscribe_event(\"E_LUMINOR_ROUTING_ATTEMPT\", \"flatstore:" storage "/routing/events.log\");"
            routing_r2 = "    subscribe_event(\"E_LUMINOR_ROUTING_ATTEMPT\", \"flatstore:" routing_r2_path "\");"
            admission = "    subscribe_event(\"E_LUMINOR_ROUTING_ADMISSION\", \"flatstore:" storage "/routing/events.log\");"
            admission_r2 = "    subscribe_event(\"E_LUMINOR_ROUTING_ADMISSION\", \"flatstore:" routing_r2_path "\");"
            media = "    subscribe_event(\"E_LUMINOR_MEDIA_OBSERVATION\", \"flatstore:" storage "/routing/events.log\");"
        }
        drop_media_codec && $0 == codec_parameter { next }
        drop_media_refusal && $0 == refusal_parameter { next }
        (drop_cdr && ($0 == cdr || (cdr_format == "v2" &&
            $0 ~ /^[[:space:]]*subscribe_event\("E_LUMINOR_CDR_JOURNAL",/))) ||
            ((drop_routing || drop_routing_affinity) && $0 == routing) ||
            (drop_routing && routing_r2_path != "" && $0 == admission) ||
            (drop_routing_r2 && ($0 == routing_r2 || $0 == admission_r2)) ||
            ($0 ~ /^[[:space:]]*subscribe_event[[:space:]]*\([[:space:]]*"E_LUMINOR_MEDIA_OBSERVATION"[[:space:]]*,/ &&
                (drop_routing || $0 != media)) { suppressed=1; next }
        { print }
        END { if (suppressed) print "Affected journal subscriptions disabled for this start" > "/dev/stderr" }
    '
}

legacy_journal_boundary() {
    [[ ! -s $1 || $(tail -c 1 -- "$1" | od -An -tx1 | tr -d '[:space:]') == 0a ]]
}

wait_for_observability_reader() {
    local command=$1 journal=$2 deadline=$3
    while :; do
        if timeout 1 /opt/luminor/sbc/bin/luminor-cdr-spool "$command" "$journal" >/dev/null 2>&1; then
            return 0
        fi
        if ((SECONDS >= deadline)); then return 1; fi
        sleep .2
    done
}

journal_is_usable() {
    local file=$1 expected_device=$2
    [[ -f $file && ! -L $file && -w $file && $(realpath -e -- "$file") == "$file" &&
       $(stat -c '%d:%a:%h' -- "$file") == "$expected_device:640:1" ]]
}

render_ladder_bind_context() {
    local context version=b1
    local correlation=$ladder_correlation
    if grep -Fqx '# luminor-requires: ladder-bind-context-b2' "$config"; then
        version=b2
        if ! ladder_v2_installed ||
           ! context=$(ladder_v2_context "$correlation"); then
            echo 'SIP Ladder b2 requires named sockets and a compatible installed collector' >&2
            return 69
        fi
    elif [[ ${LUMINOR_SIP_LADDER_BIND_CONTEXT:-0} != 1 ]] ||
       ! grep -Fq 'trace("luminor_ladder", "b", "sip", , , $var(ladder_correlation));' "$config"; then
        cat
        return
    elif ! context=$(LC_ALL=C awk -v correlation="$correlation" '
        function ipv4(value, octets, j, n) {
            n = split(value, octets, /[.]/)
            if (n != 4) return 0
            for (j = 1; j <= n; j++)
                if (octets[j] !~ /^(0|[1-9][0-9]?[0-9]?)$/ || octets[j]+0 > 255) return 0
            return 1
        }
        $0 ~ correlation { correlations++ }
        $0 == "socket=udp:127.0.0.1:15060" { next }
        /^socket=(udp|tcp|tls):/ {
            count = split($1, socket, ":")
            if (count != 3 || !ipv4(socket[2]) || (ip != "" && ip != socket[2]) || seen[socket[1]]++) invalid = 1
            ip = socket[2]
            observed = ip
            if (NF != 1) {
                if (NF != 3 || $2 != "as" || split($3, alias, ":") != 2 || !ipv4(alias[1]) || alias[2] != socket[3]) invalid = 1
                observed = alias[1]
            }
            if (trace_ip != "" && trace_ip != observed) invalid = 1
            trace_ip = observed
            if (socket[1] == "socket=udp" && socket[3] == "5060") mask += 1
            else if (socket[1] == "socket=tcp" && socket[3] == "5060") mask += 2
            else if (socket[1] == "socket=tls" && socket[3] == "5061") mask += 4
            else invalid = 1
        }
        END {
            if (invalid || correlations != 1 || !mask) exit 1
            printf "b1:%s:%d\n", trace_ip, mask
        }
    ' "$config"); then
        echo 'SIP Ladder bind context requires canonical SIP sockets and correlation' >&2
        cat
        return
    fi
    if [[ $mode == --activate || $mode == --start ]] && ! ladder_collector_can_receive_context "$version"; then
        echo 'Running SIP Ladder collector did not confirm bind context support' >&2
        if [[ $version == b2 ]]; then return 69; fi
        cat
        return
    fi
    LC_ALL=C awk -v correlation="$correlation" -v context="$context" -v version="$version" '
        $0 ~ correlation {
            sub(/"[)];$/, ":" context "\");")
            print "# luminor-ladder-bind-context: " version
        }
        { print }
    '
}

if [[ $mode != --check ]]; then
    temporary=$(mktemp -- "$(dirname -- "$destination")/.opensips-runtime.XXXXXXXX")
else
    temporary=$(mktemp)
fi
trap 'rm -f -- "$temporary"' EXIT
{
    printf 'mpath="%s/"\nmpath="%s/"\n' "${patched%/}" "$stock"
    if ((registrant_force_log)); then printf 'log_level=2\n'; fi
    write_artifact | render_ladder_bind_context
    if [[ ${LUMINOR_REGISTRANT_ADMIN:-0} == 1 ]]; then
        cat <<EOF

loadmodule "$stock/mi_fifo.so"
modparam("mi_fifo", "fifo_name", "/run/luminor-sbc-signaling/registrant-mi.fifo")
modparam("mi_fifo", "fifo_mode", 384)
modparam("mi_fifo", "reply_dir", "/run/luminor-sbc-signaling/")
EOF
    fi
    if ((sip_inventory)); then
        cat <<EOF

loadmodule "$patched/mi_datagram.so"
modparam("b2b_entities", "inventory_page_enabled", 1)
modparam("mi_datagram", "inventory_only", 1)
modparam("mi_datagram", "socket_name", "/run/luminor-sip-inventory/engine.sock")
modparam("mi_datagram", "unix_socket_group", "luminor-sip-inventory")
modparam("mi_datagram", "unix_socket_mode", 432)
EOF
    fi
    if [[ $metrics == 1 ]]; then
        # Add the exporter after the artifact so its modules are not available
        # to earlier artifact module-parameter directives.
        cat <<EOF

loadmodule "$stock/httpd.so"
loadmodule "$stock/prometheus.so"
modparam("httpd", "ip", "127.0.0.1")
modparam("httpd", "port", 18888)
modparam("httpd", "buf_size", 16384)
modparam("httpd", "conn_timeout", 2)
modparam("prometheus", "group_mode", 1)
modparam("prometheus", "statistics", "UAS_transactions UAC_transactions 2xx_transactions 3xx_transactions 4xx_transactions 5xx_transactions 6xx_transactions inuse_transactions received_replies local_replies")
EOF
        if [[ $intake == 1 ]]; then
            printf '%s\n' 'modparam("prometheus", "statistics", "rcv_requests rcv_replies drop_requests drop_replies err_requests err_replies waiting_udp")'
        fi
        if [[ $media_metrics == 1 ]]; then
            printf '%s\n' 'modparam("prometheus", "statistics", "media_observations_enqueued media_observations_queue_busy media_observations_queue_full media_observations_queue_closed media_observations_evi_unavailable media_observations_evi_error media_observations_evi_ok")'
        fi
    fi
} > "$temporary"

# Recovered configurations may already have an mpath before the artifact.
requirements=$(sed -n '/^# luminor-requires:/p' "$temporary")
while IFS= read -r requirement; do
    case "$requirement" in
        '# luminor-requires: rc2-media-draft-v1')
            if [[ $mode != --check ]]; then
                echo 'RC.2 media drafts cannot be activated' >&2
                exit 69
            fi
            ;;
        '# luminor-requires: retry-caller-id-v1')
            release_manifest=$(dirname -- "$0")/retry-caller-id-v1.sha256
            if ! (cd -- "$patched" && sha256sum -- tm.so b2b_entities.so b2b_logic.so rtp_relay.so rtpengine.so) |
                 cmp -s -- "$release_manifest" -; then
                echo 'Caller ID by retry requires the exact OpenSIPS modules matched to this configuration package' >&2
                exit 69
            fi
            ;;
        '# luminor-requires: cdr-journal-frame-v2')
            if [[ $mode != --check && $mode != --activate ]]; then
                echo 'Framed CDR journal requires guarded signaling activation' >&2
                exit 69
            fi
            ;;
        '# luminor-requires: routing-provenance-v2')
            if [[ ! $routing_r2_path ]]; then
                echo 'Unsupported routing provenance r2 artifact' >&2
                exit 69
            fi
            ;;
        '# luminor-requires: routing-admission-a1')
            [[ $routing_r2_path ]] || exit 69
            ;;
        '# luminor-requires: routing-evaluation-v3')
            [[ $routing_r2_path && $routing_format == r3 ]] || exit 69
            ;;
        '# luminor-requires: routing-relay-affinity-v1')
            [[ $routing_affinity_path ]] || exit 69
            ;;
        '# luminor-requires: media-observation-m3')
            [[ $media_codec_journal ]] || exit 69
            ;;
        '# luminor-requires: media-offer-refusal-mf1')
            [[ $media_refusal_journal ]] || exit 69
            ;;
        '# luminor-requires: b2b-ng-context-identity-v1')
            [[ $ng_identity == 1 ]] || exit 69
            ;;
        '# luminor-requires: b2b-setup-retention-v1')
            [[ $setup_retention == 1 ]] || exit 69
            ;;
        '# luminor-requires: fixed-transcode-policy-v1')
            # The W2 compatibility gate above checks this marker before rendering.
            # opensips -C verifies the policy command against the selected modules.
            ;;
        '# luminor-requires: fixed-transcode-opus-v3')
            [[ $opus_requirements == 1 ]] || exit 69
            ;;
        '# luminor-requires: fixed-transcode-g722-v5')
            [[ $g722_requirements == 1 ]] || exit 69
            ;;
        '# luminor-requires: ladder-bind-context-b2')
            grep -Fqx '# luminor-ladder-bind-context: b2' -- "$temporary" || exit 69
            ;;
        '# luminor-requires: w2-standard-affinity-v1')
            [[ $standard_affinity == 1 ]] || exit 69
            ;;
        '# luminor-requires: nap-rtp-interface-v1 '*)
            [[ $standard_affinity == 1 ]] || exit 69
            if ! /usr/bin/python3 -B "$(dirname -- "$0")/rtpengine-runtime.py" \
                --check-standard-pair /etc/luminor/sbc/rtpengine-standard.conf \
                --signaling-config "$config" /etc/luminor/sbc/rtpengine.conf >/dev/null; then
                echo 'NAP RTP interface policy rejected by the installed relay contract' >&2
                exit 69
            fi
            ;;
        '# luminor-requires: registrant-unix-v1')
            [[ $registrant_artifact == 1 ]] || exit 69
            ;;
        '# luminor-requires:'*)
            echo 'Unsupported Luminor OpenSIPS capability' >&2
            exit 69
            ;;
    esac
done <<< "$requirements"
"$opensips" -C -f "$temporary"
if [[ $mode != --check ]]; then
    mv -fT -- "$temporary" "$destination"
fi
if [[ $mode == --activate ]]; then
    if [[ $writer_lock ]]; then
        # OpenSIPS closes inherited descriptors during startup. Keep the
        # lock in the supervisor until the foreground daemon exits.
        exec /usr/bin/flock --shared --nonblock --conflict-exit-code 69 --close "$writer_lock" \
            "$opensips" -F -f "$destination"
    fi
fi
if [[ $mode == --start || $mode == --activate ]]; then
    exec "$opensips" -F -f "$destination"
fi
