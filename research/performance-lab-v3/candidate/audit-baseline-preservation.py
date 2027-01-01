"""Confere cada arquivo do baseline congelado e o escopo dos commits de pesquisa."""
from hashlib import sha1, sha256
import json
from pathlib import Path
import subprocess
import sys

baseline = "55daf2c190dffe94be1d90b7129c36ad043c922e"
tree = "270ceba667632e7a2862e0220c2cc212c03eb2ac"
start = "86d0320a"
research, original = map(Path, sys.argv[1:3])


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args])


def entries(repo, revision):
    result = {}
    for record in git(repo, "ls-tree", "-rz", "--full-tree", revision).split(b"\0"):
        if record:
            metadata, path = record.split(b"\t", 1)
            result[path] = metadata.split()
    return result


def verify_blobs(repo, files):
    all_sha256 = sha256()
    with subprocess.Popen(["git", "-C", str(repo), "cat-file", "--batch"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        try:
            for path, (mode, kind, oid) in sorted(files.items()):
                process.stdin.write(oid + b"\n")
                process.stdin.flush()
                response = process.stdout.readline().split()
                if len(response) != 3 or response[:2] != [oid, kind] or kind != b"blob":
                    raise ValueError("Objeto do manifesto Git divergente")
                size = int(response[2])
                data = process.stdout.read(size)
                if len(data) != size or process.stdout.read(1) != b"\n":
                    raise ValueError("Dados de blob incompletos")
                header = b"blob " + str(size).encode() + b"\0"
                if sha1(header + data).hexdigest().encode() != oid:
                    raise ValueError("Hash de objeto Git divergente")
                all_sha256.update(path + b"\0" + mode + b"\0" + sha256(data).digest())
        finally:
            process.stdin.close()
        if process.wait() != 0:
            raise ValueError("Git não concluiu a leitura")
    return all_sha256.hexdigest()


frozen = entries(original, baseline)
if len(frozen) != 710 or frozen != entries(research, baseline):
    raise ValueError("A árvore congelada difere entre os repositórios")
for repo in (research, original):
    if git(repo, "rev-parse", baseline + "^{tree}").decode().strip() != tree:
        raise ValueError("Identidade da árvore divergente")
checksums = [verify_blobs(repo, frozen) for repo in (research, original)]
if checksums[0] != checksums[1]:
    raise ValueError("Os bytes do baseline diferem entre os repositórios")
head = entries(research, "HEAD")
different = [path.decode("utf8") for path, entry in frozen.items() if head.get(path) != entry]
missing = [path for path in frozen if path not in head]
changed_mode = [path for path, entry in frozen.items() if path in head and entry[:2] != head[path][:2]]
paths = set(line for line in git(research, "log", "--format=", "--name-only", start + "..HEAD").splitlines() if line)
outside = [path.decode("utf8") for path in paths
           if not path.startswith(b"research/") and path != b"docs/SBC_PERF_RESEARCH.md"]
if missing or changed_mode or outside:
    raise ValueError("Foi encontrada divergência de proteção a revisar")
print(json.dumps({
    "status": "PASS",
    "baseline_commit": baseline,
    "baseline_tree": tree,
    "original_files_per_repository": len(frozen),
    "baseline_content_manifest_sha256": checksums[0],
    "research_revision": git(research, "rev-parse", "HEAD").decode().strip(),
    "preexisting_experimental_blob_differences": sorted(different),
    "scope_start_exclusive": git(research, "rev-parse", start).decode().strip(),
    "research_commits_checked": int(git(research, "rev-list", "--count", start + "..HEAD")),
    "unique_files_covered_by_commit_scope": len(paths),
    "out_of_research_scope_paths": outside,
    "original_workspace_writes": False,
}, indent=2, ensure_ascii=False))
