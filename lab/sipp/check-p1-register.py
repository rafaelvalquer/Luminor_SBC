"""Local test registrar for the P1 UDP registration and renewal scenario."""

import argparse
import hashlib
import hmac
import os
import re
import secrets
import socket
import time


def md5(text):
    return hashlib.md5(text.encode("ascii"), usedforsecurity=False).hexdigest()


def authorize(header, uri, nonce, password):
    if not header.startswith("Digest "):
        return False
    fields = {name.lower(): quoted or plain for name, quoted, plain in
              re.findall(r'(\w+)\s*=\s*(?:"([^"]*)"|([^, ]+))', header[7:])}
    if any(fields.get(key) != value for key, value in {
        "realm": "registrar.lab", "nonce": nonce, "username": "pbx", "uri": uri,
    }.items()):
        return False
    expected = md5(f"{md5(f'pbx:registrar.lab:{password}')}:{nonce}:{md5(f'REGISTER:{uri}')}")
    return hmac.compare_digest(fields.get("response", ""), expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-rejection", action="store_true")
    args = parser.parse_args()
    secret = os.environ["LUMINOR_REGISTER_TEST_PASSWORD"]
    nonce = secrets.token_hex(16)
    accepted = {}
    challenged = False
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as peer:
        peer.bind(("192.168.56.30", 5060))
        print("READY", flush=True)
        deadline = time.monotonic() + (20 if args.expect_rejection else 75)
        while time.monotonic() < deadline:
            peer.settimeout(max(0.1, deadline - time.monotonic()))
            packet, address = peer.recvfrom(8192)
            lines = packet.decode("ascii").split("\r\n")
            method, uri, version = lines[0].split()
            if address != ("192.168.56.20", 5060) or method != "REGISTER" or version != "SIP/2.0":
                raise RuntimeError("unexpected SIP request")
            headers = {name.lower(): value.strip() for name, sep, value in
                       (line.partition(":") for line in lines[1:] if line) if sep}
            auth = headers.get("authorization", "")
            if not auth:
                status = "401 Unauthorized"
                extra = f'WWW-Authenticate: Digest realm="registrar.lab", nonce="{nonce}", algorithm=MD5\r\n'
                challenged = True
            elif authorize(auth, uri, nonce, secret):
                if args.expect_rejection or not challenged:
                    raise RuntimeError("unexpected authenticated registration")
                status = "200 OK"
                contact = headers["contact"].split(";expires=", 1)[0]
                extra = f"Contact: {contact};expires=60\r\nExpires: 60\r\n"
                accepted.setdefault((headers["call-id"], headers["cseq"]), time.monotonic())
            else:
                if not args.expect_rejection or not challenged:
                    raise RuntimeError("registration sent invalid authentication")
                status, extra = "403 Forbidden", ""
            to = headers["to"]
            if ";tag=" not in to:
                to += ";tag=registrar-lab"
            reply = (f"SIP/2.0 {status}\r\nVia: {headers['via']}\r\nFrom: {headers['from']}\r\nTo: {to}\r\n"
                     f"Call-ID: {headers['call-id']}\r\nCSeq: {headers['cseq']}\r\n" + extra + "Content-Length: 0\r\n\r\n")
            peer.sendto(reply.encode("ascii"), address)
            print(f"REGISTER CSeq={headers['cseq']} -> {status}", flush=True)
            if status.startswith("403"):
                print("PASS: incorrect Digest rejected")
                return
            if len(accepted) == 2:
                first, second = accepted.values()
                if not 0 < second - first < 60:
                    raise RuntimeError("renewal failed to precede expiration")
                print(f"PASS: authenticated registration and renewal after {second - first:.2f}s")
                return
    raise RuntimeError("registration did not reach the expected state")


if __name__ == "__main__":
    main()
