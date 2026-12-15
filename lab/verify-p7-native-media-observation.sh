#!/usr/bin/env bash
# Compile the native media boundary against the pinned OpenSIPS Bencode code.
set -euo pipefail
umask 077
[[ $# == 3 || $# == 4 ]]
repo=$(cd "$(dirname "$0")/.." && pwd)
archive=$(realpath -e -- "$1")
capture=$(realpath -e -- "$2")
out=$(realpath -e -- "$3")
live=()
if [[ ${LUMINOR_MEDIA_TEST_RTCP_QUALITY:-0} == 1 ]]; then live=(--quality); fi
if [[ $# == 4 ]]; then live+=(--live "$(realpath -e -- "$4")"); fi
source_switch=${LUMINOR_MEDIA_TEST_RTCP_SOURCE_SWITCH_DIR:-}
if [[ -n $source_switch ]]; then live+=(--source-switch "$(realpath -e -- "$source_switch")"); fi
printf '%s  %s\n' 3c1efc45ba181eda6a4e65cb9fb74eb9d9b12872f29ef95ffa615b05dd83dbce "$archive" |
    sha256sum -c --strict
build=$(mktemp -d)
trap 'rm -rf -- "$build"' EXIT
tar -xzf "$archive" --no-same-owner -C "$build"
upstream="$build/opensips-3.6.10/modules/rtpengine"
native="$repo/engines/opensips/native"
sanitize=(-g -O1 -fsanitize=address,undefined -fno-omit-frame-pointer -no-pie)
headers=(-isystem "$upstream" -I "$native" -DBENCODE_MALLOC=malloc -DBENCODE_FREE=free -include stdlib.h)
# The pinned vendor's Bencode hash performs an unaligned read. Keep all
# checks enabled in the producer and retain ASan and other UBSan checks here.
cc "${sanitize[@]}" -fno-sanitize=alignment "${headers[@]}" -c "$upstream/bencode.c" -o "$build/bencode.o"
cc -std=gnu11 -Wall -Wextra -Werror "${sanitize[@]}" "${headers[@]}" \
    "$repo/lab/test-p7-native-media-ng.c" "$native/media_ng.c" "$build/bencode.o" -o "$build/test-ng"
cc -std=c11 -Wall -Wextra -Werror -pedantic "${sanitize[@]}" -I "$native" \
    "$repo/lab/test-p7-native-media-observation.c" "$native/media_observation.c" -o "$build/test-observation"
cc -std=c11 -Wall -Wextra -Werror -pedantic "${sanitize[@]}" -I "$native" \
    "$repo/lab/test-p7-native-media-queue.c" "$native/media_queue.c" -o "$build/test-queue"
cc -std=gnu11 -Wall -Wextra -Werror "${sanitize[@]}" "${headers[@]}" \
    "$repo/lab/encode-p7-native-media-ng.c" "$native/media_ng.c" "$native/media_observation.c" \
    "$build/bencode.o" -o "$build/encode"
(
    ulimit -f 256
    export ASAN_OPTIONS=detect_leaks=1:halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1
    timeout 15 "$build/test-observation" >"$out/format.m1" 2>"$out/format-sanitizer.log"
    timeout 20 "$build/test-queue" >"$out/queue-controls.log" 2>"$out/queue-sanitizer.log"
    timeout 15 "$build/test-ng" >"$out/ng-controls.log" 2>"$out/ng-sanitizer.log"
    timeout 30 python3 -B "$repo/lab/check-p7-native-media-wire.py" "$build/encode" "$capture" "$out" "${live[@]}" \
        >"$out/wire-controls.log" 2>"$out/wire-sanitizer.log"
)
cat "$out/queue-controls.log" "$out/ng-controls.log" "$out/wire-controls.log"
