#!/usr/bin/env python3
"""Try to break xmr_direct_engine.py on real nodes: every tick is a new process, one per party.

    qualify_xmr_direct.py <PRL/XMR | ZEC/XMR> <pearld | zebrad> <monero directory> <evidence.jsonl> [scenario ...]

A crash scenario kills the engine (SIGKILL) at every durable step of one party, in order, within one swap: before
the journal line, in the middle of it, after it, and after each broadcast. It fails if one step is not reached.
Each verdict is read from the chains: who holds the coin, who holds the XMR, and that Bob paid exactly once.
"""
from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "litecoin")]

from coincurve.keys import PrivateKey  # noqa: E402
from lab_nodes import Daemon, EphemeralKey, Fail, Pair, RpcError, free_port, require, require_isolation, sha256_file  # noqa: E402
from xmr_direct_engine import Wallet  # noqa: E402
from prl_xmr_lab import Monero, Party  # noqa: E402
from qualify_swaps import lose_mempool, reorg  # noqa: E402
from xmr_suites import SUITES  # noqa: E402

PAIR = sys.argv[1] if len(sys.argv) > 1 else "PRL/XMR"
SUITE = SUITES[PAIR]
FEE = SUITE.fee
# An absolute delay also runs during the set-up: the same scenarios need a longer first delay.
AMOUNT, XMR, T1, T2 = 10_000_000, 10**12, 32 if SUITE.absolute else 22, 17


def steps(*kinds) -> list[str]:
    out = []
    for kind in kinds:
        out += [kind] if ":" in kind else [f"before:{kind}", f"torn:{kind}", f"after:{kind}"]
    return out


ALICE = steps("OUT_public", "GOT_public", "FUND", "OUT_funding", "GOT_refund", "OUT_refund", "LOCK", "sent:lock", "OUT_claim",
              "SHARE", "SWEEP", "sent:SWEEP")
BOB = steps("OUT_public", "GOT_public", "GOT_funding", "OUT_refund", "GOT_refund", "XMR", "sent:XMR", "GOT_claim",
            "CLAIM", "sent:claim")


def new_pay() -> str:
    return SUITE.new_pay(int.from_bytes(PrivateKey().secret, "big")).hex()


class World:
    """Two nodes of the coin, one Monero daemon, and one Monero wallet program per party."""

    def __init__(self, binary: str, monero: Path, root: Path, activations: dict | None = None):
        self.root, self.monero, self.wallets = root, monero, {}
        self.key = EphemeralKey(root, "miner")
        self.prl = Pair(*(Daemon({"pearl": "pearld", "zcash": "zebrad"}[SUITE.chain], binary, root / f"coin{i}",
                                miner_key=self.key, activations=activations) for i in range(2)))
        self.port, self.p2p, self.processes = free_port(), free_port(), {}

    def spawn(self, label, name, *args):
        with open(self.root / f"{label}.log", "ab") as log:
            self.processes[label] = subprocess.Popen([str(self.monero / name), *args], stdout=log, stderr=log,
                                                     stdin=subprocess.DEVNULL, cwd=self.root)

    def monerod(self):
        self.spawn("monerod", "monerod", "--regtest", "--offline", "--fixed-difficulty", "1", "--non-interactive",
                   "--keep-fakechain",  # else a restarted Regtest daemon deletes its chain
                   "--data-dir", str(self.root / "chain"), "--rpc-bind-port", str(self.port), "--no-zmq",
                   "--p2p-bind-ip", "127.0.0.1", "--p2p-bind-port", str(self.p2p))
        self.wait(self.port, "get_info")

    @staticmethod
    def wait(port, method):
        deadline = time.monotonic() + 60
        while True:
            try:
                return Monero.call(port, method)
            except OSError:
                require(time.monotonic() < deadline, "Monero did not start")
                time.sleep(0.2)

    def start(self):
        for node in self.prl.nodes:
            node.start()
        self.monerod()
        for party in ("alice", "bob"):
            port, folder = free_port(), self.root / f"wallets-{party}"
            folder.mkdir()
            self.spawn(f"wallet-{party}", "monero-wallet-rpc", "--daemon-address", f"127.0.0.1:{self.port}",
                       "--trusted-daemon", "--rpc-bind-port", str(port), "--disable-rpc-login", "--wallet-dir", str(folder),
                       "--allow-mismatched-daemon-version")
            self.wait(port, "get_version")
            Monero.call(port, "create_wallet", filename="home", password="", language="English")
            self.wallets[party] = Wallet({"wallet": port, "daemon": self.port, "funds": "home", "restore": 0})
        self.miner = self.wallets["bob"].rpc("get_address")["address"]
        info = Monero.call(self.port, "get_info")
        require(info["nettype"] == "fakechain" and info["offline"], "Monero Regtest offline required")
        self.version = info["version"]
        self.mine(130, 130)
        return self

    def mine(self, prl: int, xmr: int):
        if prl:
            self.prl.mine(prl)
        if xmr and self.processes["monerod"].poll() is None:
            Monero.call(self.port, "generateblocks", amount_of_blocks=xmr, wallet_address=self.miner)

    def kill(self, label):
        self.processes[label].kill()
        self.processes[label].wait()

    def stop(self):
        for p in self.processes.values():
            p.terminate()
        for p in self.processes.values():
            try:
                p.wait(20)
            except subprocess.TimeoutExpired:
                p.kill()
        self.prl.stop()
        self.key.destroy()


class Swap:
    def __init__(self, world: World, root: Path):
        self.world, self.root, self.mail = world, root, root / "mail"
        root.mkdir(mode=0o700)
        self.mail.mkdir()
        self.pay = {p: new_pay() for p in ("alice", "bob")}
        self.index, self.states, self.notes, self.crashes = {}, {}, {"alice": [], "bob": []}, []
        terms = {"version": 1, "network": "regtest", "pair": PAIR, "feeBps": 0, "amount": AMOUNT, "xmr": XMR, "t1": T1,
                 "t2": T2, "start": world.prl.first.height(), "nonce": os.urandom(16).hex()}
        if SUITE.chain == "zcash":
            terms["branch"] = world.prl.first.next_branch()
        self.start, self.terms = terms["start"], terms
        height = Monero.call(world.port, "get_block_count")["count"] - 1
        for party in ("alice", "bob"):
            wallet, folder = world.wallets[party], root / party
            folder.mkdir()
            wallet.open("home")
            made = wallet.rpc("create_address", account_index=0)
            self.index[party] = made["address_index"]
            runtime = {"role": party, "fresh": True, "mailbox": str(self.mail), "payCoin": self.pay[party],
                       "payXmr": made["address"], "xmr": wallet.cfg | {"restore": height}, "coin": [n.spec for n in world.prl.nodes]}
            for name, data in (("terms", terms), ("runtime", runtime), ("secrets", Party.draw())):
                (folder / f"{name}.json").write_text(json.dumps(data))

    def records(self, party, kind):
        path = self.root / party / "journal.jsonl"
        if not path.exists():
            return []
        lines = [json.loads(x) for x in path.read_text().splitlines() if x.endswith("}")]
        return [x["data"] for x in lines if x["type"] == kind]

    def tick(self, party, plan: list[str]) -> str | None:
        """One tick; with a crash plan, die at the next planned step, start again, and so on."""
        while True:
            env = dict(os.environ, SWAP_CRASH_AT=plan[0] if plan else "")
            done = subprocess.run([sys.executable, str(HERE / "xmr_direct_engine.py"), "tick", str(self.root / party)],
                                  capture_output=True, text=True, env=env, timeout=180)
            if done.returncode == -signal.SIGKILL and plan:
                self.crashes.append(f"{party}:{plan.pop(0)}")
                continue
            if done.returncode:
                error = (done.stderr.strip().splitlines() or ["?"])[-1]
                self.notes[party].append("ERROR " + error[:300])
                require("Fail" in error or "node" in error, f"{party} engine crashed: {done.stderr[-900:]}")
                return self.states.get(party)
            reply = json.loads(done.stdout)
            self.notes[party] += reply["notes"]
            return reply["state"]

    def run(self, *, crash=None, absent=lambda party, n: False, hook=None, final=("settled", "refunded", "punished"),
            rounds=70, idle=()) -> None:
        """idle: parties that never come back, so nobody waits for them."""
        crash = {p: list((crash or {}).get(p, [])) for p in ("alice", "bob")}
        with ThreadPoolExecutor(2) as pool:
            for n in range(rounds):
                here = [p for p in ("alice", "bob") if not absent(p, n)]
                for p, state in zip(here, pool.map(lambda p: self.tick(p, crash[p]), here)):
                    self.states[p] = state
                require("LOST" not in self.states.values(), f"a party lost its coins: {self.notes}")
                if hook:
                    hook(n)
                self.world.mine(1, 4)
                if all(self.states.get(p) in final for p in ("alice", "bob") if p not in idle):
                    break
            else:
                raise Fail(f"no end after {rounds} rounds: {self.states} {self.notes['alice'][-4:]} {self.notes['bob'][-4:]}")
        self.rounds = n + 1
        require(not any(crash.values()), f"crash points never reached: {crash}")

    # --- facts, read from the chains ---------------------------------------------------------------
    def depth(self) -> int:
        """Confirmations of Alice's lock."""
        funded = self.records("alice", "FUND")
        if not funded:
            return 0
        try:
            return self.world.prl.first.tx(funded[0]["txid"]).get("confirmations", 0) or 0
        except Fail:
            return 0

    def age(self) -> int:
        """Blocks counted towards the first delay, as the engine counts them."""
        return self.world.prl.first.height() - self.start if SUITE.absolute else self.depth()

    def got_xmr(self, party) -> int:
        wallet, index = self.world.wallets[party], self.index[party]
        wallet.open("home")
        reply = wallet.rpc("get_balance", account_index=0, address_indices=[index])
        return sum(x["balance"] for x in reply.get("per_subaddress", []) if x["address_index"] == index)

    def got_prl(self, party) -> int:
        sums = {sum(o["value"] for o in n.scan(bytes.fromhex(self.pay[party]), self.start)["outputs"].values())
                for n in self.world.prl.nodes}
        require(len(sums) == 1, "nodes disagree on a payment")
        return sums.pop()

    def verdict(self) -> dict:
        self.world.mine(0, 2)
        prl, xmr = ({p: get(p) for p in ("alice", "bob")} for get in (self.got_prl, self.got_xmr))
        paid = len(self.records("bob", "XMR"))
        require(paid <= 1, "Bob built his payment twice")
        address = None
        if paid:
            wallet = self.world.wallets["alice"]
            engine_view = shared_view(self)
            wallet.open("check-" + self.root.name, *engine_view)
            incoming = wallet.rpc("get_transfers", **{"in": True, "pool": True})
            address = [t["amount"] for k in ("in", "pool") for t in incoming.get(k, [])]
            require(address == [XMR], f"Bob paid {address} instead of once")
        near = 0.99 * XMR
        table = {
            "SETTLED": prl == {"alice": 0, "bob": AMOUNT - FEE} and near < xmr["alice"] < XMR and not xmr["bob"],
            "REFUNDED": prl == {"alice": AMOUNT - 2 * FEE, "bob": 0} and near < xmr["bob"] < XMR and not xmr["alice"],
            "ALICE REFUNDED, BOB NEVER PAID": prl == {"alice": AMOUNT - 2 * FEE, "bob": 0} and not paid,
            "PUNISHED": prl == {"alice": 0, "bob": AMOUNT - 2 * FEE} and paid == 1 and not any(xmr.values()),
            "NOTHING MOVED": not any(prl.values()) and not paid and not self.depth()}
        outcome = next((k for k, ok in table.items() if ok), f"UNEXPECTED coin={prl} xmr={xmr} paid={paid}")
        return {"outcome": outcome, "rounds": getattr(self, "rounds", None), "crashes": len(self.crashes)}


def shared_view(swap: Swap):
    """The shared XMR address and its view key, computed again from the journals of the laboratory."""

    folder = swap.root / "alice"
    terms = json.loads((folder / "terms.json").read_text())
    me = Party(hashlib.sha256(json.dumps(terms, sort_keys=True).encode()).digest(),
               json.loads((folder / "secrets.json").read_text()), SUITE)
    peer = swap.records("alice", "GOT_public")[0]
    me.accept({k: bytes.fromhex(peer[k]) for k in ("key", "view", "proof")})
    return me.xmr_address, me.view_key


# --- scenarios: (expected outcome, body) ----------------------------------------------------------------
def once(condition, action):
    """A hook that acts one time, and says whether it did."""
    done = []

    def hook(n):
        if not done and condition(n):
            done.append(action())
    hook.done = done
    return hook


def acted(swap, hook, **options):
    swap.run(hook=hook, **options)
    require(hook.done, "the planned event never happened")


def late(swap, party, until):
    """`party` stops as soon as Bob has journalled his payment, and is back `until` blocks into the first delay."""
    gone = []

    def absent(p, n):
        if p == party and swap.records("bob", "XMR") and swap.age() < until:
            gone.append(n)
            return True
        return False
    swap.run(absent=absent)
    require(gone, f"{party} was never absent")


def altered(swap):
    """Each cryptographic field of each message is changed once in transit, then the true message comes back."""
    changed, fields = {}, {"alice-public": ["proof"], "bob-public": ["proof"], "bob-refund": ["agreed", "refund", "recover"],
                           "alice-refund": ["agreed", "refund"], "alice-claim": ["claim"]}
    todo = [(m, f) for m, fs in fields.items() for f in fs]

    def deliver(party, n):  # just before the ticks of a round
        if party == "alice":
            for path in [p for p, r in changed.items() if r < n]:
                path.unlink(missing_ok=True)
                del changed[path]
        return False

    original, turn = swap.tick, threading.Lock()

    def tick(party, plan):
        with turn:  # one party at a time, else a message could be read before it is altered
            return alter(party, plan)

    def alter(party, plan):
        # The receiver reads a changed copy; the sender's journal is untouched.
        other = "bob" if party == "alice" else "alice"
        for item in [t for t in todo if t[0].startswith(other)]:
            path = swap.mail / f"{item[0]}.json"
            if path.exists() and not swap.records(party, "GOT_" + item[0].split("-")[1]):
                truth = path.read_text()
                data = json.loads(truth)
                raw = bytearray.fromhex(data[item[1]])
                raw[len(raw) // 2] ^= 1
                path.write_text(json.dumps(data | {item[1]: raw.hex()}))
                original(party, plan)
                name = item[0].split("-")[1]
                require(not swap.records(party, "GOT_" + name), f"altered {item} accepted")
                require(any(f"message {name} refused" in x for x in swap.notes[party]), f"{item}: refusal not reported")
                path.write_text(truth)
                todo.remove(item)
        return original(party, plan)
    swap.tick = tick
    swap.run(absent=deliver)
    require(not todo, f"never altered: {todo}")


def redirected(swap, victim):
    """The payment address of one party is replaced in transit by a valid one: the signatures no longer match, nothing moves."""
    original, done, turn = swap.tick, [], threading.Lock()

    def tick(party, plan):
        with turn:  # as in altered()
            return redirect(party, plan)

    def redirect(party, plan):
        path = swap.mail / f"{victim}-public.json"
        if party != victim and path.exists() and not done:
            thief = new_pay()
            path.write_text(json.dumps(json.loads(path.read_text()) | {"pay": thief}))
            done.append(thief)
        return original(party, plan)
    swap.tick = tick
    try:
        swap.run(rounds=12)
    except Fail as error:
        require("no end after" in str(error), str(error))
    require(done, "never redirected")
    require(any("signed other terms" in x for x in swap.notes["alice"]), "the address was not the reason")


def early(swap):
    """The nodes themselves refuse a refund before the first delay and a punishment before the second one."""
    world, refused = swap.world, {}

    def attempt(name, *signers):
        folders = {p: swap.root / p for p in ("alice", "bob")}
        secrets = {p: int(json.loads((f / "secrets.json").read_text())["signing"], 16) for p, f in folders.items()}
        funded = swap.records("alice", "FUND")[0]["txid"]
        deal = SUITE.deal(*(SUITE.key(secrets[p]) for p in ("alice", "bob")), (funded, 0),
                          *(bytes.fromhex(swap.pay[p]) for p in ("alice", "bob")), swap.terms)
        raw = deal.raw(name, *(SUITE.sign(secrets[p], deal.digest(name)) for p in signers))
        for node in world.prl.nodes:
            try:
                node.send(raw)
                raise Fail(f"{name} accepted before its delay")
            except RpcError as error:
                refused.setdefault(name, str(error)[:200])

    def hook(n):
        if "refund" not in refused and swap.records("bob", "XMR") and swap.depth() >= 1:
            attempt("refund", "alice", "bob")
        if "punish" not in refused and swap.age() >= T1:
            spk = bytes.fromhex(swap.pay["alice"])
            require(not world.prl.first.scan(spk, swap.start)["outputs"], "Alice already recovered")
            funded = swap.records("alice", "FUND")[0]["txid"]
            block = next((t for h in range(swap.start, world.prl.first.height() + 1)
                          for t in world.prl.first.block_txs(world.prl.first.block_hash(h))
                          if any(v.get("txid") == funded for v in t["vin"])), None)
            if block:  # the refund is mined: its output exists, only the delay protects it
                attempt("punish", "bob")
    # Alice never releases, comes back at T1, and is refunded.
    swap.run(hook=hook, absent=lambda p, n: p == "alice" and bool(swap.records("bob", "XMR")) and swap.age() < T1 + 2)
    require(set(refused) == {"refund", "punish"}, f"not attempted: {refused}")
    swap.refused = refused


def upgrade(swap):
    """Zcash only: a network upgrade is scheduled before the end. The refund would die with it: nothing may move."""
    try:
        swap.run(rounds=8)
    except Fail as error:
        require("no end after" in str(error), str(error))
    require(any("network upgrade is scheduled" in x for x in swap.notes["alice"]), "the upgrade was not the reason")


def scenarios(world: World) -> dict:
    prl = world and world.prl  # None: only the names are wanted

    def confirmed(swap, party, kind, at=1):
        """True when the lock spend recorded in the chain by name has `at` confirmations."""
        funded = swap.records("alice", "FUND")
        if not funded or not swap.records(party, kind):
            return None
        contract = json.loads((swap.mail / "alice-public.json").read_text()), json.loads((swap.mail / "bob-public.json").read_text())
        spk = SUITE.lock_spk(*(bytes.fromhex(m["key"]) for m in contract), swap.terms)
        spend = prl.first.scan(spk, swap.start)["spends"].get((funded[0]["txid"], 0))
        if spend and spend["height"] and prl.first.height() - spend["height"] + 1 >= at:
            return spend["txid"]
        return None

    def reorg_lock(swap):
        def undo():
            block = reorg(prl, swap.records("alice", "FUND")[0]["txid"])
            lose_mempool(prl)
            return block
        acted(swap, once(lambda n: swap.records("bob", "XMR"), undo))

    def reorg_claim(swap):
        def undo():
            block = reorg(prl, confirmed(swap, "bob", "CLAIM"))
            lose_mempool(prl)
            return block
        acted(swap, once(lambda n: confirmed(swap, "bob", "CLAIM"), undo))

    def monero_reorg(swap):
        def pop():
            world.mine(0, 3)
            require(world.wallets["bob"].confirmations(swap.records("bob", "XMR")[0]["txid"]) >= 1, "XMR not mined yet")
            return world.wallets["bob"].daemon("pop_blocks", nblocks=5)["status"] == "OK"
        acted(swap, once(lambda n: swap.records("bob", "XMR"), pop))

    def monero_dark(swap, forget=False):
        """Monero is down from Bob's payment until the refund is confirmed: the coin must not wait for it.
        forget: Monero also comes back without Bob's payment, which was never mined."""
        down = []

        def hook(n):
            if not down and swap.records("bob", "XMR"):
                world.kill("monerod")
                down.append(n)
            elif len(down) == 1 and swap.age() >= T1 + 6:
                require(prl.first.scan(bytes.fromhex(swap.pay["alice"]), swap.start)["outputs"], "Alice was held back")
                world.monerod()
                if forget:
                    Monero.call(world.port, "flush_txpool")
                    paid = swap.records("bob", "XMR")[0]["txid"]
                    require(world.wallets["bob"].confirmations(paid) is None, "Monero still knows the payment")
                down.append(n)
        hook.done = down
        acted(swap, hook)
        require(len(down) == 2, "Monero never came back")

    def node_down(swap):
        """One node of the coin, of two, is dead when Bob should pay: he must wait, then go on when it is back."""
        down = []

        def hook(n):
            if not down and swap.records("alice", "OUT_refund"):
                prl.second.kill9()
                down.append(n)
            elif len(down) == 1 and n >= down[0] + 5:
                require(not swap.records("bob", "XMR"), "Bob paid with one observer missing")
                prl.second.start()
                prl.sync()
                down.append(n)
        hook.done = down
        acted(swap, hook)

    def mail_lost(swap):
        hook = lambda n: [p.unlink() for p in swap.mail.iterdir()] if n % 3 == 0 else None  # noqa: E731
        swap.run(hook=hook)

    def journal_lost(swap):
        """Bob's journal vanishes after his payment: the engine must refuse to start over and pay again."""
        def lose():
            os.replace(swap.root / "bob" / "journal.jsonl", swap.root / "bob" / "kept.jsonl")
            before = len(swap.notes["bob"])
            swap.tick("bob", [])
            require(any("refusing to start again" in x for x in swap.notes["bob"][before:]), "started over")
            os.replace(swap.root / "bob" / "kept.jsonl", swap.root / "bob" / "journal.jsonl")
            return True
        acted(swap, once(lambda n: swap.records("bob", "XMR"), lose))

    gone = lambda swap, party, kind: lambda p, n: p == party and bool(swap.records(party, kind))  # noqa: E731
    pause = lambda swap, kind: lambda p, n: p == "alice" and bool(swap.records("bob", kind)) and swap.age() < T1  # noqa: E731
    return {
        "settlement": ("SETTLED", lambda s: s.run()),
        "alice killed at every step": ("SETTLED", lambda s: s.run(crash={"alice": ["torn:OPEN"] + ALICE})),
        "bob killed at every step": ("SETTLED", lambda s: s.run(crash={"bob": ["torn:OPEN"] + BOB})),
        "refund, both killed at every step": ("REFUNDED", lambda s: s.run(
            absent=pause(s, "XMR"), crash={"alice": ["sent:recover"], "bob": ["sent:refund", *steps("SHARE", "SWEEP"),
                                                                              "sent:SWEEP"]})),
        "bob vanishes before paying": ("ALICE REFUNDED, BOB NEVER PAID", lambda s: s.run(
            absent=gone(s, "bob", "OUT_refund"), idle=("bob",), crash={"alice": ["sent:refund", "sent:recover"]})),
        "alice vanishes for good": ("PUNISHED", lambda s: s.run(
            absent=gone(s, "alice", "OUT_refund"), idle=("alice",), crash={"bob": ["sent:refund", "sent:punish"]})),
        "bob vanishes after paying": ("REFUNDED", lambda s: s.run(
            absent=lambda p, n: p == "bob" and bool(s.records("bob", "XMR")) and s.age() < T1 + 8)),
        "alice back too late to release": ("REFUNDED", lambda s: late(s, "alice", T1 - 6)),
        "bob back too late to claim": ("REFUNDED", lambda s: late(s, "bob", T1 - 3)),
        "lock reorganised after bob paid": ("SETTLED", reorg_lock),
        "claim reorganised": ("SETTLED", reorg_claim),
        "monero reorganised": ("SETTLED", monero_reorg),
        "monero down until the refund": ("REFUNDED", monero_dark),
        "monero forgets bob's payment": ("REFUNDED", lambda s: monero_dark(s, forget=True)),
        "one coin node down": ("SETTLED", node_down),
        "messages lost": ("SETTLED", mail_lost),
        "messages altered": ("SETTLED", altered),
        "bob's payment address replaced": ("NOTHING MOVED", lambda s: redirected(s, "bob")),
        "alice's payment address replaced": ("NOTHING MOVED", lambda s: redirected(s, "alice")),
        "journal lost": ("SETTLED", journal_lost),
        "delays enforced by the nodes": ("REFUNDED", early),
    } | ({"network upgrade ahead": ("NOTHING MOVED", upgrade)} if SUITE.chain == "zcash" else {})


def main() -> int:
    require_isolation()
    failed = 0
    with open(sys.argv[4], "a") as log, tempfile.TemporaryDirectory(prefix="qprlxmr-") as tmp:
        world = None
        try:
            for i, name in enumerate(sys.argv[5:] or scenarios(None)):
                ahead = name == "network upgrade ahead"
                if world and ahead:  # it needs its own chain
                    world.stop()
                    world = None
                if world is None:  # first scenario, or the previous one failed: its chains cannot be trusted
                    root = Path(tmp) / f"world{i}"
                    root.mkdir()
                    world = World(sys.argv[2], Path(sys.argv[3]), root,
                                  {"NU5": 1, "NU7": 2, "NU8": 170} if ahead else None)
                    world.start()
                expected, body = scenarios(world)[name]
                row = {"scenario": name, "expected": expected, "pair": PAIR, "node": world.prl.first.spec["version"],
                       "nodeSha256": world.prl.first.spec["sha256"], "monerod": world.version,
                       "monerodSha256": sha256_file(Path(sys.argv[3]) / "monerod"), "T1": T1, "T2": T2}
                began, swap = time.monotonic(), None
                try:
                    swap = Swap(world, root / f"swap{i}")
                    body(swap)
                    row |= swap.verdict() | ({"refused": swap.refused} if hasattr(swap, "refused") else {})
                    row["status"] = "PASS" if row["outcome"] == expected else "FAIL"
                except Exception as error:  # record it, go on with the other scenarios
                    row |= {"status": "FAIL", "error": f"{type(error).__name__}: {error}"[:900],
                            "trace": traceback.format_exc()[-500:]}
                if row["status"] == "FAIL" and swap:
                    row["notes"] = {p: x[-12:] for p, x in swap.notes.items()}
                failed += row["status"] == "FAIL"
                row["seconds"] = round(time.monotonic() - began, 1)
                log.write(json.dumps(row) + "\n")
                log.flush()
                os.fsync(log.fileno())  # a power cut must not erase a verdict
                short = {k: v for k, v in row.items() if k not in ("nodeSha256", "monerodSha256", "node", "monerod")}
                print(json.dumps(short), flush=True)
                if row["status"] == "FAIL" or ahead:
                    world.stop()
                    world = None
        finally:
            if world:
                world.stop()
    return 1 if failed else 0


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main())
