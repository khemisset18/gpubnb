#!/usr/bin/env python3
"""Cross-chain HTLC swap LTC <-> ZEC or BTC <-> ZEC (transparent) on Regtest nodes.

PAIR_CHAIN selects the other chain: litecoin (default), bitcoin or dogecoin (legacy P2SH leg).

Alice gives LTC and wants ZEC; Bob gives ZEC and wants LTC. Same SHA-256
hash on both legs: LTC P2WSH (Litecoin Core 0.21.5.8), ZEC transparent P2SH
V5 / ZIP 244 (Zebra 7.1.0, NU7). The ZEC leg is built and signed by
pair_htlc.rs (zebra-script example); every ZEC transaction is checked by
Zebra's script engine and then by the node itself.

Scenarios:
  happy_path      Alice locks LTC; Bob checks it and locks ZEC; Alice claims
                  ZEC; Bob reads the preimage from the public Zebra block and
                  claims LTC
  timeout_order   Bob's ZEC refund opens well before Alice's LTC refund
                  (checked in Mainnet wall-clock time: ZEC 25 s since NU7, LTC 150 s)
  alice_vanishes  both lock, Alice never claims: Zebra refuses Bob's early
                  refund, then confirms it; Alice refunds LTC later
Disposable nodes, no peers, no real funds.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "litecoin"))
sys.path.insert(0, str(HERE.parent / "zcash"))

from segwit_htlc_swap import Chain, bob_accepts_lock  # noqa: E402
from candidate_htlc import build_synthetic_htlc_script  # noqa: E402
from native_regtest import EphemeralKey, Fail, require  # noqa: E402
import qualify as zq  # noqa: E402  (Zebra node launcher and RPC from #429)

BLOCK_SECONDS = {"litecoin": 150, "bitcoin": 600, "dogecoin": 60, "zcash": 25}  # ZIP 218: 25 s since NU7
OTHER_LOCK_BLOCKS = {"litecoin": 48, "bitcoin": 6, "dogecoin": 120}
OTHER_AMOUNT = {"litecoin": 4 * 100_000_000, "bitcoin": 4 * 100_000_000, "dogecoin": 1000 * 100_000_000}
SAFETY_SECONDS = 1800
ZEC_LOCK_BLOCKS = 36  # 15 minutes
ZEC_CONTRACT = 1_000_000
ZEC_FEE = 10_000


def check_timeouts(alice_blocks_ltc: int, bob_blocks_zec: int, chain: str = "litecoin") -> None:
    alice_s = alice_blocks_ltc * BLOCK_SECONDS[chain]
    bob_s = bob_blocks_zec * BLOCK_SECONDS["zcash"]
    require(bob_s + SAFETY_SECONDS <= alice_s, f"unsafe time-lock ordering: Bob {bob_s}s, Alice {alice_s}s")


class ZecTool:
    def __init__(self, binary: str):
        self.p = subprocess.Popen([binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                  env={"LC_ALL": "C", "RAYON_NUM_THREADS": "2"})
        label, self.miner, self.script = self.p.stdout.readline().split()
        require(label == "miner", "tool did not start")

    def ask(self, request: str, lines: int) -> dict:
        self.p.stdin.write(request + "\n")
        self.p.stdin.flush()
        out = {}
        for _ in range(lines):
            parts = self.p.stdout.readline().split()
            require(parts, f"tool refused: {request.split()[0]}")
            out[parts[0]] = parts[1:]
        return out

    def close(self):
        if self.p.poll() is None:
            self.p.stdin.write("quit\n")
            self.p.stdin.flush()
            self.p.wait(timeout=10)


def main() -> int:
    name = os.environ.get("PAIR_CHAIN", "litecoin")
    cli = {"litecoin": ("LITECOIN_BIN_DIR", "litecoin-cli", "LITECOIN_REGTEST_DATADIR"),
           "bitcoin": ("BITCOIN_BIN_DIR", "bitcoin-cli", "BITCOIN_REGTEST_DATADIR"),
           "dogecoin": None}[name]
    if name == "dogecoin":
        from doge_leg import DogeChain
        ltc = DogeChain(os.path.join(os.environ["DOGECOIN_BIN_DIR"], "dogecoin-cli"), os.environ["DOGECOIN_REGTEST_DATADIR"])
    else:
        ltc = Chain(name, os.path.join(os.environ[cli[0]], cli[1]), os.environ[cli[2]])
    pair = {"litecoin": "LTC", "bitcoin": "BTC", "dogecoin": "DOGE"}[name] + "/ZEC"
    lock_blocks = OTHER_LOCK_BLOCKS[name]
    evidence = Path(os.environ.get("PAIR_EVIDENCE", pair.replace("/", "-").lower() + "-swap.jsonl")).open("w")
    results: dict[str, str] = {}

    def record(name, **data):
        results[name] = "PASS"
        line = json.dumps({"pair": pair, "scenario": name, "status": "PASS", **data}, default=str)
        evidence.write(line + "\n")
        evidence.flush()
        print("PAIR PASS", line, flush=True)

    tool = ZecTool(os.environ["ZEC_PAIR_TOOL"])
    tmp = Path(tempfile.mkdtemp(prefix="swap-keys-"))
    os.chmod(tmp, 0o700)
    keys = []
    try:
        ltc_version = ltc.setup()
        with tempfile.TemporaryDirectory(prefix="zebra-") as scratch, \
                zq.node(Path(os.environ["ZEBRAD"]), Path(scratch) / "zec", tool.miner) as zec:
            blocks = zec.rpc("generate", 110, timeout=120)
            record("provenance", segwitChain=name, segwitNode=ltc_version, zebraGenesis=zq.GENESIS, zecBlocks=len(blocks))

            def coinbase(i):
                txid = zec.rpc("getblock", blocks[i], 1)["tx"][0]
                out = zec.rpc("gettxout", txid, 0, False)
                require(out["coinbase"] and out["scriptPubKey"]["hex"] == tool.script, "wrong coinbase")
                return txid, int(out["value"] * 100_000_000)

            def zmine(expect=None):
                h, = zec.rpc("generate", 1)
                if expect:
                    require(expect in zec.rpc("getblock", h, 1)["tx"], "tx missing from Zebra block")
                return h

            def zheight():
                return zec.rpc("getblockchaininfo")["blocks"]

            alice = EphemeralKey(tmp, "alice")
            bob = EphemeralKey(tmp, "bob")
            keys += [alice, bob]
            ltc_amount = OTHER_AMOUNT[name]

            # --- happy path --------------------------------------------------
            secret = os.urandom(32)
            h = hashlib.sha256(secret).digest()
            t_ltc, t_zec = ltc.height() + lock_blocks, zheight() + ZEC_LOCK_BLOCKS
            check_timeouts(t_ltc - ltc.height(), t_zec - zheight(), name)
            s_ltc = build_synthetic_htlc_script(h, bob.public, alice.public, t_ltc)
            a_lock = ltc.lock(s_ltc, ltc_amount)
            require(bob_accepts_lock(ltc, a_lock["txid"], s_ltc, ltc_amount), "Alice lock not verified")
            cb, value = coinbase(0)
            leg = tool.ask(f"fund {cb} 0 {value} {h.hex()} {t_zec}", 3)
            funding_txid, funding_raw = leg["funding"]
            require(zec.rpc("sendrawtransaction", funding_raw) == funding_txid, "ZEC funding refused")
            zmine(funding_txid)
            escrow = zec.rpc("gettxout", funding_txid, 0, False)
            require(escrow["scriptPubKey"]["hex"] == leg["escrow"][0] and
                    int(escrow["value"] * 100_000_000) == ZEC_CONTRACT, "ZEC escrow not as agreed")
            claim_txid, claim_raw = tool.ask(f"claim {secret.hex()}", 1)["claim"]
            require(zec.rpc("sendrawtransaction", claim_raw) == claim_txid, "ZEC claim refused")
            claim_block = zmine(claim_txid)
            require(zec.rpc("gettxout", funding_txid, 0, False) is None, "ZEC escrow still unspent")
            raw_block = zec.rpc("getblock", claim_block, 0)
            pre = bytes.fromhex(tool.ask(f"extract {raw_block} {claim_txid} {h.hex()}", 1)["preimage"][0])
            require(pre == secret, "extracted preimage differs")
            ltc_claim = ltc.broadcast(ltc.spend(s_ltc, a_lock, ltc.new_spk(), bob, branch="claim", preimage=pre))
            record("happy_path", aliceLockSegwit=a_lock["txid"], bobFundZec=funding_txid, aliceClaimZec=claim_txid,
                   preimageReadFromZebraBlock=claim_block, bobClaimSegwit=ltc_claim, zecFeeZat=ZEC_FEE)

            # --- time-lock ordering ------------------------------------------
            grid = {"litecoin": ([[12, 36], [16, 36]], [[24, 36], [48, 36]]),
                    "bitcoin": ([[3, 36], [4, 36]], [[5, 36], [6, 36]]),
                    "dogecoin": ([[30, 36], [40, 36]], [[45, 36], [120, 36]])}[name]
            refused = []
            for a_blocks, b_blocks in grid[0] + grid[1]:
                try:
                    check_timeouts(a_blocks, b_blocks, name)
                except Fail:
                    refused.append([a_blocks, b_blocks])
            require(refused == grid[0], f"ordering check wrong: {refused}")
            record("timeout_order", refused=refused, accepted=grid[1],
                   blockSeconds=BLOCK_SECONDS, safetySeconds=SAFETY_SECONDS)

            # --- Alice vanishes after both locks -------------------------------
            secret = os.urandom(32)
            h = hashlib.sha256(secret).digest()
            t_ltc, t_zec = ltc.height() + lock_blocks, zheight() + ZEC_LOCK_BLOCKS
            check_timeouts(t_ltc - ltc.height(), t_zec - zheight(), name)
            s_ltc = build_synthetic_htlc_script(h, bob.public, alice.public, t_ltc)
            a_lock = ltc.lock(s_ltc, ltc_amount)
            cb, value = coinbase(1)
            leg = tool.ask(f"fund {cb} 0 {value} {h.hex()} {t_zec}", 3)
            funding_txid, funding_raw = leg["funding"]
            refund_txid, refund_raw = leg["refund"]
            require(zec.rpc("sendrawtransaction", funding_raw) == funding_txid, "ZEC funding refused")
            zmine(funding_txid)
            try:
                zec.rpc("sendrawtransaction", refund_raw)
                raise Fail("Zebra accepted the ZEC refund before its lock")
            except zq.RpcError as error:
                early = str(error.args[0].get("message", ""))[:160]
            while zheight() < t_zec:
                zmine()
            require(zec.rpc("sendrawtransaction", refund_raw) == refund_txid, "ZEC refund refused at lock")
            zmine(refund_txid)
            alice_refund = ltc.spend(s_ltc, a_lock, ltc.new_spk(), alice, branch="refund", locktime=t_ltc)
            ltc.refused(alice_refund)
            ltc.mine(t_ltc - ltc.height())
            record("alice_vanishes", zecEarlyRefundRefused=early, bobRefundZec=refund_txid,
                   aliceRefundSegwit=ltc.broadcast(alice_refund), bobRefundBeforeAlice=True)

            # --- hardening: reorgs, ZIP 317 fee floor, fee bump (RBF) ---------------
            import hardening as H
            secret = os.urandom(32)
            h = hashlib.sha256(secret).digest()
            # Room for the reorg and the confirmation blocks mined before Bob locks.
            t_ltc, t_zec = ltc.height() + lock_blocks + H.MIN_CONF + 1, zheight() + ZEC_LOCK_BLOCKS
            s_ltc = build_synthetic_htlc_script(h, bob.public, alice.public, t_ltc)
            a_lock = ltc.lock(s_ltc, ltc_amount)
            require(not H.accepts_lock(ltc, a_lock, s_ltc, ltc_amount), "lock accepted at 1 confirmation")
            lock_block = H.reorg_out(ltc, a_lock["txid"])
            require(a_lock["txid"] in H.mempool(ltc), "reorged lock not back in mempool")
            require(not H.accepts_lock(ltc, a_lock, s_ltc, ltc_amount), "reorged lock still accepted")
            H.mine_fresh(ltc, H.MIN_CONF)
            require(H.accepts_lock(ltc, a_lock, s_ltc, ltc_amount), "lock not accepted at MIN_CONF")
            t_zec = zheight() + ZEC_LOCK_BLOCKS
            check_timeouts(t_ltc - ltc.height(), t_zec - zheight(), name)
            cb, value = coinbase(2)
            leg = tool.ask(f"fund {cb} 0 {value} {h.hex()} {t_zec}", 3)
            funding_txid, funding_raw = leg["funding"]
            require(zec.rpc("sendrawtransaction", funding_raw) == funding_txid, "ZEC funding refused")
            zmine(funding_txid)
            cheap_txid, cheap_raw = tool.ask(f"claim {secret.hex()} 1000", 1)["claim"]
            try:
                zec.rpc("sendrawtransaction", cheap_raw)
                raise Fail("Zebra accepted a ZEC claim below the ZIP 317 conventional fee")
            except zq.RpcError as error:
                zip317 = str(error.args[0].get("message", ""))[:200]
            require(cheap_txid not in zec.rpc("getrawmempool"), "under-paid claim entered the mempool")
            claim_txid, claim_raw = tool.ask(f"claim {secret.hex()}", 1)["claim"]
            require(zec.rpc("sendrawtransaction", claim_raw) == claim_txid, "ZEC claim refused")
            claim_block = zmine(claim_txid)
            pre = bytes.fromhex(tool.ask(f"extract {zec.rpc('getblock', claim_block, 0)} {claim_txid} {h.hex()}",
                                         1)["preimage"][0])
            require(pre == secret, "extracted preimage differs")
            dest = ltc.new_spk()
            bob_fees = H.fee_ladder(ltc, lambda fee, seq: ltc.spend(s_ltc, a_lock, dest, bob, branch="claim",
                                                                   preimage=pre, fee=fee, sequence=seq))
            high_txid = bob_fees["high"]
            ltc.mine(1)
            bob_block = H.reorg_out(ltc, high_txid)
            require(high_txid in H.mempool(ltc), "reorged claim not back in mempool")
            new_block = H.remine_and_check(ltc, high_txid, bob_block)
            record("reorg_and_fees", minConf=H.MIN_CONF, lockRefusedAt1Conf=True, lockReorgedOut=lock_block,
                   zip317UnderpaidRefused=zip317, aliceClaimZec=claim_txid, bobClaimFees=bob_fees,
                   bobClaimReorgedOut=bob_block,
                   bobClaimReconfirmed=new_block)
    finally:
        tool.close()
        for k in keys:
            k.destroy()
        try:
            tmp.rmdir()
        except OSError:
            pass
        evidence.write(json.dumps({"scenario": "summary", "results": results, "realFunds": False}) + "\n")
        evidence.close()
    print(json.dumps(results, indent=1))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Fail, zq.RpcError, RuntimeError) as exc:
        print(f"PAIR FAIL {exc}", file=sys.stderr)
        sys.exit(1)
