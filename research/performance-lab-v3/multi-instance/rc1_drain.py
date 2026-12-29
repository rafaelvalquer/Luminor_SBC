"""Read the signaling and media drain state of the isolated lifecycle fixture."""
import sys

from bridge_daemon_failure import b2b_inventory, inventory_keys
from bridge_lifecycle import LAB

import ng


class ActiveDialogs(RuntimeError):
    """At least one signaling or media inventory still reports activity."""


def sip_counts(server):
    if str(LAB) not in sys.path:
        sys.path.append(str(LAB))
    from opensips_statistics import sample_statistics

    entities, tuples = inventory_keys(b2b_inventory(server))
    tm = sample_statistics(server.parent, {"tm:inuse_transactions"})
    return {"entities": len(entities), "tuples": len(tuples), "transactions": tm["tm:inuse_transactions"]}


def drain_snapshot(server, ports):
    """Bracket NG with SIP inventories. Admission must be closed by the caller."""
    if not ports or len(set(ports)) != len(ports) or any(
        type(port) is not int or not 1 <= port <= 65535 for port in ports
    ):
        raise ValueError("informe todas as portas NG, sem duplicatas")
    before = sip_counts(server)
    media = {}
    for port in ports:
        listed = ng.list_calls(port=port, limit=64)
        stats = ng.statistics(port=port)
        current = stats.get("currentstatistics") if isinstance(stats, dict) else None
        total = current.get("sessionstotal") if isinstance(current, dict) else None
        if type(total) is not int or total < 0:
            raise ValueError(f"NG {port} retornou contador de sessões inválido")
        media[str(port)] = {"listed": listed["count"], "sessions": total,
                            "truncated": listed["limit_reached"] or listed["count"] >= 64}
    return {"sip_before": before, "media": media, "sip_after": sip_counts(server)}


def require_drained(snapshot):
    """Fail closed when either SIP sample or any media endpoint is busy."""
    for side in ("sip_before", "sip_after"):
        if any(snapshot[side].values()):
            raise ActiveDialogs("OpenSIPS ainda contém entidades, tuplas ou transações")
    for port, state in snapshot["media"].items():
        if any(state.values()):
            raise ActiveDialogs(f"NG {port} ainda contém sessões ou a lista foi truncada")
