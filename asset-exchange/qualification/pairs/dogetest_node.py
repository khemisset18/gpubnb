"""Dogecoin testnet through public servers. A node of our own would need the headers of 68 million blocks.

The first server answers everything. Before a new deposit the second one, run by another company and allowing few calls,
must know the same block: one lying or isolated server is not enough to start a swap. Between a deposit and its end only
the first server is read, which is one more reason to keep this for coins without value.
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.request
from decimal import Decimal
from pathlib import Path

import legs
from doge_leg import legacy_sighash, serialize_legacy_tx
from lab_nodes import FileKey, Node, RpcError, Unreachable, atomic, require
import steady_dns

steady_dns.install()

GENESIS = "bb0a78264637406b6360aad926284d544d7049f45189db5664f3c4d07350559e"
SERVERS = ("https://dogecoin-testnet.drpc.org", "https://dogecoin-testnet.gateway.tatum.io")
MATURITY = 240


class Https:
    def __init__(self, url: str, pauses=(2, 5, 15)):
        self.url, self.pauses = url, pauses

    def __call__(self, method, *params, **_):
        for pause in (*self.pauses, None):
            try:
                return self._once(method, params)
            except Unreachable:
                if pause is None:
                    raise
                time.sleep(pause)

    def _once(self, method, params):
        body = json.dumps({"jsonrpc": "1.0", "id": 1, "method": method, "params": params}).encode()
        request = urllib.request.Request(self.url, body, {"Content-Type": "application/json", "User-Agent": "rpc-client"})
        try:
            with urllib.request.urlopen(request, timeout=20) as answer:
                raw = answer.read()
        except urllib.error.HTTPError as error:
            raw = error.read()
            if error.code == 429 or error.code >= 500 and b'"error"' not in raw:
                raise Unreachable(f"{method}: server busy ({error.code})") from error
        except OSError as error:
            raise Unreachable(f"{method}: {error}") from error
        try:
            reply = json.loads(raw, parse_float=Decimal)
        except json.JSONDecodeError:
            raise Unreachable(f"{method}: {raw[:100]!r}") from None
        if reply.get("error"):
            raise RpcError(f"{method}: {reply['error'].get('message')}")
        require("result" in reply, f"{method}: answer without a result")
        return reply["result"]


class DogeTestNode(Node):
    """spec: {"chain": "dogecoin", "kind": "dogecoind", "public": true, "minerKey": file, "minerPublic": hex}"""

    def __init__(self, spec: dict):
        super().__init__({"rpcPort": 0, "cookie": "", **spec})
        self.rpc, self.second = Https(SERVERS[0]), Https(SERVERS[1], (15, 30))
        self.hashes: dict[int, str] = {}
        self.parents: dict[str, str] = {}

    def genuine(self) -> None:
        for server in (self.rpc, self.second):
            require(server("getblockhash", 0) == GENESIS, "dogecoin: not the test network, refused")

    def confirmed_elsewhere(self) -> bool:
        """The second server has, at the same height, a very recent block of the first one."""
        height = self.height() - 2
        try:
            return self.second("getblockhash", height) == self.rpc("getblockhash", height)
        except (Unreachable, RpcError):
            return False

    def block_hash(self, height: int) -> str:
        return self.hashes.get(height) or self.rpc("getblockhash", height)

    def scan(self, spk: bytes, since: int) -> dict:
        """Same reading as a local node. Hashes already seen are kept only while they are ancestors of the tip."""
        self.hashes.clear() if since < min(self.hashes, default=since) else None
        tip = self.rpc("getblockcount")
        name, height, chain = self.rpc("getblockhash", tip), tip, {}
        while height >= since and self.hashes.get(height) != name:
            chain[height] = name
            if name not in self.parents:
                self.parents[name] = self.rpc("getblockheader", name)["previousblockhash"]
            name, height = self.parents[name], height - 1
        self.hashes = {h: x for h, x in self.hashes.items() if h <= height} | chain
        self.height = lambda: tip
        try:
            return super().scan(spk, since)
        finally:
            del self.height

    def new_spk(self) -> bytes:
        return legs.p2pkh_spk(bytes.fromhex(self.spec["minerPublic"]))

    # --- coins of the test key ----------------------------------------------------------------
    def _book(self) -> Path:
        return Path(self.spec["minerKey"]).with_name("coins.txt")

    def coins(self, spk: bytes) -> list[dict]:
        """No address index on the servers: mined blocks (dogetest_coins.py) and our own change are written down."""
        mined = Path(self.spec["minerKey"]).with_name("mined.jsonl")
        points = [f"{r['txid']}:{r['vout']}" for r in map(json.loads, mined.read_text().splitlines())] \
            if mined.exists() else []
        points += self._book().read_text().split() if self._book().exists() else []
        out, tip = [], self.height()
        for point in points:
            txid, vout = point.split(":")
            found = self.rpc("gettxout", txid, int(vout), True)
            if found and found["scriptPubKey"]["hex"] == spk.hex():
                out.append({"txid": txid, "outputIndex": int(vout), "script": spk.hex(), "satoshis": atomic(found["value"]),
                            "height": tip + 1 - found["confirmations"], "coinbase": found["coinbase"]})
        return out

    def sign_coin(self, key: FileKey, coin: dict, outputs) -> tuple[str, bytes]:
        inputs, own = [{"txid": coin["txid"], "vout": coin["outputIndex"], "sequence": 0xFFFFFFFE}], self.new_spk()
        sig = key.sign(legacy_sighash(1, inputs, 0, own, outputs, 0))
        raw = serialize_legacy_tx(1, inputs, [legs.push(sig) + legs.push(key.public)], outputs, 0)
        txid = hashlib.sha256(hashlib.sha256(raw).digest()).digest()[::-1].hex()
        with open(self._book(), "a", encoding="utf-8") as book:
            for n, (_, spk) in enumerate(outputs):
                if spk == own:
                    book.write(f"{txid}:{n}\n")
        return txid, raw
