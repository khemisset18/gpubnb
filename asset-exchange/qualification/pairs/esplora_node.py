"""Bitcoin and Litecoin seen through a public Esplora server (mempool.space, blockstream.info, litecoinspace.org ...),
for people who do not run a full node. Same interface as lab_nodes.Node for the swap engine and the guardian.

The server reads the chain and relays transactions. It gets no key and no signature before the transaction is public.
It can hide a transaction or invent one, so the engine is always given TWO servers of different companies: it only
deposits, or reveals the secret, when both show the same tip and the same lock. Public test networks only: the first
block of the network is checked, and a main network is refused.
"""
from __future__ import annotations

import contextlib
import hashlib
import http.client
import json
import ssl
import threading
from urllib.parse import urlsplit

from lab_nodes import Fail, Node, RpcError, Unreachable, pushes, require
import steady_dns

steady_dns.install()
GENESIS = {"bitcoin": "00000008819873e925422c1ff0f99f7cc9bbb232af63a077a480a3633bee1ef6",   # Signet
           "litecoin": "4966625a4b2851d9fdee139e56211a0d88575f59ed816ff5e6a63deb4e3e29a0"}  # Testnet4
PAGES = 40  # of 25 transactions: anybody may send dust to a lock to make its history long
HEX64 = frozenset("0123456789abcdef")


def _hash(text) -> str:
    require(isinstance(text, str) and len(text) == 64 and set(text) <= HEX64, "esplora: not a hash")
    return text


class EsploraNode(Node):
    """spec: {"chain": "bitcoin", "kind": "esplora", "url": "https://.../api"}"""

    def __init__(self, spec: dict):
        super().__init__({"rpcPort": 0, "cookie": "", **spec})
        self.url, self.rpc = urlsplit(spec["url"]), self._rpc
        require(self.url.scheme == "https" and self.chain in GENESIS, "esplora: https address of a known chain expected")
        self.local, self.genuine = threading.local(), False

    # --- transport ---------------------------------------------------------------------------
    def _ask(self, method: str, path: str, body: str | None = None) -> tuple[int, bytes]:
        for fresh in (False, True):  # a kept connection may have been closed by the server meanwhile
            c = getattr(self.local, "c", None)
            if c is None or fresh:
                c = self.local.c = http.client.HTTPSConnection(self.url.netloc, timeout=20,
                                                               context=ssl.create_default_context())
            try:
                c.request(method, self.url.path + path, body, {"User-Agent": "swap-client"})
                answer = c.getresponse()
                return answer.status, answer.read(20_000_000)
            except (OSError, http.client.HTTPException) as error:
                self.local.c = None
                c.close()
                if fresh:
                    raise Unreachable(f"{self.url.netloc}: {error}") from error
        raise AssertionError

    def _get(self, path: str, body: str | None = None):
        status, raw = self._ask("GET" if body is None else "POST", path, body)
        if status == 429 or status >= 500:
            raise Unreachable(f"{self.url.netloc}: server busy ({status})")
        text = raw.decode(errors="replace").strip()
        if not 200 <= status < 300:
            raise RpcError(f"{self.url.netloc}: {text[:300]}")
        return text

    def _json(self, path: str):
        text = self._get(path)
        try:
            return json.loads(text)
        except ValueError:
            raise Unreachable(f"{self.url.netloc}: unreadable answer") from None

    def _check(self) -> None:
        if not self.genuine:
            require(self._get("/block-height/0") == GENESIS[self.chain], f"{self.chain}: not the test network, refused")
            self.genuine = True

    @contextlib.contextmanager
    def _strict(self):
        """An answer of another shape than expected is no answer."""
        try:
            yield
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise Unreachable(f"{self.url.netloc}: unreadable answer ({type(error).__name__})") from error

    # --- views -------------------------------------------------------------------------------
    def _tip(self) -> tuple[int, str]:
        self._check()
        name = _hash(self._get("/blocks/tip/hash"))
        with self._strict():
            height = self._json(f"/block/{name}")["height"]
        require(type(height) is int and height >= 0, "esplora: no height")
        return height, name

    def height(self) -> int:
        return self._tip()[0]

    def tip_time(self) -> int:
        """When the newest block that this server knows was made, in unix time."""
        _, name = self._tip()
        with self._strict():
            at = self._json(f"/block/{name}")["timestamp"]
        require(type(at) is int, "esplora: no time")
        return at

    def block_hash(self, height: int) -> str:
        self._check()
        return _hash(self._get(f"/block-height/{height}"))

    def fee_rate(self) -> float:
        """Satoshis per virtual byte asked today for one of the next six blocks."""
        self._check()
        found = self._json("/fee-estimates")
        with self._strict():
            return float(found["6"]) if found else 1.0  # an empty list: no traffic to estimate from

    def _history(self, spk: bytes) -> list[dict]:
        base, out, last = f"/scripthash/{hashlib.sha256(spk).hexdigest()}/txs", [], ""
        page = self._json(base)  # everything unconfirmed, then the 25 last confirmed
        for _ in range(PAGES):
            out += page
            done = [t for t in page if t["status"]["confirmed"]]
            if len(done) < 25 or done[-1]["txid"] == last:
                return out
            last = _hash(done[-1]["txid"])
            page = self._json(f"{base}/chain/{last}")
        raise Fail(f"{self.chain}: this address has too long a history")

    def scan(self, spk: bytes, since: int) -> dict:
        for _ in range(4):
            tip, name = self._tip()
            with self._strict():
                history = self._history(spk)
            if _hash(self._get("/blocks/tip/hash")) == name:
                break
        else:
            raise Unreachable(f"{self.url.netloc}: the chain keeps moving, no consistent view")
        with self._strict():
            return {"tip": tip, "tipHash": name, **self._read(spk.hex(), since, tip, history)}

    @staticmethod
    def _read(want: str, since: int, tip: int, history: list[dict]) -> dict:
        outputs, spends, txs = {}, {}, []
        for tx in {t["txid"]: t for t in history}.values():
            status = tx["status"]
            height = status["block_height"] if status["confirmed"] else None
            if height is None or since <= height <= tip:
                txs.append((_hash(tx["txid"]), height, tx))
        for txid, height, tx in txs:
            for n, out in enumerate(tx["vout"]):
                if out["scriptpubkey"] == want:
                    require(type(out["value"]) is int, "esplora: no value")
                    outputs[txid, n] = {"value": out["value"], "height": height}
        for txid, height, tx in txs:
            for vin in tx["vin"]:
                point = (vin.get("txid"), vin.get("vout"))
                if point in outputs:
                    spends[point] = {"txid": txid, "height": height, "pushes": pushes(
                        {"txinwitness": vin.get("witness") or [], "scriptSig": {"hex": vin.get("scriptsig") or ""}})}
        return {"outputs": outputs, "spends": spends}

    # --- wallet ------------------------------------------------------------------------------
    def coins(self, spk: bytes) -> dict:
        """Coins of an address: confirmed ones may be spent, the others are announced only."""
        tip, _ = self._tip()
        found = self._json(f"/scripthash/{hashlib.sha256(spk).hexdigest()}/utxo")
        free, coming = [], 0
        with self._strict():
            for u in found:
                if u["status"]["confirmed"] and u["status"]["block_height"] <= tip:
                    free.append({"txid": _hash(u["txid"]), "vout": int(u["vout"]), "value": int(u["value"])})
                else:
                    coming += int(u["value"])
        return {"coins": free, "pending": coming, "height": tip}

    def send(self, raw: bytes) -> str:
        self._check()
        return _hash(self._get("/tx", raw.hex()))

    def known(self, txid: str) -> bool:
        self._check()
        status, raw = self._ask("GET", f"/tx/{_hash(txid)}/status")
        if status == 404:
            return False
        if status != 200:
            raise Unreachable(f"{self.url.netloc}: no answer about a transaction ({status})")
        with self._strict():
            return type(json.loads(raw)["confirmed"]) is bool

    def _rpc(self, method: str, *params, **_):
        raise RpcError(f"{method}: not offered by this kind of server")
