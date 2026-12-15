#!/usr/bin/env bash
# Mount only a freshly created regular image, inside a private mount namespace.
set -euo pipefail
umask 077
out=$(realpath -e -- "${1:?expected the private evidence directory}")
shift
if [[ ${1:-} != --inside ]]; then
    exec unshare --mount --propagation private -- "$BASH" "$0" "$out" --inside "$@"
fi
shift
[[ $EUID == 0 && $(stat -Lc %i /proc/self/ns/net) != "$(stat -Lc %i /proc/1/ns/net)" &&
    $(stat -Lc %i /proc/self/ns/mnt) != "$(stat -Lc %i /proc/1/ns/mnt)" ]]
[[ $(ip -o link show | wc -l) == 1 && -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
image="$out/archive.ext4"
directory="$out/archive"
mkdir -m0700 -- "$directory"
(set -o noclobber; : >"$image")
truncate -s 32M -- "$image"
mkfs.ext4 -q -F -- "$image"
mount -o loop,nodev,nosuid,noexec -- "$image" "$directory"
trap 'umount -- "$directory"' EXIT
chmod 0700 "$directory"
[[ $(stat -c %d "$directory") != "$(stat -c %d "$out")" ]]
"$@"
