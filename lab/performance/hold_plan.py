"""Dimensione a carga e a captura sem tratar limites da bancada como capacidade do SBC."""
from dataclasses import dataclass
from hashlib import file_digest
from math import ceil
import sys


CALLS = (10, 25, 50, 75, 100)  # Degraus sugeridos da série legada.
CAPS = (2, 4, 5, 8)  # Taxas do piloto fixo; o executor de patamares recebe inteiros.
WINDOWS = (30, 60, 300, 420, 600, 1800, 3600)
MAX_MEDIA_SECONDS = 4320
MIB = 1024 * 1024
GZIP_SIP_CAPTURE_MIB = 32
SIPP_SELECT_FDS = 1024
SIPP_FD_HEADROOM = 32
RYZEN_PCMA_PROFILE = "ryzen-pcma-sipp373"
RC2_LOCAL_PROFILE = "rc2-local"
RC2_PROFILES = ("rc2-routed-generator", "rc2-routed-sbc", RC2_LOCAL_PROFILE)
RYZEN_SIPP_SHA256 = "172f9e32572897911d335bb5e2d926291bd7d91230f100245a6d26f64c215a0d"


@dataclass(frozen=True)
class SafetyBudget:
    capture_mib: int = 2304
    reserve_disk_mib: int = 1024
    reserve_ram_mib: int = 64
    generator_fds: int = SIPP_SELECT_FDS

    def as_args(self):
        return self.capture_mib, self.reserve_disk_mib, self.reserve_ram_mib, self.generator_fds


DEFAULT_BUDGET = SafetyBudget()


class ResourceLimit(ValueError):
    """Uma restrição mensurável da bancada ou do executor impede este degrau."""


def media_ports(calls):
    if type(calls) is not int or calls < 1:
        raise ValueError("Quantidade de chamadas deve ser positiva")
    ports = ((20000, 20000 + max(400, 4*calls) - 1),
             (21000, 21000 + max(200, 2*calls) - 1),
             (22000, 22000 + max(200, 2*calls) - 1))
    if any(end > 65535 for _, end in ports):
        raise ResourceLimit("O patamar excede o espaço UDP do pool RTP reservado")
    return ports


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
    min_ram_kib: int
    media_ports: tuple
    watch: bool

    @property
    def scope(self):
        return hold_scope(self.window)


def hold_scope(window):
    if window >= 1800:
        return "concorrencia_sustentacao"
    if window >= 300:
        return "concorrencia_refinamento"
    return "concorrencia_exploratoria"


def hold_plan(calls, caps, window, budget=DEFAULT_BUDGET, *, profile=None, partitions=1):
    if type(caps) is not int or caps < 1 or window not in WINDOWS:
        raise ValueError("Informe CAPS positivos e uma janela suportada")
    ports = media_ports(calls)
    if caps > calls:
        raise ValueError("A coorte deve conter ao menos um segundo da taxa solicitada")
    if (min(budget.capture_mib, budget.reserve_disk_mib, budget.reserve_ram_mib) <= 0 or
            not SIPP_FD_HEADROOM < budget.generator_fds <= SIPP_SELECT_FDS):
        raise ValueError("Orçamento inválido para o gerador SIPp atual")
    if profile not in (None, RYZEN_PCMA_PROFILE, *RC2_PROFILES):
        raise ValueError("Perfil de carga desconhecido")
    ryzen = profile == RYZEN_PCMA_PROFILE
    if (type(partitions) is not int or partitions < 1 or
            (partitions > 1 and (not ryzen or caps % partitions))):
        raise ValueError("Divisão em pares exige perfil Ryzen PCMA e CAPS divisíveis")
    if partitions > 1 and calls // partitions < 2:
        raise ValueError("Cada par exige pelo menos duas chamadas para medir a taxa de oferta")
    largest_pair = ceil(calls / partitions)
    descriptors_per_call = 1 if ryzen else 2
    if descriptors_per_call*largest_pair + SIPP_FD_HEADROOM > budget.generator_fds:
        raise ResourceLimit("SIPp de um único UAC/UAS excederia os descritores seguros de select()")
    ramp = ceil(largest_pair / (caps // partitions))
    hold = window + ramp + 13
    media = hold - 3
    sipp_timeout = hold + ramp + 25
    if media > MAX_MEDIA_SECONDS:
        raise ResourceLimit("Aquecimento e duração excedem o intervalo do validador de mídia")
    # Quatro pernas de 50 pps; 16 bytes de registro PCAP por pacote.
    # RC.2 usa duas pernas de G.711 (216 bytes) e duas de G.729 (76 bytes).
    record_bytes = 146 if profile in RC2_PROFILES else 230 if ryzen else 216
    if profile == RC2_LOCAL_PROFILE:
        record_bytes += 14  # Linux loopback Ethernet.
    file_mib = ceil(4*50*calls*media*record_bytes*1.15 / MIB) + 32
    if file_mib > budget.capture_mib:
        raise ResourceLimit("Captura prevista excede o orçamento da bancada")
    scratch_mib = 0
    if profile in RC2_PROFILES:
        # Duas fixtures no gerador e duas saídas temporárias por chamada no SBC.
        streams = calls if profile in ("rc2-routed-sbc", RC2_LOCAL_PROFILE) else 1
        scratch_mib = ceil(streams * 180 * 50 * media / MIB)
    free_kib = (file_mib + scratch_mib + budget.reserve_disk_mib) * 1024
    # Reserva conservadora para engines/gerador e buffers por chamada. É uma guarda
    # de partida, não uma medição do consumo nem um limite comercial.
    min_ram_kib = (budget.reserve_ram_mib + 40 + ceil(calls/2)) * 1024
    extended = window > 60 or calls > 100 or caps > 8 or sipp_timeout > 150
    analysis = 180 if extended else 60
    generator = sipp_timeout + (160 if extended else 70)
    idle = generator + (60 if extended else 15)
    runtime = idle + analysis + 110
    return HoldPlan(window, hold, media, sipp_timeout, runtime, idle, generator, analysis,
                    file_mib, free_kib, min_ram_kib, ports, extended)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "verify-ryzen-sipp":
        with open(sys.argv[2], "rb") as binary:
            if file_digest(binary, "sha256").hexdigest() != RYZEN_SIPP_SHA256:
                raise SystemExit("FAIL_RESOURCE_LIMIT SIPp diverge do binário IPv4 PCMA qualificado")
        print("SIPp Ryzen SHA-256 OK")
        raise SystemExit(0)
    action, *arguments = sys.argv[1:]
    partitions = 1
    if action == "node-partitioned":
        action = "node"
        partitions = int(arguments.pop(0))
    calls, caps, window, *limits = arguments
    profile = limits.pop() if len(limits) == 5 else None
    budget = SafetyBudget(*map(int, limits)) if limits else DEFAULT_BUDGET
    try:
        plan = hold_plan(int(calls), int(caps), int(window), budget, profile=profile, partitions=partitions)
    except ResourceLimit as error:
        raise SystemExit(f"FAIL_RESOURCE_LIMIT {error}") from error
    sbc, uac, uas = plan.media_ports
    if action == "node":
        print(plan.runtime_s, plan.idle_s, plan.free_kib, plan.media_s, plan.min_ram_kib, sbc[1], int(plan.watch))
    elif action == "load":
        print(plan.hold_s, plan.media_s, plan.sipp_timeout_s, uac[1], uas[1])
    else:
        raise SystemExit("Ação desconhecida")
