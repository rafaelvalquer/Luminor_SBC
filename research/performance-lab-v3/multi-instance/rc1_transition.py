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


TERMINAL = {"applied", "restored", "rejected"}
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

    def deployment_path(self, deployment_id):
        if type(deployment_id) is not int or not 0 < deployment_id < 2**63:
            raise ValueError("identificador de deployment RC.1 inválido")
        return self.journal / f"deployment-{deployment_id}.json"

    def switch(self, target, *, deployment_id=None, expected_generation=None):
        with self.locked():
            if self.pending() is not None:
                raise RuntimeError("recupere a transição RC.1 pendente antes de outra troca")
            previous = self.backend.selected()
            if deployment_id is not None:
                path = self.deployment_path(deployment_id)
                if path.exists():
                    raise RuntimeError("deployment RC.1 já registrado; consulte seu recibo")
                if expected_generation != previous:
                    raise RuntimeError("a geração anterior não corresponde à autorização")
            else:
                if expected_generation is not None:
                    raise ValueError("geração esperada exige o identificador de deployment")
                path = self.journal / f"{uuid.uuid4().hex}.json"
            self.validate_pair(previous, target)
            if previous == target:
                raise ValueError("a revisão solicitada já está selecionada")
            journal = {"previous": previous, "target": target, "status": "pending", "events": []}
            if deployment_id is not None:
                journal["deployment_id"] = deployment_id
            rejection = self.backend.preflight(previous, target)
            if rejection is not None:
                journal.update(status="rejected", preflight=rejection)
                atomic_json(path, journal)
                return journal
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

    def recover(self, *, deployment_id=None, expected_pair=None):
        with self.locked():
            bound_path = self.deployment_path(deployment_id) if deployment_id is not None else None
            pending = self.pending()
            if pending is None:
                raise RuntimeError("nenhuma transição RC.1 pendente")
            path, journal = pending
            if journal.get("deployment_id") != deployment_id or bound_path is not None and path != bound_path:
                raise RuntimeError("a retomada exige o deployment vinculado ao diário")
            if expected_pair is not None and expected_pair != (journal["previous"], journal["target"]):
                raise RuntimeError("gerações do diário divergem da autorização da retomada")
            self.validate_pair(journal["previous"], journal["target"])
            self.restore(path, journal)
            return journal

    def receipt(self, deployment_id, *, verify=None):
        with self.locked():
            journal = json.loads(self.deployment_path(deployment_id).read_bytes())
            if journal.get("deployment_id") != deployment_id:
                raise RuntimeError("identidade de deployment divergente no recibo")
            if verify is not None:
                verify(journal)
            return journal
