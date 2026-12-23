#!/bin/bash
# Diagnostico da aplicacao do patch FP-A em clone limpo da tag.
set -uo pipefail
cd /tmp
rm -rf rtpengine-check
git clone -q --depth 1 --branch mr12.5.1.31 https://github.com/sipwise/rtpengine rtpengine-check
cd rtpengine-check
sed 's/\r$//' /repo/research/performance-lab-v2/rtp-fastpath/hybrid-dataplane/patches/fp-a-poller-batch.patch > /tmp/p.patch
echo "== git apply --check =="
git apply --check -v /tmp/p.patch 2>&1 || true
echo "== cabecalho do patch =="
head -5 /tmp/p.patch
echo "== contexto do poller no clone =="
grep -n "static int poller_poll" lib/poller.c
