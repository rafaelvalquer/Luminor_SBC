"""Consolidate the verified Debian, Go and npm inventory of a distribution bundle."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import tarfile
from urllib.parse import quote

from jsonschema import Draft7Validator
from referencing import Registry, Resource


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def manifest(root):
    entries = {}
    for line in (root / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        path = (root / name).resolve(strict=True)
        name = path.relative_to(root).as_posix()
        if name in entries or sha256(path) != digest:
            raise ValueError(f"duplicate or invalid manifest entry: {name}")
        entries[name] = digest
    return entries


def props(values):
    return [{"name": name, "value": value} for name, value in values.items()]


def component(ref, name, kind, *, version=None, digest=None, properties=None):
    row = {"bom-ref": ref, "name": name, "type": kind}
    if version is not None:
        row["version"] = version
    if digest is not None:
        row["hashes"] = [{"alg": "SHA-256", "content": digest}]
    if properties:
        row["properties"] = props(properties)
    return row


def add_installed_packages(path, expected, release, components, dependencies, distributed):
    if sha256(path) != expected:
        raise ValueError("installed dpkg inventory does not match its expected digest")
    platform = release + ":installed-debian"
    components[platform] = component(platform, "Debian 13 installed packages", "operating-system")
    dependencies[release].add(platform)
    installed = set()
    with path.open(encoding="utf-8", newline="") as rows:
        for status, name, version, arch, source, source_version in csv.reader(rows, delimiter="\t"):
            ref = f"deb:{name}:{arch}:{version}"
            if status.strip() != "ii" or not all((name, version, arch)) or ref in installed:
                raise ValueError(f"invalid installed dpkg record: {ref}")
            installed.add(ref)
            values = {"debian:source": source, "debian:source:version": source_version}
            if ref in components:
                components[ref]["properties"].extend(props(values))
            else:
                values["debian:architecture"] = arch
                components[ref] = component(ref, name, "library", version=version, properties=values)
    if distributed - installed:
        raise ValueError("installed dpkg inventory omits distributed package versions")
    dependencies[platform] = installed


def consolidate(bundle, inventory, expected, *, installed=None, installed_sha256=None):
    if sha256(bundle / "SHA256SUMS") != expected:
        raise ValueError("bundle manifest does not match the expected digest")
    bundle_files = manifest(bundle)
    package_files = manifest(bundle / "packages")
    files = manifest(inventory)
    if (inventory / "bundle-manifest.sha256").read_text().strip() != expected:
        raise ValueError("inventory refers to a different bundle")

    release = "luminor:bundle:" + expected
    deb_refs = {}
    components = {}
    dependencies = {release: set()}
    package_names = set()
    for record in sorted((inventory / "debian").iterdir()):
        checksum, filename = (record / "package.sha256").read_text().strip().split("  ", 1)
        if package_files.get(filename) != checksum or filename in package_names:
            raise ValueError(f"Debian package is not uniquely identified in bundle: {filename}")
        package_names.add(filename)
        fields = dict(line.split(": ", 1) for line in (record / "control.txt").read_text().splitlines())
        name, version, arch = (fields[k] for k in ("Package", "Version", "Architecture"))
        if name != record.name:
            raise ValueError(f"package name differs from inventory path: {name}")
        ref = f"deb:{name}:{arch}:{version}"
        values = {"debian:architecture": arch, "luminor:bundle:path": "packages/" + filename}
        values.update({f"debian:{k.lower()}": v for k, v in fields.items() if k not in {"Package", "Version", "Architecture"}})
        docs = {path: digest for path, digest in files.items() if path.startswith(f"debian/{name}/usr/share/doc/")}
        shared_doc = f"debian/{name}/shared-doc-package.txt"
        if not docs and name in {"openssh-server", "openssh-sftp-server"} and shared_doc in files:
            client = f"deb:openssh-client:{arch}:{version}"
            if (inventory / shared_doc).read_text().strip() == "openssh-client" and deb_refs.get("openssh-client") == client:
                path = "debian/openssh-client/usr/share/doc/openssh-client/copyright"
                docs = {path: files[path], shared_doc: files[shared_doc]}
        if not docs:
            raise ValueError(f"Debian package has no license evidence in the inventory: {name}")
        values["luminor:license:evidence"] = json.dumps(docs, sort_keys=True)
        components[ref] = component(ref, name, "library", version=version, digest=checksum, properties=values)
        deb_refs[name] = ref
        dependencies[release].add(ref)
    if package_names != package_files.keys():
        raise ValueError("inventory does not cover the complete .deb payload")

    support_dir = "installer/support-ssh"
    support_manifest = f"{support_dir}/SHA256SUMS"
    support = None
    if support_manifest in bundle_files:
        support = "luminor:support-ssh:" + bundle_files[support_manifest]
        support_files = manifest(bundle / support_dir)
        if support_files.keys() != {"authority.pem", "luminor-support-ssh", "luminor-support-sshd",
                                    "pam_luminor_support.so", "sshd_config.example"}:
            raise ValueError("support SSH bundle has an unexpected file inventory")
        go_record = "support-ssh/luminor-support-ssh.go.txt"
        elf_record = "support-ssh/pam_luminor_support.elf.txt"
        ca_record = "support-ssh/authority.fingerprint.txt"
        values = {"luminor:go:build-info:sha256": files[go_record],
                  "luminor:elf:build-info:sha256": files[elf_record],
                  "luminor:support-ssh:ca:fingerprint": (inventory / ca_record).read_text().strip()}
        components[support] = component(support, "Luminor SBC SSH support", "application",
                                        digest=bundle_files[support_manifest], properties=values)
        dependencies[release].add(support)
        dependencies[support] = {deb_refs[name] for name in ("openssh-server", "libpam0g", "libpam-modules")}
        support_files["install-host.sh"] = bundle_files[f"{support_dir}/install-host.sh"]
        for name, digest in support_files.items():
            path = f"{support_dir}/{name}"
            ref = "bundle-file:" + path
            components[ref] = component(ref, name, "file", digest=digest, properties={"luminor:bundle:path": path})
            dependencies[support].add(ref)
    elif any(name.startswith("support-ssh/") for name in files):
        raise ValueError("support SSH inventory has no corresponding bundle payload")

    revision = (inventory / "alpha-revision.txt").read_text().strip()
    alpha = "luminor:alpha:" + revision
    components[alpha] = component(alpha, "Luminor SBC administration", "application", version=revision,
                                  digest=bundle_files["alpha.tar.gz"])
    dependencies[release].add(alpha)
    dependencies[alpha] = set()
    npm_path = "sbom/console-npm.cdx.json"
    npm = None
    with tarfile.open(bundle / "alpha.tar.gz", "r:gz") as archive:
        if archive.extractfile("./COMMIT").read().decode().strip() != revision:
            raise ValueError("Alpha archive and inventory revisions differ")
        if npm_path in files:
            npm_raw = archive.extractfile("./" + npm_path).read()
            if hashlib.sha256(npm_raw).hexdigest() != files[npm_path]:
                raise ValueError("npm inventory differs from the packaged SBOM")
            npm = json.loads(npm_raw)
        for entry in sorted(archive.getmembers(), key=lambda item: item.name):
            if not entry.isfile():
                continue
            name = entry.name.removeprefix("./")
            digest = hashlib.file_digest(archive.extractfile(entry), "sha256").hexdigest()
            ref = "alpha-file:" + name
            components[ref] = component(ref, name, "file", digest=digest)
            dependencies[alpha].add(ref)

    for name in sorted(files):
        if not (name.startswith("go/") or name.endswith(".go.txt")):
            continue
        rows = (inventory / name).read_text().splitlines()
        binary, toolchain = rows[0].rsplit(": ", 1)
        properties = {"go:toolchain": toolchain, "luminor:go:build-info:sha256": files[name]}
        ref = "go-binary:" + name
        components[ref] = component(ref, binary, "application", properties=properties)
        if name.startswith("go/"):
            parent = alpha
        elif name.startswith("support-ssh/"):
            if name != go_record or binary != "luminor-support-ssh":
                raise ValueError("unexpected support SSH Go build information")
            parent = support
        else:
            parent = deb_refs[name.split("/")[1]]
        dependencies.setdefault(parent, set()).add(ref)
        dependencies[ref] = set()
        if parent == alpha:
            dependencies[ref].add("alpha-file:bin/" + binary)
        elif parent == support:
            dependencies[ref].add(f"bundle-file:{support_dir}/{binary}")
        last = None
        for row in rows[1:]:
            kind, *fields = row.lstrip("\t").split("\t")
            if kind == "=>":
                raise ValueError(f"unexpected Go module replacement in {binary}: {last}")
            if kind != "dep":
                continue
            module, version, *checksum = fields
            last = module
            pkg = f"pkg:golang/{quote(module)}@{quote(version, safe='')}"
            record = component(pkg, module, "library", version=version,
                               properties={"go:sum": checksum[0]} if checksum else None)
            if components.setdefault(pkg, record) != record:
                raise ValueError(f"Go module metadata differs between executables: {pkg}")
            dependencies[ref].add(pkg)

    if npm:
        root = npm["metadata"]["component"]
        for record in [root, *npm["components"]]:
            ref = "alpha-npm:" + record["bom-ref"]
            components[ref] = dict(record, **{"bom-ref": ref})
        dependencies[alpha].add("alpha-npm:" + root["bom-ref"])
        for row in npm["dependencies"]:
            dependencies["alpha-npm:" + row["ref"]] = {"alpha-npm:" + ref for ref in row["dependsOn"]}
    evidence = {"luminor:bundle:manifest:sha256": expected,
                "luminor:inventory:sha256": sha256(inventory / "SHA256SUMS"),
                "luminor:scope": "distributed bundle; installed OS and full build provenance excluded"}
    if installed is not None:
        add_installed_packages(installed, installed_sha256, release, components, dependencies, set(deb_refs.values()))
        evidence["luminor:installed:dpkg:sha256"] = installed_sha256
        evidence["luminor:scope"] = "distributed bundle and observed dpkg inventory; full build provenance excluded"
    if set(dependencies) - (components.keys() | {release}) or any(targets - components.keys() for targets in dependencies.values()):
        raise ValueError("SBOM contains an unresolved dependency reference")
    return {
        "$schema": "http://cyclonedx.org/schema/bom-1.5.schema.json",
        "bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
        "metadata": {
            "component": component(release, "Luminor SBC Debian 13 amd64", "application", version="0.1.0"),
            "properties": props(evidence),
        },
        "components": [components[ref] for ref in sorted(components)],
        "dependencies": [{"ref": ref, "dependsOn": sorted(dependencies[ref])} for ref in sorted(dependencies)],
        "compositions": [{"aggregate": "incomplete", "assemblies": [release]}],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("manifest_sha256")
    parser.add_argument("inventory", type=Path)
    parser.add_argument("schema_dir", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--installed-dpkg-tsv", type=Path)
    parser.add_argument("--installed-sha256")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{64}", args.manifest_sha256):
        parser.error("expected lowercase SHA-256")
    if args.installed_dpkg_tsv is not None or args.installed_sha256 is not None:
        if args.installed_dpkg_tsv is None or not re.fullmatch(r"[a-f0-9]{64}", args.installed_sha256 or ""):
            parser.error("provide both installed dpkg inventory and its lowercase SHA-256")
    bom = consolidate(args.bundle.resolve(strict=True), args.inventory.resolve(strict=True), args.manifest_sha256,
                      installed=args.installed_dpkg_tsv, installed_sha256=args.installed_sha256)
    schemas = [json.loads(path.read_bytes()) for path in sorted(args.schema_dir.glob("*.schema.json"))]
    registry = Registry().with_resources((schema["$id"], Resource.from_contents(schema)) for schema in schemas)
    schema = next(schema for schema in schemas if schema["$id"] == bom["$schema"])
    Draft7Validator(schema, registry=registry).validate(bom)
    with args.output.open("x", encoding="utf-8", newline="\n") as output:
        output.write(json.dumps(bom, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
