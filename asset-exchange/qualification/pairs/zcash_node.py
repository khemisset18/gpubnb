"""Zcash on its REAL network, through public lightwalletd servers (lightwalletd.py), for the wallet and the guardian.

Real blocks hold transactions of several formats, shielded ones included. Both sides of a swap use the format of legs.py
(V5, transparent only): it is the only one read here, and its number is recomputed from its bytes. A payment to a contract
in another format is seen by nobody: so a contract is never offered to be paid from another wallet (wallet.py)."""
from __future__ import annotations

import hashlib

from lightwalletd import ALPHABET, LightNode, field, fields
from lab_nodes import RpcError, Unreachable, require

KEEP_BRANCH = {}  # last rules seen on the network: a refund must not depend on one more answer


def address(spk: bytes) -> str:
    p2sh = len(spk) == 23 and spk[:2] == b"\xa9\x14" and spk[-1:] == b"\x87"
    require(p2sh or (len(spk) == 25 and spk[:3] == b"\x76\xa9\x14"), "transparent output script expected")
    raw = bytes.fromhex("1cbd" if p2sh else "1cb8") + (spk[2:22] if p2sh else spk[3:23])
    raw += hashlib.sha256(hashlib.sha256(raw).digest()).digest()[:4]
    n, text = int.from_bytes(raw, "big"), ""
    while n:
        n, r = divmod(n, 58)
        text = ALPHABET[r] + text
    return text


class ZcashNode(LightNode):
    """spec: {"chain": "zcash", "kind": "light", "url": "https://host:port"}"""
    NETWORK = "main"
    genuine = False

    def __init__(self, spec: dict):
        super().__init__({**spec, "server": spec["url"].removeprefix("https://")})

    def call(self, method: str, message: bytes = b"") -> list[bytes]:
        try:
            if not self.genuine:
                info = fields(super().call("GetLightdInfo")[0])
                require(info[4][0] == self.NETWORK.encode(), "zcash: this server is on another network, refused")
                self.genuine = True
            return super().call(method, message)
        except (IndexError, KeyError, ValueError, UnicodeDecodeError) as error:
            raise Unreachable(f"{self.spec['server']}: unreadable answer") from error

    def history(self, spk: bytes, since: int, tip: int) -> list[tuple[int, bytes]]:
        span = field(1, field(1, since)) + field(2, field(1, tip))
        found = [fields(raw) for raw in self.call("GetTaddressTxids", field(1, address(spk)) + field(2, span))]
        return [(tx[2][0], tx[1][0]) for tx in found if since <= tx.get(2, [0])[0] <= tip]

    def readable(name):  # pylint: disable=no-self-argument
        """The same question as LightNode; an answer without sense counts as a silent server."""
        def ask(self, *args):
            try:
                return getattr(super(ZcashNode, self), name)(*args)
            except (IndexError, KeyError, TypeError, ValueError) as error:
                raise Unreachable(f"{self.spec['server']}: unreadable answer") from error
        return ask

    height, block_hash, scan, send = map(readable, ("height", "block_hash", "scan", "send"))
    del readable

    def tip_time(self) -> int:
        return self.times[self.block_hash(self.height())]

    def next_branch(self) -> int:
        try:
            KEEP_BRANCH["zcash"] = super().next_branch()
        except (KeyError, ValueError, Unreachable, RpcError):
            require("zcash" in KEEP_BRANCH, "zcash: the rules of the next block are unknown")
        return KEEP_BRANCH["zcash"]

    def coins(self, spk: bytes) -> dict:
        """Any format may pay the wallet. A false value would only make our payment invalid: signatures cover it (ZIP 244)."""
        tip, free = self.height(), []
        try:
            reply = fields(self.call("GetAddressUtxos", field(1, address(spk)) + field(2, 1) + field(3, 200))[0])
            for u in map(fields, reply.get(1, [])):
                require(u[3][0] == spk, "zcash: a coin of another address")
                if 0 < u[5][0] <= tip:
                    free.append({"txid": u[1][0][::-1].hex(), "vout": u.get(2, [0])[0], "value": u[4][0]})
        except (IndexError, KeyError, ValueError) as error:
            raise Unreachable(f"{self.spec['server']}: unreadable coins") from error
        return {"coins": free, "pending": 0, "height": tip}

    def known(self, txid: str) -> bool:
        try:
            return bool(self.call("GetTransaction", field(3, bytes.fromhex(txid)[::-1])))
        except RpcError as error:
            if any(x in str(error).lower() for x in ("no such", "not found", "notfound", "no%20such", "not%20found")):
                return False
            raise
