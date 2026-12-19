#!/usr/bin/env python3
"""HTLC signer whose keys never leave a Ledger application running in the Speculos emulator.

The application is Ledger's own "Bitcoin legacy" firmware application, built from source, one per coin. This module
is the gateway between the swap engine and the device:

  1. external_signer.sign() applies the usual policy and computes the digest itself;
  2. the device receives the funding transaction (so that it knows the real amount), the script and the outputs;
  3. a robot plays the user: it presses "accept" only after it has read the exact amount, destination and fee on the
     emulated screen, and rejects otherwise;
  4. the signature of the device is verified against the digest of step 1 before it is used.

NOT a physical device: no secure element, no real screen, no human. The application shows the payment but not the
contract (role, lock height, secret hash): that part rests on the gateway. Loopback HTTP only, emulator test seed only.
"""
from __future__ import annotations

import json
import re
import struct
import threading
import time
import urllib.request

import external_signer
import taproot
from lab_nodes import COIN, Fail, require
from legs import compact, dsha, serialize_outputs

H = 0x80000000
# path: usual purpose and coin type of the application. mode: P2 of the first HASH INPUT START (0 legacy,
# 2 segwit, 3 Bitcoin Cash). The applications use Mainnet prefixes, except the Bitcoin testnet one.
APPS = {
    "bitcoin": dict(path=(84 | H, 1 | H, H, 0), mode=2, p2pkh=111, p2sh=196, hrp="tb", hashtype=1),
    "litecoin": dict(path=(84 | H, 2 | H, H, 0), mode=2, p2pkh=48, p2sh=50, hrp="ltc", hashtype=1),
    "dogecoin": dict(path=(44 | H, 3 | H, H, 0), mode=0, p2pkh=30, p2sh=22, hrp=None, hashtype=1),
    "bitcoin-cash": dict(path=(44 | H, 145 | H, H, 0), mode=3, p2pkh=0, p2sh=5, hrp="bitcoincash", hashtype=0x41),
}
B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
B32 = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


class Rejected(Fail):
    """The user refused on the device."""


def base58check(payload: bytes) -> str:
    raw = payload + dsha(payload)[:4]
    n, text = int.from_bytes(raw, "big"), ""
    while n:
        n, r = divmod(n, 58)
        text = B58[r] + text
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + text


def to5(data: bytes) -> list[int]:
    bits = "".join(f"{b:08b}" for b in data)
    bits += "0" * (-len(bits) % 5)
    return [int(bits[i:i + 5], 2) for i in range(0, len(bits), 5)]


def checksum(values: list[int], size: int, generators, shift: int) -> list[int]:
    check, mask = 1, (1 << shift) - 1
    for v in values + [0] * size:
        top = check >> shift
        check = (check & mask) << 5 ^ v
        for i, g in enumerate(generators):
            check ^= g if top >> i & 1 else 0
    check ^= 1
    return [check >> 5 * (size - 1 - i) & 31 for i in range(size)]


def shown_address(chain: str, spk: bytes) -> str:
    """The address the application must display for this output."""
    app = APPS[chain]
    p2pkh = spk[:3] == b"\x76\xa9\x14" and spk[-2:] == b"\x88\xac" and len(spk) == 25
    p2sh = spk[:2] == b"\xa9\x14" and spk[-1:] == b"\x87" and len(spk) == 23
    if p2pkh or p2sh:
        h = spk[3:23] if p2pkh else spk[2:22]
        if chain != "bitcoin-cash":
            return base58check(bytes([app["p2pkh" if p2pkh else "p2sh"]]) + h)
        data = to5(bytes([0 if p2pkh else 8]) + h)
        values = [ord(c) & 31 for c in app["hrp"]] + [0] + data
        data += checksum(values, 8, (0x98F2BC8E61, 0x79B76D99E2, 0xF33E5FB3C4, 0xAE2EABE2A8, 0x1E4F43E470), 35)
        return "".join(B32[d] for d in data)
    require(app["hrp"] and spk[0] == 0 and spk[1] in (20, 32) and len(spk) == spk[1] + 2, "output type not supported")
    hrp, data = app["hrp"], [0] + to5(spk[2:])
    values = [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp] + data
    data += checksum(values, 6, (0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3), 25)
    return hrp + "1" + "".join(B32[d] for d in data)


def coins(atomic: int) -> str:
    whole, part = divmod(atomic, COIN)
    return f"{whole}.{part:08d}".rstrip("0").rstrip(".")


def verify(public: bytes, digest: bytes, der: bytes) -> tuple[int, int]:
    """ECDSA check of the device's answer, in pure Python; returns (r, s)."""
    require(der[0] == 0x30 and der[1] == len(der) - 2 and der[2] == 2, "device: malformed signature")
    n = der[3]
    require(der[4 + n] == 2 and len(der) == 6 + n + der[5 + n], "device: malformed signature")
    r, s = int.from_bytes(der[4:4 + n], "big"), int.from_bytes(der[6 + n:], "big")
    require(0 < r < taproot.N and 0 < s < taproot.N, "device: signature out of range")
    x, y = taproot.lift_x(public[1:])
    point = (x, y if y & 1 == public[0] & 1 else taproot.P - y)
    w = pow(s, -1, taproot.N)
    z = int.from_bytes(digest, "big")
    got = taproot._add(taproot._mul(taproot.G, z * w % taproot.N), taproot._mul(point, r * w % taproot.N))
    require(got is not None and got[0] % taproot.N == r, "device: signature does not match the agreed spend")
    return r, s


def der(r: int, s: int) -> bytes:
    s = min(s, taproot.N - s)  # low S, required by relay policy
    parts = b""
    for v in (r, s):
        raw = v.to_bytes((v.bit_length() + 8) // 8, "big")
        parts += b"\x02" + bytes([len(raw)]) + raw
    return b"\x30" + bytes([len(parts)]) + parts


class Speculos:
    def __init__(self, port: int):
        self.api = f"http://127.0.0.1:{port}"

    def http(self, path: str, body: dict | None = None, timeout=10) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.api + path, data=data, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            raw = reply.read()
        return json.loads(raw) if raw.strip() else {}

    def apdu(self, ins: int, p1: int, p2: int, data: bytes) -> bytes:
        require(len(data) <= 255, "APDU too long")
        reply = bytes.fromhex(self.http("/apdu", {"data": (bytes([0xE0, ins, p1, p2, len(data)]) + data).hex()},
                                        timeout=120)["data"])
        status = reply[-2:].hex()
        if status == "6985":
            raise Rejected("refused on the device")
        require(status == "9000", f"device: instruction {ins:02x} answered {status}")
        return reply[:-2]

    def screen(self) -> str:
        events = self.http("/events?currentscreenonly=true").get("events", [])
        return " ".join(e["text"] for e in events if e.get("text")).strip()

    def press(self, button: str) -> None:
        self.http(f"/button/{button}", {"action": "press-and-release"})


class DeviceSigner:
    """Same interface as signer_service.SignerClient; `fetch(txid)` returns a raw funding transaction."""

    def __init__(self, chain: str, device: Speculos, index: int, allowed: set[str], max_fee: int, fetch):
        self.chain, self.app, self.device = chain, APPS[chain], device
        path = (*self.app["path"], index)
        self.path = bytes([len(path)]) + b"".join(struct.pack(">I", p) for p in path)
        self.allowed, self.max_fee, self.fetch = allowed, max_fee, fetch
        raw = device.apdu(0x40, 0, 0, self.path)
        require(raw[0] == 65 and raw[1] == 4, "device: unexpected public key")
        self.public = bytes([2 + (raw[65] & 1)]) + raw[2:34]
        self.user_rejects, self.reviews, self.expected_outputs = False, [], None

    # --- same call as the other signers -------------------------------------------------------------------
    def sign_spend(self, **request) -> bytes:
        self.pending = request
        req = request | {"script": request["script"].hex(), "outputs": [[v, s.hex()] for v, s in request["outputs"]]}
        reply = external_signer.sign(req, self, self.allowed, self.max_fee)
        if "sig" not in reply:
            raise Fail(f"gateway refused: {reply['refused']}")
        return bytes.fromhex(reply["sig"])

    def sign(self, digest: bytes) -> bytes:
        """Called by the policy once it has accepted the spend."""
        raw = self._device_signature(**self.pending)
        r, s = verify(self.public, digest, b"\x30" + raw[1:-1])  # the first byte also carries a parity bit
        return der(r, s) + raw[-1:]

    # --- device protocol --------------------------------------------------------------------------------------
    def _trusted_input(self, point: dict) -> bytes:
        """The device hashes the whole funding transaction, so nobody can lie to it about the amount."""
        version, inputs, outputs, locktime = parse(self.fetch(point["txid"]))
        send = lambda p1, data: self.device.apdu(0x42, p1, 0, data)  # noqa: E731
        send(0, struct.pack(">I", point["vout"]) + version + compact(len(inputs)))
        for previous, script, sequence in inputs:
            send(0x80, previous + compact(len(script)))
            send(0x80, script + sequence)
        send(0x80, compact(len(outputs)))
        for amount, script in outputs:
            send(0x80, amount + compact(len(script)))
            send(0x80, script)
        return send(0x80, locktime)

    def _start(self, p2: int, version: bytes, trusted: bytes, script: bytes, sequence: bytes) -> None:
        self.device.apdu(0x44, 0, p2, version + b"\x01")
        self.device.apdu(0x44, 0x80, 0, b"\x01" + bytes([len(trusted)]) + trusted + compact(len(script)))
        self.device.apdu(0x44, 0x80, 0, script + sequence)

    def _device_signature(self, *, sighash, script, amount, inputs, outputs, locktime, **_) -> bytes:
        (point,), mode = inputs, self.app["mode"]
        version = struct.pack("<I", 1 if sighash == "legacy" else 2)
        sequence, trusted = struct.pack("<I", point["sequence"]), self._trusted_input(point)
        self._start(mode, version, trusted, b"" if mode else script, sequence)
        self._review(compact(len(outputs)) + serialize_outputs(outputs), self.expected_outputs or outputs, amount)
        if mode:  # the amounts are fixed now: second pass with the script being signed
            self._start(0x80, version, trusted, script, sequence)
        return self.device.apdu(0x48, 0, 0, self.path + b"\x00" + struct.pack(">I", locktime)
                                + bytes([self.app["hashtype"]]))

    def _review(self, data: bytes, outputs, amount: int) -> None:
        """Robot user. `outputs` is what the user expects to pay, not what the host sent."""
        result: dict = {}

        def finalize():
            try:
                self.device.apdu(0x4A, 0x80, 0, data)
                result["ok"] = True
            except Exception as error:  # handed over to the caller's thread
                result["error"] = error
        wanted = [coins(v) for v, _ in outputs] + [coins(amount - sum(v for v, _ in outputs))]
        addresses = [shown_address(self.chain, spk) for _, spk in outputs]
        thread, seen, last, deadline = threading.Thread(target=finalize, daemon=True), [], "", time.monotonic() + 60
        thread.start()
        reason = None
        while thread.is_alive():
            require(time.monotonic() < deadline, f"device: no decision after {seen[-6:]}")
            time.sleep(0.25)
            text = self.device.screen()
            if not text or text == last:
                continue
            last = text
            seen.append(text)
            joined = re.sub(r"[^A-Za-z0-9.]", "", re.sub(r"\(\d+/\d+\)|Address|Amount|Fees?", "", " ".join(seen)))
            decide = re.match(r"(?i)\W*(accept|approve|confirm|reject|cancel)", text)
            if not decide:
                self.device.press("right")
                continue
            accept = decide[1].lower() in ("accept", "approve", "confirm")
            # Amount and address are checked before the output is accepted, the fee before the whole payment is.
            last_step = "send" in text.lower()
            missing = [a for a in addresses if a not in joined] + [w for w in wanted[:-1] if w not in joined]
            if last_step and wanted[-1] not in joined:
                missing.append(f"fee {wanted[-1]}")
            if self.user_rejects or missing:
                reason = reason or (f"screen does not show {missing}" if missing else "user rejects")
                self.device.press("right" if accept else "both")
            else:
                require(accept, f"device: unexpected question {text!r}")
                self.device.press("both")
        self.reviews.append({"screens": seen, "rejectedBecause": reason})
        if "error" in result:
            raise type(result["error"])(f"{result['error']} ({reason}); screens {seen[-6:]}")
        require(reason is None, "device accepted although the user refused")


def parse(raw: bytes):
    """(version, [(outpoint, script, sequence)], [(amount, script)], locktime), all as raw bytes, without witness."""
    at = 4

    def take(n):
        nonlocal at
        at += n
        require(at <= len(raw), "truncated transaction")
        return raw[at - n:at]

    def number():
        first = take(1)[0]
        return first if first < 0xFD else int.from_bytes(take({0xFD: 2, 0xFE: 4, 0xFF: 8}[first]), "little")
    segwit = raw[4:6] == b"\x00\x01"
    at += 2 if segwit else 0
    inputs = [(take(36), take(number()), take(4)) for _ in range(number())]
    outputs = [(take(8), take(number())) for _ in range(number())]
    return raw[:4], inputs, outputs, raw[-4:]
