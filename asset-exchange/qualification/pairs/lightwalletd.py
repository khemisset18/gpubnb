"""Zcash Testnet seen through a public lightwalletd server, for computers that cannot hold a full node.

The server only reads the chain and relays transactions: keys and signatures stay here. It can still lie about what it
shows (hide a transaction, invent a tip), which a full node of one's own could not. Public test networks only.

gRPC is spoken through curl, which checks the TLS certificate. The few protobuf fields needed are read by hand.
"""
from __future__ import annotations

import hashlib
import struct
import subprocess

import swap_engine  # noqa: F401  (sets the import path of the laboratory modules)
import legs
from lab_nodes import Node, RpcError, Unreachable, pushes, require

SERVICE = "cash.z.wallet.sdk.rpc.CompactTxStreamer"
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def varint(n: int) -> bytes:
    out = bytearray()
    while n > 0x7F:
        out.append(n & 0x7F | 0x80)
        n >>= 7
    return bytes(out) + bytes([n])


def field(number: int, value) -> bytes:
    if isinstance(value, int):
        return varint(number << 3) + varint(value)
    value = value.encode() if isinstance(value, str) else value
    return varint(number << 3 | 2) + varint(len(value)) + value


def fields(raw: bytes) -> dict[int, list]:
    out, i = {}, 0

    def number():
        nonlocal i
        n = shift = 0
        while True:
            require(i < len(raw) and shift < 70, "truncated protobuf")
            b, i = raw[i], i + 1
            n |= (b & 0x7F) << shift
            shift += 7
            if b < 0x80:
                return n

    while i < len(raw):
        key = number()
        if key & 7 == 0:
            value = number()
        else:
            size = {2: None, 1: 8, 5: 4}.get(key & 7, -1)
            require(size != -1, "unknown protobuf type")
            size = number() if size is None else size
            value, i = raw[i:i + size], i + size
            require(len(value) == size, "truncated protobuf")
        out.setdefault(key >> 3, []).append(value)
    return out


def testnet_address(spk: bytes) -> str:
    p2sh = len(spk) == 23 and spk[:2] == b"\xa9\x14"
    require(p2sh or (len(spk) == 25 and spk[:3] == b"\x76\xa9\x14"), "transparent output script expected")
    raw = bytes.fromhex("1cba" if p2sh else "1d25") + (spk[2:22] if p2sh else spk[3:23])
    raw += hashlib.sha256(hashlib.sha256(raw).digest()).digest()[:4]
    n, text = int.from_bytes(raw, "big"), ""
    while n:
        n, r = divmod(n, 58)
        text = ALPHABET[r] + text
    return text


def read_transaction(raw: bytes) -> dict | None:
    """Our own format only (V5, no shielded part). Anyone may pay a script: what we cannot read is not ours."""
    try:
        tx = legs.parse_transparent_v5(raw)
    except (ValueError, KeyError, IndexError, struct.error):
        return None
    return {"txid": legs.v5_txid(tx["branch"], tx["inputs"], tx["outputs"], tx["locktime"], tx["expiry"]),
            "outputs": tx["outputs"],
            "inputs": [i | {"scriptSig": {"hex": s.hex()}} for i, s in zip(tx["inputs"], tx["scriptSigs"])]}


class LightNode(Node):
    """The part of Node that the swap engine uses, with a test key instead of a wallet."""

    def __init__(self, spec: dict):
        super().__init__({"rpcPort": 0, "cookie": "", **spec})
        self.rpc, self.times, self.sent = self._rpc, {}, {}

    def call(self, method: str, message: bytes = b"") -> list[bytes]:
        url = f"https://{self.spec['server']}/{SERVICE}/{method}"
        try:
            done = subprocess.run(
                ["curl", "-sS", "--http2", "--proto", "=https", "-m", "40", "-X", "POST", "-H", "content-type: application/grpc",
                 "-H", "te: trailers", "--data-binary", "@-", "-D", "/dev/stderr", url],
                input=b"\0" + struct.pack(">I", len(message)) + message, capture_output=True, timeout=60)
        except subprocess.TimeoutExpired as error:
            raise Unreachable(f"{method}: no answer") from error
        headers = dict(line.split(": ", 1) for line in done.stderr.decode(errors="replace").splitlines() if ": " in line)
        if done.returncode or "grpc-status" not in headers:
            raise Unreachable(f"{method}: {done.stderr[-200:]!r}")
        if headers["grpc-status"].strip() != "0":
            raise RpcError(f"{method}: {headers.get('grpc-message', headers['grpc-status'])}")
        out, i, body = [], 0, done.stdout
        while i < len(body):
            size = struct.unpack_from(">I", body, i + 1)[0]
            require(body[i] == 0 and i + 5 + size <= len(body), f"{method}: truncated answer")
            out.append(body[i + 5:i + 5 + size])
            i += 5 + size
        return out

    def _rpc(self, method: str, *params):
        if method == "getblockchaininfo":
            info = fields(self.call("GetLightdInfo")[0])
            return {"chain": info[4][0].decode(), "blocks": self.height(), "branch": info[6][0].decode()}
        if method == "getblockheader":
            return {"time": self.times[params[0]]}
        if method == "getnetworkinfo":
            info = fields(self.call("GetLightdInfo")[0])
            return {"subversion": f"lightwalletd {info[1][0].decode()} ({self.spec['server']})"}
        raise RpcError(f"{method}: not available through lightwalletd")

    def height(self) -> int:
        return fields(self.call("GetLatestBlock")[0])[1][0]

    def block_hash(self, height: int) -> str:
        block = fields(self.call("GetBlock", field(1, height))[0])
        require(block[2][0] == height, "another block was returned")
        name = block[3][0][::-1].hex()
        self.times[name] = block[5][0]
        return name

    def next_branch(self) -> int:
        return int(self.rpc("getblockchaininfo")["branch"], 16)

    def history(self, spk: bytes, since: int, tip: int) -> list[tuple[int, bytes]]:
        span = field(1, field(1, since)) + field(2, field(1, tip))
        found = self.call("GetTaddressTxids", field(1, testnet_address(spk)) + field(2, span))
        return [(tx[2][0], tx[1][0]) for tx in map(fields, found)]

    def waiting(self) -> list[bytes]:
        """Transactions sent from here that the server still knows and that are not in a block."""
        out = []
        for txid, raw in self.sent.items():
            try:
                height = fields(self.call("GetTransaction", field(3, bytes.fromhex(txid)[::-1]))[0]).get(2, [0])[0]
            except RpcError:  # refused, replaced or forgotten: it no longer counts as seen
                continue
            if height == 0 or height >> 32:  # 0, or -1 as an unsigned number: mempool
                out.append(raw)
        return out

    def scan(self, spk: bytes, since: int) -> dict:
        tip, outputs, spends = self.height(), {}, {}
        tip_hash = self.block_hash(tip)
        seen = [(h, read_transaction(raw)) for h, raw in self.history(spk, since, tip)]
        seen += [(None, read_transaction(raw)) for raw in self.waiting()]
        seen = [(h, tx) for h, tx in seen if tx]
        for height, tx in seen:
            for n, (value, script) in enumerate(tx["outputs"]):
                if script == spk:
                    outputs.setdefault((tx["txid"], n), {"value": value, "height": height})
        for height, tx in seen:
            for vin in tx["inputs"]:
                point = (vin["txid"], vin["vout"])
                if point in outputs:
                    spends.setdefault(point, {"txid": tx["txid"], "height": height, "pushes": pushes(vin)})
        return {"tip": tip, "tipHash": tip_hash, "outputs": outputs, "spends": spends}

    def send(self, raw: bytes) -> str:
        reply = fields(self.call("SendTransaction", field(1, raw))[0])
        text = reply.get(2, [b""])[0].decode(errors="replace")
        if reply.get(1, [0])[0]:
            raise RpcError(f"SendTransaction: {text}")
        txid = read_transaction(raw)["txid"]
        self.sent[txid] = raw
        return txid

    def coins(self, spk: bytes) -> list[dict]:
        reply = fields(self.call("GetAddressUtxos", field(1, testnet_address(spk)) + field(2, 1) + field(3, 100))[0])
        return [{"txid": u[1][0][::-1].hex(), "outputIndex": u.get(2, [0])[0], "script": u[3][0].hex(),
                 "satoshis": u[4][0], "height": u[5][0]} for u in map(fields, reply.get(1, []))]

