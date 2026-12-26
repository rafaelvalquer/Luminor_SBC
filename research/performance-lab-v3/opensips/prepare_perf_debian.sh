#!/bin/bash
# Extrai o perf Debian 13 em um diretório privado da rodada.
set -Eeuo pipefail
umask 077
root=$(realpath -e -- "${1:?informe o diretório do ensaio}")
[[ $root == /tmp/luminor-codex-p2.* && ! -e $root/perf-local ]]
mkdir "$root/perf-download" "$root/perf-root"
cd "$root/perf-download"
apt-get download 'linux-perf=6.12.122-1'
dpkg-deb -x ./*.deb "$root/perf-root"
binary="$root/perf-root/usr/bin/perf"
[[ -x $binary ]]
library_path="$root/perf-root/usr/lib/x86_64-linux-gnu"
LD_LIBRARY_PATH="$library_path" ldd "$binary" > "$root/perf.ldd.before"
if grep -Fq 'not found' "$root/perf.ldd.before"; then
    mkdir dependencies
    cd dependencies
    apt-get download libbabeltrace1 libdebuginfod1t64 libdw1t64 libopencsd1 libperl5.40 libpython3.13 \
        libslang2 libtraceevent1 libtracefs1 libunwind8
    for package in ./*.deb; do dpkg-deb -x "$package" "$root/perf-root"; done
fi
LD_LIBRARY_PATH="$library_path" ldd "$binary" > "$root/perf.ldd"
if grep -F 'not found' "$root/perf.ldd" >&2; then
    exit 1
fi
cat > "$root/perf-local" <<'EOF'
#!/bin/bash
set -eu
root=$(dirname -- "$(realpath -- "$0")")
export LD_LIBRARY_PATH="$root/perf-root/usr/lib/x86_64-linux-gnu"
exec "$root/perf-root/usr/bin/perf" "$@"
EOF
chmod 0700 "$root/perf-local"
(cd "$root" && find perf-download -type f -name '*.deb' -print0 | sort -z | xargs -0 sha256sum &&
    sha256sum perf-local perf-root/usr/bin/perf) > "$root/perf.package.sha256"
"$root/perf-local" version
