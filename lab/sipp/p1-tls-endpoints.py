"""Terminate TLS for SIPp's two TCP sockets in an isolated P1 namespace."""

import argparse
import asyncio
from contextlib import AsyncExitStack
from pathlib import Path
import ssl


async def copy(source, destination):
    while data := await source.read(65536):
        destination.write(data)
        await destination.drain()


async def forward(reader, writer, host, port, **options):
    remote = None
    try:
        incoming, remote = await asyncio.open_connection(host, port, **options)
        tls = writer.get_extra_info("ssl_object") or remote.get_extra_info("ssl_object")
        print(f"TLS {tls.version()} {writer.get_extra_info('peername')} -> {host}:{port}", flush=True)
        tasks = [asyncio.create_task(copy(reader, remote)), asyncio.create_task(copy(incoming, writer))]
        _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    except (OSError, ssl.SSLError) as exc:
        print(f"Connection failed: {exc}", flush=True)
    finally:
        if remote:
            remote.close()
        writer.close()


async def run(directory, untrusted_egress, egress_addresses, listen_caller, forward_source):
    client = ssl.create_default_context(cafile=str(directory / "ca.pem"))
    client.load_cert_chain(directory / "uac.pem", directory / "uac-key.pem")
    def server_context(name):
        server = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH, cafile=str(directory / "ca.pem"))
        server.verify_mode = ssl.CERT_REQUIRED
        server.load_cert_chain(directory / f"{name}.pem", directory / f"{name}-key.pem")
        return server

    async def ingress(reader, writer):
        await forward(reader, writer, "192.168.56.20", 5061, ssl=client,
                      server_hostname="sbc", local_addr=("192.168.56.10", 0))

    async with AsyncExitStack() as stack:
        await stack.enter_async_context(await asyncio.start_server(ingress, "192.168.56.20", 5070))
        server = server_context("untrusted" if untrusted_egress else "uas")
        listeners = [(address, server) for address in egress_addresses]
        if listen_caller:
            listeners.append(("192.168.56.10", server_context("uac")))
        for address, context in listeners:
            async def egress(reader, writer, destination=address):
                await forward(reader, writer, destination, 5071,
                              local_addr=(forward_source, 0) if forward_source else None)

            await stack.enter_async_context(await asyncio.start_server(egress, address, 5061, ssl=context))
        print("READY", flush=True)
        await asyncio.Future()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("certificates", type=Path)
    parser.add_argument("--untrusted-egress", action="store_true")
    parser.add_argument("--listen-caller", action="store_true")
    parser.add_argument("--egress", nargs="+", default=["192.168.56.30"])
    parser.add_argument("--egress-forward-source", choices=["192.168.56.20"])
    args = parser.parse_args()
    asyncio.run(run(args.certificates, args.untrusted_egress, args.egress, args.listen_caller,
                    args.egress_forward_source))
