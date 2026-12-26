#!/bin/bash
# Monta os módulos do candidato recovery já exercitado em 25375d02.
set -Eeuo pipefail
umask 077
root=$(realpath -e -- "${1:?informe o diretório do ensaio}")
[[ $root == /tmp/luminor-codex-p2.* && ! -e $root/runtime && ! -e $root/recovery-modules ]]
base=/tmp/luminor-25375d0-runtime
modules=(tm.so rtp_relay.so b2b_logic.so b2b_entities.so rtpengine.so)
(
    cd "$base/modules"
    sha256sum -c --strict <<'EOF'
dbc686ace98c68f514f649764e37c6748e7ab5d7fa256fde49c4131cc439c025  tm.so
54955b07a7f96b5105f97bb2d178a11eaf6a143632fd835fe4ae0c6be3e2e406  rtp_relay.so
b6d027330e261a94a442193940e1583b80c54c908003d0b0ace6e36f3baa5218  b2b_logic.so
571684867944acc29dd9d0a6d0260d4642212f4b0bfcb441bdc652a74be3b8f8  b2b_entities.so
bd7c0905ff968eda013a856676ab2d81fd2b45a914dd1f21bc758dd5e11fd116  rtpengine.so
EOF
) > "$root/recovery-baseline.check"
mkdir "$root/recovery-modules"
tar -xf "$root/recovery-modules.tar" -C "$root/recovery-modules" --no-same-owner
(
    cd "$root/recovery-modules"
    sha256sum -c --strict <<'EOF'
3563c3fffa3f8c3a52cc233abe71c3ecded4399d36fcb2635f00601a82886383  tm.so
7bcd1e03eb4f6ef8003b391e244019175c49154ba5ba48c29972a92ca60953a6  rtp_relay.so
eadd553fac794c664c9c53d191b785cbc97e8010b5905668b5a9f9bc4503da11  b2b_logic.so
fc78c5308ad0be86cd89c05045d4819f9760495a59a59c8c04e9e79e175a8e81  b2b_entities.so
5262be3dc84ca6a86aec27f8fd2f9e34b01cb72f09c907714faadfa5ef3ef3ca  rtpengine.so
EOF
) > "$root/recovery-modules.check"
mkdir -m 0700 -- "$root/runtime" "$root/runtime/modules"
ln -s -- "$base/bin" "$root/runtime/bin"
ln -s -- "$base/lib" "$root/runtime/lib"
for stock in "$base"/modules/*.so; do
    name=${stock##*/}
    case "$name" in
        tm.so|rtp_relay.so|b2b_logic.so|b2b_entities.so|rtpengine.so) continue ;;
    esac
    ln -s -- "$stock" "$root/runtime/modules/$name"
done
for module in "${modules[@]}"; do
    install -m 0755 -- "$root/recovery-modules/$module" "$root/runtime/modules/$module"
done
(
    cd "$root/runtime"
    sha256sum bin/opensips bin/rtpengine "${modules[@]/#/modules/}"
) > "$root/recovery-runtime.sha256"
