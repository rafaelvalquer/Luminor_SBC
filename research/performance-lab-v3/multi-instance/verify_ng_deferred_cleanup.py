"""Fixture offline de reconciliação de dois diálogos NG sintéticos."""
from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from typing import Protocol

FRAME_COUNT = 20


class OwnershipError(RuntimeError):
    """A prova não demonstrou posse estável e exclusiva."""


@dataclass(frozen=True)
class Daemon:
    namespace: str
    pid: int
    start_ticks: int
    port: int
    set_id: int


@dataclass(frozen=True)
class Session:
    daemon: Daemon
    call_id: str
    generation: int
    from_tag: str
    to_tag: str
    branch: str | None
    ports: tuple[int, int]


@dataclass(frozen=True)
class Terminal:
    session: Session
    caller_bye_200: bool
    callee_bye_200: bool
    revision: int


@dataclass(frozen=True)
class Lease:
    daemon: Daemon
    revision: int
    admission_frozen: bool


class Backend(Protocol):
    def lease(self) -> Lease: ...
    def healthy(self) -> bool: ...
    def list_calls(self) -> tuple[str, ...]: ...
    def query(self, call_id: str) -> Session | None: ...
    def delete_owned(self, identity: Session, lease: Lease) -> str: ...
    def forward(self, survivor: Session, packets: tuple[tuple[bytes, ...], ...]) -> tuple[tuple[bytes, ...], ...]: ...


def frames(start: int) -> tuple[tuple[bytes, ...], ...]:
    """Duas sequências RTP PT 8 de 160 bytes, uma por direção."""
    return tuple(
        tuple(struct.pack("!BBHII", 0x80, 8, n, n * 160, ssrc) + bytes([ssrc]) * 160
              for n in range(start, start + FRAME_COUNT))
        for ssrc in (101, 102)
    )


def verify_media(backend: Backend, survivor: Session, start: int) -> None:
    expected = frames(start)
    if backend.forward(survivor, expected) != expected:
        raise OwnershipError("A mídia PCMA bidirecional da sobrevivente divergiu.")


def verify_inventory(backend: Backend, lease: Lease, target: Session, survivor: Session) -> bool:
    if backend.lease() != lease or lease.admission_frozen is not True:
        raise OwnershipError("Mudou a geração do daemon ou a admissão deixou de estar congelada.")
    listed = backend.list_calls()
    if len(set(listed)) != len(listed) or set(listed) not in (
        {survivor.call_id}, {target.call_id, survivor.call_id}
    ):
        raise OwnershipError("Inventário incompleto, duplicado ou fora do manifesto da fixture.")
    if backend.query(survivor.call_id) != survivor:
        raise OwnershipError("A identidade da sobrevivente divergiu.")
    is_listed = target.call_id in listed
    expected = target if is_listed else None
    if backend.query(target.call_id) != expected:
        raise OwnershipError("A consulta não comprovou a identidade ou a ausência do alvo.")
    if backend.lease() != lease:
        raise OwnershipError("A autorização mudou durante a consulta.")
    return is_listed


def reconcile(backend: Backend, lease: Lease, terminal: Terminal, survivor: Session, *,
              media_start: int) -> str:
    target = terminal.session
    if (target.daemon != lease.daemon or survivor.daemon != lease.daemon
            or not target.call_id or target.call_id == survivor.call_id
            or not target.from_tag or not target.to_tag or not survivor.from_tag or not survivor.to_tag
            or any(len(set(session.ports)) != 2 or any(not 0 < p < 65536 for p in session.ports)
                   for session in (target, survivor))
            or set(target.ports) & set(survivor.ports)
            or target.generation <= 0 or survivor.generation <= 0
            or terminal.revision != lease.revision
            or terminal.caller_bye_200 is not True or terminal.callee_bye_200 is not True):
        raise OwnershipError("Autorização terminal inválida ou identidade ambígua.")
    if backend.lease() != lease or lease.admission_frozen is not True or not backend.healthy():
        raise OwnershipError("O daemon da fixture não está saudável sob a autorização original.")

    existed = verify_inventory(backend, lease, target, survivor)
    verify_media(backend, survivor, media_start)
    existent_after_media = verify_inventory(backend, lease, target, survivor)
    if existed != existent_after_media:
        raise OwnershipError("O inventário mudou antes do delete.")

    if existed:
        # O backend da fixture confere posse dentro do semáforo de admissão.
        # O protocolo NG de produção não promete compare-and-delete.
        if backend.delete_owned(target, lease) != "ok":
            raise OwnershipError("O backend deixou o resultado do delete sem confirmação.")
    if verify_inventory(backend, lease, target, survivor):
        raise OwnershipError("O alvo continua presente depois do delete.")
    verify_media(backend, survivor, media_start + FRAME_COUNT)
    if verify_inventory(backend, lease, target, survivor):
        raise OwnershipError("O alvo reapareceu ao verificar a mídia.")
    return "deleted" if existed else "already_absent"


@dataclass
class MockBackend:
    token: Lease
    sessions: dict[str, Session]
    available: bool = True

    def __post_init__(self) -> None:
        self.deletes: list[Session] = []
        self.media_packets = 0

    def lease(self) -> Lease:
        return self.token

    def healthy(self) -> bool:
        return self.available

    def list_calls(self) -> tuple[str, ...]:
        return tuple(self.sessions)

    def query(self, call_id: str) -> Session | None:
        return self.sessions.get(call_id)

    def delete_owned(self, identity: Session, lease: Lease) -> str:
        if (lease.admission_frozen is not True or self.token != lease or not self.healthy()
                or self.query(identity.call_id) != identity):
            raise OwnershipError("A posse mudou antes da operação mutante.")
        self.deletes.append(identity)
        del self.sessions[identity.call_id]
        return "ok"

    def forward(self, survivor: Session, packets: tuple[tuple[bytes, ...], ...]) -> tuple[tuple[bytes, ...], ...]:
        if self.query(survivor.call_id) != survivor:
            raise OwnershipError("O relay simulado não encontrou a sessão sobrevivente.")
        self.media_packets += sum(map(len, packets))
        return packets


def mock_fixture() -> tuple[MockBackend, Lease, Terminal, Session]:
    daemon = Daemon("fixture-netns", 12, 100, 22230, 43)
    target = Session(daemon, "p2-fixture-a", 1, "from_tag", "to_tag", None, (30000, 30002))
    survivor = Session(daemon, "p2-fixture-b", 2, "from_tag", "to_tag", None, (30004, 30006))
    lease = Lease(daemon, revision=1, admission_frozen=True)
    terminal = Terminal(target, caller_bye_200=True, callee_bye_200=True, revision=lease.revision)
    backend = MockBackend(lease, {target.call_id: target, survivor.call_id: survivor})
    return backend, lease, terminal, survivor


def main() -> None:
    backend, lease, terminal, survivor = mock_fixture()
    first = reconcile(backend, lease, terminal, survivor, media_start=1)
    second = reconcile(backend, lease, terminal, survivor, media_start=1 + 2 * FRAME_COUNT)
    if [first, second] != ["deleted", "already_absent"] or backend.deletes != [terminal.session]:
        raise RuntimeError("A execução mockada não demonstrou idempotência exata.")
    print(json.dumps({"scope": "offline_mock_no_sip_no_udp", "status": "PASS",
                      "first": first, "second": second, "delete_count": len(backend.deletes),
                      "remaining_calls": backend.list_calls(),
                      "mock_pcma_frames": backend.media_packets}, indent=2))


if __name__ == "__main__":
    main()
