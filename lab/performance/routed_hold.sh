#!/bin/bash
set -euo pipefail
umask 077
[[ -z $(ip route show default) && -z $(ip -6 route show default) ]]
if [[ $(readlink /proc/self/ns/net) == "$(readlink /proc/1/ns/net)" ]]; then
    [[ ${LUMINOR_PERF_CONTAINER:-} == 1 && -f /.dockerenv && $(ip -o link show | wc -l) -eq 1 ]]
    ip link show dev lo >/dev/null
fi
calls=$1 cps=$2 window=$3 device=$4
shift 4
target=192.168.56.20
sip_leg=both
rtp_args=()
local_rc2=
local_pcma=
if [[ $device == local-bridge ]]; then
    if [[ ${5:-} == rc2-local ]]; then
        local_rc2=yes
    else
        local_pcma=yes
    fi
    [[ $(ip -o link show | wc -l) -eq 1 ]]
    device=lo
    rtp_args=(--ethernet)
elif [[ $device == lo ]]; then
    [[ $(ip -o link show | wc -l) -eq 1 ]]
    target=192.168.56.30
    sip_leg=direct
    rtp_args=(--direct)
else
    [[ $device =~ ^lw[a-f0-9]{12}$ ]]
fi
root=$(cd -- "$(dirname -- "$0")" && pwd -P)
tools="$root/lab/performance"
buffer_kib=16384
if [[ ${5:-} == ryzen-pcma-sipp373 ]]; then
    [[ ${LUMINOR_PERF_CONTAINER:-} == 1 && -f /.dockerenv &&
       ( ${rtp_args[*]} == --ethernet || ${rtp_args[*]} == --direct ) &&
       $(ulimit -Sn) == 1024 && $(ulimit -Hn) == 1024 &&
       ! -e $root/rc2/profile.json ]]
    python3 -B "$tools/hold_plan.py" verify-ryzen-sipp "$(command -v sipp)" >&2
    buffer_kib=${LUMINOR_PERF_RYZEN_CAPTURE_KIB:-65536}
    [[ $buffer_kib == 65536 || $buffer_kib == 131072 ]]
fi
if [[ ${5:-} == rc2-routed-generator ]]; then
    [[ $device != lo && -f $root/rc2/profile.json ]]
elif [[ ${5:-} == rc2-local ]]; then
    [[ $local_rc2 && -f $root/rc2/profile.json ]]
fi
partitions=${LUMINOR_PERF_RYZEN_PARTITIONS:-}
sip_filter='udp port 5060'
if [[ $local_pcma ]]; then
    sip_filter="($sip_filter) or udp port 2223"
fi
kernel_port_max=${LUMINOR_PERF_LOCAL_KERNEL_PORT_MAX:-}
if [[ $kernel_port_max ]]; then
    [[ $local_pcma && ! $partitions && $kernel_port_max =~ ^[0-9]{5}$ ]]
fi
if [[ $partitions ]]; then
    [[ $partitions =~ ^[2-8]$ && ${5:-} == ryzen-pcma-sipp373 &&
       ( ${rtp_args[*]} == --ethernet || ${rtp_args[*]} == --direct ) && -f pcma-shard/partitions.json ]]
    partition_args=(--calls "$calls" --caps "$cps" --window "$window"
                    --partitions "$partitions" --capture-mib "$1")
    if [[ $sip_leg == direct ]]; then partition_args+=(--direct); fi
    table=$(python3 -B "$tools/pcma_shard_plan.py" "${partition_args[@]}" --partition-table)
    read -r hold media timeout_s <<< "${table%%$'\n'*}"
    mapfile -t load_table <<< "${table#*$'\n'}"
    sip_filter="udp portrange 5060-$((5059 + partitions))"
    if [[ $sip_leg == both ]]; then
        sip_filter="($sip_filter) or udp port 2223"
    fi
else
    limits=$(python3 -B "$tools/hold_plan.py" load "$calls" "$cps" "$window" "$@")
    read -r hold media timeout_s uac_rtp_max uas_rtp_max <<< "$limits"
    load_table=("0 $calls $cps 5060 21000 $uac_rtp_max 22000 $uas_rtp_max")
fi
rc2_codec=
rc2_ng_port=
if [[ -f $root/rc2/profile.json ]]; then
    [[ $device != lo || $local_rc2 ]]
    rc2_codec=$(python3 -B "$tools/routed_rc2.py" config "$root/rc2")
    if [[ $local_rc2 ]]; then
        rc2_ng_port=$(python3 -B "$tools/routed_rc2.py" ng-port "$root/rc2")
        sip_filter="($sip_filter) or udp port $rc2_ng_port"
    fi
    python3 -B "$tools/routed_rc2.py" generator "$root/rc2" "$hold" "$media"
else
    sed "s/5500/$((hold*1000))/" p0-uac.xml > hold-uac.xml
    sed "s/12000/$(((hold+20)*1000))/" p0-uas.xml > hold-uas.xml
    python3 -B "$tools/hold_rtp.py" generate "$media"
fi
if [[ $partitions || ( $rc2_codec && ${rtp_args[*]} == --ethernet ) ]]; then
    # Receba novamente o ACK sem reiniciar a mídia ou avançar a espera pelo BYE.
    sed -i '/<recv request="BYE"/i\  <recv request="ACK" optional="true" advance_state="false"/>' hold-uas.xml
fi

capture=
capture_writer=
callees=()
callers=()
sampler=
cleanup() {
    for pid in "${callees[@]}" "${callers[@]}" "$capture" "$capture_writer" "$sampler"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; fi
    done
    for pid in "${callees[@]}" "${callers[@]}" "$capture" "$capture_writer" "$sampler"; do
        if [[ $pid ]]; then wait "$pid" || true; fi
    done
    if [[ -p capture.pipe ]]; then rm -f -- capture.pipe; fi
}
trap cleanup EXIT
trap 'exit 124' TERM INT HUP
capture_path=hold.pcap
native_capture_sink=${LUMINOR_PERF_LIGHTSAIL_KERNEL_CAPTURE_SINK:-0}
capture_gzip=${LUMINOR_PERF_CAPTURE_GZIP:-0}
[[ $native_capture_sink == 0 || $native_capture_sink == 1 ]]
[[ $capture_gzip == 0 || ( $capture_gzip == 1 && $native_capture_sink == 1 ) ]]
capture_file=hold.pcap
if [[ ${LUMINOR_PERF_RYZEN_CAPTURE_RAM:-0} == 1 ]]; then
    [[ $partitions && ${LUMINOR_PERF_CAPTURE_SINK:-0} == 0 && $native_capture_sink == 0 && -f capture-ram-budget.kib &&
       $(findmnt -n -o FSTYPE --mountpoint /capture-ram) == tmpfs ]]
    capture_path=/capture-ram/hold.pcap
    [[ ! -e $capture_path ]]
fi
capture_sink_args=()
if [[ $native_capture_sink == 1 ]]; then
    [[ $local_pcma && $kernel_port_max && $device == lo && ! $partitions &&
       ! -f /.dockerenv && ${LUMINOR_PERF_CONTAINER:-0} == 0 &&
       ${LUMINOR_PERF_CAPTURE_SINK:-0} == 0 && ${LUMINOR_PERF_RYZEN_CAPTURE_QUEUE_BATCHES:-8} == 8 &&
       $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" ]]
    # A fila nativa usa lotes menores sob o limite de 275 MiB da unidade.
    capture_sink_args=(--queue-batches 8 --batch-mib 8)
    if [[ $capture_gzip == 1 ]]; then
        raw_capture_limit=${LUMINOR_PERF_CAPTURE_RAW_BYTES:-}
        [[ $raw_capture_limit =~ ^[1-9][0-9]+$ && $raw_capture_limit -ge 24 ]]
        capture_sink_args+=(--gzip --raw-limit "$raw_capture_limit")
        capture_file=hold.pcap.gz
    fi
elif [[ ${LUMINOR_PERF_CAPTURE_SINK:-} == 1 ]]; then
    [[ ${LUMINOR_PERF_CONTAINER:-} == 1 && -f /.dockerenv && $device == lo ]]
    queue_batches=${LUMINOR_PERF_RYZEN_CAPTURE_QUEUE_BATCHES:-8}
    if [[ $queue_batches == 16 ]]; then
        [[ ${5:-} == ryzen-pcma-sipp373 ]]
        cgroup_bytes=$(python3 -B "$tools/routed_resource.py" effective-memory-limit)
        ((cgroup_bytes >= 3 * 1024**3))
        printf '%s\n' "$cgroup_bytes" > capture-memory-max.bytes
    else
        [[ $queue_batches == 8 ]]
    fi
    capture_sink_args=(--queue-batches "$queue_batches")
fi
if ((${#capture_sink_args[@]})); then
    mkfifo -m 600 capture.pipe
    python3 -B "$tools/capture_sink.py" "$capture_file" "${capture_sink_args[@]}" < capture.pipe > capture-sink.json &
    capture_writer=$!
    tcpdump -B "$buffer_kib" -ni "$device" -w - udp > capture.pipe 2> capture.log &
else
    [[ ${LUMINOR_PERF_RYZEN_CAPTURE_QUEUE_BATCHES:-8} == 8 ]]
    tcpdump -B "$buffer_kib" -ni "$device" -w "$capture_path" udp > capture.log 2>&1 &
fi
capture=$!
for ((attempt=0; attempt<30; attempt++)); do
    if grep -q 'listening on' capture.log; then break; fi
    sleep .1
done
grep -q 'listening on' capture.log
sampler_args=()
if [[ $kernel_port_max ]]; then sampler_args+=(--kernel-table 42); fi
if [[ ${LUMINOR_PERF_SAMPLE_WORKERS:-} == 1 && ${LUMINOR_PERF_CONTAINER:-} == 1 ]]; then
    sampler_args+=(--workers)
fi
python3 -B "$tools/hold_sampler.py" samples.jsonl "${sampler_args[@]}" &
sampler=$!
for row in "${load_table[@]}"; do
    read -r index cohort rate port uac_min uac_max uas_min uas_max <<< "$row"
    suffix=
    if ((index)); then suffix="-$index"; fi
    sipp -sf hold-uas.xml -i 192.168.56.30 -p "$port" -mi 192.168.56.30 \
        -min_rtp_port "$uas_min" -max_rtp_port "$uas_max" -m "$cohort" -l "$cohort" \
        -timeout "${timeout_s}s" -timeout_error -trace_stat -stf "uas$suffix.csv" > "uas$suffix.log" 2>&1 &
    callees+=("$!")
    for ((attempt=0; attempt<30; attempt++)); do
        if ss -H -lun "sport = :$port" | grep -Fq "192.168.56.30:$port"; then break; fi
        kill -0 "$!"
        sleep .1
    done
    ss -H -lun "sport = :$port" | grep -Fq "192.168.56.30:$port"
done
uac_status=0 uas_status=0 capture_status=0
for row in "${load_table[@]}"; do
    read -r index cohort rate port uac_min uac_max uas_min uas_max <<< "$row"
    suffix=
    if ((index)); then suffix="-$index"; fi
    target_port=5060
    if [[ $sip_leg == direct ]]; then target_port=$port; fi
    sipp "$target":$target_port -sf hold-uac.xml -i 192.168.56.10 -p "$port" -mi 192.168.56.10 \
        -min_rtp_port "$uac_min" -max_rtp_port "$uac_max" -r "$rate" -rp 1000 -m "$cohort" -l "$cohort" \
        -timeout "${timeout_s}s" -timeout_error -trace_stat -stf "uac$suffix.csv" > "uac$suffix.log" 2>&1 &
    callers+=("$!")
done
for pid in "${callers[@]}"; do wait "$pid" || uac_status=$?; done
callers=()
for pid in "${callees[@]}"; do wait "$pid" || uas_status=$?; done
callees=()
# Deixe a última resposta BYE sair do buffer de captura antes de encerrar.
sleep 1
kill -TERM "$capture" && wait "$capture" || capture_status=$?
capture=
writer_status=0
if [[ $capture_writer ]]; then
    wait "$capture_writer" || writer_status=$?
    if ((writer_status != 0)); then capture_status=$writer_status; fi
    capture_writer=
    rm -- capture.pipe
fi
kill -TERM "$sampler"
wait "$sampler"
sampler=
if [[ $capture_path != hold.pcap ]]; then
    copy_started=$SECONDS
    python3 -B "$tools/capture_sink.py" hold.pcap.tmp < "$capture_path" > capture-persist.json
    cmp -s -- "$capture_path" hold.pcap.tmp
    mv -- hold.pcap.tmp hold.pcap
    python3 -B -c 'import os; fd = os.open(".", os.O_RDONLY | os.O_DIRECTORY); os.fsync(fd); os.close(fd)'
    rm -- "$capture_path"
    printf '%s\n' "$((SECONDS - copy_started))" > capture-ram-persist-s.txt
fi
if [[ ${LUMINOR_PERF_DEFER_LOCAL_VALIDATION:-0} == 1 ]]; then
    [[ ( $local_rc2 || $kernel_port_max ) && ! -e capture.ready && ! -e validation.ready ]]
    : > capture.ready
    deadline=$((SECONDS+30))
    while [[ ! -f validation.ready && $SECONDS -lt $deadline ]]; do sleep .1; done
    if [[ ! -f validation.ready ]]; then
        echo "FAIL_RESOURCE_LIMIT análise local não foi liberada após a captura" >&2
        exit 1
    fi
fi
sip_extract_status=0 rtp_status=0 metrics_status=1 routing_status=-1 kernel_status=-1
if [[ $capture_gzip == 1 ]]; then
    sip_capture_bytes=$(PYTHONPATH="$tools" python3 -B -c 'from hold_plan import GZIP_SIP_CAPTURE_MIB, MIB; print(GZIP_SIP_CAPTURE_MIB * MIB)')
    gzip -dc -- "$capture_file" | head -c "$raw_capture_limit" |
        prlimit --fsize="$sip_capture_bytes:$sip_capture_bytes" -- tcpdump -nr - -w hold-sip.pcap "$sip_filter" \
        > sip-capture.log 2>&1 || sip_extract_status=$?
    rtp_args+=(--max-pcap-bytes "$raw_capture_limit")
else
    tcpdump -nr "$capture_file" -w hold-sip.pcap "$sip_filter" > sip-capture.log 2>&1 || sip_extract_status=$?
fi
sip_status=$sip_extract_status
if ((sip_status == 0)); then
    if [[ $partitions ]]; then
        python3 -B "$tools/pcma_shard_plan.py" "${partition_args[@]}" --sip-capture hold-sip.pcap --output . \
            > sip.json || sip_status=$?
        if [[ $sip_leg == both ]]; then
            routing_status=0
            python3 -B "$tools/bridge_internal_latency.py" hold-sip.pcap --calls "$calls" > routing.json || routing_status=$?
        fi
    else
        python3 -B "$tools/hold_sip.py" hold-sip.pcap --calls "$calls" --window "$window" --leg "$sip_leg" \
            > sip.json || sip_status=$?
        if [[ $rc2_ng_port || $local_pcma ]]; then
            routing_status=0
            python3 -B "$tools/bridge_internal_latency.py" hold-sip.pcap --calls "$calls" \
                --ng-port "${rc2_ng_port:-2223}" > routing.json || routing_status=$?
        fi
    fi
fi
sip_window=()
if ((sip_status == 0)); then
    sip_window=(--sip sip.json)
    metrics_status=0
    python3 -B "$tools/hold_metrics.py" samples.jsonl --sip sip.json > metrics.json || metrics_status=$?
fi
if [[ $kernel_port_max && $sip_status == 0 ]]; then
    kernel_status=0
    python3 -B "$tools/hold_kernel.py" samples.jsonl --sip sip.json --calls "$calls" --max-port "$kernel_port_max" \
        > kernel.json || kernel_status=$?
    python3 -B - "$tools" "$calls" > sdp-ports.json <<'PY_PORTS' || rtp_status=$?
import json
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
from hold_sip import SBC, UAC, UAS
from rc2_report import sdp_ports

roles = {SBC: "sbc", UAC: "uac", UAS: "uas"}
ports = sdp_ports(Path("hold-sip.pcap"), 8, int(sys.argv[2]), egress_pt=8)
print(json.dumps({f"{roles[src]}_{roles[dst]}": sorted(pairs) for (src, dst), pairs in ports.items()}))
PY_PORTS
    rtp_args+=(--sdp-ports sdp-ports.json)
fi
analysis_started=$SECONDS
if ((capture_status != 0 || rtp_status != 0)) || ! grep -Fxq '0 packets dropped by kernel' capture.log ||
   [[ $partitions && $sip_status != 0 ]]; then
    rtp_status=1
elif [[ $rc2_codec ]]; then
    rc2_args=(hold.pcap hold-sip.pcap --codec "$rc2_codec"
        --calls "$calls" --seconds "$media" --window "$window" --inputs "$root/rc2")
    if [[ $local_rc2 ]]; then rc2_args+=(--ethernet --audio); fi
    python3 -B "$tools/rc2_routed_media.py" "${rc2_args[@]}" > rtp.json || rtp_status=$?
    if ((rtp_status != 0 && sip_status == 0)); then
        python3 -B "$tools/rc2_routed_media.py" "${rc2_args[@]}" --counts-only > rc2-counts.json || true
    fi
else
    if [[ $partitions ]]; then rtp_args+=(--sdp-ports sdp-ports.json); fi
    python3 -B "$tools/hold_rtp.py" inspect "$capture_file" --calls "$calls" --seconds "$media" "${sip_window[@]}" "${rtp_args[@]}" \
        > rtp.json || rtp_status=$?
fi
python3 - "$calls" "$cps" "$window" "$media" "$uac_status" "$uas_status" "$capture_status" "$sip_status" "$rtp_status" "$metrics_status" "$routing_status" "$kernel_status" "$((SECONDS - analysis_started))" "$native_capture_sink" "$writer_status" "$capture_gzip" "$sip_extract_status" "${raw_capture_limit:-0}" "$capture_file" "$tools" <<'PY'
import json
from hashlib import file_digest
from pathlib import Path
import sys

calls, caps, window, media, uac, uas, capture, sip, rtp, metrics, routing_status, kernel_status, analysis_s, native, writer, compressed, sip_extract, raw_limit = map(int, sys.argv[1:-2])
pcap = Path(sys.argv[-2])
stored_bytes = pcap.stat().st_size if pcap.is_file() else None
rtp_data = json.loads(Path("rtp.json").read_text()) if rtp == 0 else None
pcap_bytes = (rtp_data or {}).get("pcap_bytes") if compressed else stored_bytes
capture_sink = {}
if native:
    sys.path.insert(0, sys.argv[-1])
    from capture_sink import valid_lightsail_capture
    try:
        stats = json.loads(Path("capture-sink.json").read_bytes()) if writer == 0 else None
    except (OSError, ValueError):
        stats = None
    verified = (writer == 0 and (not compressed or (sip_extract == 0 and rtp_data is not None))
                and valid_lightsail_capture(stats, stored_bytes, decoded=rtp_data if compressed else None))
    capture_sink["capture_sink"] = {"method": "fifo_gzip" if compressed else "fifo_writeback",
                                    "writer_status": writer, "bytes_verified": verified, "stats": stats}
    if compressed and stored_bytes is not None:
        from resource import RLIMIT_FSIZE, getrlimit

        with pcap.open("rb") as file:
            capture_sink["capture_sink"].update(stored_bytes=stored_bytes,
                                                stored_limit_bytes=getrlimit(RLIMIT_FSIZE)[0],
                                                raw_limit_bytes=raw_limit,
                                                stored_sha256=file_digest(file, "sha256").hexdigest())
    if not verified:
        capture = capture or 1
with Path("capture.log").open() as log:
    complete = any(line.strip() == "0 packets dropped by kernel" for line in log)
sip_data = json.loads(Path("sip.json").read_text()) if sip == 0 else None
with Path("samples.jsonl").open("rb") as file:
    sampler_hash = file_digest(file, "sha256").hexdigest()
counts = Path("rc2-counts.json")
routing = Path("routing.json")
routing_data = json.loads(routing.read_bytes()) if routing.is_file() and routing.stat().st_size else None
if routing_data:
    routing_data["meta_p99_ms"] = 5
    routing_data["p99_dentro_da_meta"] = routing_data["latency_ms"]["ingress_to_egress"]["p99"] <= 5
kernel_path = Path("kernel.json")
kernel = {"kernel_status": kernel_status,
          "kernel": json.loads(kernel_path.read_bytes()) if kernel_path.is_file() and kernel_path.stat().st_size else None}
print(json.dumps({"hold": {**(kernel if kernel_status >= 0 else {}), **capture_sink,
                           "routing": routing_data, "routing_status": routing_status if routing_status >= 0 else None,
                           "rc2_counts": json.loads(counts.read_bytes()) if counts.is_file() and counts.stat().st_size else None,
                           "calls": calls, "caps_configured": caps, "window_s": window, "media_s": media,
                           "uac_status": uac, "uas_status": uas, "capture_complete": complete and capture == 0,
                           "sip": sip_data, "rtp": rtp_data, "samples_sha256": sampler_hash,
                           "pcap_bytes": pcap_bytes, "rtp_analysis_s": analysis_s,
                           "metrics": json.loads(Path("metrics.json").read_text()) if metrics == 0 else None}}))
PY
if [[ $local_rc2 ]]; then
    ((uac_status == 0 && uas_status == 0 && capture_status == 0 && sip_status == 0 &&
      rtp_status == 0 && metrics_status == 0))
fi
