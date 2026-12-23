#!/bin/bash
# Build duplo do RTPengine mr12.5.1.31 na Hostinger: controle e A2b (revalidacao).
set -e
mkdir -p /tmp/fp-a2-build
cd /tmp/fp-a2-build
if [ ! -d rtpengine ]; then
    git clone -q --depth 1 --branch mr12.5.1.31 https://github.com/sipwise/rtpengine
fi
cd rtpengine
make -j4 >/tmp/fp-a2-build/build-control.log 2>&1
cp daemon/rtpengine /tmp/fp-a2-build/rtpengine-control
sed 's/\r$//' /tmp/fp-a2-revalidate.patch > /tmp/fp-a2.patch
git apply --whitespace=nowarn /tmp/fp-a2.patch
make -j4 >/tmp/fp-a2-build/build-a2b.log 2>&1
cp daemon/rtpengine /tmp/fp-a2-build/rtpengine-a2b
echo BUILD-DONE
