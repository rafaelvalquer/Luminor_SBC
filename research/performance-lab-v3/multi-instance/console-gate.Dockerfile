# Browser runtime for the optional P4 canary. Build with --network none.
FROM luminor-v2-browser-lab:local AS browser
FROM luminor-sbc-lab:candidate-20261224

COPY --from=browser /bin/ /browser/bin/
COPY --from=browser /lib/ /browser/lib/
COPY --from=browser /usr/ /browser/usr/
COPY --from=browser /etc/ /browser/etc/

RUN mkdir -p /browser/proc /browser/dev /browser/tmp /browser/modules /browser/probe && \
    touch /browser/dev/null /browser/dev/urandom /browser/dev/random && \
    printf '%s\n' '#!/bin/sh' 'set -eu' \
        'exec unshare --mount --pid --fork --kill-child --mount-proc=/browser/proc -- /bin/sh -c '\''for device in null urandom random; do mount --bind "/dev/$device" "/browser/dev/$device"; done; exec chroot --userspec=65533:65533 --groups=65533 /browser /usr/bin/node /probe/p4_console_probe.cjs --chrome /usr/bin/chromium "$@"'\'' console "$@"' \
        > /usr/local/bin/p4-console-browser && chmod 0755 /usr/local/bin/p4-console-browser
