#!/bin/bash
# Instala linux-perf na imagem do SBC para profiling interno (imagem derivada).
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq linux-perf procps >/dev/null
perf --version
