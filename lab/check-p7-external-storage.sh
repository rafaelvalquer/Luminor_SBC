#!/usr/bin/env bash
# Read-only preflight. Run on the external Debian host under its exclusive lab lock.
set -euo pipefail
export LC_ALL=C

blocked() {
    printf 'P7_EXTERNAL_STORAGE=BLOCKED\n%s\n' "$1" >&2
    exit 1
}

if [[ $# != 1 ]]; then
    printf 'Usage: %s OBSERVABILITY_MOUNTPOINT\n' "$0" >&2
    exit 2
fi

storage=$(realpath -e -- "$1") || blocked "Storage path does not exist: $1"
[[ -d $storage ]] || blocked "Storage path is not a directory: $storage"
mount=$(findmnt -rn -o MAJ:MIN,FSTYPE,FSROOT,OPTIONS --mountpoint "$storage") ||
    blocked "Cannot identify an exact storage mount: $storage"
[[ $mount != *$'\n'* ]] || blocked "Ambiguous storage mount: $storage"
read -r device filesystem fsroot options <<< "$mount"
[[ $filesystem == ext4 && $fsroot == / && ,$options, == *,rw,* ]] ||
    blocked "Expected a writable ext4 filesystem root at $storage"

root_device=$(findmnt -rn -o MAJ:MIN --target /) ||
    blocked "Cannot identify root device"
var_device=$(findmnt -rn -o MAJ:MIN --target /var/lib) ||
    blocked "Cannot identify /var/lib device"
for id in "$device" "$root_device" "$var_device"; do
    [[ $id =~ ^[0-9]+:[0-9]+$ ]] || blocked "Invalid device identity: $id"
done
[[ $device != "$root_device" && $device != "$var_device" ]] ||
    blocked "Storage shares the device of / or /var/lib: $device"
printf 'storage=%s\ndevice=%s\nroot_device=%s\nvar_lib_device=%s\nP7_EXTERNAL_STORAGE=PASS\n' \
    "$storage" "$device" "$root_device" "$var_device"
