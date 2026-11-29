"""Replay keyless Regtest recovery after the relay floor returns below the committed budget."""
import argparse
from collections import Counter
from pathlib import Path
import re
import tempfile
from zipfile import ZipFile

from fee_plan import verify_plan
from private_node import private_node, record, require
from qualify import relay_minimum, submit_fixture_block
from qualify_fee_plan import check_previous, pool_ids, restore, selected_pair, submit_payment
from qualify_observers import ALLOWED_RPC, ARCHIVE_SHA, PLAN_SHA, VERIFIER_SHA, digest, read_blocks, verify_namespace
from qualify_pressure import payments


AUTHORIZATION = "AUTHORIZE_PRL_PRIVATE_FEE_RELIEF"
CAP = 3_000
HIGH_FLOOR = 21_747
RELIEF_FLOOR = 20_000
LOW_FLOOR = 1_000
RPC_BUDGET = 780


def archived_child(path):
    with ZipFile(path) as archive:
        rows = []
        for entry in archive.infolist():
            match = re.fullmatch(r"rate-20000/106-([a-f0-9]{64})\.blk", entry.filename)
            if match:
                require(0 < entry.file_size <= 1_000_000, "unexpected archive block size")
                rows.append((match[1], archive.read(entry).hex()))
        require(len(rows) == 1, "unexpected archived child confirmation")
        return rows[0]


class RecoveryNode:
    def __init__(self, node, counters, blocks, payments_to_send=()):
        self.node = node
        self.counters = counters
        self.blocks = {raw for _, raw in blocks}
        self.payments = {p.raw for p in payments_to_send}
        self.admissions = []

    def rpc(self, method, *args, **kwargs):
        require(method in ALLOWED_RPC | {"sendrawtransaction", "getconnectioncount"}, "unexpected private RPC")
        require(sum(self.counters.values()) < RPC_BUDGET, "private RPC budget exhausted")
        if method in {"sendrawtransaction", "submitblock"}:
            permitted = self.payments if method == "sendrawtransaction" else self.blocks
            require(len(args) == 1 and args[0] in permitted, "only committed transactions and blocks may be submitted")
            permitted.remove(args[0])
        self.counters[method] += 1
        result = self.node.rpc(method, *args, **kwargs)
        if method == "testmempoolaccept":
            self.admissions.append(result[0])
        return result


def refuse_above_cap(a, b, tip, quotes, refund, counters):
    selected, rates = selected_pair([a, b], quotes)
    require(selected is None and rates == [LOW_FLOOR, HIGH_FLOOR], "unexpected signed quote over budget")
    try:
        submit_payment([a, b], "regtest", 104, tip, rates, refund)
    except RuntimeError as error:
        require(str(error) == "signed payment failed private observer admission or transaction identity",
                "unexpected native capped-refund refusal")
        admitted, refused = a.admissions[-1], b.admissions[-1]
        minimum = relay_minimum(HIGH_FLOOR, refund.vsize)
        require(minimum == CAP + 1 and admitted.get("allowed") is True
                and refused.get("allowed", False) is False and refused.get("txid") == refund.txid
                and f"has {CAP} fees which is under the required amount of {minimum}" in refused.get("reject-reason", ""),
                "the native refusal does not match the signed cap")
    else:
        raise RuntimeError("over-budget refund was sent")
    require(counters["sendrawtransaction"] == 0, "unexpected submission while fee floor exceeds the cap")
    for node in (a, b):
        require(not pool_ids(node), "mempool changed after fee refusal")
        check_previous(node, refund.previous, 104, tip)
    record("budget-refusal-preserved-funding", relay_floor=HIGH_FLOOR, required_grains=minimum,
           cap_grains=CAP, funding_unspent=True, sends=0, tip=tip)


def confirm_archived(nodes, block, height, payment, destination):
    confirmed_amount = payment.previous[1] - payment.fee
    for node in nodes:
        submit_fixture_block(node, *block)
        require(node.rpc("getblockcount") == height and node.rpc("getbestblockhash") == block[0]
                and node.rpc("gettxout", payment.previous[0], 0, False) is None
                and not pool_ids(node), "confirmation did not replace the pending payment")
        check_previous(node, (payment.txid, confirmed_amount, destination), height, block[0])
    record("payment-confirmed-on-both", txid=payment.txid, height=height, block=block[0],
           paid_grains=confirmed_amount, fee_grains=payment.fee)


def run(args):
    verify_namespace(args.parent_namespace)
    digest(args.verifier, VERIFIER_SHA, 16 * 1024**2)
    plan, quotes = verify_plan(args.plan, PLAN_SHA, "regtest", args.verifier)
    common, refund_block = read_blocks(args.archive, ARCHIVE_SHA)
    child_block = archived_child(args.archive)
    tip = common[-1][0]
    cheap, _ = payments(plan, quotes[0])
    refund, child = payments(plan, quotes[-1])
    require(refund.fee == CAP and child.fee == CAP, "unexpected committed cap")
    blocks = [*common, refund_block, child_block]
    counters = Counter()
    with tempfile.TemporaryDirectory(prefix="prl-relief-") as temporary:
        root = Path(temporary)
        with private_node(args.pearld, root / "a", "regtest", plan["payout"]) as a_node:
            a = RecoveryNode(a_node, counters, blocks, (cheap, refund, child))
            restore(a, common)
            with private_node(args.pearld, root / "above", "regtest", plan["payout"],
                              relay_grains_per_kvb=HIGH_FLOOR) as b_node:
                b = RecoveryNode(b_node, counters, common)
                restore(b, common)
                refuse_above_cap(a, b, tip, quotes, refund, counters)
            # New state and a lower node relay floor. The only source is the
            # same signed plan and public blocks held outside either node.
            with private_node(args.pearld, root / "relief", "regtest", plan["payout"],
                              relay_grains_per_kvb=RELIEF_FLOOR) as b_node:
                b = RecoveryNode(b_node, counters, blocks, (refund, child))
                restore(b, common)
                selected, rates = selected_pair([a, b], quotes)
                require(selected == quotes[-1] and rates == [LOW_FLOOR, RELIEF_FLOOR], "unexpected recovery quote")
                submit_payment([a], "regtest", 104, tip, [LOW_FLOOR], cheap)
                require(pool_ids(a) == {cheap.txid} and not pool_ids(b), "unexpected pre-replacement mempools")
                submit_payment([a, b], "regtest", 104, tip, rates, refund, replaceable=cheap.txid)
                require(all(pool_ids(node) == {refund.txid} for node in (a, b)), "capped replacement failed")
                record("fee-relief-replaced-pending-refund", old_txid=cheap.txid, refund_txid=refund.txid,
                       relay_floors=rates, cap_grains=CAP, signing_processes=0)
                confirm_archived((a, b), refund_block, 105, refund, plan["destination"])
                submit_payment([a, b], "regtest", 105, refund_block[0], rates, child)
                confirm_archived((a, b), child_block, 106, child, plan["nextScript"])
                require(all(node.rpc("getconnectioncount") == 0 for node in (a, b)), "unexpected external peer")
    require(not root.exists() and counters["submitblock"] == 316 and counters["sendrawtransaction"] == 5,
            "unexpected retained state or native scope")
    record("fee-relief-complete", network="regtest", archived_blocks=316, generated_blocks=0, signatures=0,
           sends=5, rpc_counts=dict(counters), plan_sha256=PLAN_SHA, archive_sha256=ARCHIVE_SHA,
           private_data_removed=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorization", choices=(AUTHORIZATION,), required=True)
    parser.add_argument("--parent-namespace", required=True)
    for arg in ("pearld", "verifier", "plan", "archive"):
        parser.add_argument("--" + arg, type=Path, required=True)
    run(parser.parse_args())
