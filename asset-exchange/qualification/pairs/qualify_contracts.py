#!/usr/bin/env python3
"""Attacks on the Ethereum and Solana lock contracts themselves, on private nodes.

    qualify_contracts.py <nodes.json> <evidence.jsonl> <contracts> <ethereum|solana>

Here a stranger (the laboratory faucet) talks to the contract directly, without the engine or the external signer,
and the balances are read back from the chain. No real funds.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import tempfile
import time
from pathlib import Path

from account_lab import EthPair, SolPair
from lab_nodes import EphemeralKey, Fail, require, require_isolation
import account_terms
import eth_leg
import sol_leg
from signer_service import SolanaKey



class Checks:
    def __init__(self, log, chain):
        self.log, self.chain, self.count = log, chain, {"PASS": 0, "FAIL": 0}

    def run(self, name, body):
        start, row = time.monotonic(), {"scenario": name, "chain": self.chain}
        try:
            row |= {"status": "PASS", "detail": body()}
        except Exception as error:  # record and go on
            row |= {"status": "FAIL", "error": f"{type(error).__name__}: {error}"[:800]}
        self.count[row["status"]] += 1
        self.log.write(json.dumps(row | {"seconds": round(time.monotonic() - start, 1)}) + "\n")
        self.log.flush()
        print(json.dumps(row)[:600], flush=True)


# --- Ethereum ----------------------------------------------------------------------------------

def ethereum(pair: EthPair, root: Path, checks: Checks) -> None:
    amount, node = 10**17, pair.first
    parties = [EphemeralKey(root, n) for n in ("eth-claimer", "eth-refunder")]
    claimer, refunder = (eth_leg.address(k.public) for k in parties)

    def new(blocks=30, **over):
        secret = os.urandom(32)
        raw = account_terms.describe(**({
            "chain": "ethereum", "network": pair.network, "contract": pair.contract, "claimer": claimer,
            "refunder": refunder, "hash": hashlib.sha256(secret).hexdigest(), "amount": amount,
            "lock": node.height() + blocks} | over))
        return raw, account_terms.parse(raw), secret

    def deposit(lock):
        """lock(hash, claimer, refunder, time-lock): the faucet pays for the refunder."""
        data = bytes.fromhex("799f212b") + b"".join(
            eth_leg._word(lock[k]) for k in ("hash", "claimer", "refunder", "lock"))
        return pair.call(data, lock["amount"])

    def outcome(receipt, ok):
        require((receipt["status"] == "0x1") is ok, f"status {receipt['status']}")
        return receipt["transactionHash"]

    def view(raw):
        return node.scan(raw, 0), pair.second.scan(raw, 0)

    def paid(address, before, value=amount):
        require(pair.balance(address) - before == value, f"received {pair.balance(address) - before}")

    def stranger_claims():
        raw, lock, secret = new()
        outcome(deposit(lock), True)
        before = pair.balance(claimer)
        done = outcome(pair.call(eth_leg.call_data(lock, "claim", secret)), True)
        paid(claimer, before)
        for v in view(raw):
            (point, spend), = v["spends"].items()
            require(spend["pushes"] == [secret] and point in v["outputs"], "claim not recognised")
        return done
    checks.run("a stranger who knows the secret can only pay the claimer", stranger_claims)

    def refusals():
        _, lock, secret = new()
        outcome(deposit(lock), True)
        wrong = {"other preimage": eth_leg.call_data(lock | {"hash": hashlib.sha256(b"x" * 32).hexdigest()}, "claim", b"x" * 32),
                 "other claimer": eth_leg.call_data(lock | {"claimer": pair.faucet_address}, "claim", secret),
                 "larger amount": eth_leg.call_data(lock | {"amount": 2 * amount}, "claim", secret),
                 "other time-lock": eth_leg.call_data(lock | {"lock": lock["lock"] - 29}, "refund"),
                 "refund to a stranger": eth_leg.call_data(lock | {"refunder": pair.faucet_address}, "refund"),
                 "refund too early": eth_leg.call_data(lock, "refund")}
        out = {name: outcome(pair.call(data), False) for name, data in wrong.items()}
        outcome(pair.call(eth_leg.call_data(lock, "claim", secret)), True)
        out["second claim"] = outcome(pair.call(eth_leg.call_data(lock, "claim", secret)), False)
        pair.mine(30)
        out["refund after the claim"] = outcome(pair.call(eth_leg.call_data(lock, "refund")), False)
        return out
    checks.run("wrong secret, party, amount or time, and double payment are refused", refusals)

    def node_call_fails(data):
        """Simulated in the next block, so that no block passes: refused there means refused."""
        try:
            node.rpc("eth_call", {"to": "0x" + pair.contract, "data": "0x" + data.hex()}, "pending")
        except Fail as error:
            require("revert" in str(error), str(error))
            return {"status": "0x1", "transactionHash": None}
        raise Fail("a refund to a stranger would be accepted")

    def boundary():
        """Refund refused in the block before the time-lock, accepted in the block of the time-lock."""
        _, lock, _ = new(blocks=12)
        outcome(deposit(lock), True)
        pair.mine(lock["lock"] - 2 - node.height())
        early = pair.call(eth_leg.call_data(lock, "refund"))
        outcome(early, False)
        outcome(node_call_fails(eth_leg.call_data(lock | {"refunder": pair.faucet_address}, "refund")), True)
        before = pair.balance(refunder)
        due = pair.call(eth_leg.call_data(lock, "refund"))
        outcome(due, True)
        paid(refunder, before)
        blocks = [int(x["blockNumber"], 16) - lock["lock"] for x in (early, due)]
        require(blocks == [-1, 0], f"tested at {blocks}")
        return {"refusedAt": -1, "acceptedAt": 0}
    checks.run("the time-lock opens at the exact block", boundary)

    def late_claim():
        _, lock, secret = new(blocks=5)
        outcome(deposit(lock), True)
        pair.mine(20)
        return outcome(pair.call(eth_leg.call_data(lock, "claim", secret)), True)
    checks.run("a claim stays possible after the time-lock while nobody refunded", late_claim)

    def twice():
        _, lock, _ = new()
        outcome(deposit(lock), True)
        return outcome(deposit(lock), False)
    checks.run("a second deposit for the same swap is refused", twice)

    def spoof():
        """One wei locked with our secret hash and refunded: its Refund log must not hide our deposit."""
        raw, lock, secret = new()
        outcome(deposit(lock), True)
        fake = lock | {"amount": 1, "lock": 1, "claimer": pair.faucet_address}
        outcome(deposit(fake), True)
        outcome(pair.call(eth_leg.call_data(fake, "refund")), True)
        for v in view(raw):
            require(len(v["outputs"]) == 1 and not v["spends"], f"fooled by a foreign refund: {v}")
        outcome(deposit(fake), True)
        outcome(pair.call(eth_leg.call_data(fake, "claim", secret)), True)
        for v in view(raw):
            require(not v["spends"], "fooled by a foreign claim")
        outcome(pair.call(eth_leg.call_data(lock, "claim", secret)), True)
        for v in view(raw):
            require([s["pushes"] for s in v["spends"].values()] == [[secret]], "real claim missed")
        return "foreign Refund and Claim logs ignored on geth and reth"
    checks.run("foreign logs with the same secret hash do not fool the observer", spoof)

    def batch():
        """The secret is still read when the claim goes through another function of the contract."""
        raw, lock, secret = new(claimer=pair.faucet_address)
        outcome(deposit(lock), True)
        words = [eth_leg._word(x) for x in (0x80, 0xC0, 0x100, 0x140)]
        for value in (secret.hex(), lock["amount"], lock["refunder"], lock["lock"]):
            words += [eth_leg._word(1), eth_leg._word(value)]
        done = outcome(pair.call(bytes.fromhex("c2c3a8c9") + b"".join(words)), True)
        for v in view(raw):
            require([s["pushes"] for s in v["spends"].values()] == [[secret]], "batch claim missed")
        return done
    checks.run("a batch claim is recognised and reveals the secret", batch)

    def other_code():
        raw, _, _ = new(contract=pair.faucet_address)
        try:
            node.verify_contract(raw)
        except Fail as error:
            node.verify_contract(new()[0])
            return str(error)
        raise Fail("another contract was accepted")
    checks.run("any other contract is refused before a deposit", other_code)

    def gas():
        _, lock, secret = new()
        used = {"lock": deposit(lock), "claim": pair.call(eth_leg.call_data(lock, "claim", secret))}
        _, lock, _ = new(blocks=2)
        deposit(lock)
        pair.mine(3)
        used["refund"] = pair.call(eth_leg.call_data(lock, "refund"))
        used = {k: int(v["gasUsed"], 16) for k, v in used.items()}
        require(all(used[k] * 1.3 < eth_leg.GAS[k] for k in used), f"gas limits too close: {used}")
        return used
    checks.run("gas used stays well below the signed limits", gas)
    for k in parties:
        k.destroy()


# --- Solana ------------------------------------------------------------------------------------

def solana(pair: SolPair, root: Path, checks: Checks) -> None:
    amount, node = 10**8, pair.first
    keys = {n: SolanaKey(root / f"sol-{n}.pem", create=True) for n in ("claimer", "refunder")}
    claimer, refunder, me = keys["claimer"].public, keys["refunder"].public, pair.faucet.public
    pair.give(refunder.hex(), 10**10)
    program = bytes.fromhex(pair.contract)

    def new(seconds=60, **over):
        secret = os.urandom(32)
        raw = account_terms.describe(**({
            "chain": "solana", "network": pair.network, "contract": pair.contract, "claimer": claimer.hex(),
            "refunder": refunder.hex(), "hash": hashlib.sha256(secret).hexdigest(), "amount": amount,
            "lock": pair.now() + seconds} | over))
        return raw, account_terms.parse(raw), secret

    def deposit(lock, account=None, amount_=None, signer="refunder"):
        account = account or sol_leg.swap_account(lock)
        data = b"\0" + bytes.fromhex(lock["hash"] + lock["claimer"]) + struct.pack(
            "<Qq", amount_ or lock["amount"], lock["lock"])
        return pair.submit(keys[signer], [(program, [(keys[signer].public, True), (account, True),
                                                     (sol_leg.SYSTEM, False)], data)])

    def close(lock, secret=None, to=None, account=None):
        to = to or bytes.fromhex(lock["claimer" if secret else "refunder"])
        return pair.submit(pair.faucet, [(program, [(account or sol_leg.swap_account(lock), True), (to, True)],
                                          b"\1" + secret if secret else b"\2")])

    def refused(error, code):
        require(error == f"custom program error: {hex(code)}", f"expected refusal {code}, got {error}")
        return code

    def good(error):
        require(error is None, f"refused: {error}")

    def stranger_claims():
        raw, lock, secret = new()
        good(deposit(lock))
        before = pair.balance(claimer.hex())
        good(close(lock, secret))
        require(pair.balance(claimer.hex()) - before == amount, "claimer not paid exactly")
        view = node.scan(raw, 0)
        require([s["pushes"] for s in view["spends"].values()] == [[secret]], "claim not recognised")
        return "paid exactly, secret readable in the account"
    checks.run("a stranger who knows the secret can only pay the claimer", stranger_claims)

    def refusals():
        _, lock, secret = new()
        good(deposit(lock))
        out = {"other preimage": refused(close(lock, b"x" * 32), 5), "claim to a stranger": refused(close(lock, secret, me), 2),
               "refund too early": refused(close(lock), 6)}
        good(close(lock, secret))
        out |= {"second claim": refused(close(lock, secret), 4), "refund after the claim": refused(close(lock), 4),
                "deposit after the claim": refused(deposit(lock), 3)}
        return out
    checks.run("wrong secret, party or time, and double payment are refused", refusals)

    def terms():
        _, lock, _ = new()
        _, late, _ = new(seconds=-5)
        _, other, _ = new()
        own = new()[1] | {"claimer": refunder.hex()}
        return {"deadline in the past": refused(deposit(late), 1),
                "amount too small to be paid out": refused(deposit(new(amount=890_879)[1]), 1),
                "claimer is the refunder": refused(deposit(own), 1),
                "account of another swap": refused(deposit(lock, sol_leg.swap_account(other)), 2),
                "amount differs from the account": refused(deposit(lock, amount_=amount * 2), 2)}
    checks.run("inconsistent deposits are refused", terms)

    def twice():
        _, lock, _ = new()
        good(deposit(lock))
        return refused(deposit(lock), 3)
    checks.run("a second deposit for the same swap is refused", twice)

    def grief():
        """A stranger sends coins to the future swap account: the deposit must still work."""
        out = []
        for gift in (890_880, 5 * 10**8):
            _, lock, secret = new()
            pair.give(sol_leg.swap_account(lock).hex(), gift)
            good(deposit(lock))
            before = pair.balance(claimer.hex())
            good(close(lock, secret))
            require(pair.balance(claimer.hex()) - before == amount, "claimer not paid exactly")
            out.append(gift)
        return {"giftsInLamports": out}
    checks.run("coins sent in advance to the swap account do not block it", grief)

    def boundary():
        _, lock, _ = new(seconds=8)
        good(deposit(lock))
        early = refused(close(lock), 6)
        pair.wait_until(lock["lock"])
        stranger = refused(close(lock, None, me), 2)
        before = pair.balance(refunder.hex())
        good(close(lock))
        require(pair.balance(refunder.hex()) - before == amount, "refunder not paid exactly")
        return {"beforeDeadline": early, "toAStrangerAfterDeadline": stranger, "afterDeadline": "refunded", "secondRefund": refused(close(lock), 4)}
    checks.run("refund only once the deadline has passed", boundary)

    def late_claim():
        _, lock, secret = new(seconds=5)
        good(deposit(lock))
        pair.wait_until(lock["lock"] + 1)
        good(close(lock, secret))
        return "accepted"
    checks.run("a claim stays possible after the deadline while nobody refunded", late_claim)

    def foreign():
        """An account the program does not own, or a malformed call, is never treated as a swap."""
        _, lock, secret = new()
        out = {"foreign account": refused(close(lock, secret, account=me), 2)}
        good(deposit(lock))
        account = sol_leg.swap_account(lock)
        for name, data in (("empty call", b""), ("unknown call", b"\7"), ("long secret", b"\1" + secret + b"\0"),
                           ("short secret", b"\1" + secret[:31])):
            error = pair.submit(pair.faucet, [(program, [(account, True), (claimer, True)], data)])
            require(error is not None, f"{name} accepted")
            out[name] = error[-60:]
        return out
    checks.run("foreign accounts and malformed calls are refused", foreign)

    def other_code():
        raw, _, _ = new(contract=sol_leg.LOADER.hex())
        try:
            node.verify_contract(raw)
        except Fail as error:
            node.verify_contract(new()[0])
            return str(error)
        raise Fail("another program was accepted")
    checks.run("any other program is refused before a deposit", other_code)
    for k in keys.values():
        k.path.unlink()


def main() -> int:
    require_isolation()
    config, chain = json.loads(Path(sys.argv[1]).read_text()), sys.argv[4]
    with tempfile.TemporaryDirectory(prefix="exchange-contracts-") as tmp, open(sys.argv[2], "a") as log:
        root = Path(tmp)
        pair = {"ethereum": EthPair, "solana": SolPair}[chain](config[chain], root)
        checks = Checks(log, chain)
        try:
            log.write(json.dumps({"scenario": "provenance", "status": "INFO", "commit": os.environ.get("GPUBNB_COMMIT"),
                                  "nodes": [n.spec["version"] for n in pair.nodes],
                                  "sha256": [n.spec["sha256"] for n in pair.nodes]}) + "\n")
            {"ethereum": ethereum, "solana": solana}[chain](pair, root, checks)
        finally:
            pair.stop()
    print(json.dumps({"suite": "contracts", "chain": chain, **checks.count}))
    return 1 if checks.count["FAIL"] or not checks.count["PASS"] else 0


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main())
