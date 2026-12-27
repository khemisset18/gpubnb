#!/usr/bin/env python3
"""The test networks of the two-computer trial: real nodes, blocks, faucet and guardian. Coins without any value.

    nodes.py <nodes.json> <directory> [chain ...]

Runs inside a network namespace that only has a loopback: no node can reach, or be reached from, any network. The
only door is the Unix socket <directory>/hub.sock, used by gateway.mjs. Everything is kept in <directory>: after a
shutdown the same chains go on.

Blocks: mined at the nominal pace of each chain, SPEED times faster, while a swap or a payment is waiting; nothing is
mined when nobody needs it. After a stop during a swap the missing time is caught up, as real chains never wait.
"""
from __future__ import annotations

import json
import os
import signal
import sys
import threading
import time
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import CHAINS, COIN, FAUCET, PROFILE, READ_ONLY, SPEED, Fail, network_id, require, serve, write_json  # noqa: E402

import account_lab  # noqa: E402
import eth_leg  # noqa: E402
import sol_leg  # noqa: E402
from account_nodes import JsonRpc  # noqa: E402
from account_terms import ACCOUNT_CHAINS  # noqa: E402
from agent.safety import fee_now  # noqa: E402
from guardian import FINAL, Courier, Guardian  # noqa: E402
from watching import Keeper  # noqa: E402
from lab_nodes import Daemon, EphemeralKey, FileKey, Node, Pair, atomic, require_isolation  # noqa: E402
from signer_service import SolanaKey  # noqa: E402

CATCH_UP = 3 * 3600  # real seconds: more than the longest swap


PORTS = threading.Lock()  # free_port() does not expect several threads


class SavedDaemon(Daemon):
    def __init__(self, kind, binary, root, **options):
        saved = root / "daemon.json"
        if not saved.exists():
            with PORTS:
                super().__init__(kind, binary, root, **options)
            write_json(saved, {"spec": self.spec, "p2p": self.p2p})
            return
        old = json.loads(saved.read_text())
        self.binary, self.extra, self.dir, self.process = str(binary), [], root, None
        self.p2p, self.activations = old["p2p"], options.get("activations") or {"NU5": 1, "NU7": 2}
        Node.__init__(self, old["spec"])  # pylint: disable=non-parent-init-called


class SavedEthDaemon(account_lab.EthDaemon):
    def __init__(self, kind, binary, root, genesis):
        saved = root / "daemon.json"
        if not saved.exists():
            super().__init__(kind, binary, root, genesis)
            write_json(saved, {"spec": self.spec, "auth": self.auth})
            return
        old = json.loads(saved.read_text())
        self.binary, self.dir, self.genesis_file, self.auth = str(binary), root, genesis, old["auth"]
        self.secret = bytes.fromhex((root / "jwt").read_text())
        account_lab.EthNode.__init__(self, old["spec"])  # pylint: disable=non-parent-init-called
        self.engine_rpc = JsonRpc({"rpcPort": self.auth})


class SavedEth(account_lab.EthPair):
    """The laboratory plays the consensus client: it must remember every block it had built."""

    def __init__(self, config, root: Path):  # pylint: disable=super-init-not-called
        self.book, saved = root / "ethereum-blocks.jsonl", root / "ethereum.json"
        account_lab.EthDaemon, original = SavedEthDaemon, account_lab.EthDaemon
        try:
            if not saved.exists():
                for left in root.glob("ethereum*"):  # a first start that was interrupted
                    raise Fail(f"incomplete Ethereum network in {left}: use a new directory")
                super().__init__(config, root)
                self.book.write_text("".join(json.dumps(b) + "\n" for b in self.chain))
                write_json(saved, {"contract": self.contract})
                return
            self.faucet = FileKey(root / "faucet-ethereum.pem")
            self.faucet_address = eth_leg.address(self.faucet.public)
            genesis = root / "ethereum-genesis.json"
            self.nodes = [SavedEthDaemon(k, p, root / f"ethereum{i}", genesis) for i, (k, p) in enumerate(config)]
        finally:
            account_lab.EthDaemon = original
        self.first, self.second, self.frozen, self.load, self.burner = *self.nodes, set(), 0, None
        self.network, self.contract = str(account_lab.CHAIN_ID), json.loads(saved.read_text())["contract"]
        lines = self.book.read_text().split("\n")
        self.chain = [json.loads(line) for line in lines[:-1]]  # a torn last line was never announced
        self.book.write_text("".join(json.dumps(b) + "\n" for b in self.chain))
        for node in self.nodes:
            node.start()
        self.sync()
        self.nonce = int(self.first.rpc("eth_getTransactionCount", "0x" + self.faucet_address, "pending"), 16)

    def _block(self, busy):
        out = super()._block(busy)
        if self.book.exists():
            with open(self.book, "a") as f:
                f.write(json.dumps(self.chain[-1]) + "\n")
        return out

    def stop(self):
        for node in self.nodes:  # and keep the faucet key: the network starts again
            node.stop()


class SavedSol(account_lab.SolPair):
    def __init__(self, config, root: Path):  # pylint: disable=super-init-not-called
        saved = root / "solana.json"
        if not saved.exists():
            super().__init__(config, root)
            write_json(saved, {"contract": self.contract, "command": self.validator.command, "port": self.validator.port,
                               "version": self.first.spec["version"], "sha256": self.first.spec["sha256"]})
            return
        old = json.loads(saved.read_text())
        self.faucet, self.contract = SolanaKey(root / "faucet-solana.pem"), old["contract"]
        self.validator = object.__new__(account_lab.Validator)
        self.validator.dir, self.validator.port, self.validator.command = root / "solana", old["port"], old["command"]
        self.validator.rpc = JsonRpc({"rpcPort": old["port"]})
        self.validator.start()
        self.nodes = [account_lab.Relay(old["port"], old["version"], old["sha256"]).start() for _ in range(2)]
        self.first, self.second = self.nodes
        self.frozen = account_lab._Frozen()  # pylint: disable=protected-access
        self.network = self.first.genesis()

    def stop(self):
        for n in self.nodes:
            n.stop()
        self.validator.stop()  # and keep the faucet key


class Index:
    """Coins of every script of one chain, built from its blocks. Rebuilt when the chain changes its past."""

    def __init__(self, node: Node):
        self.node, self.lock = node, threading.Lock()
        self.reset()

    def reset(self):
        self.hashes, self.coins, self.owner = [], {}, {}

    def update(self):
        tip = self.node.height()
        if self.hashes and (len(self.hashes) > tip + 1 or self.node.block_hash(len(self.hashes) - 1) != self.hashes[-1]):
            self.reset()
        for height in range(len(self.hashes), tip + 1):
            block = self.node.block_hash(height)
            for tx in self.node.block_txs(block) if height else []:
                self.apply(tx, height)
            self.node.blocks.pop(block, None)
            self.hashes.append(block)

    def apply(self, tx, height):
        for vin in tx["vin"]:
            point = (vin.get("txid"), vin.get("vout"))
            spk = self.owner.pop(point, None)
            if spk:
                self.coins[spk].pop(point, None)
        reward = "coinbase" in tx["vin"][0] if tx["vin"] else True
        for n, out in enumerate(tx["vout"]):
            spk, point = out["scriptPubKey"]["hex"], (tx["txid"], n)
            self.owner[point] = spk
            self.coins.setdefault(spk, {})[point] = {"value": atomic(out["value"]), "height": height, "reward": reward}

    def of(self, spk: str) -> dict:
        with self.lock:
            self.update()
            coins, spent, coming = dict(self.coins.get(spk, {})), set(), 0
            for txid in self.node.mempool():
                try:
                    tx = self.node.tx(txid)
                except Fail:
                    continue
                spent |= {(v.get("txid"), v.get("vout")) for v in tx["vin"]}
                coming += sum(atomic(o["value"]) for o in tx["vout"] if o["scriptPubKey"]["hex"] == spk)
            tip = len(self.hashes) - 1
            free = [{"txid": t, "vout": n, "value": c["value"]} for (t, n), c in coins.items()
                    if (t, n) not in spent and (not c["reward"] or tip - c["height"] >= 100)]
            return {"coins": free, "pending": coming, "height": tip}


class Chain:
    def __init__(self, name: str, config: list, root: Path):
        self.name, self.lock, self.owed, self.at = name, threading.RLock(), 0.0, time.monotonic()
        self.needed = time.monotonic()  # last time somebody waited for a block here
        self.index = None
        if name in ACCOUNT_CHAINS:
            first = not (root / f"{name}.json").exists()
            self.pair = {"ethereum": SavedEth, "solana": SavedSol}[name](config, root)
            if first:
                self.pair.mine(2 if name == "solana" else 70)
            return
        extra = {}
        if name in ("zcash", "pearl"):
            path = root / f"miner-{name}.pem"
            extra["miner_key"] = FileKey(path) if path.exists() else EphemeralKey(root, f"miner-{name}")
        nodes = []
        for i, (kind, path, *heights) in enumerate(config):
            if name == "zcash" and heights:
                extra["activations"] = heights[0]
            nodes.append(SavedDaemon(kind, path, root / f"{name}{i}", **extra).start())
        self.pair = Pair(*nodes)
        self.pair.link()
        want = 440 if name == "litecoin" else 130
        while self.pair.first.height() < want:
            self.pair.mine(min(50, want - self.pair.first.height()))
        self.pair.sync()
        self.index = Index(nodes[0])

    def mine(self, n: int):
        with self.lock:
            self.pair.mine(n)

    def give(self, to: str, value: int):
        with self.lock:
            first = self.pair.first
            if self.name in ACCOUNT_CHAINS:
                self.pair.give(to, value)
            elif self.name in ("zcash", "pearl"):
                first.send(first.coinbase_spend([(value, bytes.fromhex(to))])[1])
            else:
                kind = {"bitcoin": "segwit", "litecoin": "segwit"}.get(self.name)
                spk = bytes.fromhex(to)
                decoded = first.rpc("decodescript", to)
                address = decoded.get("address") or (decoded.get("addresses") or [None])[0]
                require(address and (kind is None or spk[:2] == b"\0\x14"), "address refused")
                first.rpc("sendtoaddress", address, str(Decimal(value) / COIN))
            self.needed = time.monotonic()


class Hub:
    def __init__(self, config: dict, root: Path, names: list[str]):
        self.root, self.chains, self.guards, self.given = root, {}, {}, {}
        self.stop, self.problems, self.clock = threading.Event(), {}, root / "clock.json"
        self.guard_lock = threading.Lock()
        errors = []

        def start(name):
            try:
                self.chains[name] = Chain(name, config[name], root)
            except Exception as error:  # pylint: disable=broad-except
                errors.append(f"{name}: {error}")
        # One after the other for the heavy ones, or a small computer runs out of memory while they all start.
        light = [threading.Thread(target=start, args=(n,)) for n in names if n not in ACCOUNT_CHAINS]
        for t in light:
            t.start()
        for t in light:
            t.join()
        for n in names:
            if n in ACCOUNT_CHAINS:
                start(n)
        if errors:
            self.close()
            raise Fail("; ".join(errors))
        self.courier, self.keeper = Courier(root / "courier"), Keeper(root)
        for name in ACCOUNT_CHAINS:
            if name in self.chains and self._balance(name, self.courier.addresses[name]) < FAUCET[name] // 5:
                self.chains[name].give(self.courier.addresses[name], FAUCET[name])
        (root / "guards").mkdir(exist_ok=True)
        for folder in (root / "guards").iterdir():
            if not (folder / "over").exists():
                try:
                    self._watch(folder)
                except (Fail, KeyError, OSError, TypeError, ValueError) as error:  # one bad file leaves the others alone
                    print(folder.name, f"unreadable package: {error}"[:300], flush=True)

    # --- guardian ----------------------------------------------------------------------------
    def _watch(self, folder: Path):
        terms = json.loads((folder / "package.json").read_text())["terms"]
        nodes = {leg: self.chains[terms[leg]].pair.nodes for leg in ("long", "short")}
        self.guards[folder.name] = Guardian(folder, self.courier, nodes=nodes)

    def guard(self, key: str, package: dict, r: dict) -> dict:
        require(all(package["terms"][leg] in self.chains for leg in ("long", "short")), "unknown chain")
        folder = self.root / "guards" / Path(key).name
        with self.guard_lock:
            self.keeper.admit(key, folder, r)
            Guardian.install(folder, package)
            self.keeper.admitted(folder, r["number"])
            if not (folder / "over").exists():
                self._watch(folder)
        return {"points": package["points"], "receipt": self.keeper.receipt(key, folder, r.get("nonce"))}

    def _guard_round(self):
        if (self.root / "guardian.off").exists():  # test/failures.sh: this guardian fails, its networks go on
            return
        for key, guardian in list(self.guards.items()):
            try:
                state = guardian.tick()
                self.problems.pop(key, None)
                self.keeper.looked(key, guardian.package, next(
                    (f"{s.chain}: no server answers" for s in guardian.side.values() if not s.views), None))
            except Exception as error:  # pylint: disable=broad-except
                self.problems[key] = str(error)[:200]
                self.keeper.looked(key, guardian.package, str(error)[:200])
                continue
            if state["notes"]:
                print(time.strftime("%H:%M:%S"), key, state["notes"], flush=True)
                with open(guardian.dir / "actions.log", "a") as f:
                    f.write(json.dumps({"at": int(time.time()), "notes": state["notes"]}) + "\n")
            if state["state"] in FINAL and self.guards.get(key) is guardian:
                (guardian.dir / "over").write_text(state["state"])
                del self.guards[key]

    # --- blocks ------------------------------------------------------------------------------
    def _wanted(self, chain: Chain) -> bool:
        if any(chain.name in (g.terms["long"], g.terms["short"]) for g in list(self.guards.values())):
            return True
        try:
            if chain.name != "solana" and chain.pair.first.mempool():
                chain.needed = time.monotonic()
        except Fail:
            pass
        return time.monotonic() - chain.needed < 120

    def _mine_round(self, chain: Chain):
        now = time.monotonic()
        passed, chain.at = now - chain.at, now
        if chain.name == "solana" or not self._wanted(chain):
            chain.owed = 0
            return
        chain.owed += passed * SPEED / CHAINS[chain.name]["seconds"]
        if int(chain.owed):
            n = min(int(chain.owed), 25)
            chain.mine(n)
            chain.owed -= n

    def _miner(self, chain: Chain):
        while not self.stop.wait(0.5):
            try:
                self._mine_round(chain)
                self.problems.pop(chain.name, None)
            except Exception as error:  # pylint: disable=broad-except
                self.problems[chain.name] = str(error)[:200]
                with chain.lock:
                    for node in chain.pair.nodes:  # a node that died comes back by itself
                        if node.process.poll() is not None and not self.stop.is_set():
                            try:
                                node.start()
                            except Exception:  # pylint: disable=broad-except
                                continue
                    chain.pair.link()

    def run(self):
        if self.clock.exists() and self.guards:  # swaps were running: the world did not stop with this computer
            away = min(CATCH_UP, time.time() - json.loads(self.clock.read_text()))
            for chain in self.chains.values():
                chain.owed = away * SPEED / CHAINS[chain.name]["seconds"]
            print(f"catching up {int(away)} s", flush=True)
        for chain in self.chains.values():
            chain.at = time.monotonic()
            threading.Thread(target=self._miner, args=(chain,), daemon=True).start()
        while not self.stop.wait(1.5):
            self._guard_round()
            write_json(self.clock, time.time())

    # --- requests ----------------------------------------------------------------------------
    def _balance(self, name: str, address: str) -> int:
        return self.chains[name].pair.balance(address)

    def _node(self, r):
        chain = self.chains.get(r["chain"])
        require(chain is not None and r.get("node", 0) in (0, 1), "unknown chain or node")
        return chain, chain.pair.nodes[r.get("node", 0)]

    def answer(self, r: dict):
        op = r["op"]
        if op == "info":
            return self.info()
        if op == "guard":
            return self.guard(r["id"], r["package"], r)
        if op == "guard-state":
            folder = self.root / "guards" / Path(r["id"]).name
            log = folder / "actions.log"
            return {"known": folder.exists(), "over": (folder / "over").exists(),
                    "receipt": self.keeper.receipt(r["id"], folder, r["nonce"]) if r.get("nonce") else None,
                    "actions": [json.loads(x) for x in log.read_text().splitlines()[-5:]] if log.exists() else []}
        chain, node = self._node(r)
        if op == "height":
            return node.height()
        if op == "waiting":  # somebody waits for a time-lock that no guardian knows about
            chain.needed = time.monotonic()
            return True
        if op == "scan":
            view = node.scan(bytes.fromhex(r["spk"]), r["since"])
            view["outputs"] = [[*p, o] for p, o in view["outputs"].items()]
            view["spends"] = [[*p, s | {"pushes": [x.hex() for x in s["pushes"]]}] for p, s in view["spends"].items()]
            return view
        if op == "hash-at":
            return node.block_hash(r["height"])
        if op == "fee-now":
            return fee_now(node)
        if op == "known":
            return node.known(r["txid"])
        if op == "send":
            chain.needed = time.monotonic()
            return node.send(bytes.fromhex(r["raw"]))
        if op == "next-branch":
            return node.next_branch()
        if op == "coins":
            require(chain.index is not None, "not a coin chain")
            return chain.index.of(r["spk"])
        if op == "balance":
            return self._balance(chain.name, r["address"])
        if op == "rpc":
            require(r["method"] in READ_ONLY, "method not allowed")
            if r["method"] in ("eth_sendRawTransaction", "sendTransaction"):
                chain.needed = time.monotonic()
            return node.rpc(r["method"], *r["params"])
        if op == "faucet":
            return self.faucet(chain, r["to"])
        raise Fail("unknown operation")

    def faucet(self, chain: Chain, to: str):
        bytes.fromhex(to)
        last = self.given.get((chain.name, to), 0)
        require(time.time() - last > 60, "faucet: one payment per minute and per address")
        self.given[chain.name, to] = time.time()
        chain.give(to, FAUCET[chain.name])
        return {"value": str(FAUCET[chain.name])}

    def info(self):
        chains = {}
        for name, chain in self.chains.items():
            nodes = []
            for n in chain.pair.nodes:
                try:
                    nodes.append({"software": n.spec["version"][:60], "height": n.height(), "ok": True})
                except Fail:
                    nodes.append({"software": n.spec["version"][:60], "height": None, "ok": False})
            chains[name] = {"nodes": nodes, "networkId": network_id(name), "active": self._wanted(chain),
                            "seconds": CHAINS[name]["seconds"] / SPEED if name != "solana" else 0.4,
                            "contract": getattr(chain.pair, "contract", None), "network": getattr(chain.pair, "network", None),
                            "problem": self.problems.get(name)}
        return {"speed": SPEED, "profile": PROFILE, "chains": chains, "watching": len(self.guards), "mode": "TEST", "realFunds": False,
                "guardian": self.keeper.public}

    def close(self):
        self.stop.set()
        threads = [threading.Thread(target=c.pair.stop) for c in self.chains.values()]
        for t in threads:
            t.start()
        for t in threads:
            t.join()


def main():
    os.umask(0o077)
    require(PROFILE == "lab", "these are the laboratory networks")
    require_isolation()
    config, root = json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2])
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    hub = Hub(config, root, sys.argv[3:] or list(config))
    signal.signal(signal.SIGTERM, lambda *_: hub.stop.set())
    signal.signal(signal.SIGINT, lambda *_: hub.stop.set())
    threading.Thread(target=serve, args=(root / "hub.sock", hub.answer), daemon=True).start()
    print("ready", flush=True)
    try:
        hub.run()
    finally:
        hub.close()
        (root / "hub.sock").unlink(missing_ok=True)


if __name__ == "__main__":
    main()
