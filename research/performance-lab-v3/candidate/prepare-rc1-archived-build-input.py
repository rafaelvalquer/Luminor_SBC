"""Aplica os oito finais LF da build RC.1 a uma árvore exportada e descartável."""
import argparse
from hashlib import sha256
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_tree", type=Path)
    parser.add_argument("release_evidence", type=Path)
    args = parser.parse_args()
    root = args.source_tree.resolve(strict=True)
    paths = json.loads(args.release_evidence.read_bytes())["normalize_source_lf"]
    if len(paths) != 8:
        raise ValueError("A prova de release não identifica os oito arquivos esperados")
    edits = {}
    for name, row in paths.items():
        path = (root / name).resolve(strict=True)
        if not path.is_relative_to(root) or row["required_eol"] != "LF" or (root / name).is_symlink():
            raise ValueError(f"Caminho fora da árvore de build: {name}")
        original = path.read_bytes()
        normalized = original.replace(b"\r\n", b"\n")
        if sha256(normalized).hexdigest() != row["build_sha256"]:
            raise ValueError(f"Arquivo divergente da source RC.1: {name}")
        if normalized != original:
            edits[path] = normalized
    for path, content in edits.items():
        path.write_bytes(content)
    print(f"{len(edits)} de oito arquivos precisaram de normalização LF")


if __name__ == "__main__":
    main()
