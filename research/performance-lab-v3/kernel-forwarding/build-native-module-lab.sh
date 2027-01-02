#!/usr/bin/env bash
# Compile the Debian kernel module against the running lab kernel.
set -Eeuo pipefail
umask 077
export LC_ALL=C

lock=$HOME/luminor-lab/aws-suite.lock
[[ -f $lock && ! -L $lock ]]
exec 9<"$lock"
flock -nx 9
if pgrep -x 'opensips|rtpengine|sipp|qemu-system-x86' >/dev/null; then
    echo 'Bancada em uso' >&2
    exit 3
fi

version=12.5.1.31-1+deb13u1
kernel=$(uname -r)
headers=/lib/modules/$kernel/build
[[ -d $headers ]]
out=$(mktemp -d /var/tmp/luminor-p3-dkms-build.XXXXXXXX)
printf 'build_directory=%s\n' "$out"
cd "$out"
apt-get download "rtpengine-kernel-dkms=$version" >download.log 2>&1
set -- ./*.deb
[[ $# == 1 && -f $1 ]]
printf 'dkms_package_sha256='
sha256sum "$1" | cut -d' ' -f1
dpkg-deb -x "$1" source
source_file=$(find source/usr/src -type f -name xt_RTPENGINE.c)
[[ -f $source_file ]]
module_dir=$(dirname "$(realpath "$source_file")")
[[ -f $module_dir/Makefile ]]
make -j1 -C "$headers" M="$module_dir" modules >compile.log 2>&1
module=$module_dir/xt_RTPENGINE.ko
[[ -s $module ]]
vermagic=$(readelf -p .modinfo "$module" | sed -n 's/^.*vermagic=//p')
[[ ${vermagic%% *} == "$kernel" ]]
printf 'kernel=%s\n' "$kernel"
printf 'module_sha256='
sha256sum "$module" | cut -d' ' -f1
printf 'module_bytes='
stat -c %s "$module"
printf 'vermagic=%s\n' "$vermagic"
printf 'compiler='
cc --version | sed -n '1p'
printf 'loaded_after='
if grep -q '^xt_RTPENGINE ' /proc/modules; then echo yes; else echo no; fi
