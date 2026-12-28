"""Extract the stable trace identity from legacy and current HEP frames."""
from ipaddress import IPv4Address
import re


IDENTITY = re.compile(rb"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}:[a-f0-9]{32}:[a-f0-9]{64}")


def canonical_identity(correlation, frame_size):
    node, boot, trace, *context = correlation.split(b":")
    identity = b":".join((node, boot, trace))
    assert IDENTITY.fullmatch(identity), "invalid logical correlation"
    assert 6 <= frame_size - (len(correlation) - len(identity)) <= 32768
    if context:
        if context[0] == b"b2":
            _, endpoints = context
            fields = endpoints.split(b",")
            assert 1 <= len(fields) <= 64 and len(set(fields)) == len(fields)
            for field in fields:
                assert field[:1] in {b"u", b"t", b"s"}
                address, port = field[1:].split(b"/")
                assert re.fullmatch(rb"[1-9][0-9]{3,4}", port) and 1024 <= int(port) <= 65535
                ip = IPv4Address(address.decode("ascii"))
                assert not (ip.is_unspecified or ip.is_multicast)
        else:
            version, address, mask = context
            assert version == b"b1" and mask in {b"1", b"2", b"3", b"4", b"5", b"6", b"7"}
            ip = IPv4Address(address.decode("ascii"))
            assert not (ip.is_unspecified or ip.is_multicast)
    return identity.decode("ascii")
