FROM debian:13-slim AS guest
RUN printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d && chmod 0755 /usr/sbin/policy-rc.d
ARG RTPENGINE_VERSION=12.5.1.31-1+deb13u1
RUN apt-get update && \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        linux-image-amd64 linux-headers-amd64 initramfs-tools busybox kmod \
        iproute2 iptables nftables python3 \
        "rtpengine-daemon=$RTPENGINE_VERSION" \
        "rtpengine-kernel-dkms=$RTPENGINE_VERSION" && \
    rm -rf /var/lib/apt/lists/*
RUN set -eu; set -- /boot/vmlinuz-*; test "$#" = 1; kernel=${1##*/vmlinuz-}; \
    dkms autoinstall -k "$kernel"; modinfo -k "$kernel" xt_RTPENGINE; \
    mkdir -p /evidence /opt/luminor-proof
FROM debian:13-slim
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        qemu-system-x86 seabios e2fsprogs util-linux && rm -rf /var/lib/apt/lists/*
COPY --from=guest / /guest/
COPY lab/rtpengine_ng.py lab/verify-rc2-kernel-flows.py /guest/opt/luminor-proof/
COPY research/performance-lab-v3/kernel-forwarding/verify_additional_media.py /guest/opt/luminor-proof/
COPY research/performance-lab-v3/kernel-forwarding/verify_hybrid_reoffer.py /guest/opt/luminor-proof/
COPY research/performance-lab-v3/kernel-forwarding/verify_kernel_cohort.py /guest/opt/luminor-proof/
COPY research/performance-lab-v3/kernel-forwarding/verify_kernel_cpu_control.py /guest/opt/luminor-proof/
COPY benchmarks/capacity-cps10/results/qualification/local_passthrough_g729_q1/uac.g729 /guest/opt/luminor-proof/
COPY --chmod=0755 research/performance-lab-v3/kernel-forwarding/guest-init.sh /guest/usr/local/sbin/luminor-kernel-proof
COPY research/performance-lab-v3/kernel-forwarding/boot.sh /usr/local/sbin/luminor-qemu
ENTRYPOINT ["/bin/bash", "/usr/local/sbin/luminor-qemu"]
