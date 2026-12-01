#!/usr/bin/env bash
# Source only after entering the lab's private mount and network namespaces.

bind_rtpengine_candidate() {
    local candidate manifest_dir installed hash
    candidate=$(realpath -e -- "$1")
    manifest_dir=$2
    installed=/usr/lib/luminor/sbc/rtpengine
    [[ $(readlink /proc/self/ns/mnt) != "$(readlink /proc/1/ns/mnt)" &&
       $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" && -x $candidate ]] || return 2
    mount --bind -- "$candidate" /usr/bin/rtpengine
    if [[ -f $installed/rtpengine && -f $installed/SHA256SUMS ]]; then
        hash=$(sha256sum -- "$candidate")
        printf '%s  rtpengine\n' "${hash%% *}" > "$manifest_dir/candidate-rtpengine.sha256"
        mount --bind -- "$candidate" "$installed/rtpengine"
        mount --bind -- "$manifest_dir/candidate-rtpengine.sha256" "$installed/SHA256SUMS"
    fi
}
