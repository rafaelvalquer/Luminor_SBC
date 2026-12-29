"""Coordinate a durable transition between two closed-on-start RC.1 revisions."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import uuid


TERMINAL = {"applied", "restored"}
BACKEND_ERRORS = (OSError, RuntimeError, ValueError, subprocess.SubprocessError)
REVISION = re.compile(r"[0-9a-f]{64}")


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_json(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".intent-", delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write((json.dumps(data, sort_keys=True) + "\n").encode())
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(temp, path)
            sync_directory(path.parent)
        finally:
            temp.unlink(missing_ok=True)


class Transition:
    """Use one lock and keep one durable record per operation.

    The backend must prove quiescence for every selected generation before
    stopping units, including recovery after a partial start or a prior open.
    """

    def __init__(self, state, backend):
        self.state = Path(state)
        self.backend = backend
        self.journal = self.state / "transitions"

    @contextmanager
    def locked(self):
        with (self.state / "transition.lock").open("a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.journal.mkdir(mode=0o700, exist_ok=True)
            sync_directory(self.state)
            yield

    def pending(self):
        pending = []
        for path in sorted(self.journal.glob("*.json")):
            data = json.loads(path.read_bytes())
            if data.get("status") not in TERMINAL:
                pending.append((path, data))
        if len(pending) > 1:
            raise RuntimeError("mais de uma transição RC.1 pendente")
        return pending[0] if pending else None

    def effect(self, path, journal, name, generation, operation):
        event = {"effect": name, "generation": generation, "confirmed": False}
        journal["events"].append(event)
        atomic_json(path, journal)
        proof = operation(generation)
        if not isinstance(proof, dict) or not proof:
            raise RuntimeError(f"efeito RC.1 sem confirmação estruturada: {name}")
        try:
            json.dumps(proof, allow_nan=False)
        except (TypeError, ValueError) as error:
            raise RuntimeError(f"confirmação RC.1 inválida: {name}") from error
        if self.backend.selected() != generation:
            raise RuntimeError(f"geração selecionada divergiu após {name}")
        event.update(confirmed=True, proof=proof)
        atomic_json(path, journal)

    def switch(self, target):
        with self.locked():
            if self.pending() is not None:
                raise RuntimeError("recupere a transição RC.1 pendente antes de outra troca")
            previous = self.backend.selected()
            self.validate_pair(previous, target)
            if previous == target:
                raise ValueError("a revisão solicitada já está selecionada")
            path = self.journal / f"{uuid.uuid4().hex}.json"
            journal = {"previous": previous, "target": target, "status": "pending", "events": []}
            atomic_json(path, journal)
            try:
                self.replace(path, journal, previous, target)
            except BACKEND_ERRORS as error:
                journal["failure"] = str(error)
                atomic_json(path, journal)
                if [e["effect"] for e in journal["events"]] == ["quiesce"]:
                    raise RuntimeError("troca interrompida antes da parada; revisão preservada") from error
                self.restore(path, journal)
                return journal
            journal["status"] = "applied"
            atomic_json(path, journal)
            return journal

    def validate_pair(self, previous, target):
        for revision in (previous, target):
            if not isinstance(revision, str) or not REVISION.fullmatch(revision):
                raise ValueError("identificador de geração RC.1 inválido")
            self.backend.validate(revision)

    def replace(self, path, journal, current, restore):
        if self.backend.selected() != current:
            raise RuntimeError("geração ativa mudou antes da parada coordenada")
        self.effect(path, journal, "quiesce", current, self.backend.quiesce)
        self.effect(path, journal, "stop", current, self.backend.stop)
        self.effect(path, journal, "select", restore, self.backend.select)
        self.effect(path, journal, "start_closed", restore, self.backend.start_closed)
        self.effect(path, journal, "open", restore, self.backend.open)

    def restore(self, path, journal):
        previous, target = journal["previous"], journal["target"]
        current = self.backend.selected()
        if current not in (previous, target):
            raise RuntimeError("ponteiro RC.1 mudou para uma geração fora da transição")
        self.replace(path, journal, current, previous)
        journal["status"] = "restored"
        atomic_json(path, journal)

    def recover(self):
        with self.locked():
            pending = self.pending()
            if pending is None:
                raise RuntimeError("nenhuma transição RC.1 pendente")
            path, journal = pending
            self.validate_pair(journal["previous"], journal["target"])
            self.restore(path, journal)
            return journal
