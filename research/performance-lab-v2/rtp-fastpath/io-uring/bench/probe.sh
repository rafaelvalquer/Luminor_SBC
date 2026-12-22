#!/usr/bin/env bash
# Sonda disponibilidade de io_uring no ambiente (EXP-RTP-009).
set -euo pipefail
LAB=/work/research/performance-lab-v2
gcc -O2 -o /tmp/probe "$LAB/rtp-fastpath/io-uring/bench/probe.c"
/tmp/probe
