#!/usr/bin/env python3
"""The profile of real coins, run whole on private nodes: same programs, same settings, coins WITHOUT value.

    unshare -Urnm bash -c 'ip link set lo up; exec python3 real_lab.py <nodes.json> <directory> <pace> <chain> <chain> -- <command ...>'

The wallet, the vault, the guardian and the book are the ones the user starts for real coins. Three things differ, put in
their place from outside by a module that only this trial creates: the addresses of the servers, the block that names each
network, and how often the programs look. The servers here speak the Electrum protocol over TLS, one in front of each node.
Runs only where there is no network but the loopback: nothing here can reach a real network.

<pace>: blocks come that many times faster than on the real networks; the file <directory>/pace changes it on the way.
The command gets HUB, A, B, C (directories), PA, PB, PC (ports) and GPUBNB_GATE."""
from __future__ import annotations

import hashlib
import json
import os
import random
import socketserver
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
from decimal import Decimal
from pathlib import Path

os.environ.setdefault("GPUBNB_BOARD", "off")  # never the shared book of the site
os.environ.update(GPUBNB_NETWORKS="main-private", GPUBNB_REAL_FUNDS="I-accept-to-lose-them", PYTHONDONTWRITEBYTECODE="1")
APP = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(APP), str(APP / "agent")]
from common import CHAINS, COIN, Fail, RpcError, require  # noqa: E402
import destination  # noqa: E402
import account_lab  # noqa: E402
account_lab.CHAIN_ID = 1  # the private Ethereum bears the number of the real one: this is what the real mode signs for
from lab_nodes import Daemon, EphemeralKey, Pair, free_port, require_isolation  # noqa: E402
from segwit_v0 import dsha  # noqa: E402

GATE, PAGES = 7600, {"a": 7611, "b": 7612, "c": 7613}
GIFT = {"bitcoin": COIN // 100, "litecoin": COIN, "dogecoin": 1000 * COIN, "bitcoin-cash": COIN // 5, "zcash": COIN // 50, "pearl": 10 * COIN,
        "ethereum": 3 * 10**16, "solana": 3 * 10**8}


def shim(nodes: dict, ports: dict, light: dict, pearl: dict, accounts: dict) -> str:
    """What the trial changes. Never part of the application."""
    genesis = {c: {0: pair.first.block_hash(0)} for c, pair in nodes.items() if c in ports}
    return f"""import sys
sys.path[:0] = [{str(APP)!r}, {str(APP / 'agent')!r}, {str(APP / 'test')!r}]
import common
common.TICK = 2
import electrum_node, sources
electrum_node.CHECKPOINTS.update({genesis!r})
sources.SERVERS = {{c: ["ssl://127.0.0.1:%d" % p for p in ports] for c, ports in {ports!r}.items()}}
if {light!r}:
    import light_lab, lightwalletd
    light_lab.NODES.update({light!r})
    lightwalletd.LightNode.call = light_lab.call
    sources.SERVERS["zcash"] = ["https://" + x for x in light_lab.NODES]
if {pearl!r}:
    import pearl_lab, pearl_node
    pearl_lab.NODES.update({pearl!r})
    pearl_node.PearlNode.ask = pearl_lab.ask
    sources.SERVERS["pearl"] = list(pearl_lab.NODES)
    pearl_node.GENESIS = {next(iter(pearl.values()), {}).get("genesis")!r}
if {accounts!r}:
    import time, account_nodes, light_lab
    from account_nodes import EthNode, JsonRpc
    GAS = {{"ethereum": 15 * 10**14, "solana": 5_000_000}}
    LEAST, MOST = {{"ethereum": 2 * 10**15, "solana": 5 * 10**7}}, {{"ethereum": 6 * 10**15, "solana": 16 * 10**7}}
    PORTS, was = {{}}, JsonRpc.__init__
    for c, it in {accounts!r}.items():
        common.CONTRACTS[c], common.NETWORK_IDS[c] = {{"network": it["network"], "address": it["contract"]}}, "mainnet"
        common.GAS[c], common.MINIMUM[c], common.MAXIMUM[c] = GAS[c], LEAST[c], MOST[c]
        sources.SERVERS[c] = ["https://%s%d.trial" % (c, i) for i in range(2)]
        PORTS.update(zip(sources.SERVERS[c], it["ports"]))
    sources.SPARE.clear()
    JsonRpc.__init__ = lambda self, spec: was(self, {{"rpcPort": PORTS[spec["url"]]}} if "url" in spec else spec)
    # Private blocks are dated twelve seconds apart whatever the real pace: the hour they were first seen instead.
    EthNode.tip_time = lambda self: light_lab.SEEN.setdefault(self.block("latest")["hash"], int(time.time()))
sources.KEEP = 1
from agent import safety
import safety as other
safety.EVERY = other.EVERY = 5
"""


class Index:
    """History of every script, as an Electrum server keeps it. Built from the blocks of one node."""

    def __init__(self, node):
        self.node, self.lock = node, threading.Lock()
        self.names, self.past, self.owner = [], {}, {}

    @staticmethod
    def key(spk: str) -> str:
        return hashlib.sha256(bytes.fromhex(spk)).digest()[::-1].hex()

    def touch(self, tx, height, past, owner):
        keys = set()
        for vin in tx["vin"]:
            keys.add(owner.get((vin.get("txid"), vin.get("vout"))) or self.owner.get((vin.get("txid"), vin.get("vout"))))
        for out in tx["vout"]:
            key = self.key(out["scriptPubKey"]["hex"])
            owner[tx["txid"], out["n"]] = key
            keys.add(key)
        for key in keys - {None}:
            past.setdefault(key, []).append({"tx_hash": tx["txid"], "height": height})

    def of(self, key: str) -> list:
        with self.lock:
            tip = self.node.height()
            if self.names and (len(self.names) > tip + 1 or self.node.block_hash(len(self.names) - 1) != self.names[-1]):
                self.names, self.past, self.owner = [], {}, {}
            for height in range(len(self.names), tip + 1):
                name = self.node.block_hash(height)
                for tx in self.node.block_txs(name) if height else []:
                    self.touch(tx, height, self.past, self.owner)
                self.names.append(name)
            waiting, owner = {}, {}
            for txid in self.node.mempool():
                try:
                    self.touch(self.node.tx(txid), 0, waiting, owner)
                except RpcError:
                    continue
            return self.past.get(key, []) + waiting.get(key, [])


def merkle(ids: list[str], position: int) -> list[str]:
    row, branch = [bytes.fromhex(x)[::-1] for x in ids], []
    while len(row) > 1:
        row += [row[-1]] * (len(row) % 2)
        branch.append(row[position ^ 1][::-1].hex())
        row, position = [dsha(row[i] + row[i + 1]) for i in range(0, len(row), 2)], position // 2
    return branch


class Electrum:
    def __init__(self, node):
        self.node, self.index = node, Index(node)

    def header(self, height):
        return self.node.rpc("getblockheader", self.node.block_hash(height), False)

    def answer(self, method: str, p: list):
        rpc, name = self.node.rpc, method.removeprefix("blockchain.")
        if name == "server.version":
            return ["trial", "1.4"]
        if name == "headers.subscribe":
            tip = self.node.height()
            return {"height": tip, "hex": self.header(tip)}
        if name == "block.header":
            return self.header(p[0])
        if name == "estimatefee":
            return -1
        if name == "relayfee":
            return float(rpc("getnetworkinfo")["relayfee"])
        if name == "scripthash.get_history":
            return self.index.of(p[0])
        if name == "scripthash.listunspent":
            out, spent = [], set()
            txs = [(self.node.tx(h["tx_hash"]), h["height"]) for h in self.index.of(p[0])]
            for tx, _ in txs:
                spent |= {(v.get("txid"), v.get("vout")) for v in tx["vin"]}
            for tx, height in txs:
                out += [{"tx_hash": tx["txid"], "tx_pos": o["n"], "height": height, "value": int(Decimal(str(o["value"])) * COIN)}
                        for o in tx["vout"] if Index.key(o["scriptPubKey"]["hex"]) == p[0] and (tx["txid"], o["n"]) not in spent]
            return out
        if name == "transaction.get":
            return rpc("getrawtransaction", p[0], 0)
        if name == "transaction.get_merkle":
            ids = rpc("getblock", self.node.block_hash(p[1]), 1)["tx"]
            return {"pos": ids.index(p[0]), "merkle": merkle(ids, ids.index(p[0])), "block_height": p[1]}
        if name == "transaction.broadcast":
            return rpc("sendrawtransaction", p[0])
        raise RpcError(f"unknown method {method}")

    def listen(self, context) -> int:
        server = self

        class One(socketserver.StreamRequestHandler):
            def handle(self):
                try:
                    with context.wrap_socket(self.request, server_side=True) as wire, wire.makefile("rwb") as file:
                        for line in file:
                            r = json.loads(line)
                            try:
                                reply = {"result": server.answer(r["method"], r["params"])}
                            except (Fail, ValueError) as error:
                                reply = {"error": {"code": 1, "message": str(error)}}
                            file.write(json.dumps({"id": r["id"], **reply}).encode() + b"\n")
                            file.flush()
                except (OSError, ValueError):
                    pass

        class Many(socketserver.ThreadingTCPServer):
            daemon_threads, allow_reuse_address = True, True
        port = free_port()
        threading.Thread(target=Many(("127.0.0.1", port), One).serve_forever, daemon=True).start()
        return port


def miner(pair: Pair, chain: str, root: Path, lock, stop):
    """Blocks come by luck, as on a real network, only faster. Nothing else may go to sleep: a last block that is too old
    stops every new deposit."""
    while not stop.is_set():
        pace = float((root / "pace").read_text())
        if stop.wait(random.expovariate(1) * CHAINS[chain]["seconds"] / pace):
            return
        try:
            with lock:
                pair.gossip()
                pair.mine(1)
        except Fail as error:
            print("miner", chain, error, flush=True)


def give(pair: Pair, chain: str, text: str, value: int) -> None:
    if chain == "ethereum":
        pair._pay(destination.parse(chain, text), value)  # pylint: disable=protected-access
        return
    if chain == "solana":
        pair.give(destination.parse(chain, text).hex(), value)
        return
    if chain in ("zcash", "pearl"):
        pair.first.send(pair.first.coinbase_spend([(value, destination.parse(chain, text))])[1])
        return
    decoded = pair.first.rpc("decodescript", destination.parse(chain, text).hex())
    pair.first.rpc("sendtoaddress", decoded.get("address") or decoded["addresses"][0], str(Decimal(value) / COIN))


def helper(pairs, root, stop):
    """Gives coins without value to each wallet that has none, once."""
    given, waiting = set(), []
    for line in (root / "hub.log").read_text().splitlines():  # the guardian pays the network fees of what it sends
        if line.startswith("fees "):
            _, chain, text = line.split()
            waiting.append((chain, text, {"ethereum": 5 * 10**15, "solana": 5 * 10**7}[chain]))
    while not stop.wait(1):
        for one in list(waiting):
            chain, text, value = one
            try:
                give(pairs[chain], chain, text, value)
                waiting.remove(one)
            except Fail as error:  # asked again a second later
                print("gift", chain, str(error)[:200], flush=True)
        for who, port in PAGES.items():
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=20) as r:
                    state = json.load(r)
            except (OSError, ValueError):
                continue
            for chain, b in (state.get("balances") or {}).items():
                if b.get("ok") and (who, chain) not in given:
                    require(state["mode"] == "REAL" and state["realFunds"] is True, "the page must say that coins are real")
                    given.add((who, chain))
                    waiting.append((chain, b["receive"], GIFT[chain]))


def main():
    split = sys.argv.index("--")
    config, root, pace, *chains = sys.argv[1:split]
    command = sys.argv[split + 1:]
    require_isolation()
    root, stop = Path(root), threading.Event()
    root.mkdir(mode=0o700, parents=True)
    (root / "pace").write_text(pace)
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "2", "-subj",
                    "/CN=trial", "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", root / "key.pem", "-out", root / "cert.pem"],
                   check=True, capture_output=True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(root / "cert.pem", root / "key.pem")
    config, pairs, ports, light, pearl, accounts, threads, children = json.loads(Path(config).read_text()), {}, {}, {}, {}, {}, [], []
    try:
        for chain in chains:
            if chain in account_lab.PAIRS:
                pairs[chain] = pair = account_lab.PAIRS[chain](config[chain], root)
                if chain == "ethereum":
                    pair.mine(70)
                    pair.contract = pair.deploy()
                    threads.append(threading.Thread(target=miner, args=(pair, chain, root, threading.Lock(), stop), daemon=True))
                accounts[chain] = {"network": pair.network if chain == "solana" else str(account_lab.CHAIN_ID), "contract": pair.contract,
                                   "ports": [n.spec["rpcPort"] for n in pair.nodes]}
                continue
            extra = {"miner_key": EphemeralKey(root, f"miner-{chain}")} if chain in ("zcash", "pearl") else {}
            nodes = [Daemon(kind, path, root / f"{chain}{i}", activations=(more or [None])[0], **extra).start()
                     for i, (kind, path, *more) in enumerate(config[chain])]
            pairs[chain] = pair = Pair(*nodes)
            pair.link()
            want = 440 if chain == "litecoin" else 130
            while pair.first.height() < want:
                pair.mine(min(50, want - pair.first.height()))
            if chain == "zcash":
                light.update({f"127.0.0.{i + 1}:1": n.spec for i, n in enumerate(nodes)})
            elif chain == "pearl":
                first = nodes[0].rpc("getblockhash", 0)
                pearl.update({u: n.spec | {"genesis": first} for u, n in zip(("https://pearlchain.live", "https://blockbook.pearlresearch.ai"), nodes)})
            else:
                ports[chain] = [Electrum(n).listen(context) for n in nodes]
            threads.append(threading.Thread(target=miner, args=(pair, chain, root, threading.Lock(), stop), daemon=True))
        (root / "shim").mkdir()
        (root / "shim" / "sitecustomize.py").write_text(shim(pairs, ports, light, pearl, accounts))
        env = os.environ | {"PYTHONPATH": str(root / "shim"), "SSL_CERT_FILE": str(root / "cert.pem"), "GPUBNB_GATE": str(GATE),
                            "HUB": str(root / "hub"), **{k.upper(): str(root / k) for k in PAGES}, **{"P" + k.upper(): str(p) for k, p in PAGES.items()}}

        def start(name, *args):
            with open(root / f"{name}.log", "ab") as log:
                children.append(subprocess.Popen(args, env=env, stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True))
            for _ in range(120):
                if "ready" in (root / f"{name}.log").read_text():
                    return
                time.sleep(0.5)
            raise Fail(f"{name} did not start: " + (root / f"{name}.log").read_text()[-1500:])
        start("hub", "python3", str(APP / "hub" / "watch.py"), str(root / "hub"))
        start("gate", "node", str(APP / "hub" / "gateway.mjs"), str(root / "hub"), str(GATE))
        for who, port in PAGES.items():
            (root / who).mkdir(mode=0o700)
            start(who, "node", str(APP / "agent" / "server.mjs"), str(root / who), str(port))
        threads.append(threading.Thread(target=helper, args=(pairs, root, stop), daemon=True))
        for t in threads:
            t.start()
        code = subprocess.run(command, env=env, check=False).returncode
    finally:
        stop.set()
        for child in children:
            child.terminate()
        time.sleep(2)
        for pair in pairs.values():
            pair.stop()
    print("exit", code, flush=True)
    sys.exit(code)


if __name__ == "__main__":
    os.umask(0o077)
    main()
