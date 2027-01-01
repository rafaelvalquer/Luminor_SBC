"""Audita o payload do pacote RC.1 sem instalar ou extrair arquivos."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile


package = Path(sys.argv[1])
with package.open("rb") as data:
    fingerprint = hashlib.file_digest(data, "sha256").hexdigest()
if fingerprint != "2bda54b37ae6ac8fe3344ce90b6b761179a6e6f41bf0f8dc651556c33b78b841":
    raise ValueError("O pacote não corresponde à revisão verificada na VM")
payload = {}
checksums = None
process = subprocess.Popen(["dpkg-deb", "--fsys-tarfile", str(package)], stdout=subprocess.PIPE)
try:
    with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
        for member in archive:
            path = member.name.removeprefix("./")
            if member.isdir():
                continue
            if not member.isfile() or path in payload:
                raise ValueError("Arquivo não regular ou duplicado no pacote")
            with archive.extractfile(member) as source:
                data = source.read()
            if path == "usr/lib/luminor-rc1-lab/payload.sha256":
                checksums = dict(reversed(row.split("  ", 1)) for row in data.decode().splitlines())
            else:
                payload[path] = hashlib.sha256(data).hexdigest()
finally:
    process.stdout.close()
    if process.wait() != 0:
        raise ValueError("dpkg-deb não concluiu a leitura")
if payload != checksums or len(payload) != 19:
    raise ValueError("Manifesto interno do pacote divergente")
if any(path.endswith((".so", ".deb", ".pcap")) or Path(path).name in ("rtpengine", "opensips")
       for path in payload):
    raise ValueError("Arquivo fora do escopo do pacote do controlador")
prerm = subprocess.check_output(["dpkg-deb", "--info", str(package), "prerm"])
subprocess.run(["sh", "-n"], input=prerm, check=True)
print(json.dumps({"status": "PASS", "out_sha256": fingerprint, "payload_members": len(payload),
                  "prerm_syntax": "PASS", "controller_only": True}, indent=2))
