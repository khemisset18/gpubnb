"""Public test networks read directly by the program that needs them: the wallet of each user, and the guardian.

Two servers of different companies for each chain. Answers the same questions as hub/nodes.py, so that nothing else in
the application changes. No server of GPUbnb is between a user and the blockchains: that one only has the order book
and the guardian."""
from __future__ import annotations

import threading
import time

from common import CONTRACTS, NETWORK_IDS, PROFILE, READ_ONLY, SPEED, Fail, Unreachable, require

from account_nodes import EthNode, SolNode
from account_terms import ACCOUNT_CHAINS
from esplora_node import EsploraNode
import sol_leg

SERVERS = {
    "bitcoin": ["https://mempool.space/signet/api", "https://blockstream.info/signet/api"],
    "ethereum": ["https://ethereum-sepolia-rpc.publicnode.com", "https://sepolia.gateway.tenderly.co"],
    "solana": ["https://api.devnet.solana.com", "https://solana-devnet.gateway.tatum.io"],
}
KEEP = 12  # seconds a view may be used again: free servers allow few calls


class Checked:
    """JSON-RPC of an account chain. Nothing passes before the server has proved that it is on the test network."""

    def __init__(self, node, network: str):
        self.rpc, self.network, self.good, self.lock = node.rpc, network, None, threading.Lock()
        self.method = "eth_chainId" if node.chain == "ethereum" else "getGenesisHash"

    def __call__(self, method, *params, **options):
        with self.lock:
            if self.good is None:
                found = self.rpc(self.method)
                require((str(int(found, 16)) if self.method == "eth_chainId" else found) == self.network,
                        "not the test network: refused")
                self.good = found
        return self.good if method == self.method else self.rpc(method, *params, **options)


def open_nodes() -> dict[str, list]:
    require(PROFILE == "public-test", "public servers are only for the public test networks")
    out = {}
    for chain, urls in SERVERS.items():
        kind = {"ethereum": EthNode, "solana": SolNode}.get(chain, EsploraNode)
        out[chain] = [kind({"chain": chain, "kind": "esplora" if kind is EsploraNode else "public", "url": u}) for u in urls]
        if chain in ACCOUNT_CHAINS:
            for node in out[chain]:
                node.rpc = Checked(node, CONTRACTS[chain]["network"])
    return out


class Sources:
    def __init__(self, nodes: dict | None = None):
        self.nodes, self.kept, self.lock = nodes or open_nodes(), {}, threading.Lock()
        self.locks: dict = {}

    def _keep(self, key, load, seconds=KEEP):
        with self.lock:
            mine = self.locks.setdefault(key, threading.Lock())
        with mine:  # the same question asked twice at once is sent once
            at, value = self.kept.get(key, (0, None))
            if value is None or time.monotonic() - at > seconds:
                value = load()
                self.kept[key] = (time.monotonic(), value)
            return value

    def _first(self, chain: str, ask):
        """Balances: one server is enough, the other one when it does not answer."""
        for last, node in enumerate(self.nodes[chain], 1):
            try:
                return ask(node)
            except Unreachable:
                if last == len(self.nodes[chain]):
                    raise
        raise AssertionError

    def answer(self, r: dict):
        op = r["op"]
        if op == "info":
            return self.info()
        require(r["chain"] in self.nodes and r.get("node", 0) in (0, 1), "unknown chain or node")
        chain, n = r["chain"], r.get("node", 0)
        node = self.nodes[chain][n]
        if op == "height":
            return node.height()
        if op == "scan":
            view = self._keep(("scan", chain, n, r["spk"], r["since"]), lambda: node.scan(bytes.fromhex(r["spk"]), r["since"]))
            return view | {"outputs": [[*p, o] for p, o in view["outputs"].items()],
                           "spends": [[*p, s | {"pushes": [x.hex() for x in s["pushes"]]}] for p, s in view["spends"].items()]}
        if op == "send":
            try:
                return node.send(bytes.fromhex(r["raw"]))
            finally:
                self.forget(chain)
        if op == "coins":
            require(chain not in ACCOUNT_CHAINS, "not a coin chain")
            found = self._keep(("coins", chain, r["spk"]), lambda: self._first(chain, lambda x: x.coins(bytes.fromhex(r["spk"]))))
            return found | {"coins": [dict(c) for c in found["coins"]]}
        if op == "balance":
            return self._keep(("balance", chain, r["address"]), lambda: self._first(chain, lambda x: self._balance(x, r["address"])))
        if op == "rpc":
            require(r["method"] in READ_ONLY, "method not allowed")
            if r["method"] in ("eth_sendRawTransaction", "sendTransaction"):
                self.forget(chain)
            return node.rpc(r["method"], *r["params"])
        raise Fail("not on public networks")

    def forget(self, chain: str) -> None:
        with self.lock:
            for key in [k for k in self.kept if k[1] == chain]:
                self.kept.pop(key, None)

    @staticmethod
    def _balance(node, address: str) -> int:
        if node.chain == "ethereum":
            return int(node.rpc("eth_getBalance", "0x" + address, "latest"), 16)
        return node.rpc("getBalance", sol_leg.b58(bytes.fromhex(address)), {"commitment": "finalized"})["value"]

    def _state(self, node) -> dict:
        try:
            return {"software": node.spec["url"].split("/")[2], "height": node.height(), "ok": True}
        except Fail as error:
            return {"software": node.spec["url"].split("/")[2], "height": None, "ok": False, "problem": str(error)[:120]}

    def info(self) -> dict:
        def load():
            found, threads = {}, []
            for chain, nodes in self.nodes.items():
                for n, node in enumerate(nodes):
                    def look(key=(chain, n), node=node):
                        found[key] = self._state(node)
                    threads.append(threading.Thread(target=look, daemon=True))
            for t in threads:
                t.start()
            for t in threads:
                t.join(45)
            return {chain: {"nodes": [found.get((chain, n), {"software": "?", "height": None, "ok": False}) for n in (0, 1)],
                            "networkId": NETWORK_IDS[chain], "active": True, "problem": None,
                            "contract": CONTRACTS.get(chain, {}).get("address"), "network": CONTRACTS.get(chain, {}).get("network")}
                    for chain in self.nodes}
        return {"speed": SPEED, "profile": PROFILE, "mode": "TEST", "realFunds": False, "chains": self._keep(("info", ""), load, 40)}
