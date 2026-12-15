"""Defina os limites de captura, carga e vida útil dos patamares PCMA."""
from dataclasses import dataclass
from math import ceil
import sys


CALLS = (10, 25, 50, 75, 100)
CAPS = (2, 4, 5, 8)
WINDOWS = (30, 60, 300, 600, 1800, 3600)
MAX_MEDIA_SECONDS = 3660
MIB = 1024 * 1024
MAX_PCAP_MIB = 2304


@dataclass(frozen=True)
class HoldPlan:
    window: int
    hold_s: int
    media_s: int
    sipp_timeout_s: int
    runtime_s: int
    idle_s: int
    generator_deadline_s: int
    analysis_deadline_s: int
    file_mib: int
    free_kib: int

    @property
    def scope(self):
        return hold_scope(self.window)


def hold_scope(window):
    if window >= 1800:
        return "concorrencia_sustentacao"
    if window >= 300:
        return "concorrencia_refinamento"
    return "concorrencia_exploratoria"


def hold_plan(calls, caps, window):
    if calls not in CALLS or caps not in CAPS or window not in WINDOWS:
        raise ValueError("Chamadas, CAPS ou janela fora da matriz PCMA")
    ramp = ceil(calls / caps)
    hold = window + ramp + 13
    media = hold - 3
    sipp_timeout = hold + ramp + 25
    if window <= 60:
        return HoldPlan(window, hold, media, sipp_timeout, 310, 235, 220, 60, 512, 1024 * 1024)
    # Quatro pernas de 50 pps. RAW IPv4 tem 200 bytes/pacote e 16 bytes por registro PCAP.
    # A folga cobre SIP, eventual RTCP e cabeçalhos auxiliares.
    file_mib = ceil(4 * 50 * calls * media * 216 * 1.15 / MIB) + 32
    if file_mib > MAX_PCAP_MIB:
        raise ValueError("Captura prevista excede o limite da bancada entre VPSs")
    return HoldPlan(window, hold, media, sipp_timeout, sipp_timeout + 525, sipp_timeout + 320,
                    sipp_timeout + 220, 180, file_mib, (file_mib + 1024) * 1024)


if __name__ == "__main__":
    action, calls, caps, window = sys.argv[1:]
    plan = hold_plan(int(calls), int(caps), int(window))
    if action == "node":
        print(plan.runtime_s, plan.idle_s, plan.free_kib, plan.media_s)
    elif action == "load":
        print(plan.hold_s, plan.media_s, plan.sipp_timeout_s)
    else:
        raise SystemExit("Ação desconhecida")
