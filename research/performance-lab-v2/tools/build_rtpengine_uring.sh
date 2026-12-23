#!/usr/bin/env bash
# Compila o RTPengine mr12.5.1.31 (mesma versao do runtime do SBC) com liburing.
# Executado em container Debian bookworm isolado; nao altera o runtime existente.
# Saida: /out/rtpengine-uring (binario experimental) e /out/build.log
set -uo pipefail
export DEBIAN_FRONTEND=noninteractive

{
echo "== inicio $(date -u) =="
apt-get update -qq
apt-get install -y -qq \
    git build-essential pkgconf gperf python3 pandoc \
    default-libmysqlclient-dev discount \
    libavcodec-dev libavfilter-dev libavformat-dev libavutil-dev libswresample-dev \
    libbcg729-dev libcurl4-openssl-dev libevent-dev libglib2.0-dev libhiredis-dev \
    libiptc-dev libjson-glib-dev libmnl-dev libmosquitto-dev libncurses-dev \
    libnftnl-dev libopus-dev libpcap0.8-dev libpcre2-dev libspandsp-dev libssl-dev \
    libsystemd-dev liburing-dev libwebsockets-dev libxtables-dev zlib1g-dev \
    >/dev/null 2>&1 || echo "aviso: instalacao de dependencias com erros"

cd /work
if [ ! -d rtpengine ]; then
    git clone --depth 1 --branch mr12.5.1.31 https://github.com/sipwise/rtpengine /work/rtpengine
fi
cd /work/rtpengine

# aplica o patch candidato FP-A (se presente). FP_A_PATCH permite alternar entre
# fp-a-poller-batch.patch (A2) e fp-a-poller-batch-revalidate.patch (A2b).
PATCH=${FP_A_PATCH:-/repo/research/performance-lab-v2/rtp-fastpath/hybrid-dataplane/patches/fp-a-poller-batch-revalidate.patch}
if [ -f "$PATCH" ]; then
    sed 's/\r$//' "$PATCH" > /tmp/fp-a.patch
    git apply --whitespace=nowarn /tmp/fp-a.patch && echo "== patch FP-A aplicado: $PATCH ==" \
        || echo "== aviso: patch FP-A nao aplicado =="
fi

make -j"$(nproc)"
mkdir -p /out
BIN=$(find /work/rtpengine -maxdepth 3 -type f -name rtpengine -perm -u+x | head -1)
if [ -n "$BIN" ]; then
    cp "$BIN" /out/rtpengine-uring
    echo "== binario: $BIN =="
    echo "== ldd =="
    ldd /out/rtpengine-uring | grep -i uring || echo "SEM liburing ligado"
else
    echo "== binario nao encontrado =="
fi
echo "== fim $(date -u) =="
} 2>&1 | tee /out/build.log
