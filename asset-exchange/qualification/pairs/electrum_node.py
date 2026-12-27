"""Bitcoin, Litecoin, Dogecoin and Bitcoin Cash seen through a public Electrum server, on their REAL networks.
Same interface as lab_nodes.Node for the swap engine and the guardian.

The server reads the chain and relays transactions; it never gets a key. What it says is checked here as far as possible:
the blocks known beforehand (which network this is), the number of every transaction (recomputed from its bytes), and its
place in a block (Merkle proof against the header). It can still hide something, or show another branch: the engine is
always given TWO servers of different operators and risks nothing new unless both show the same tip and the same lock.
"""
from __future__ import annotations

import hashlib
import json
import socket
import ssl
import struct
import threading

from lab_nodes import Fail, Node, RpcError, Unreachable, pushes, require
from segwit_v0 import dsha
import steady_dns

steady_dns.install()
# Hashes of blocks that only the right network has. Bitcoin and Bitcoin Cash share their first 478 558 blocks.
CHECKPOINTS = {
    "bitcoin": {0: "000000000019d6689c085ae165831e934ff763ae46a2a6c172b3f1b60a8ce26f",
                478559: "00000000000000000019f112ec0a9982926f1258cdcc558dd7c3b7e5dc7fa148"},
    "bitcoin-cash": {0: "000000000019d6689c085ae165831e934ff763ae46a2a6c172b3f1b60a8ce26f",
                     478559: "000000000000000000651ef99cb9fcbe0dadde1d424bd9f15ff20136191a5eec"},
    "litecoin": {0: "12a765e31ffd4059bada1e25190f6e98c99d9714d334efa41a195a7e7e04bfe2"},
    "dogecoin": {0: "1a91e3dace36e2be3bf030a65679fe821aa1d6ef92e7c9902eb318182c355691"},
}
LONGEST = 200  # transactions of one address: anybody may send dust to a lock to make its history long
MAX_LINE = 8 * 1024 * 1024
HEX64 = frozenset("0123456789abcdef")


def _hash(text) -> str:
    require(isinstance(text, str) and len(text) == 64 and set(text) <= HEX64, "electrum: not a hash")
    return text


def read_transaction(raw: bytes) -> dict:
    """Inputs, outputs and number of a transaction, from its bytes alone. ValueError when it is not one."""
    at = 0

    def take(n: int) -> bytes:
        nonlocal at
        if n < 0 or at + n > len(raw):
            raise ValueError("truncated transaction")
        at += n
        return raw[at - n:at]

    def number() -> int:
        n = take(1)[0]
        return n if n < 0xFD else int.from_bytes(take({0xFD: 2, 0xFE: 4, 0xFF: 8}[n]), "little")

    version, flag = take(4), 0
    if raw[4:5] == b"\0":  # BIP 144; Litecoin adds the bit 8 for its private part, which we never need
        flag = take(2)[1]
        if flag not in (1, 8, 9):
            raise ValueError("unknown transaction flag")
    body, vin, vout = at, [], []
    for _ in range(number()):
        txid, n = take(32)[::-1].hex(), int.from_bytes(take(4), "little")
        script = take(number())
        take(4)
        vin.append({"txid": txid, "vout": n, "scriptSig": {"hex": script.hex()}, "txinwitness": []})
    for n in range(number()):
        value = struct.unpack("<q", take(8))[0]
        vout.append({"n": n, "value": value, "spk": take(number()).hex()})
    end = at
    if flag & 1:
        for each in vin:
            each["txinwitness"] = [take(number()).hex() for _ in range(number())]
    if flag & 8:
        at = len(raw) - 4
    locktime = take(4)
    if at != len(raw) or not vin and flag & 8 == 0:
        raise ValueError("not a transaction")
    return {"txid": dsha(version + raw[body:end] + locktime)[::-1].hex(), "vin": vin, "vout": vout}


def merkle_root(txid: str, position: int, branch: list[str]) -> bytes:
    """Root of the tree that holds txid at this position, in the byte order of a block header."""
    here = bytes.fromhex(_hash(txid))[::-1]
    for other in branch:
        other = bytes.fromhex(_hash(other))[::-1]
        here = dsha(other + here if position & 1 else here + other)
        position >>= 1
    if position:
        raise ValueError("position outside the block")
    return here


class ElectrumNode(Node):
    """spec: {"chain": "litecoin", "kind": "electrum", "url": "ssl://host:port"}"""

    def __init__(self, spec: dict):
        super().__init__({"rpcPort": 0, "cookie": "", **spec})
        require(spec["url"].startswith("ssl://") and self.chain in CHECKPOINTS, "electrum: ssl address of a known chain expected")
        self.host, port = spec["url"][6:].rsplit(":", 1)
        self.port, self.rpc = int(port), self._rpc
        self.lock, self.wire, self.file, self.count = threading.Lock(), None, None, 0
        self.genuine, self.raws, self.proved = False, {}, {}

    # --- transport ---------------------------------------------------------------------------
    def _close(self) -> None:
        for x in (self.file, self.wire):
            try:
                if x is not None:
                    x.close()
            except OSError:
                pass
        self.file = self.wire = None

    def _exchange(self, method: str, params):
        if self.wire is None:
            plain = socket.create_connection((self.host, self.port), 15)
            try:
                self.wire = ssl.create_default_context().wrap_socket(plain, server_hostname=self.host)
            except BaseException:
                plain.close()
                raise
            self.wire.settimeout(20)
            self.file = self.wire.makefile("rwb")
            self._question("server.version", ("swap-client", "1.4"))
        return self._question(method, params)

    def _question(self, method: str, params):
        self.count += 1
        number = self.count
        self.file.write(json.dumps({"jsonrpc": "2.0", "id": number, "method": method, "params": list(params)}).encode() + b"\n")
        self.file.flush()
        for _ in range(1000):  # news about blocks may come in between
            line = self.file.readline(MAX_LINE)
            if not line.endswith(b"\n"):
                raise OSError("connection closed")
            answer = json.loads(line)
            if isinstance(answer, dict) and answer.get("id") == number:
                return answer
        raise OSError("no answer")

    def ask(self, method: str, *params):
        with self.lock:
            for again in (False, True):  # a kept connection may have been closed by the server meanwhile
                try:
                    answer = self._exchange(method, params)
                    break
                except (OSError, ValueError) as error:
                    self._close()
                    if again:
                        raise Unreachable(f"{self.host}: {error}") from error
        if answer.get("error") is not None:
            error = answer["error"]
            text = str(error.get("message") if isinstance(error, dict) else error)[:300]
            if "busy" in text.lower() or "excessive" in text.lower() or "limit" in text.lower():
                raise Unreachable(f"{self.host}: {text}")
            raise RpcError(f"{self.host}: {text}")
        return answer.get("result")

    # --- blocks ------------------------------------------------------------------------------
    def _header(self, height: int) -> bytes:
        try:
            raw = bytes.fromhex(self.ask("blockchain.block.header", height))[:80]  # Dogecoin may add its proof of work
        except (TypeError, ValueError) as error:
            raise Unreachable(f"{self.host}: unreadable block") from error
        require(len(raw) == 80, "electrum: not a block header")
        return raw

    def _check(self) -> None:
        if not self.genuine:
            for height, name in CHECKPOINTS[self.chain].items():
                require(dsha(self._header(height))[::-1].hex() == name, f"{self.chain}: this server is on another network, refused")
            self.genuine = True

    def _tip(self) -> tuple[int, bytes]:
        self._check()
        found = self.ask("blockchain.headers.subscribe")
        try:
            height, raw = found["height"], bytes.fromhex(found["hex"])[:80]
        except (KeyError, TypeError, ValueError) as error:
            raise Unreachable(f"{self.host}: unreadable answer") from error
        require(type(height) is int and height > 0 and len(raw) == 80, "electrum: no height")
        return height, raw

    def height(self) -> int:
        return self._tip()[0]

    def tip_time(self) -> int:
        return struct.unpack("<I", self._tip()[1][68:72])[0]

    def block_hash(self, height: int) -> str:
        self._check()
        return dsha(self._header(height))[::-1].hex()

    def fee_rate(self) -> float:
        """Atomic units per byte asked today for one of the next six blocks, never below what servers relay."""
        self._check()
        try:
            asked, floor = float(self.ask("blockchain.estimatefee", 6)), float(self.ask("blockchain.relayfee"))
        except RpcError:
            asked, floor = -1.0, float(self.ask("blockchain.relayfee"))
        except (TypeError, ValueError) as error:
            raise Unreachable(f"{self.host}: unreadable fee") from error
        return max(asked, floor) * 10**8 / 1000

    # --- transactions ------------------------------------------------------------------------
    def _raw(self, txid: str) -> bytes:
        if txid not in self.raws:
            try:
                raw = bytes.fromhex(self.ask("blockchain.transaction.get", _hash(txid)))
                genuine = read_transaction(raw)["txid"] == txid
            except (TypeError, ValueError) as error:
                raise Unreachable(f"{self.host}: unreadable transaction") from error
            require(genuine, "electrum: these are not the bytes of this transaction")
            self.raws[txid] = raw
        return self.raws[txid]

    def _prove(self, txid: str, height: int) -> None:
        """The transaction really is in the block of that height."""
        header = self._header(height)
        if self.proved.get(txid) == header:
            return
        found = self.ask("blockchain.transaction.get_merkle", txid, height)
        try:
            good = merkle_root(txid, found["pos"], found["merkle"]) == header[36:68]
        except (KeyError, TypeError, ValueError) as error:
            raise Unreachable(f"{self.host}: unreadable proof") from error
        require(good, "electrum: this transaction is not in the block the server says")
        self.proved[txid] = header

    @staticmethod
    def _key(spk: bytes) -> str:
        return hashlib.sha256(spk).digest()[::-1].hex()

    def scan(self, spk: bytes, since: int) -> dict:
        for _ in range(4):
            tip, header = self._tip()
            history = self.ask("blockchain.scripthash.get_history", self._key(spk))
            require(isinstance(history, list), "electrum: no history")
            if len(history) > LONGEST:
                raise Fail(f"{self.chain}: this address has too long a history")
            view = self._read(spk.hex(), since, tip, history)
            if self._tip()[1] == header:
                return {"tip": tip, "tipHash": dsha(header)[::-1].hex(), **view}
        raise Unreachable(f"{self.host}: the chain keeps moving, no consistent view")

    def _read(self, want: str, since: int, tip: int, history: list) -> dict:
        outputs, spends, seen = {}, {}, []
        for each in history:
            try:
                txid, height = _hash(each["tx_hash"]), each["height"]
            except (KeyError, TypeError) as error:
                raise Unreachable(f"{self.host}: unreadable history") from error
            require(type(height) is int, "electrum: no height")
            if height > 0:
                if not since <= height <= tip:
                    continue
                self._prove(txid, height)
            seen.append((txid, height if height > 0 else None, read_transaction(self._raw(txid))))
        for txid, height, tx in seen:
            for out in tx["vout"]:
                if out["spk"] == want:
                    outputs[txid, out["n"]] = {"value": out["value"], "height": height}
        for txid, height, tx in seen:
            for vin in tx["vin"]:
                point = (vin["txid"], vin["vout"])
                if point in outputs and (point not in spends or height is not None):
                    spends[point] = {"txid": txid, "height": height, "pushes": pushes(vin)}
        return {"outputs": outputs, "spends": spends}

    # --- wallet ------------------------------------------------------------------------------
    def coins(self, spk: bytes) -> dict:
        """Coins of an address: confirmed ones may be spent, the others are announced only."""
        tip, _ = self._tip()
        found, free, coming = self.ask("blockchain.scripthash.listunspent", self._key(spk)), [], 0
        try:
            for u in found:
                txid, n, value = _hash(u["tx_hash"]), int(u["tx_pos"]), int(u["value"])
                if 0 < u["height"] <= tip:
                    out = read_transaction(self._raw(txid))["vout"][n]
                    require(out["value"] == value and out["spk"] == spk.hex(), "electrum: this coin is not what the server says")
                    free.append({"txid": txid, "vout": n, "value": value})
                else:
                    coming += value
        except (IndexError, KeyError, TypeError, ValueError) as error:
            raise Unreachable(f"{self.host}: unreadable coins") from error
        return {"coins": free, "pending": coming, "height": tip}

    def send(self, raw: bytes) -> str:
        self._check()
        return _hash(self.ask("blockchain.transaction.broadcast", raw.hex()))

    def known(self, txid: str) -> bool:
        self._check()
        try:
            return isinstance(self.ask("blockchain.transaction.get", _hash(txid)), str)
        except RpcError as error:
            if any(x in str(error).lower() for x in ("no such", "not found", "no information")):
                return False
            raise

    def _rpc(self, method: str, *params, **_):
        """The only question of a full node that the wallet asks: a transaction, as bytes or read."""
        if method != "getrawtransaction":
            raise RpcError(f"{method}: not offered by this kind of server")
        self._check()
        raw = self._raw(params[0])
        if len(params) < 2 or not params[1]:
            return raw.hex()
        tx = read_transaction(raw)
        return {"txid": tx["txid"], "vin": tx["vin"],
                "vout": [{"n": o["n"], "value": o["value"] / 10**8, "scriptPubKey": {"hex": o["spk"]}} for o in tx["vout"]]}
