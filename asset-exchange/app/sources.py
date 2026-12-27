"""Public networks read directly by the program that needs them: the wallet of each user, and the guardian.

Two servers of different companies for each chain. Answers the same questions as hub/nodes.py, so that nothing else in
the application changes. No server of GPUbnb is between a user and the blockchains: that one only has the order book
and the guardian."""
from __future__ import annotations

import threading
import time

from common import CONTRACTS, MODE, NETWORK_IDS, PROFILE, READ_ONLY, REAL, SPEED, Fail, Unreachable, require

from agent.safety import fee_now
from account_nodes import EthNode, SolNode
from account_terms import ACCOUNT_CHAINS
from electrum_node import ElectrumNode
from esplora_node import EsploraNode
import sol_leg
from pearl_node import PearlNode
from zcash_node import ZcashNode

SERVERS = {
    "bitcoin": ["https://mempool.space/signet/api", "https://blockstream.info/signet/api"],
    "ethereum": ["https://ethereum-sepolia-rpc.publicnode.com", "https://sepolia.gateway.tenderly.co"],
    "solana": ["https://api.devnet.solana.com", "https://solana-devnet.api.onfinality.io/public"],
}
# Asked when the second server of the chain refuses a call. Never for the first one: two views must stay independent.
SPARE = {"solana": "https://solana-devnet.gateway.tatum.io"}
if REAL:  # two companies for each coin; the certificate of each server is checked
    SERVERS = {
        "bitcoin": ["ssl://bitcoin.stackwallet.com:50002", "ssl://btc-electrum.cakewallet.com:50002"],
        "litecoin": ["ssl://litecoin.stackwallet.com:20063", "ssl://ltc-electrum.cakewallet.com:50002"],
        "dogecoin": ["ssl://dogecoin.stackwallet.com:50022", "ssl://electrum1.cipig.net:20060"],
        "bitcoin-cash": ["ssl://bch.imaginary.cash:50002", "ssl://bch.loping.net:50002"],
        "zcash": ["https://zec.rocks:443", "https://us.zec.stardust.rest:443"],
        "pearl": ["https://pearlchain.live", "https://blockbook.pearlresearch.ai"],
        "ethereum": ["https://ethereum-rpc.publicnode.com", "https://mainnet.gateway.tenderly.co"],
        "solana": ["https://api.mainnet-beta.solana.com", "https://solana-rpc.publicnode.com"],
    }
    SERVERS = {c: urls for c, urls in SERVERS.items() if c in NETWORK_IDS}
    SPARE = {"solana": "https://solana-mainnet.gateway.tatum.io"}
KEEP = 12  # seconds a view may be used again: free servers allow few calls


class SameHead:
    """Two honest Ethereum servers are often one block apart, so that their answers differ most of the time. Both are
    read at the newest block that both have: the comparison stays exact, hash included. Further apart than LAG, or
    with one server silent, each answers for itself, and the engine sees that they do not agree."""
    LAG = 2

    def __init__(self):
        self.servers, self.at, self.height, self.lock = [], float("-inf"), None, threading.Lock()

    def block(self, number: int):
        with self.lock:
            # The engine reads server 0, then server 1: the second one uses the height found for the first.
            if time.monotonic() - self.at > (3 if number == 0 else 30):
                try:
                    heights = [int(ask("eth_blockNumber"), 16) for ask in self.servers]
                    self.height = min(heights) if max(heights) - min(heights) <= self.LAG else None
                except Fail:
                    self.height = None
                self.at = time.monotonic()
            height = self.height
        ask = self.servers[number]
        return (ask("eth_getBlockByNumber", hex(height), False) if height is not None else None) \
            or ask("eth_getBlockByNumber", "latest", False)


class Checked:
    """JSON-RPC of an account chain. Nothing passes before the server has proved that it is on the test network."""

    head, number, spare = None, 0, None

    def __init__(self, node, network: str):
        self.rpc, self.network, self.good, self.lock = node.rpc, network, None, threading.Lock()
        self.method = "eth_chainId" if node.chain == "ethereum" else "getGenesisHash"

    def __call__(self, method, *params, **options):
        with self.lock:
            if self.good is None:
                found = self.rpc(self.method)
                require((str(int(found, 16)) if self.method == "eth_chainId" else found) == self.network,
                        f"not the network of {PROFILE}: refused")
                self.good = found
        if self.head and method == "eth_getBlockByNumber" and params[0] == "latest":
            return self.head.block(self.number)
        if method == self.method:
            return self.good
        try:
            return self.rpc(method, *params, **options)
        except Unreachable:
            if self.spare is None:
                raise
            return self.spare(method, *params, **options)


def open_nodes() -> dict[str, list]:
    require(PROFILE != "lab", "public servers are not for the laboratory")
    out = {}
    for chain, urls in SERVERS.items():
        kind = {"ethereum": EthNode, "solana": SolNode, "zcash": ZcashNode, "pearl": PearlNode}.get(chain, ElectrumNode if REAL else EsploraNode)
        name = {EsploraNode: "esplora", ElectrumNode: "electrum", ZcashNode: "light", PearlNode: "blockbook"}.get(kind, "public")
        out[chain] = [kind({"chain": chain, "kind": name, "url": u}) for u in urls]
        if chain in ACCOUNT_CHAINS:
            for node in out[chain]:
                node.rpc = Checked(node, CONTRACTS[chain]["network"])
            if chain in SPARE:
                other = kind({"chain": chain, "kind": "public", "url": SPARE[chain]})
                out[chain][1].rpc.spare = Checked(other, CONTRACTS[chain]["network"])
    head = SameHead()
    for number, node in enumerate(out.get("ethereum", ())):
        head.servers.append(node.rpc.rpc)
        node.rpc.head, node.rpc.number = head, number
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
        if op == "tip-time":
            return self._keep(("tip-time", chain, n), node.tip_time)
        if op == "scan":
            view = self._keep(("scan", chain, n, r["spk"], r["since"]), lambda: node.scan(bytes.fromhex(r["spk"]), r["since"]))
            return view | {"outputs": [[*p, o] for p, o in view["outputs"].items()],
                           "spends": [[*p, s | {"pushes": [x.hex() for x in s["pushes"]]}] for p, s in view["spends"].items()]}
        if op == "next-branch":
            return self._keep(("next-branch", chain, n), node.next_branch, 60)
        if op == "hash-at":
            return node.block_hash(r["height"])
        if op == "fee-now":
            return self._keep(("fee-now", chain, n), lambda: {"fee": fee_now(node)}, 60)["fee"]
        if op == "known":
            return node.known(r["txid"])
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
            if r["method"] == "getMultipleAccounts":  # the engine looks twice in a row
                return self._keep(("rpc", chain, n, repr(r["params"])), lambda: node.rpc(r["method"], *r["params"]))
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
        return {"speed": SPEED, "profile": PROFILE, **MODE, "chains": self._keep(("info", ""), load, 120)}
