#!/usr/bin/env bash
# Update only the administrative Alpha from a CLI-authenticated private stage.
set -euo pipefail
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C

die() { printf 'FAIL %s\n' "$*" >&2; exit 69; }

[[ $# == 1 && $EUID == 0 && $(id -g) == 0 ]] || die 'uso: upgrade-alpha.sh ESTAGIO_PRIVADO (como root:root)'
[[ $(. /etc/os-release; printf '%s:%s' "$ID" "$VERSION_ID") == debian:13 &&
   $(dpkg --print-architecture) == amd64 && $(cat /proc/1/comm) == systemd ]] ||
    die 'a atualização requer Debian 13 amd64 com systemd'

stage=$1
[[ $stage == /run/* && -d $stage && ! -L $stage &&
   $(realpath -e -- "$stage") == "$stage" && $(stat -c '%u:%g:%a' -- "$stage") == 0:0:700 ]] ||
    die 'estágio de atualização inválido'

exec 9>/run/lock/luminor-sbc-unified.lock
flock -n 9 || die 'há outra instalação ou atualização unificada em andamento'

shopt -s dotglob nullglob
entries=("$stage/"*)
((${#entries[@]} == 4)) || die 'o estágio deve conter somente o Alpha e o trio Debian'
declare -A seen=()
for file in "${entries[@]}"; do
    [[ -f $file && ! -L $file && $(stat -c '%u:%g:%a:%h' -- "$file") == 0:0:600:1 ]] ||
        die 'o estágio contém um arquivo sem proteção'
    case ${file##*/} in
        alpha.tar.gz) continue ;;
        *.deb) ;;
        *) die 'arquivo inesperado no estágio de atualização' ;;
    esac
    package=$(dpkg-deb -f "$file" Package) || die 'metadados Debian inválidos'
    version=$(dpkg-deb -f "$file" Version) || die 'versão Debian inválida'
    architecture=$(dpkg-deb -f "$file" Architecture) || die 'arquitetura Debian inválida'
    case $package:$architecture in
        luminor-sbc-config:all|luminor-sbc-opensips-modules:amd64|luminor-sbc-rtpengine:amd64) ;;
        *) die 'o estágio contém um pacote fora do trio suportado' ;;
    esac
    [[ ! ${seen[$package]+seen} ]] || die 'pacote Debian duplicado no estágio'
    seen[$package]=1
    installed=$(dpkg-query -W -f='${db:Status-Status}:${Version}:${Architecture}' "$package") ||
        die "o pacote instalado $package é obrigatório"
    [[ $installed == "installed:$version:$architecture" ]] ||
        die "a revisão Alpha selecionada não corresponde ao pacote instalado $package"
done
[[ -f $stage/alpha.tar.gz && ${#seen[@]} == 3 ]] || die 'o estágio não contém o conjunto completo'
for package in postgresql-17 postgresql-client-17; do
    [[ $(dpkg-query -W -f='${db:Status-Status}' "$package" 2>/dev/null) == installed ]] ||
        die "a atualização requer $package instalado"
done

root=/opt/luminor/sbc/alpha
previous=$(readlink -- "$root/current") || die 'a atualização requer uma revisão Alpha ativa'
if [[ ${LUMINOR_ALPHA_UPGRADE_FROM+x} && $previous != "$LUMINOR_ALPHA_UPGRADE_FROM" ]]; then
    die 'a revisão Alpha ativa mudou durante a preparação da atualização'
fi
[[ $previous =~ ^releases/[0-9a-f]{40}$ && -d $root/$previous &&
   $(realpath -e -- "$root/$previous") == "$root/$previous" ]] ||
    die 'a revisão Alpha atual não usa o caminho canônico'
installed_helper=$(dirname -- "$(realpath -e -- "${BASH_SOURCE[0]}")")/install-alpha-console.sh
[[ -f $installed_helper && ! -L $installed_helper && $(stat -c '%u:%g:%a:%h' "$installed_helper") == 0:0:644:1 ]] ||
    die 'instalador administrativo empacotado indisponível'

work=$(mktemp -d /var/tmp/luminor-alpha-apply.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
for file in "${entries[@]}"; do
    [[ $file == *.deb ]] || continue
    payload=$(mktemp -d "$work/package.XXXXXXXX")
    dpkg-deb -x "$file" "$payload"
    [[ -d $payload/usr && ! -L $payload/usr ]] || die 'pacote Debian sem arquivos de runtime'
    runtime=("$payload/usr")
    if [[ -d $payload/opt/luminor/sbc/lib ]]; then
        runtime+=("$payload/opt/luminor/sbc/lib")
    fi
    # Debian pode omitir a documentação na instalação. O manifesto do bundle
    # já autenticou o pacote inteiro, inclusive licenças e patches distribuídos.
    find "${runtime[@]}" -path "$payload/usr/share/doc" -prune -o \( -type f -o -type l \) -print0 >"$work/package-files"
    [[ -s $work/package-files ]] || die 'pacote Debian sem arquivos de runtime'
    while IFS= read -r -d '' entry; do
        installed_path=${entry#"$payload"}
        if [[ -L $entry ]]; then
            [[ -L $installed_path && $(readlink -- "$entry") == "$(readlink -- "$installed_path")" ]] ||
                die "o conteúdo do trio instalado difere do bundle em $installed_path"
        else
            [[ -f $installed_path && ! -L $installed_path ]] && cmp -s -- "$entry" "$installed_path" ||
                die "o conteúdo do trio instalado difere do bundle em $installed_path"
        fi
    done <"$work/package-files"
done
mkdir -m 0700 "$work/alpha"
release=$(/usr/bin/python3 -IB - "$stage/alpha.tar.gz" "$work/alpha" "$root/$previous" <<'PY'
import gzip
import hashlib
from itertools import chain
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import sys
import tarfile

MAX_FILES = 8192
MAX_BYTES = 512 * 1024 * 1024
MAX_TAR_BYTES = MAX_BYTES + 32 * 1024 * 1024
MAX_INDEX = 2 * 1024 * 1024
INDEX = PurePosixPath("SHA256SUMS")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def valid_name(name):
    path = PurePosixPath(name)
    require(not path.is_absolute() and ".." not in path.parts
            and "\\" not in name and len(name) <= 1024 and name.isprintable(),
            "caminho inválido no Alpha")
    return path


class BoundedTar:
    def __init__(self, stream):
        self.stream = stream
        self.remaining = MAX_TAR_BYTES

    def read(self, size):
        require(0 <= size <= self.remaining, "limite do fluxo tar do Alpha excedido")
        data = self.stream.read(size)
        self.remaining -= len(data)
        return data


def extract(source, destination):
    seen = set()
    total = 0
    with gzip.open(source, "rb") as compressed, tarfile.open(fileobj=BoundedTar(compressed), mode="r|") as archive:
        for member in archive:
            path = valid_name(member.name)
            require(path not in seen and len(seen) < MAX_FILES, "inventário do Alpha excedido ou duplicado")
            seen.add(path)
            require(member.type in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE),
                    "tipo de arquivo inválido no Alpha")
            output = destination / path
            if member.isdir():
                require(member.size == 0, "diretório inválido no Alpha")
                output.mkdir(parents=True, exist_ok=True)
                continue
            total += member.size
            require(path.parts and 0 <= member.size <= total <= MAX_BYTES, "limite de extração do Alpha excedido")
            output.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as stream, output.open("xb") as target:
                shutil.copyfileobj(stream, target)
                require(target.tell() == member.size, "arquivo Alpha truncado")


def verified_files(directory):
    inline = set()
    nodes = 0
    for path in chain((directory,), directory.rglob("*")):
        nodes += 1
        require(nodes <= MAX_FILES + 1, "inventário Alpha excedido")
        info = path.lstat()
        require(info.st_uid == 0 and info.st_gid == 0 and not info.st_mode & 0o022,
                "Árvore Alpha sem proteção")
        if stat.S_ISREG(info.st_mode):
            require(info.st_nlink == 1, "arquivo Alpha com múltiplos vínculos")
            inline.add(path.relative_to(directory))
        else:
            require(stat.S_ISDIR(info.st_mode), "tipo de arquivo inválido na árvore Alpha")
    index = directory / INDEX
    require(INDEX in inline and index.stat().st_size <= MAX_INDEX, "manifesto Alpha ausente ou excessivo")
    files = {}
    total = 0
    for line in index.read_text(encoding="utf-8").splitlines():
        digest, sep, raw = line.partition("  ")
        name = valid_name(raw)
        require(sep and re.fullmatch("[0-9a-f]{64}", digest) and name != INDEX
                and name in inline and name not in files, "registro inválido no manifesto Alpha")
        path = directory / name
        total += path.stat().st_size
        require(total <= MAX_BYTES, "limite do conteúdo Alpha excedido")
        with path.open("rb") as stream:
            require(hashlib.file_digest(stream, "sha256").hexdigest() == digest, "SHA-256 Alpha divergente")
        files[name] = digest
    require(files.keys() == inline - {INDEX}, "manifesto Alpha não cobre todos os arquivos")
    return files


def migrations(files):
    found = {name: digest for name, digest in files.items()
             if name.parts[0] == "migrations" or name == PurePosixPath("migrate-alpha.sh")}
    require(any(name.parts[0] == "migrations" for name in found), "migrações Alpha ausentes")
    return found


source, destination, current = map(Path, sys.argv[1:])
try:
    extract(source, destination)
    candidate = verified_files(destination)
    active = verified_files(current)
    revision = (destination / "COMMIT").read_text(encoding="ascii").strip()
    require(re.fullmatch("[0-9a-f]{40}", revision)
            and (current / "COMMIT").read_text(encoding="ascii").strip() == current.name,
            "identidade Alpha inválida")
    require(migrations(candidate) == migrations(active), "as migrações ou seu executor divergem do Alpha ativo")
    print(revision)
except (OSError, ValueError, tarfile.TarError) as error:
    sys.exit(f"FAIL {error}")
PY
) || die 'a validação administrativa falhou antes da atualização'

LUMINOR_ALPHA_EXPECT_CURRENT="$previous" bash "$installed_helper" "$release" "$work/alpha"
