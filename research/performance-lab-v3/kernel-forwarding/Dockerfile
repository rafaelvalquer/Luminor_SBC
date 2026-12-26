FROM debian:13-slim AS guest
RUN printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d && chmod 0755 /usr/sbin/policy-rc.d
ARG RTPENGINE_VERSION=12.5.1.31-1+deb13u1
RUN apt-get update && \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        linux-image-amd64 linux-headers-amd64 initramfs-tools busybox kmod \
        iproute2 iptables nftables python3-minimal \
        "rtpengine-daemon=$RTPENGINE_VERSION" "rtpengine-iptables=$RTPENGINE_VERSION" \
        "rtpengine-kernel-dkms=$RTPENGINE_VERSION" && \
    rm -rf /var/lib/apt/lists/*
RUN set -eu; set -- /boot/vmlinuz-*; test "$#" = 1; kernel=${1##*/vmlinuz-}; \
    dkms autoinstall -k "$kernel"; modinfo -k "$kernel" xt_RTPENGINE; \
    mkdir -p /evidence /opt/luminor-proof
COPY lab/rtpengine_ng.py lab/verify-rc2-kernel-flows.py /opt/luminor-proof/
COPY --chmod=0755 research/performance-lab-v3/kernel-forwarding/guest-init.sh /usr/local/sbin/luminor-kernel-proof

FROM debian:13-slim
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        qemu-system-x86 seabios e2fsprogs util-linux && rm -rf /var/lib/apt/lists/*
COPY --from=guest / /guest/
COPY research/performance-lab-v3/kernel-forwarding/boot.sh /usr/local/sbin/luminor-qemu
ENTRYPOINT ["/bin/bash", "/usr/local/sbin/luminor-qemu"]
