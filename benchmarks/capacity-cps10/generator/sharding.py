"""Planejamento de shards SIPp para a campanha CAPS 10.

Cada processo SIPp usa `select()` com FD_SETSIZE=1024 e aborta perto de 1014
chamadas simultâneas. Para patamares acima disso o gerador é dividido em
shards com IPs e trunks dedicados; o CAPS total é mantido por fase entre os
shards.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

DEFAULT_MAX_CALLS_PER_SHARD = 800
MAX_SHARDS = 40
UAC_BASE_IP = "192.168.56.10"
UAS_BASE_IP = "192.168.56.30"
UAC_SHARD_BASE = 100
UAS_SHARD_BASE = 150
BASE_CALLED_NUMBER = 7000


@dataclass(frozen=True)
class Shard:
    index: int
    uac_ip: str
    uas_ip: str
    called_number: str

    def label(self, role: str, count: int) -> str:
        return role if count == 1 else f"{role}_{self.index}"

    def xml_key(self, role: str, count: int) -> str:
        return role if count == 1 else f"{role}_{self.index}"


def plan_shards(calls: int, shards: int | None = None,
                max_calls_per_shard: int = DEFAULT_MAX_CALLS_PER_SHARD) -> list[Shard]:
    if calls < 1:
        raise ValueError("calls deve ser positivo")
    if shards is None:
        count = max(1, math.ceil(calls / max_calls_per_shard))
    else:
        count = shards
    if not 1 <= count <= MAX_SHARDS:
        raise ValueError(f"shards fora do intervalo 1..{MAX_SHARDS}: {count}")
    result = []
    for index in range(count):
        if index == 0:
            uac_ip, uas_ip = UAC_BASE_IP, UAS_BASE_IP
        else:
            uac_ip = f"192.168.56.{UAC_SHARD_BASE + index}"
            uas_ip = f"192.168.56.{UAS_SHARD_BASE + index}"
        result.append(Shard(index, uac_ip, uas_ip, str(BASE_CALLED_NUMBER + index)))
    return result


def distribute_calls(total_calls: int, shard_count: int) -> list[int]:
    if shard_count < 1:
        raise ValueError("shard_count deve ser positivo")
    base, remainder = divmod(total_calls, shard_count)
    return [base + (1 if index < remainder else 0) for index in range(shard_count)]


def rate_parameters(caps: float, shard_count: int) -> dict:
    """Período por shard e defasagem entre shards para somar exatamente `caps`."""
    if caps <= 0:
        raise ValueError("caps deve ser positivo")
    period_s = shard_count / caps
    offset_step_s = 1.0 / caps
    rp_ms = max(1, int(round(period_s * 1000.0)))
    effective_caps = 1000.0 * shard_count / rp_ms
    return {
        "period_s": round(period_s, 6),
        "offset_step_s": round(offset_step_s, 6),
        "rp_ms": rp_ms,
        "stagger_last_s": round((shard_count - 1) * offset_step_s, 6),
        "nominal_caps": round(effective_caps, 6),
    }
