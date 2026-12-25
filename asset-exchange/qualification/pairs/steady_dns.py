"""Name resolution on a home connection that loses requests: ask two public resolvers when the system one
does not answer, and remember what worked.

Safe for HTTPS only: whatever address is used, the server still has to prove its name with its certificate."""
from __future__ import annotations

import os
import socket
import threading
import time

# Read by the C library at the first lookup: one second per question, not five.
os.environ.setdefault("RES_OPTIONS", "timeout:1 attempts:1")
RESOLVERS = ("1.1.1.1", "9.9.9.9")
KEEP = 6 * 3600  # seconds an address may still be used when the resolver does not answer
_system, _known, _lock = socket.getaddrinfo, {}, threading.Lock()


def _name(raw: bytes, at: int) -> int:
    """Position after a name of a DNS message."""
    while raw[at]:
        if raw[at] >= 0xC0:
            return at + 2
        at += 1 + raw[at]
    return at + 1


def addresses(raw: bytes, number: bytes) -> list[str]:
    """IPv4 addresses of a DNS answer (RFC 1035); empty when it is not a good answer to this question."""
    if len(raw) < 12 or raw[:2] != number or not raw[2] & 0x80 or raw[3] & 0x0F:
        return []
    at, out = 12, []
    try:
        for _ in range(int.from_bytes(raw[4:6], "big")):
            at = _name(raw, at) + 4
        for _ in range(int.from_bytes(raw[6:8], "big")):
            at = _name(raw, at)
            kind, size = raw[at:at + 2], int.from_bytes(raw[at + 8:at + 10], "big")
            at += 10
            if kind == b"\0\1" and size == 4 and len(raw) >= at + 4:
                out.append(socket.inet_ntoa(raw[at:at + 4]))
            at += size
    except IndexError:
        return []
    return out


def ask(host: str) -> list[str]:
    number = os.urandom(2)
    labels = host.encode("idna").rstrip(b".").split(b".")
    question = number + b"\1\0\0\1" + bytes(6) + b"".join(bytes([len(x)]) + x for x in labels) + b"\0\0\1\0\1"
    for server in RESOLVERS:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(1.5)
            try:
                s.connect((server, 53))
                s.send(question)
                found = addresses(s.recv(4096), number)
            except OSError:
                continue
            if found:
                return found
    return []


def resolve(host, port, *args, tries=4, pause=0.25, **options):
    key = (host, port, args, tuple(sorted(options.items())))
    error = None
    for n in range(tries):
        try:
            found = _system(host, port, *args, **options)
        except socket.gaierror as failure:
            error = failure
            with _lock:
                at, old = _known.get(key, (0, None))
            if old and time.time() - at < KEEP:
                return old
            if failure.errno != socket.EAI_AGAIN:  # "this name does not exist" is an answer
                raise
            found = [x for ip in ask(host) for x in _system(ip, port, *args, **options)]
            if not found:
                time.sleep(pause * (n + 1))
                continue
            with _lock:
                _known[key] = (time.time(), found)
            return found
        else:
            with _lock:
                _known[key] = (time.time(), found)
            return found
    raise error


def install() -> None:
    socket.getaddrinfo = resolve
