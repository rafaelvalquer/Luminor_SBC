#!/bin/bash
# Ensaio funcional PCMA e conversão opcional G.729 dentro do guest isolado.
set -euo pipefail
umask 077
[[ $(systemd-detect-virt --vm) == qemu && $(ip -o link show | wc -l) == 1 ]]
[[ $(cat /etc/luminor-cli-vm-fixture) == luminor-cli-v2 ]]
ip -o link show dev lo >/dev/null
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
fixtures=$1
forwarding=$2
profile=${3:-pcma}
ctl=/opt/luminor/sbc/bin/luminorctl
table=42
kernel_list=/proc/rtpengine/$table/list
rule_args=(--config-file=none --table="$table" --nftables-chain=luminor_cli_test --nftables-base-chain=INPUT --nftables-family=ip)
media_args=("--table=-1")
kernel_configured=no
case "$forwarding" in
    userspace) ;;
    kernel) media_args=(--table="$table" --nftables-chain= --no-fallback --endpoint-learning=immediate) ;;
    *) exit 2 ;;
esac
uas_scenario=p0-uas.xml
calls=1
sipp_rate=()
capture_filter='udp port 5060 or udp port 21000 or udp port 22000'
modes=(baseline diagnostics)
case "$profile" in
    pcma) ;;
    parallel|parallel-window)
        [[ $forwarding == userspace ]]
        calls=2
        sipp_rate=(-r 4 -rp 1000)
        capture_filter='udp port 5060 or udp portrange 21000-21015 or udp portrange 22000-22015'
        ;;
    g729)
        [[ $forwarding == userspace ]]
        uas_scenario=p0-uas-g729.xml
        modes=(diagnostics)
        ;;
    *) exit 2 ;;
esac
work=$(mktemp -d)
pids=()
cleanup() {
    local result=$? rules
    for pid in "${pids[@]}"; do
        kill "$pid" 2>/dev/null || :
        wait "$pid" 2>/dev/null || :
    done
    if [[ $kernel_configured == yes ]]; then
        systemctl stop luminor-sbc-media.service || result=1
        rtpengine "${rule_args[@]}" --nftables-stop || result=1
        [[ ! -e $kernel_list ]] || result=1
        rules=$(nft list ruleset) || result=1
        [[ $rules != *luminor_cli_test* ]] || result=1
        if ((result == 0)); then
            echo 'PASS 12.1: tabela de encaminhamento e regra de teste removidas'
        fi
    fi
    if ((result)); then
        for file in "$work"/*/{uac,uas,tcpdump}.log; do
            [[ ! -f $file ]] || tail -25 -- "$file"
        done
        journalctl -q --no-pager -u luminor-sbc-signaling.service -u luminor-sbc-media.service -n 20 || :
    fi
    rm -rf -- "$work"
    exit "$result"
}
trap cleanup EXIT
for ip in 192.168.56.{10,20,30}; do ip addr replace "$ip/32" dev lo; done
config=/run/luminor-cli-p0.cfg
{
    printf 'mpath="/usr/lib/x86_64-linux-gnu/opensips/modules/"\n'
    if [[ $profile == g729 ]]; then
        sed -e 's/"replace-origin replace-session-connection";/"replace-origin replace-session-connection codec-mask-PCMA codec-transcode-G729";/'             "$fixtures/p0.cfg"
    else
        cat "$fixtures/p0.cfg"
    fi
} >"$config"
if [[ $profile == g729 ]]; then grep -q 'codec-transcode-G729' "$config"; fi
dir=/run/systemd/system
install -d -m 0755 "$dir/luminor-sbc-signaling.service.d" "$dir/luminor-sbc-media.service.d"
cat >"$dir/luminor-sbc-signaling.service.d/call.conf" <<'UNIT'
[Service]
ExecStart=
ExecStart=/usr/sbin/opensips -F -P /run/luminor-cli-opensips.pid -f /run/luminor-cli-p0.cfg
UNIT
if [[ $forwarding == kernel ]]; then
    modprobe xt_RTPENGINE
    test ! -e "$kernel_list"
    dpkg-query -W rtpengine-kernel-dkms linux-headers-"$(uname -r)" nftables
    sha256sum "$(modinfo -n xt_RTPENGINE)"
    kernel_configured=yes
    rtpengine "${rule_args[@]}" --nftables-start
    rtpengine "${rule_args[@]}" --nftables-status
fi
{
    printf '[Service]\nExecStart=\n'
    printf 'ExecStart=/usr/bin/rtpengine --config-file=none --foreground --log-stderr'
    printf ' %s' "${media_args[@]}"
    printf ' --pidfile=/run/luminor-cli-rtpengine.pid --interface=192.168.56.20 --listen-ng=127.0.0.1:2223 --port-min=31000 --port-max=31499 --delete-delay=0\n'
} >"$dir/luminor-sbc-media.service.d/call.conf"
systemctl daemon-reload
systemctl stop luminor-sbc-signaling.service
systemctl restart luminor-sbc-media.service
ng_ready() {
    python3 -c 'import sys; sys.path.insert(0,"/opt/luminor-cli-vm"); from rtpengine_ng import exchange; assert exchange({"command":"ping"}).get("result") == "pong"' 2>/dev/null
}
for ((attempt=0; attempt<20; attempt++)); do
    if ng_ready; then break; fi
    sleep .15
done
ng_ready
systemctl start luminor-sbc-signaling.service
for ((attempt=0; attempt<30; attempt++)); do
    if "$ctl" --json health >"$work/health.json" &&         ss -Hlun 'sport = :5060' | grep -Fq '192.168.56.20:5060'; then break; fi
    sleep .2
done
grep -q '"healthy": true' "$work/health.json"
ss -Hlun 'sport = :5060' | grep -Fq '192.168.56.20:5060'
if [[ $forwarding == kernel ]]; then
    nft -j -s list ruleset >"$work/firewall-before.json"
    denied=0
    LC_ALL=C runuser -u nobody -- nft -j list tables >"$work/firewall-nobody.json" 2>"$work/firewall-nobody.err" || denied=$?
    [[ $denied == 1 ]]
    grep -Fq 'Operation not permitted' "$work/firewall-nobody.err"
    "$ctl" --json security status >"$work/security-root.json"
    unprivileged=0
    runuser -u nobody -- "$ctl" --json security status >"$work/security-nobody.json" 2>"$work/security-nobody.err" || unprivileged=$?
    [[ $unprivileged == 1 ]]
    nft -j -s list ruleset >"$work/firewall-after.json"
    python3 - "$work" <<'PY'
import json
import sys
from pathlib import Path

work = Path(sys.argv[1])
before = json.loads((work / "firewall-before.json").read_text())
after = json.loads((work / "firewall-after.json").read_text())
chain_name = "luminor_cli_test"
chain, = (item["chain"] for item in before["nftables"] if item.get("chain", {}).get("name") == chain_name)
assert any(item.get("table", {}).get("name") == chain["table"] for item in before["nftables"])
expected_fields = {
    "schema_version", "files", "known_port_listeners", "internal_bindings",
    "nftables_inventory", "certificate_period", "unverified_controls",
}
assert before == after, "the security command changed the firewall ruleset"
for actor, expected in (("root", "inventory_read"), ("nobody", "unknown")):
    text = (work / f"security-{actor}.json").read_text()
    report = json.loads(text)
    assert report["nftables_inventory"] == expected, report
    assert report["internal_bindings"] == "observed_loopback", report
    assert "efetividade do firewall" in report["unverified_controls"], report
    assert report.keys() == expected_fields, report
    assert all(json.dumps(name) not in text for name in (chain_name, chain["table"]))
print("PASS 16 nftables: inventário autorizado, acesso comum recusado e regras preservadas", flush=True)
PY
fi


sed 's/milliseconds="5500"/milliseconds="7500"/' "$fixtures/p0-uac.xml" >"$work/p0-uac.xml"
grep -q 'milliseconds="7500"' "$work/p0-uac.xml"
if [[ $profile == g729 ]]; then
    dpkg-query -W libbcg729-0 libbcg729-dev
    cc -Wall -Wextra -O2 "$fixtures/make-g729-tone.c" -o "$work/make-g729-tone" -lbcg729 -lm
    "$ctl" --json media status >"$work/initial-media.json"
    python3 "$fixtures/verify-vm-transcode.py" initial "$work/initial-media.json"
fi
for mode in "${modes[@]}"; do
    mkdir "$work/$mode"
    cd "$work/$mode"
    ffmpeg -v error -f lavfi -i 'sine=frequency=440:sample_rate=8000:duration=4' -ac 1 -f alaw uac.alaw
    if [[ $profile == g729 ]]; then
        "$work/make-g729-tone" >uas.g729
    else
        ffmpeg -v error -f lavfi -i 'sine=frequency=880:sample_rate=8000:duration=4' -ac 1 -f alaw uas.alaw
    fi
    tcpdump --immediate-mode -ni lo -U -s 0 -w call.pcap  "$capture_filter" >tcpdump.log 2>&1 &
    capture=$!
    pids+=("$capture")
    sipp -sf "$fixtures/$uas_scenario" -i 192.168.56.30 -p 5060 -mi 192.168.56.30         -min_rtp_port 22000 -max_rtp_port "$((22000 + 2 * calls - 1))" -m "$calls" -l "$calls" -timeout 25s -timeout_error >uas.log 2>&1 &
    receiver=$!
    pids+=("$receiver")
    sleep .5
    sipp 192.168.56.20:5060 -sf "$work/p0-uac.xml" -i 192.168.56.10 -p 5060 -mi 192.168.56.10         -min_rtp_port 21000 -max_rtp_port "$((21000 + 2 * calls - 1))" -m "$calls" -l "$calls" "${sipp_rate[@]}" -timeout 25s -timeout_error >uac.log 2>&1 &
    caller=$!
    pids+=("$caller")
    if [[ $profile == parallel-window ]]; then
        sha=$(sha256sum "$ctl")
        sha=${sha%% *}
        python3 -B "$fixtures/sample-cli-load-window.py" --binary "$ctl" --sha256 "$sha" \
            --window-id "qemu-$mode" --condition "$mode" --output window.jsonl \
            --start-at "$(( $(date +%s) + 2 ))" --duration 4 --interval 5 --timeout 4 &
        sampler=$!
        pids+=("$sampler")
        wait "$sampler"
    elif [[ $mode == diagnostics ]]; then
        for ((attempt=0; attempt<25; attempt++)); do
            kill -0 "$caller"
            "$ctl" --json media sessions >sessions.json
            if python3 -c 'import json,sys; exit(len(json.load(open("sessions.json"))["calls"]) != int(sys.argv[1]))' "$calls"; then break; fi
            sleep .15
        done
        python3 -c 'import json,sys; assert len(json.load(open("sessions.json"))["calls"]) == int(sys.argv[1])' "$calls"
        media_ready=no
        # The engine refreshes the forwarding gauges on its own timer.
        attempts=5
        if [[ $forwarding == kernel ]]; then attempts=15; fi
        for ((attempt=0; attempt<attempts; attempt++)); do
            kill -0 "$caller"
            "$ctl" --json media status >media.json
            if python3 - "$forwarding" "$calls" <<'PY'
import json
import sys

media = json.load(open("media.json"))["media"]
runtime = media["runtime"] or {}
kernel = sys.argv[1] == "kernel"
modes = {"kernel", "mixed"} if kernel else {"userspace"}
ready = (media["statistics"] and media["statistics"]["sessions"] == int(sys.argv[2])
         and runtime.get("processing_mode") in modes
         and runtime["kernel_forwarding_observed"] is kernel
         and any(entry["port_pool"] and entry["port_pool"]["used"] > 0
                 for entry in runtime["interfaces"] or []))
sys.exit(not ready)
PY
            then
                media_ready=yes
                break
            fi
            sleep .25
        done
        if [[ $media_ready != yes ]]; then
            cat media.json >&2
            exit 1
        fi
        if [[ $forwarding == kernel ]]; then
            python3 - "$kernel_list" <<'PY'
from pathlib import Path
import json
import re
import sys

sys.path.insert(0, "/opt/luminor-cli-vm")
from rtpengine_ng import exchange, summarize_session

call, = json.load(open("sessions.json"))["calls"]
raw = exchange({"command": "query", "call-id": call})
streams = [stream for stream in summarize_session(raw, call)["streams"] if stream["rtp"]]
assert len(streams) == 2 and len({stream["local_port"] for stream in streams}) == 2
assert all(stream["kernelized"] for stream in streams), streams
entries = Path(sys.argv[1]).read_text().split("local inet4 ")[1:]
counts = []
for stream in streams:
    entry, = (block for block in entries
              if block.partition("\n")[0].endswith(f":{stream['local_port']}"))
    match = re.search(r"RTP payload type\s+8:\s+\d+ bytes,\s+([1-9]\d*) packets", entry)
    assert match, entry
    counts.append(int(match[1]))
print(f"PASS 12.1: RTP PCMA confirmado nas duas pernas no módulo; pacotes observados {counts}")
PY
        fi
        if [[ $profile != parallel ]]; then
            session=$(python3 -c 'import json; call, = json.load(open("sessions.json"))["calls"]; print(call)')
            verified_codecs=no
            for ((attempt=0; attempt<3; attempt++)); do
                kill -0 "$caller"
                "$ctl" --json media codecs --session "$session" >codecs.json
                if python3 - "$profile" <<'PY'
import json
import sys

report = json.load(open("codecs.json"))
rows = report["observed"]
assert report["negotiated"] is None
assert json.load(open("sessions.json"))["calls"][0] not in json.dumps(report)
expected = ["G729/8000", "PCMA/8000"] if sys.argv[1] == "g729" else ["PCMA/8000", "PCMA/8000"]
observed = sorted(codec.removesuffix("/1") if codec.count("/") == 2 else codec
                  for row in rows if row["media_index"] == 1 and (codec := row["codec"]))
both = len(rows) == 2 and {row["leg"] for row in rows} == {1, 2} and observed == expected
sys.exit(not both)
PY
                then
                    verified_codecs=yes
                    break
                fi
                sleep .15
            done
            if [[ $verified_codecs != yes ]]; then
                cat codecs.json >&2
                exit 1
            fi
            if [[ $profile == g729 ]]; then
                "$ctl" --json media status >transcoding-active.json
                python3 "$fixtures/verify-vm-transcode.py" active transcoding-active.json
                echo 'PASS 12.2: NG observou PCMA e G.729 nas duas pernas da chamada'
            else
                echo 'PASS 12.2: NG reportou PCMA como codec predominante nas duas pernas'
            fi
        fi
        "$ctl" --json sip status >signaling.json
        python3 -c 'import json; uptime=json.load(open("signaling.json"))["sip"]["process_uptime_seconds"]; assert uptime is not None and uptime > 0, "uptime ausente no SIP status da chamada"'
        "$ctl" --json health >health.json &
        health=$!
        pids+=("$health")
        ( "$ctl" --json doctor >doctor.json || test "$?" -eq 1 ) &
        doctor=$!
        pids+=("$doctor")
        wait "$health"
        wait "$doctor"
        kill -0 "$caller"
        python3 - "$forwarding" "$profile" "$calls" <<'PY'
import json
import sys

assert json.load(open("health.json"))["healthy"]
checks = {row["id"]: row for row in json.load(open("doctor.json"))["checks"]}
assert checks["rtpengine-ng"]["result"] == "PASS"
check = checks["rtpengine-media-runtime"]
assert check["result"] == "PASS", check
assert check["evidence"]["statistics"]["sessions"] == int(sys.argv[3])
runtime = check["evidence"]["runtime"]
kernel = sys.argv[1] == "kernel"
if sys.argv[2] == "g729":
    assert runtime["processing_mode"] in {"idle", "userspace"}, check
    assert len(runtime["transcoding_chains"]) == 2
    assert all(row["active_contexts"] == 1 and row["input_packets"] > 0
               for row in runtime["transcoding_chains"]), check
else:
    assert runtime["processing_mode"] in ({"kernel", "mixed"} if kernel else {"userspace"}), check
assert runtime["kernel_forwarding_observed"] is kernel, check
assert any(item["port_pool"] and 0 < item["port_pool"]["used"] < item["port_pool"]["total"]
           for item in runtime["interfaces"])
print(f"PASS 10.4: Doctor observou sessão, portas ocupadas e modo {runtime['processing_mode']}")
PY
    fi
    wait "$caller"
    wait "$receiver"
    kill -TERM "$capture"
    wait "$capture"
    pids=()
    printf '%s %s\n' "$forwarding" "$mode"
    if [[ $forwarding == kernel ]]; then sha256sum call.pcap; fi
    if [[ $profile == parallel || $profile == parallel-window ]]; then
        verification=(call.pcap "$mode")
        if [[ $profile == parallel-window ]]; then verification+=(window.jsonl "$sha"); fi
        python3 -B "$fixtures/verify-vm-parallel-audio.py" "${verification[@]}"
        "$ctl" --json media sessions | python3 -c 'import json,sys; assert not json.load(sys.stdin)["calls"]'
        continue
    fi
    python3 "$fixtures/extract-pcma.py" call.pcap received-uac.wav --endpoint 192.168.56.10 --port 21000 | tee uac-audio.log
    grep -q ': 200 packets, 0 duplicates, 0 missing samples' uac-audio.log
    if [[ $profile == g729 ]]; then
        python3 "$fixtures/verify-vm-transcode.py" capture call.pcap
        sha256sum call.pcap
        ffmpeg -v error -f g729 -i received-uas.g729 -c:a pcm_s16le received-uas.wav
    else
        python3 "$fixtures/extract-pcma.py" call.pcap received-uas.wav --endpoint 192.168.56.30 --port 22000 | tee uas-audio.log
        grep -q ': 200 packets, 0 duplicates, 0 missing samples' uas-audio.log
    fi
    python3 "$fixtures/check-pcma-tones.py" received-uac.wav received-uas.wav
    "$ctl" --json media sessions | python3 -c 'import json,sys; assert not json.load(sys.stdin)["calls"]'
    if [[ $forwarding == kernel ]]; then
        remaining=$(cat "$kernel_list")
        [[ -z $remaining ]]
    fi
done
if [[ $profile == g729 ]]; then
    "$ctl" --json media status >transcoding-final.json
    python3 "$fixtures/verify-vm-transcode.py" final transcoding-final.json
    echo 'PASS 12.2: PCMA ↔ G.729, áudio bilateral e contextos liberados após BYE'
elif [[ $profile == parallel-window ]]; then
    echo 'PASS amostragem funcional: áudio PCMA e janelas correlacionadas com a captura SIP'
elif [[ $profile == parallel ]]; then
    echo 'PASS QG7 funcional concorrente: duas chamadas sobrepostas em cada condição com áudio e zero sessões ao encerrar'
else
    printf '%s\n' "PASS QG7 funcional ($forwarding): chamada PCMA com e sem diagnóstico, áudio bilateral e zero sessões ao encerrar"
fi
