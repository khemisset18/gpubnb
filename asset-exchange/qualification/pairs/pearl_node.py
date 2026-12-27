"""Pearl on its REAL network, through the two public services that run their own node and index: the Blockbook of the
Pearl developers, and pearlchain.live (community, documented as open to anybody who builds on Pearl).

Same interface as lab_nodes.Node. A server never gets a key. The first block tells the network; the bytes of a
transaction are read again and must give its number. pearlchain.live does not give the bytes: its own view tells what is
in which block, and the witness of a spend is taken from Blockbook. So a secret must never have to be READ on Pearl: with
real coins Pearl is always the long side of a swap, whose claim reveals nothing new (common.py refuses the contrary)."""
from __future__ import annotations

import calendar
import http.client
import json
import ssl
import threading
import time
from urllib.parse import urlsplit

from electrum_node import LONGEST, read_transaction
from lab_nodes import Fail, Node, RpcError, Unreachable, pushes, require
import steady_dns

steady_dns.install()
GENESIS = "a18d3093b7ff618f0cdd073fa3d10374e2e0105fe7ef53ff48b55f41c58dadd7"
BYTES = "https://blockbook.pearlresearch.ai"  # the only one that gives the bytes of a transaction
MAX_ANSWER = 16 * 1024 * 1024
LETTERS = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
UNREADABLE = (AttributeError, IndexError, KeyError, TypeError, ValueError)


def _hash(text) -> str:
    if not isinstance(text, str) or len(text) != 64 or set(text) - set("0123456789abcdef"):
        raise ValueError("not a hash")
    return text


def address(spk: bytes) -> str:
    """prl1p...: BIP 350, version 1 only."""
    require(len(spk) == 34 and spk[:2] == b"\x51\x20", "pearl: Taproot output expected")
    bits = "".join(f"{b:08b}" for b in spk[2:]) + "0000"
    data = [1] + [int(bits[i:i + 5], 2) for i in range(0, 260, 5)]
    check = 1
    for v in [ord(c) >> 5 for c in "prl"] + [0] + [ord(c) & 31 for c in "prl"] + data + [0] * 6:
        top = check >> 25
        check = (check & 0x1FFFFFF) << 5 ^ v
        for i, g in enumerate((0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)):
            check ^= g if top >> i & 1 else 0
    check ^= 0x2BC830A3
    return "prl1" + "".join(LETTERS[d] for d in data + [check >> 5 * (5 - i) & 31 for i in range(6)])


class PearlNode(Node):
    """spec: {"chain": "pearl", "kind": "blockbook", "url": "https://host"}"""

    def __init__(self, spec: dict):
        super().__init__({"rpcPort": 0, "cookie": "", **spec})
        self.host = urlsplit(spec["url"]).netloc
        require(spec["url"].startswith("https://") and self.chain == "pearl", "pearl: https address expected")
        self.full = spec["url"] == BYTES
        self.genuine, self.raws, self.times, self.lock = False, {}, {}, threading.Lock()

    # --- transport ---------------------------------------------------------------------------
    def ask(self, path: str, body: str | None = None):
        """An answer of the server. RpcError: it understood and refused."""
        try:
            wire = http.client.HTTPSConnection(self.host, timeout=20, context=ssl.create_default_context())
            try:
                wire.request("GET" if body is None else "POST", path, body,
                             {"User-Agent": "swap-client", **({} if body is None else {"Content-Type": "text/plain"})})
                reply = wire.getresponse()
                raw = reply.read(MAX_ANSWER)
            finally:
                wire.close()
            answer = json.loads(raw)
        except (OSError, ValueError, http.client.HTTPException) as error:
            raise Unreachable(f"{self.host}: {error}") from error
        if reply.status in (400, 404) and isinstance(answer, dict) and "error" in answer:
            error = answer["error"]
            raise RpcError(f"{self.host}: {str(error.get('message') if isinstance(error, dict) else error)[:300]}")
        if reply.status != 200:
            raise Unreachable(f"{self.host}: busy ({reply.status})")
        return answer

    def _check(self) -> None:
        if not self.genuine:
            require(self._name(0) == GENESIS, "pearl: this server is on another network, refused")
            self.genuine = True

    # --- blocks ------------------------------------------------------------------------------
    def _name(self, height: int) -> str:
        try:
            return _hash(self.ask(f"/api/v2/block-index/{height}")["blockHash"] if self.full
                         else self.ask(f"/api/explorer/block/{height}")["hash"])
        except UNREADABLE as error:
            raise Unreachable(f"{self.host}: unreadable block") from error

    def _tip(self) -> tuple[int, str]:
        self._check()
        found = self.ask("/api/v2")
        try:
            index, node = found["blockbook"], found["backend"]
            height, name = index["bestHeight"], _hash(node["bestBlockHash"])
            if type(height) is not int or height < 1 or node["blocks"] != height or index["inSync"] is not True:
                raise Unreachable(f"{self.host}: its index is behind its node")
            if not self.full:
                self.times = {name: calendar.timegm(time.strptime(index["lastBlockTime"][:19], "%Y-%m-%dT%H:%M:%S"))}
        except UNREADABLE as error:
            raise Unreachable(f"{self.host}: unreadable answer") from error
        return height, name

    def height(self) -> int:
        return self._tip()[0]

    def tip_time(self) -> int:
        _, name = self._tip()
        if name not in self.times:  # what Blockbook calls lastBlockTime is when it saw the block, not the time in the block
            try:
                self.times = {name: int(self.ask(f"/api/v2/block/{name}")["time"])}
            except UNREADABLE as error:
                raise Unreachable(f"{self.host}: unreadable block") from error
        return self.times[name]

    def block_hash(self, height: int) -> str:
        self._check()
        return self._name(height)

    def fee_rate(self) -> float:
        """Atomic units per byte asked today for one of the next six blocks, never below what nodes relay."""
        self._check()
        try:
            return max(1.0, float(self.ask("/api/v2/estimatefee/6")["result"]) * 10**8 / 1000)
        except UNREADABLE as error:
            raise Unreachable(f"{self.host}: unreadable fee") from error

    # --- transactions ------------------------------------------------------------------------
    def _raw(self, txid: str) -> bytes:
        if txid not in self.raws:
            if self.full:
                try:
                    raw = bytes.fromhex(self.ask(f"/api/v2/tx/{_hash(txid)}")["hex"])
                    genuine = read_transaction(raw)["txid"] == txid
                except UNREADABLE as error:
                    raise Unreachable(f"{self.host}: unreadable transaction") from error
                require(genuine, "pearl: these are not the bytes of this transaction")
            else:
                with self.lock:
                    if not hasattr(self, "bytes"):
                        self.bytes = PearlNode({**self.spec, "url": BYTES})
                try:
                    raw = self.bytes._raw(txid)
                except RpcError as error:  # not seen there yet
                    raise Unreachable(str(error)) from error
            self.raws[txid] = raw
        return self.raws[txid]

    def scan(self, spk: bytes, since: int) -> dict:
        for _ in range(4):
            tip, name = self._tip()
            found = self.ask(f"/api/v2/address/{address(spk)}?details=txs&pageSize={LONGEST}")
            try:
                if found.get("totalPages", 1) > 1 or found["txs"] > LONGEST:
                    raise Fail("pearl: this address has too long a history")
                view = self._read(spk.hex(), since, tip, found.get("transactions") or [])
            except UNREADABLE as error:
                raise Unreachable(f"{self.host}: unreadable history") from error
            if self._tip()[1] == name:
                return {"tip": tip, "tipHash": name, **view}
        raise Unreachable(f"{self.host}: the chain keeps moving, no consistent view")

    def _read(self, want: str, since: int, tip: int, history: list) -> dict:
        outputs, spends, seen = {}, {}, []
        for tx in history:
            txid, height = _hash(tx["txid"]), tx.get("blockHeight")
            height = height if type(height) is int and height > 0 else None
            if height is None or since <= height <= tip:
                seen.append((txid, height, tx))
        for txid, height, tx in seen:
            if self.full:
                outs = [(o["n"], o["spk"], o["value"]) for o in read_transaction(self._raw(txid))["vout"]]
            else:
                outs = [(int(o["n"]), o.get("hex"), int(o["value"])) for o in tx["vout"]]
            for n, script, value in outs:
                if script == want:
                    outputs[txid, n] = {"value": value, "height": height}
        for txid, height, tx in seen:
            for vin in tx["vin"]:
                point = (vin.get("txid"), vin.get("vout", 0))  # Blockbook leaves a zero out
                if point in outputs and (point not in spends or height is not None):
                    real = next((v for v in read_transaction(self._raw(txid))["vin"] if (v["txid"], v["vout"]) == point), None)
                    require(real is not None, "pearl: this transaction does not spend the lock")
                    spends[point] = {"txid": txid, "height": height, "pushes": pushes(real)}
        return {"outputs": outputs, "spends": spends}

    # --- wallet ------------------------------------------------------------------------------
    def coins(self, spk: bytes) -> dict:
        """A false value would only make our payment invalid: a Taproot signature covers the value and the script."""
        tip, _ = self._tip()
        free, coming = [], 0
        try:
            for u in self.ask(f"/api/v2/utxo/{address(spk)}"):
                txid, n, value, deep = _hash(u["txid"]), int(u.get("vout", 0)), int(u["value"]), int(u.get("confirmations", 0))
                if deep > 0 and not (u.get("coinbase") and deep < 100):  # freshly mined coins cannot move yet
                    free.append({"txid": txid, "vout": n, "value": value})
                else:
                    coming += value
        except UNREADABLE as error:
            raise Unreachable(f"{self.host}: unreadable coins") from error
        return {"coins": free, "pending": coming, "height": tip}

    def send(self, raw: bytes) -> str:
        self._check()
        found = self.ask("/api/v2/sendtx/" if self.full else "/api/v2/sendtx", raw.hex())
        try:
            return _hash(found["result"])
        except UNREADABLE as error:
            raise Unreachable(f"{self.host}: unreadable answer") from error

    def known(self, txid: str) -> bool:
        self._check()
        try:
            return self.ask(f"/api/v2/tx/{_hash(txid)}")["txid"] == txid
        except RpcError as error:
            if "not found" in str(error).lower():
                return False
            raise
        except UNREADABLE as error:
            raise Unreachable(f"{self.host}: unreadable transaction") from error
