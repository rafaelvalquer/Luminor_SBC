#!/usr/bin/env bash
# Run in a network-disabled Linux container with the compiled Node Agent.
set -euo pipefail
umask 077
[[ $# == 2 && $EUID == 0 && -f /.dockerenv && $(ip -o link show | wc -l) == 1 ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
bin=$(realpath -e -- "$1")
out=$(realpath -m -- "$2")
work=$(mktemp -d)
child=
cleanup() {
    if [[ $child ]]; then kill -TERM "$child" 2>/dev/null || true; wait "$child" || true; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
chmod 0755 "$work"
install -d -m0700 -o 65534 -g 65534 "$work/state" "$work/run"
mkdir -m 0700 -- "$out"
checkpoint=$work/state/health-checkpoint.json
socket=$work/run/agent.sock
start() {
    LUMINOR_SBC_HEALTH_STATE_DIR="$work/state" setpriv --reuid=65534 --regid=65534 --clear-groups \
        "$bin" --socket "$socket" >"$out/agent-$1.log" 2>&1 &
    child=$!
}
wait_for_checkpoint() {
    for _ in {1..60}; do
        if [[ -f $checkpoint && -S $socket ]] && \
            python3 -c 'import json,sys; assert any(e["reason"] == sys.argv[2] for e in json.load(open(sys.argv[1]))["history"])' \
                "$checkpoint" "$1" 2>/dev/null; then return; fi
        kill -0 "$child"
        sleep .25
    done
    return 1
}
start first
for _ in {1..60}; do
    [[ ! -s $checkpoint || ! -S $socket ]] || break
    kill -0 "$child"
    sleep .25
done
[[ -s $checkpoint && -S $socket ]]
cp "$checkpoint" "$out/checkpoint-first.json"
kill -TERM "$child"
wait "$child"
child=
[[ ! -S $socket ]]
start resumed
wait_for_checkpoint agent_resumed
for _ in {1..20}; do
    if curl -fsS --unix-socket "$socket" http://localhost/v1/health/history >"$out/history.json" &&
        python3 -c 'import json,sys; assert any(e["reason"] == "agent_resumed" for e in json.load(open(sys.argv[1]))["history"])' \
            "$out/history.json" 2>/dev/null; then break; fi
    sleep .25
done
python3 - "$out/checkpoint-first.json" "$out/history.json" <<'PY'
import json
import sys
from pathlib import Path

before, current = (json.loads(Path(path).read_text()) for path in sys.argv[1:])
assert before["observed_at"] < current["observed_at"]
assert current["storage_available"] and not current["stale"]
assert current["history"][:len(before["history"])] == before["history"]
assert any(row["kind"] == "observation_gap" and row["reason"] == "agent_resumed"
           for row in current["history"])
assert {item["functional"] for item in current["components"]} == {"unknown"}
print("PASS: health checkpoint survived Node Agent restart without dashboard polling")
PY
sha256sum "$out/checkpoint-first.json" "$out/history.json"
