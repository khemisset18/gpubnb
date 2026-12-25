#!/usr/bin/env python3
"""ETH/SOL swaps on PUBLIC TEST networks: Ethereum Sepolia against Solana Devnet. Coins without any value.

    public_accounts.py address <directory>                      test keys (kept there), balances, what is missing
    public_accounts.py deploy  <directory>                      our two contracts, the Solana one without authority
    public_accounts.py start   <directory> <name> <settle|refund> <long chain>       new keys, signers and terms
    public_accounts.py run     <directory> <name>               tick both parties until the swap is over

SOLANA must name the official `solana` command (deployment and faucet transfers only). The engine is the laboratory
one, unchanged. Every chain is read through two servers run by different companies, and the network identity is
checked on each of them: a main network is refused whatever the options. `run` can be stopped and started again.

refund: Bob never locks and Alice has to take her coins back after the time-lock.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import swap_engine
from lab_nodes import CHAINS, EphemeralKey, Fail, FileKey, Unreachable, open_node, require
import eth_leg
import sol_leg
from signer_service import SignerProcess

SERVERS = {"ethereum": ["https://ethereum-sepolia-rpc.publicnode.com", "https://sepolia.gateway.tenderly.co"],
           "solana": ["https://api.devnet.solana.com", "https://solana-devnet.gateway.tatum.io"]}
# Asked when the second server is busy. Never devnet.rpcpool.com: getIdentity shows it is the first server again.
SPARE = "https://solana-devnet.api.onfinality.io/public"
NETWORKS = {"ethereum": "11155111", "solana": "EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG"}
NETWORK = "public-test"
AMOUNT = {"ethereum": 10**15, "solana": 20_000_000}      # 0.001 ETH, 0.02 SOL
GAS_MONEY = {"ethereum": 2 * 10**16, "solana": 5_000_000}
NEEDED = {"ethereum": 2 * 10**17, "solana": 4 * 10**8}  # deployment and a few swaps
# One second of Solana is one second here. Two servers may be some seconds apart.
CHAINS["solana"].update(seconds=1, margin=600, slack=30, bumpAfter=30)
CHAINS["ethereum"].update(fees=[2 * 10**9, 20 * 10**9])
# (long blocks or seconds, short blocks or seconds). A deposit on Ethereum counts once finalized: 13 to 20 minutes.
LOCKS = {("ethereum", "settle"): (1200, 5400), ("ethereum", "refund"): (490, 1500),
         ("solana", "settle"): (10_800, 300), ("solana", "refund"): (5_700, 90)}


def check_terms(t: dict) -> None:
    require(t["network"] == NETWORK and {t["long"], t["short"]} == set(NETWORKS)
            and all(t["contracts"][c]["network"] == n for c, n in NETWORKS.items()), "public test network terms only")
    laboratory_check({**t, "network": "regtest"})


laboratory_check, swap_engine.check_terms = swap_engine.check_terms, check_terms


class Patient:
    """Free servers allow few calls: wait and ask again a few times before calling an observer missing."""

    def __init__(self, rpc, spare=None):
        self.rpc, self.spare = rpc, spare

    def __call__(self, method, *params, **options):
        # The identity is asked once, before anything is at stake: time does not matter there.
        for pause in (2, 5, 10, 30, 60, 60) if method == "getGenesisHash" else (5, 15, 25, 30):
            try:
                return self.rpc(method, *params, **options)
            except Unreachable as error:
                if "(429)" not in str(error):
                    raise
                if self.spare:
                    try:
                        return self.spare(method, *params, **options)
                    except Unreachable:
                        pass
                time.sleep(pause)
        return self.rpc(method, *params, **options)


def attach() -> dict[str, list]:
    nodes = {c: [open_node({"chain": c, "kind": "public", "url": u}) for u in urls] for c, urls in SERVERS.items()}
    for n in nodes["ethereum"]:
        require(str(int(n.rpc("eth_chainId"), 16)) == NETWORKS["ethereum"], "not Sepolia: refused")
    for n in nodes["solana"]:
        n.rpc = Patient(n.rpc)
        found = n.genesis()
        require(found == NETWORKS["solana"], "not Devnet: refused")
        if n is nodes["solana"][1]:
            spare = open_node({"chain": "solana", "kind": "public", "url": SPARE})
            try:
                if spare.genesis() == NETWORKS["solana"]:
                    n.rpc.spare = spare.rpc
            except Unreachable:  # busy now: do without it
                pass
        n.genesis = lambda found=found: found  # same server for the whole run: free servers refuse to repeat it
    return nodes


def solana(root: Path, *args) -> str:
    done = subprocess.run([os.environ["SOLANA"], *args, "--keypair", str(root / "solana.json"), "--url",
                           SERVERS["solana"][0], "--commitment", "finalized"], capture_output=True, text=True, timeout=600)
    require(done.returncode == 0, f"solana {args[0]}: {done.stderr[-500:]}")
    return done.stdout.strip()


def solana_key(path: Path) -> str:
    """Address of a key file of the official command, created if absent."""
    tool = str(Path(os.environ["SOLANA"]).with_name("solana-keygen"))
    if not path.exists():
        subprocess.run([tool, "new", "--no-bip39-passphrase", "--silent", "-o", str(path)], check=True,
                       capture_output=True, timeout=60)
    return subprocess.run([tool, "pubkey", str(path)], check=True, capture_output=True, text=True, timeout=60).stdout.strip()


def ethereum_key(root: Path) -> FileKey:
    if not (root / "ethereum.pem").exists():
        EphemeralKey(root, "ethereum")
    return FileKey(root / "ethereum.pem")


def pay(root: Path, node, to: bytes, value: int, data: bytes = b"") -> dict:
    """Transaction of the test key, waited for. Returns its receipt."""
    key = ethereum_key(root)
    nonce = int(node.rpc("eth_getTransactionCount", "0x" + eth_leg.address(key.public), "latest"), 16)
    price = 2 * int(node.block("latest")["baseFeePerGas"], 16) + 10**9
    call = {"from": "0x" + eth_leg.address(key.public), "value": hex(value), "data": "0x" + data.hex()}
    gas = int(node.rpc("eth_estimateGas", call | ({"to": "0x" + to.hex()} if to else {})), 16) * 5 // 4
    tx = [int(NETWORKS["ethereum"]), nonce, 10**9, price, gas, to, value, data, []]
    txid, raw = eth_leg.signed(tx, key.sign(eth_leg.digest(tx))[:-1], key.public)
    node.rpc("eth_sendRawTransaction", "0x" + raw.hex())
    for _ in range(100):
        receipt = node.rpc("eth_getTransactionReceipt", txid)
        if receipt:
            require(receipt["status"] == "0x1", f"{txid} failed")
            return receipt
        time.sleep(3)
    raise Fail(f"{txid} not mined after five minutes")


def address(root: Path, nodes) -> None:
    own = eth_leg.address(ethereum_key(root).public)
    have = int(nodes["ethereum"][0].rpc("eth_getBalance", "0x" + own, "latest"), 16)
    print(json.dumps({"network": "Ethereum Sepolia", "address": "0x" + own, "balance": have / 1e18,
                      "needed": NEEDED["ethereum"] / 1e18}))
    own = solana_key(root / "solana.json")
    have = nodes["solana"][0].rpc("getBalance", own, {"commitment": "finalized"})["value"]
    print(json.dumps({"network": "Solana Devnet", "address": own, "balance": have / 1e9, "needed": NEEDED["solana"] / 1e9}))


def deploy(root: Path, nodes) -> None:
    path = root / "contracts.json"
    done = json.loads(path.read_text()) if path.exists() else {}
    if "ethereum" not in done:
        receipt = pay(root, nodes["ethereum"][0], b"", 0, bytes.fromhex(eth_leg.artifact()["bytecode"]))
        done["ethereum"] = {"network": NETWORKS["ethereum"], "address": receipt["contractAddress"][2:].lower()}
        path.write_text(json.dumps(done))
    if "solana" not in done:
        program = solana_key(root / "program.json")
        solana_key(root / "buffer.json")  # kept: a deployment cut in the middle goes on from there
        solana(root, "program", "deploy", str(sol_leg.PROGRAM_FILE), "--program-id", str(root / "program.json"),
               "--buffer", str(root / "buffer.json"), "--final", "--use-rpc", "--with-compute-unit-price", "1000")
        done["solana"] = {"network": NETWORKS["solana"], "address": sol_leg.unb58(program).hex()}
        path.write_text(json.dumps(done))
    print(json.dumps(done | {"solanaProgram": sol_leg.b58(bytes.fromhex(done["solana"]["address"]))}))


def signer(root: Path, party: str) -> SignerProcess:
    out = object.__new__(SignerProcess)
    out.directory, out.process = root / f"signer-{party}", None
    out.public = bytes.fromhex((root / f"signer-{party}.pub").read_text())
    return out


def now(nodes, chain: str) -> int:
    """Tip of the chain, refused if the server shows the past."""
    n = nodes[chain][0]
    tip = n.height()
    seen = tip if chain == "solana" else int(n.block(tip)["timestamp"], 16)
    require(abs(time.time() - seen) < 180, f"{chain}: this server is late")
    return tip


def start(base: Path, nodes, name: str, mode: str, long: str) -> None:
    require((long, mode) in LOCKS, "settle or refund, ethereum or solana")
    short = next(c for c in NETWORKS if c != long)
    require(swap_engine.safe_order(long, LOCKS[long, mode][0], short, LOCKS[long, mode][1]), "unsafe time-locks")
    contracts, root = json.loads((base / "contracts.json").read_text()), base / name
    root.mkdir(mode=0o700)
    secret, own, public = os.urandom(32), {}, {}
    policy = {c: {**{"network": NETWORKS[c], "contract": contracts[c]["address"]}, "maxLock": AMOUNT[c],
                  "maxFee": CHAINS[c]["fees"][-1]} for c in NETWORKS}
    for p in ("alice", "bob"):
        process = SignerProcess(root / f"signer-{p}", policy).start()
        own[p], public[p] = process.client().accounts(), process.public.hex()
        (root / f"signer-{p}.pub").write_text(public[p])
        process.kill9()
    for p, sells in (("alice", long), ("bob", short)):
        for c in NETWORKS if mode == "settle" else (long,) if p == "alice" else ():  # refund: only her deposit
            value = GAS_MONEY[c] + (AMOUNT[c] if c == sells else 0)
            if c == "ethereum":
                pay(base, nodes[c][0], bytes.fromhex(own[p][c]), value)
            else:
                solana(base, "transfer", sol_leg.b58(bytes.fromhex(own[p][c])), f"{value / 1e9:.9f}",
                       "--allow-unfunded-recipient")
    begin, (long_blocks, short_blocks) = {c: now(nodes, c) for c in NETWORKS}, LOCKS[long, mode]
    terms = {"version": 1, "network": NETWORK, "long": long, "short": short, "feeBps": 0,
             "secretHash": hashlib.sha256(secret).hexdigest(), **public, "accounts": own, "contracts": contracts,
             "longAmount": AMOUNT[long], "shortAmount": AMOUNT[short], "longStart": begin[long],
             "shortStart": begin[short], "longLock": begin[long] + long_blocks, "shortLock": begin[short] + short_blocks}
    check_terms(terms)
    for p in ("alice", "bob"):
        d = root / p
        d.mkdir(mode=0o700)
        (d / "terms.json").write_text(json.dumps(terms))
        if p == "alice":
            (d / "secret").write_text(secret.hex())
        (d / "runtime.json").write_text(json.dumps({
            "role": p, "fresh": True, "signer": str(root / f"signer-{p}" / "socket"),
            "destinations": {"long": "", "short": ""},
            "nodes": {leg: [n.spec for n in nodes[c]] for leg, c in (("long", long), ("short", short))}}))
    (root / "mode").write_text(mode)
    print(json.dumps(terms))


def run(base: Path, nodes, name: str, pause=25) -> None:
    root = base / name
    terms, mode = json.loads((root / "alice" / "terms.json").read_text()), (root / "mode").read_text()
    guard = open(root / "run.lock", "w")  # held until this process ends, however it ends
    fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
    parties = ("alice",) if mode == "refund" else ("alice", "bob")
    legs = {leg: nodes[terms[leg]] for leg in ("long", "short")}
    signers, last, states = [signer(root, p).start() for p in parties], {}, {}
    try:
        while True:
            for p in parties:
                try:
                    journal = root / p / "journal.jsonl"
                    if not (journal.exists() and '"FUND"' in journal.read_text()):  # nothing at stake yet
                        for c in NETWORKS:
                            now(nodes, c)
                    engine = swap_engine.Engine(root / p, nodes=legs)
                    try:
                        states[p] = engine.tick()
                    finally:
                        engine.close()
                except Fail as error:  # a server or signer that does not answer: say it and try again
                    states[p] = {"state": "waiting", "notes": [str(error)[:300]]}
                row = {k: states[p].get(k) for k in ("state", "ownLock", "notes")}
                if row != last.get(p) and (row["notes"] or row["state"] != (last.get(p) or {}).get("state")):
                    line = json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "party": p,
                                       "tips": states[p].get("tips"), **row})
                    with open(root / "public-log.jsonl", "a") as log:
                        log.write(line + "\n")
                    print(line, flush=True)
                last[p] = row
            if all(s["state"] in ("settled", "refunded", "unexposed", "LOST") for s in states.values()):
                break
            time.sleep(pause)
    finally:
        for s in signers:
            s.process.terminate()
    out, scripts = {}, swap_engine.scripts(terms)
    for leg, servers in legs.items():
        view = servers[0].scan(scripts[leg], terms[leg + "Start"])
        out[leg] = {"chain": terms[leg], "locks": [t for t, _ in view["outputs"]],
                    "spends": [s["txid"] for s in view["spends"].values()]}
        if terms[leg] == "solana":
            swap = sol_leg.b58(sol_leg.swap_account(swap_engine.account_terms.parse(scripts[leg])))
            found = servers[0].rpc("getSignaturesForAddress", swap, {"commitment": "finalized"})
            out[leg] |= {"account": swap, "transactions": [x["signature"] for x in found if x["err"] is None]}
    line = json.dumps({"mode": mode, "result": {p: s["state"] for p, s in states.items()}, **out})
    (root / "result.json").write_text(line + "\n")
    print(line)


def main() -> None:
    os.umask(0o077)
    command, root = sys.argv[1], Path(sys.argv[2])
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    {"address": address, "deploy": deploy, "start": start, "run": run}[command](root, attach(), *sys.argv[3:])


if __name__ == "__main__":
    main()
