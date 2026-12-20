"""UAC e UAS simultâneos dentro do namespace, atendidos pelo proxy mTLS da bancada."""
import asyncio
from contextlib import ExitStack, suppress
import importlib.util
from pathlib import Path
import re
import secrets
import time

from hold_sip import SBC, UAC, UAS
from rc2_runner import ROOT, exchange
from rtpengine_ng import summarize_session
from secure_cohort_media import Endpoint, FRAMES, PROFILES, transmit


def sdes_fixture():
    spec = importlib.util.spec_from_file_location("valid_sdes_endpoint", ROOT / "lab/sipp/sdes-uas.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Output:
    def __init__(self, writer):
        self.sendall = writer.write


async def message(reader):
    first = await reader.readline()
    if not first:
        raise EOFError("Conexão de sinalização encerrada")
    line = first.decode("ascii").split()
    token = line[1] if line[0] == "SIP/2.0" else line[0]
    fields = {}
    while True:
        raw = await reader.readline()
        if raw == b"\r\n":
            break
        if not raw:
            raise EOFError("Cabeçalho SIP incompleto")
        key, value = raw.decode("ascii").rstrip("\r\n").split(":", 1)
        fields[key.lower()] = value.strip()
    size = int(fields.get("content-length", "0"))
    if not 0 <= size <= 16384:
        raise ValueError("Comprimento SIP inesperado")
    body = (await reader.readexactly(size)).decode("ascii")
    return token, fields, body


async def final(reader, call, method, sequence):
    while True:
        code, headers, body = await message(reader)
        if headers["call-id"] != call or headers["cseq"] != f"{sequence} {method}":
            raise ValueError("Transação SIP do chamador divergente")
        if code == "200":
            return headers, body
        if not (code.isdigit() and 100 <= int(code) < 200):
            raise ValueError("Falha no estabelecimento ou encerramento SIP")


def ng_calls(expected):
    response = exchange({"command": "list", "limit": 26})
    calls = response.get("calls", [])
    if response.get("result") != "ok" or len(calls) != expected or len(set(calls)) != expected:
        raise ValueError("Quantidade de sessões ativas NG divergente")
    return calls


def ng_pairs(callers, callees, expected_packets):
    by_relay = {ep.relay: ep for ep in [*callers, *callees]}
    if len(by_relay) != len(callers) * 2:
        raise ValueError("Portas de relay reutilizadas")
    result = {}
    covered = set()
    for call in ng_calls(len(callers)):
        reply = exchange({"command": "query", "call-id": call})
        summary = [s for s in summarize_session(reply, call)["streams"] if s["rtp"]]
        streams = {s["local_port"]: s for s in summary}
        if (reply.get("result") != "ok" or len(summary) != 2 or len(streams) != 2
                or any(s["packets"] != expected_packets for s in summary)
                or not streams.keys() <= by_relay.keys() or streams.keys() & covered):
            raise ValueError("Consulta NG divergente das portas negociadas e dos contadores por sessão")
        for port, stream in streams.items():
            protocol = "RTP/SAVP" if by_relay[port].secure else "RTP/AVP"
            if (stream["protocol"] != protocol or stream["kernelized"] or stream["last_kernel_packet"]
                    or stream["errors"] or expected_packets and stream["forwarding"] != "USERSPACE"):
                raise ValueError("Protocolo, erros ou encaminhamento NG divergentes da perna")
        endpoints = {by_relay[p].address: by_relay[p] for p in streams}
        if set(endpoints) != {UAC, UAS}:
            raise ValueError("Sessão NG sem as duas pernas SIP")
        result[call] = (endpoints[UAC], endpoints[UAS])
        covered.update(streams)
    if covered != by_relay.keys():
        raise ValueError("Coorte SDP parcialmente coberta por NG")
    return result


class Egress:
    def __init__(self, endpoints, fixture):
        self.endpoints = endpoints
        self.fixture = fixture
        self.calls = {}
        self.active = set()
        self.closed = set()
        self.all_up = asyncio.Event()
        self.all_down = asyncio.Event()
        self.error = asyncio.get_running_loop().create_future()
        self.tasks = set()

    def accept(self, reader, writer):
        task = asyncio.create_task(self.connection(reader, writer))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def connection(self, reader, writer):
        try:
            while not reader.at_eof():
                try:
                    verb, headers, body = await message(reader)
                except EOFError:
                    break
                call = headers["call-id"]
                cseq, method = headers["cseq"].split()
                if method != verb or not cseq.isdigit():
                    raise ValueError("CSeq do destino inválido")
                if verb == "INVITE" and call not in self.calls and len(self.calls) < len(self.endpoints):
                    ep = self.endpoints[len(self.calls)]
                    tag = ep.negotiate(body, self.fixture)
                    ep.dialog = call
                    self.calls[call] = (headers["from"], headers["to"] + ";tag=sdes-lab", int(cseq))
                    self.fixture.reply(Output(writer), headers, UAS, ep.sdp(tag))
                    await writer.drain()
                    continue
                origin, destination, invite_seq = self.calls[call]
                if (headers["from"], headers["to"]) != (origin, destination) or body:
                    raise ValueError("Identidade do diálogo de destino divergente")
                if verb == "ACK" and call not in self.active and int(cseq) == invite_seq:
                    self.active.add(call)
                    if len(self.active) == len(self.endpoints):
                        self.all_up.set()
                elif verb == "BYE" and call in self.active - self.closed and int(cseq) > invite_seq:
                    self.fixture.reply(Output(writer), headers, UAS)
                    await writer.drain()
                    self.closed.add(call)
                    if self.closed == self.active and self.all_up.is_set():
                        self.all_down.set()
                else:
                    raise ValueError("Transição inesperada no diálogo SIP do destino")
        except Exception as error:
            if not self.error.done():
                self.error.set_result(error)
        finally:
            writer.close()

    async def stop(self):
        for task in list(self.tasks):
            task.cancel()
        await asyncio.gather(*list(self.tasks), return_exceptions=True)


async def exercise(callers, callees, egress, fixture):
    reader, writer = await asyncio.open_connection(SBC, 5070, local_addr=(UAC, 0))
    try:
        target = f"sips:7000@{SBC}:5061"
        contact = f"<sips:caller@{UAC}:5061>"
        dialogs = []
        for ep in callers:
            call = secrets.token_hex(12) + "@" + UAC
            origin = f"<sips:caller@{UAC}>;tag={secrets.token_hex(8)}"
            ep.dialog = call
            fixture.send_request(Output(writer), UAC, origin, contact, call, "INVITE", target, f"<{target}>", 1, ep.sdp())
            await writer.drain()
            headers, answer = await final(reader, call, "INVITE", 1)
            if headers["from"] != origin or ";tag=" not in headers["to"]:
                raise ValueError("Identidade da resposta SIP de ingresso divergente")
            ep.negotiate(answer, fixture, answer=True)
            uri = re.search(r"<([^<>]+)>", headers["contact"])[1]
            dialogs.append((call, origin, headers["to"], uri))
            fixture.send_request(Output(writer), UAC, origin, contact, call, "ACK", uri, headers["to"], 1)
            await writer.drain()
        await egress.all_up.wait()
        initial = ng_pairs(callers, callees, 0)
        deliveries = {}
        start = time.time_ns()
        async with asyncio.TaskGroup() as tasks:
            for ng_id, (caller, callee) in initial.items():
                deliveries[ng_id] = (tasks.create_task(caller.receive(callee)), tasks.create_task(callee.receive(caller)))
            sender = tasks.create_task(transmit([*callers, *callees]))
        end = time.time_ns()
        if initial != ng_pairs(callers, callees, FRAMES):
            raise ValueError("Associação das pernas NG mudou durante a mídia")
        for call, origin, destination, uri in dialogs:
            fixture.send_request(Output(writer), UAC, origin, contact, call, "BYE", uri, destination, 2)
            await writer.drain()
            headers, body = await final(reader, call, "BYE", 2)
            if (headers["from"], headers["to"], body) != (origin, destination, ""):
                raise ValueError("Resposta ao BYE de ingresso divergente")
        await egress.all_down.wait()
        deadline = time.monotonic() + 2
        while True:
            try:
                ng_calls(0)
                break
            except ValueError:
                if time.monotonic() >= deadline:
                    raise
                await asyncio.sleep(.05)
        rows = {}
        for call, (caller, callee) in initial.items():
            rx1, rx2 = deliveries[call]
            rows[call] = {"uac": dict(caller.public(), recepcao=rx1.result()),
                          "uas": dict(callee.public(), recepcao=rx2.result()), "pacotes_ng_por_perna": FRAMES}
        return {"sessoes": rows, "janela_midia_ns": [start, end], "atraso_max_envio_ms": sender.result(),
                "sessoes_ng_iniciais": 0, "ng_sessoes_finais": 0}
    finally:
        writer.close()
        with suppress(OSError):
            await writer.wait_closed()


async def run_endpoints(calls, profile):
    if profile not in PROFILES or not 1 <= calls <= 25:
        raise ValueError("Coorte fora do perfil de 1 a 25 chamadas")
    fixture = sdes_fixture()
    ng_calls(0)
    base = secrets.randbelow(2**32 - 2 * calls - 1) + 1
    with ExitStack() as cleanup:
        callers, callees = ([Endpoint.open(address, i, base + side*calls + i, secure, cleanup) for i in range(calls)]
                            for side, (address, secure) in enumerate(zip((UAC, UAS), PROFILES[profile])))
        egress = Egress(callees, fixture)
        async with await asyncio.start_server(egress.accept, UAS, 5071):
            task = asyncio.create_task(exercise(callers, callees, egress, fixture))
            try:
                done, _ = await asyncio.wait((task, egress.error), timeout=35, return_when=asyncio.FIRST_COMPLETED)
                if egress.error in done:
                    raise egress.error.result()
                if task not in done:
                    raise TimeoutError("Tempo excedido no endpoint SIP ou RTP da coorte")
                return task.result()
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                await egress.stop()
