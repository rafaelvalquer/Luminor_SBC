#!/usr/bin/env bash
# Depuracao do modo udp do prototipo com AddressSanitizer (uso temporario).
set -euo pipefail
LAB=/work/research/performance-lab-v2
gcc -O1 -g -fsanitize=address -pthread -o /tmp/fp_asan "$LAB/rtp-fastpath/hybrid-dataplane/src/fastpath.c"
/tmp/fp_asan udp 1 2>&1 | head -60
