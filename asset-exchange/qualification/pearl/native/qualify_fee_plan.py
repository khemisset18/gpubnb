"""Exercise bounded pre-signed Pearl refunds on isolated native nodes, or replay the public blocks."""
import argparse
from dataclasses import dataclass
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from fee_plan import choose_quote, verify_plan
from private_node import GENESIS, MAGIC, private_node, record, require
from qualify import accept, generate, relay_minimum, relay_rate, submit_fixture_block


CONFIRMED_RATES = (1_000, 11_000, 20_000, 21_746)
OVER_BUDGET = 21_747


@dataclass(frozen=True)
class Payment:
    raw: str
    txid: str
    previous: tuple[str, int, str] | None = None
    vsize: int | None = None
    fee: int | None = None


def save_block(archive, branch, height, block):
    block_hash, raw = block
    entry = ZipInfo(f"{branch}/{height:03d}-{block_hash}.blk", (1980, 1, 1, 0, 0, 0))
    archive.writestr(entry, bytes.fromhex(raw), compress_type=ZIP_DEFLATED, compresslevel=1)


def restore(node, blocks):
    height = node.rpc("getblockcount")
    require(0 <= height <= len(blocks), "observer tip is beyond the archived checkpoint")
    expected_tip = blocks[height-1][0] if height else GENESIS
    require(node.rpc("getbestblockhash") == expected_tip, "observer prefix differs from the public checkpoint")
    for block in blocks[height:]:
        submit_fixture_block(node, *block)
    require(node.rpc("getblockcount") == len(blocks) and node.rpc("getbestblockhash") == blocks[-1][0],
            "restored chain does not match public checkpoint")
    return height


def output_at(node, txid, amount, script):
    out = node.rpc("gettxout", txid, 0)
    require(out and out["value"] * 100_000_000 == amount and out["scriptPubKey"]["hex"] == script,
            "wrong confirmed output")
    return out


def selected_pair(nodes, quotes):
    rates = [relay_rate(node) for node in nodes]
    return choose_quote(quotes, max(rates)), rates


def pool_ids(node):
    pool = node.rpc("getrawmempool")
    require(type(pool) is list and all(type(txid) is str for txid in pool), "invalid private observer mempool")
    ids = frozenset(pool)
    require(len(ids) == len(pool), "duplicate transaction in private observer mempool")
    return ids


def observer_views(nodes, network, height, tip, rates, replaceable=None, *, background=frozenset()):
    require(1 <= len(nodes) <= 2 and len({id(node) for node in nodes}) == len(nodes),
            "distinct private observers required")
    views = []
    for node, rate in zip(nodes, rates, strict=True):
        pool = pool_ids(node)
        require(pool == background or (replaceable is not None and pool == background | {replaceable}),
                "unexpected payment in private observer mempool")
        require(relay_rate(node) == rate, "private observer relay floor changed")
        # Read the chain tip last, including just before the first submission.
        info = node.rpc("getblockchaininfo")
        require(info["chain"] == network and type(info["blocks"]) is int and type(info["headers"]) is int
                and info["blocks"] == info["headers"] == height and info["bestblockhash"] == tip,
                "private observer tip differs from the expected chain checkpoint")
        views.append(pool)
    return views


def check_previous(node, previous, height, tip):
    txid, amount, script = previous
    out = node.rpc("gettxout", txid, 0, False)
    require(isinstance(out, dict) and out.get("bestblock") == tip and out.get("coinbase") is False
            and type(out.get("confirmations")) is int and 0 < out["confirmations"] <= height
            and type(out.get("value")) in (int, Decimal) and out["value"] * 100_000_000 == amount
            and out.get("scriptPubKey", {}).get("hex") == script,
            "private observer does not confirm the exact payment prevout")


def check_payment(nodes, network, height, tip, rates, payment, *, replaceable=None, background=frozenset()):
    require(payment.txid not in background and replaceable not in background, "payment included in workload")
    # Pearl's witness hash covers exactly the complete bytes given to the node.
    raw = bytes.fromhex(payment.raw)
    wtxid = hashlib.sha256(hashlib.sha256(raw).digest()).digest()[::-1].hex()
    initial = observer_views(nodes, network, height, tip, rates, replaceable, background=background)
    for node in nodes:
        if payment.previous is None:
            require(node.rpc("gettxout", payment.txid, 0, False) is None, "private contract already funded")
        else:
            check_previous(node, payment.previous, height, tip)
            if background:
                txid = payment.previous[0]
                spend, = node.rpc("gettxspendingprevout", [{"txid": txid, "vout": 0}])
                spender = spend.get("spendingtxid")
                require(spend.get("txid") == txid and type(spend.get("vout")) is int and spend["vout"] == 0
                        and (spender is None or spender == replaceable), "private workload spends the payment input")
    for node in nodes:
        result = accept(node, payment.raw)
        require(result.get("allowed") is True and result.get("txid") == payment.txid and result.get("wtxid") == wtxid
                and type(result.get("vsize")) is int and result["vsize"] > 0,
                "signed payment failed private observer admission or transaction identity")
        if payment.vsize is not None:
            fee = result.get("fees", {}).get("base")
            require(result["vsize"] == payment.vsize and type(fee) in (int, Decimal)
                    and fee * 100_000_000 == payment.fee, "private admission differs from verified payment fee or size")
    # Finish the second round at the observer that will receive the first write.
    final = observer_views(nodes[::-1], network, height, tip, rates[::-1], replaceable, background=background)
    require(final[::-1] == initial,
            "private observer mempool changed after admission")


def submit_payment(nodes, network, height, tip, rates, payment, *, replaceable=None, background=frozenset()):
    check_payment(nodes, network, height, tip, rates, payment, replaceable=replaceable, background=background)
    # Every observer must pass admission before the first write. The node still
    # applies its own policy at submission. An uncertain write is not retried here.
    destinations = nodes[:1] if payment.previous is None else nodes
    for node in destinations:
        require(node.rpc("sendrawtransaction", payment.raw) == payment.txid, "submitted payment ID changed")
        remaining = pool_ids(node)
        require(payment.txid in remaining and remaining <= background | {payment.txid},
                "submitted payment missing or unexpected transactions in the mempool")


def try_funding(nodes, plan, quotes, tip):
    require(len(nodes) == 2, "two agreeing private observers required before funding")
    quote, rates = selected_pair(nodes, quotes)
    if quote is None:
        observer_views(nodes, plan["network"], 100, tip, rates)
        for node in nodes:
            require(node.rpc("gettxout", plan["fundingTxid"], 0, False) is None, "private contract already funded")
        record("funding-refused-by-cap", floors=rates, max_fee_grains=plan["maxRefundFeeGrains"],
               funding_submitted=False, tip=tip)
        return False
    submit_payment(nodes, plan["network"], 100, tip, rates, Payment(plan["funding"], plan["fundingTxid"]))
    record("funding-submitted-after-verification", funding=plan["fundingTxid"], floors=rates,
           cheapest_refund_fee=quote["FeeGrains"], maximum_refund_fee=plan["maxRefundFeeGrains"])
    return True


def check_admission(node, plan, quotes):
    rate = relay_rate(node)
    for option, quote in zip(plan["options"], quotes, strict=True):
        result = accept(node, option["refund"])
        fee = quote["FeeGrains"]
        minimum = relay_minimum(rate, quote["Vsize"])
        if fee >= minimum:
            require(result.get("allowed") and result["vsize"] == quote["Vsize"] and
                    result["fees"]["base"] * 100_000_000 == fee, "native refund admission differs from quote")
        else:
            require(not result.get("allowed") and f"has {fee} fees which is under the required amount of {minimum}"
                    in result.get("reject-reason", ""), "unexpected reason for fee refusal")
        record("refund-admission", rate=rate, fee_grains=fee, required_grains=minimum,
               allowed=bool(result.get("allowed")), txid=quote["Txid"], reason=result.get("reject-reason"))


def confirm_pair(node, peers, plan, quotes, archive, expected_fee, tip, *, replaceable=None):
    observers = [node, *peers]
    quote, rates = selected_pair(observers, quotes)
    funding = (plan["fundingTxid"], plan["contractGrains"], plan["contractScript"])
    if expected_fee is None:
        require(quote is None, "over-budget choice")
        observer_views(observers, plan["network"], plan["height"], tip, rates)
        for observer in observers:
            check_previous(observer, funding, plan["height"], tip)
        record("recovery-refused-by-cap", floor=max(rates), max_fee_grains=plan["maxRefundFeeGrains"],
               required_grains=relay_minimum(max(rates), quotes[-1]["Vsize"]), funding_unspent=True, sent=False)
        return
    require(quote and quote["FeeGrains"] == expected_fee, "unexpected recovery fee chosen")
    choice = next(row for row in plan["options"] if row["refundTxid"] == quote["Txid"])
    first = plan["contractGrains"] - quote["FeeGrains"]
    refund = Payment(choice["refund"], quote["Txid"], funding, quote["Vsize"], quote["FeeGrains"])
    child = Payment(choice["child"], quote["ChildTxid"], (quote["Txid"], first, plan["destination"]),
                    quote["ChildVsize"], quote["ChildFeeGrains"])
    payments = [(refund, first, plan["destination"], replaceable),
                (child, first - quote["ChildFeeGrains"], plan["nextScript"], None)]
    for height, (payment, amount, script, pending) in enumerate(payments, plan["height"] + 1):
        submit_payment(observers, plan["network"], height - 1, tip, rates, payment, replaceable=pending)
        block = generate(node)
        for peer in peers:
            submit_fixture_block(peer, *block)
        for observer in observers:
            require(observer.rpc("getblockhash", height) == block[0] and
                    observer.rpc("gettxout", payment.previous[0], 0) is None and
                    output_at(observer, payment.txid, amount, script)["confirmations"] == 1, "nodes disagree on payment")
        tip = block[0]
        save_block(archive, f"rate-{max(rates)}", height, block)
        record("confirmed-presigned-payment", rate=max(rates), height=height, block=block[0], txid=payment.txid,
               spent=payment.previous[0], paid_grains=amount, fee_grains=payment.fee,
               vsize=payment.vsize, observers=len(observers))


def campaign(args, root, archive):
    plan, quotes = verify_plan(args.plan, args.commitment, args.network, args.verifier)
    record("all-payments-verified-before-funding", commitment=args.commitment, network=args.network, quotes=quotes)
    seed = []
    with args.blocks.open() as source:
        for height, line in enumerate(source, 1):
            require(height <= 100 and len(line) <= 2_000_256, "oversized public chain fixture")
            block_hash, raw = json.loads(line)
            seed.append((block_hash, raw))
    require(len(seed) == 100, "unexpected coinbase maturity checkpoint")

    def observer(name, rate=1_000, existing=False):
        return private_node(args.pearld, root / name, args.network, plan["payout"],
                            relay_grains_per_kvb=rate, existing=existing)

    with observer("a") as a:
        restore(a, seed)
        # Exercise the ordinary funding entry point with independently configured, disagreeing observers.
        with observer("above-cap", OVER_BUDGET) as over:
            restore(over, seed)
            require(not try_funding([a, over], plan, quotes, seed[-1][0]), "uncovered private funding was submitted")
            require(not a.rpc("getrawmempool") and not over.rpc("getrawmempool"), "refused funding reached a mempool")
        with observer("b") as b:
            restore(b, seed)
            require(try_funding([a, b], plan, quotes, seed[-1][0]), "covered private funding refused")
            for height, block in enumerate(seed, 1):
                save_block(archive, "common", height, block)
            common = list(seed)
            for height in range(101, 105):
                block = generate(a)
                submit_fixture_block(b, *block)
                common.append(block)
                save_block(archive, "common", height, block)
                for node in (a, b):
                    output_at(node, plan["fundingTxid"], plan["contractGrains"], plan["contractScript"])
                if height == 103:
                    for option in plan["options"]:
                        result = accept(b, option["refund"])
                        require(not result.get("allowed") and "not finalized" in result.get("reject-reason", ""),
                                "premature plan refund admitted")
            cheap = plan["options"][0]
            require(a.rpc("sendrawtransaction", cheap["refund"]) == cheap["refundTxid"] and
                    a.rpc("getrawmempool") == [cheap["refundTxid"]] and not b.rpc("getrawmempool"),
                    "unexpected initial pending refund")
            record("low-fee-refund-pending-on-a", txid=cheap["refundTxid"], height=104,
                   tip=b.rpc("getbestblockhash"), b_rate=relay_rate(b))

        # A private restart may return to genesis. Only extend an independently checked public prefix.
        plan, quotes = verify_plan(args.plan, args.commitment, args.network, args.verifier)
        with observer("b", 20_000, existing=True) as b:
            require(not b.rpc("getrawmempool") and relay_rate(b) == 20_000, "unexpected restart mempool or policy")
            recovered_height = restore(b, common)
            output_at(b, plan["fundingTxid"], plan["contractGrains"], plan["contractScript"])
            record("funded-observer-restored-at-new-floor", rate=relay_rate(b), initial_height=recovered_height,
                   revalidated_blocks=len(common)-recovered_height, final_height=len(common), tip=common[-1][0])
            check_admission(b, plan, quotes)
            confirm_pair(b, [a], plan, quotes, archive, 3_000, common[-1][0], replaceable=cheap["refundTxid"])
            require(a.rpc("gettxout", cheap["refundTxid"], 0) is None, "replaced refund still canonical")
            record("pending-refund-replaced-and-observers-converged", old=cheap["refundTxid"],
                   confirmed=quotes[-1]["Txid"], common_tip=a.rpc("getbestblockhash"), floors=[1_000, 20_000])

    for rate, expected_fee in [(1_000, 1_500), (11_000, 2_000), (21_746, 3_000), (OVER_BUDGET, None)]:
        with observer(f"branch-{rate}", rate) as node:
            restore(node, common)
            require(relay_rate(node) == rate, "wrong private relay floor")
            check_admission(node, plan, quotes)
            confirm_pair(node, [], plan, quotes, archive, expected_fee, common[-1][0])


def replay(args, root, archive):
    plan, quotes = verify_plan(args.plan, args.commitment, args.network, args.verifier)
    expected_members = {("common", h) for h in range(1, 105)}
    expected_members.update((f"rate-{r}", h) for r in CONFIRMED_RATES for h in (105, 106))
    members = {}
    for entry in archive.infolist():
        branch, name = entry.filename.split("/")
        height, filename = name.split("-", 1)
        block_hash = filename.removesuffix(".blk")
        key = (branch, int(height))
        require(key in expected_members and key not in members and len(block_hash) == 64 and
                len(bytes.fromhex(block_hash)) == 32 and filename.endswith(".blk") and 0 < entry.file_size <= 1_000_000,
                "unexpected public block in archive")
        members[key] = (block_hash, archive.read(entry).hex())
    require(set(members) == expected_members, "public archive is incomplete")
    common = [members["common", h] for h in range(1, 105)]
    for rate in CONFIRMED_RATES:
        quote = choose_quote(quotes, rate)
        with private_node(args.pearld, root / str(rate), args.network, plan["payout"], relay_grains_per_kvb=rate) as node:
            restore(node, common)
            output_at(node, plan["fundingTxid"], plan["contractGrains"], plan["contractScript"])
            amount = plan["contractGrains"]-quote["FeeGrains"]
            for height, txid, prev, value, dest in [
                    (105, quote["Txid"], plan["fundingTxid"], amount, plan["destination"]),
                    (106, quote["ChildTxid"], quote["Txid"], amount-quote["ChildFeeGrains"], plan["nextScript"])]:
                block = members[f"rate-{rate}", height]
                submit_fixture_block(node, *block)
                require(node.rpc("getblockhash", height) == block[0] and node.rpc("gettxout", prev, 0) is None and
                        output_at(node, txid, value, dest)["confirmations"] == 1, "passive replay payment mismatch")
                record("public-plan-payment-replayed", rate=rate, height=height, block=block[0], txid=txid, grains=value)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--network", required=True, choices=tuple(MAGIC))
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--commitment", required=True, help="independently retained SHA-256 from preparation")
    parser.add_argument("--verify-refund", dest="verifier", type=Path, required=True)
    parser.add_argument("--pearld", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--blocks", type=Path, help="100 prepared public blocks; create a new evidence ZIP")
    mode.add_argument("--replay", action="store_true", help="passively validate all four branches from the existing ZIP")
    args = parser.parse_args()
    args.verifier = args.verifier.resolve(strict=True)
    args.pearld = args.pearld.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="prl-refund-plan-") as tmp:
        root = Path(tmp)
        if args.replay:
            with ZipFile(args.archive) as archive:
                replay(args, root, archive)
        else:
            require(not args.archive.exists(), "output archive already exists")
            with tempfile.TemporaryDirectory(dir=args.archive.parent, prefix="prl-public-archive-") as staging:
                pending = Path(staging) / "public.zip"
                with ZipFile(pending, "x") as archive:
                    campaign(args, root, archive)
                # Publish a complete archive once. An interrupted run leaves the requested path available for retry.
                os.link(pending, args.archive)
    require(not root.exists(), "private plan node data directory remains")
    record("fee-plan-run-complete", network=args.network, passive=args.replay, private_data_removed=True)
