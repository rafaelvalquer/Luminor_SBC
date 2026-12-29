"""Planeja um ensaio de múltiplas instâncias RTPengine com orçamento fixo."""

import argparse
import json


def allocate(cpus, instances, target, first=32000, last=63999, reserve_pct=25, *, skip_ng=False):
    if len(cpus) not in (4, 8) or len(set(cpus)) != len(cpus) or min(cpus) < 0:
        raise ValueError("informe quatro ou oito CPUs lógicas distintas")
    if instances < 1 or instances > len(cpus) or len(cpus) % instances:
        raise ValueError("as instâncias devem dividir o orçamento de CPU")
    if not 1024 <= first < last <= 65535 or first % 2 or last % 2 == 0:
        raise ValueError("use uma faixa de porta par até porta ímpar")
    if target < instances or not 0 <= reserve_pct <= 100:
        raise ValueError("alvo insuficiente ou reserva fora de 0–100%")

    workers = len(cpus) // instances
    calls, remainder = divmod(target, instances)
    output = []
    for index in range(instances):
        assigned = calls + int(index < remainder)
        reserved = (assigned * reserve_pct + 99) // 100
        # Duas pernas podem reservar dois pares RTP/RTCP por chamada.
        width = 4 * (assigned + reserved)
        end = first + width - 1
        if max(first, 22250) <= min(end, 22250 + instances - 1):
            if not skip_ng:
                raise ValueError("faixa RTP sobrepõe sockets NG do ensaio")
            first = 22250 + instances + instances % 2
            end = first + width - 1
        if end > last:
            raise ValueError(f"pool RTP esgotado na instância {index + 1}")
        ng_port = 22250 + index
        set_id = 50 + index
        output.append({
            "set": set_id, "cpus": cpus[index * workers:(index + 1) * workers],
            "calls_target": assigned, "calls_reserve": reserved,
            "ng_port": ng_port, "port_min": first, "port_max": end,
            "rtpengine_flags": [f"--num-threads={workers}", f"--listen-ng=127.0.0.1:{ng_port}",
                                f"--port-min={first}", f"--port-max={end}", "--table=-1"],
            "opensips_sock": f"{set_id} == udp:127.0.0.1:{ng_port}",
        })
        first = end + 1
    return {"sbc_cpus": cpus, "opensips_cpus": cpus, "instances": output}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpus", required=True)
    parser.add_argument("--instances", required=True, type=int)
    parser.add_argument("--calls", required=True, type=int)
    parser.add_argument("--first-port", type=int, default=32000)
    parser.add_argument("--last-port", type=int, default=63999)
    parser.add_argument("--reserve-pct", type=int, default=25)
    args = parser.parse_args()
    try:
        plan = allocate([int(cpu) for cpu in args.cpus.split(",")], args.instances, args.calls,
                        args.first_port, args.last_port, args.reserve_pct)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(plan, indent=2))


if __name__ == "__main__":
    main()
