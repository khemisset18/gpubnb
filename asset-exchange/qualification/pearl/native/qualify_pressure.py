"""Exercise the presigned recovery under bounded traffic on two private Simnet nodes."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile

from fee_plan import verify_plan
from private_node import private_node, record, require
from qualify import accept, generate, submit_fixture_block
from qualify_fee_plan import Payment, check_previous, output_at, pool_ids, restore, submit_payment
from qualify_observers import VERIFIER_SHA, digest, read_blocks, verify_namespace


AUTHORIZATION = "AUTHORIZE_PRL_PRIVATE_PRESSURE_CHECK"
PLAN_SHA = "b6cb5ffd452a0b4cd399f06a7d098d8ce7e79b919b8237952518ee822e0d8e76"
ARCHIVE_SHA = "4a7faf72c4512ea1f7053163e6c9701ea7799b12f295fbe7f480bdf86e9700bc"
CAPACITY = 5_000_000
BUSY_MINIMUM = 4_880_000
INITIAL_BATCH = 61
PRESSURE_BLOCKS = 6
TRAFFIC_COUNT = INITIAL_BATCH + PRESSURE_BLOCKS + 2
RATES = (1_000, 1_000)
NETWORK = "simnet"


def admit(nodes, raw, txid, fee, *, send=False):
    for node in nodes:
        result = accept(node, raw)
        require(result.get("allowed") is True and result.get("txid") == txid
                and result["fees"]["base"] * 100_000_000 == fee,
                f"native admission failed for a verified laboratory payment: {result.get('reject-reason')}")
    if send:
        for node in nodes:
            require(node.rpc("sendrawtransaction", raw) == txid, "native submission returned a different txid")


def mine(nodes):
    origin, peer = nodes
    block = generate(origin)
    submit_fixture_block(peer, *block)
    require(all(n.rpc("getbestblockhash") == block[0] for n in nodes), "observers did not adopt the same block")
    return block[0], origin.rpc("getblock", block[0])["tx"]


def pressure_snapshot(nodes, known):
    pools = [pool_ids(n) for n in nodes]
    require(pools[0] == pools[1] and pools[0] <= known, "observers disagree on the synthetic workload")
    sizes = [n.rpc("getmempoolinfo") for n in nodes]
    require(all(all(type(s.get(field)) is int for field in ("cap", "bytes", "size"))
                and s["cap"] == CAPACITY and BUSY_MINIMUM <= s["bytes"] <= CAPACITY and s["size"] == len(pools[0])
                for s in sizes), "mempool outside the intended pressure envelope")
    return pools[0], [s["bytes"] for s in sizes]


def prepare_traffic(nodes, signer, material, seed):
    a, b = nodes
    for node in nodes:
        restore(node, seed)
    # These blocks mature a new, unrelated Simnet coinbase. The previous
    # contract and beneficiary keys were destroyed in the original campaign.
    blocks = a.rpc("generate", 100, timeout=90)
    require(type(blocks) is list and len(blocks) == 100, "unexpected coinbase maturation count")
    for block_hash in blocks:
        submit_fixture_block(b, block_hash, a.rpc("getblock", block_hash, 0))
    coinbase = a.rpc("getblock", blocks[0])["tx"][0]
    out = a.rpc("gettxout", coinbase, 0, False)
    require(all(n.rpc("getblockcount") == 204 and n.rpc("getbestblockhash") == blocks[-1] for n in nodes)
            and out["coinbase"] is True and out["confirmations"] == 100
            and out["scriptPubKey"]["hex"] == material["script"], "unexpected Simnet workload coinbase")
    request = {"Network": NETWORK, "Txid": coinbase, "Value": int(out["value"] * 100_000_000),
               "Script": material["script"]}
    result, _ = signer.communicate(json.dumps(request), timeout=35)
    require(signer.returncode == 0 and 0 < len(result) < 12_000_000, "workload signer did not finish")
    signed = json.loads(result)
    require(set(signed) == {"split", "traffic"} and len(signed["traffic"]) == TRAFFIC_COUNT,
            "unexpected workload count")
    all_payments = [signed["split"], *signed["traffic"]]
    for row in all_payments:
        require(set(row) == {"Txid", "Raw", "Fee"} and re.fullmatch(r"[a-f0-9]{64}", row["Txid"])
                and 0 < len(row["Raw"]) < 180_000 and type(row["Fee"]) is int,
                "invalid Simnet workload payment")
    require(len({row["Txid"] for row in all_payments}) == len(all_payments), "repeated Simnet workload payment")
    record("traffic-signed-and-key-process-exited", coinbase=coinbase, matured_at_height=204,
           contract_signatures=0, traffic_signatures=len(all_payments), new_simnet_blocks=100)
    return signed["split"], signed["traffic"]


def send_traffic(nodes, row):
    admit(nodes, row["Raw"], row["Txid"], row["Fee"], send=True)


def dependent_refusal(nodes, payment):
    for node in nodes:
        result = accept(node, payment.raw)
        require(result.get("allowed", False) is False and result.get("reject-reason") == "missing-inputs"
                and result.get("txid") == payment.txid, "unexpected admission before the parent payment")


def payments(plan, quote):
    row = next(row for row in plan["options"] if row["refundTxid"] == quote["Txid"])
    amount = plan["contractGrains"] - quote["FeeGrains"]
    funding = (plan["fundingTxid"], plan["contractGrains"], plan["contractScript"])
    refund = Payment(row["refund"], quote["Txid"], funding, quote["Vsize"], quote["FeeGrains"])
    child = Payment(row["child"], quote["ChildTxid"], (refund.txid, amount, plan["destination"]),
                    quote["ChildVsize"], quote["ChildFeeGrains"])
    return refund, child


def exercise(nodes, plan, quotes, split, traffic):
    send_traffic(nodes, split)
    tip, included = mine(nodes)
    height = 205
    require(split["Txid"] in included and all(not pool_ids(n) for n in nodes), "split input is not confirmed")
    cheap, cheap_child = payments(plan, quotes[0])
    high, high_child = payments(plan, quotes[-1])

    dependent_refusal(nodes, cheap_child)
    submit_payment(nodes, NETWORK, height, tip, RATES, cheap)
    # This isolated admission check deliberately observes the node's ordinary
    # dependent-payment policy while its parent is still unconfirmed.
    admit(nodes, cheap_child.raw, cheap_child.txid, cheap_child.fee, send=True)
    require(all(pool_ids(n) == {cheap.txid, cheap_child.txid} for n in nodes), "dependent pair did not enter both pools")
    record("dependent-admission", refund=cheap.txid, child=cheap_child.txid, before_parent="missing-inputs",
           after_parent="retained")

    known = frozenset(row["Txid"] for row in traffic)
    for row in traffic[:INITIAL_BATCH]:
        send_traffic(nodes, row)
    background, sizes = pressure_snapshot(nodes, known)
    for node in nodes:
        check_previous(node, cheap.previous, height, tip)
    dependent_refusal(nodes, cheap_child)
    record("low-fee-pair-evicted", refund=cheap.txid, child=cheap_child.txid, mempool_bytes=sizes,
           funding_preserved=True, observers=2)

    pressure_end = INITIAL_BATCH + PRESSURE_BLOCKS
    for row in traffic[INITIAL_BATCH:pressure_end]:
        tip, included = mine(nodes)
        height += 1
        require(len(included) == 2 and included[1] in background, "expected a block occupied by ordinary payments")
        send_traffic(nodes, row)
        background, sizes = pressure_snapshot(nodes, known)
        record("sustained-pressure", height=height, block=tip, ordinary_transactions=1, mempool_bytes=sizes)

    # Unannounced transactions still stop the normal guard before it sends.
    try:
        submit_payment(nodes, NETWORK, height, tip, RATES, high)
    except RuntimeError as exc:
        require(str(exc) == "unexpected payment in private observer mempool", "wrong workload refusal")
    else:
        raise RuntimeError("unannounced workload unexpectedly accepted")
    require(all(pool_ids(n) == background for n in nodes), "unannounced workload changed during refusal")
    record("unannounced-workload-refused", peers=2, submitted=False)

    for payment, script, refill in ((high, plan["destination"], traffic[-2]),
                                    (high_child, plan["nextScript"], traffic[-1])):
        submit_payment(nodes, NETWORK, height, tip, RATES, payment, background=background)
        require(all(payment.txid in pool_ids(n) for n in nodes), "payment did not survive native eviction")
        tip, included = mine(nodes)
        height += 1
        amount = payment.previous[1] - payment.fee
        require(payment.txid in included and all(n.rpc("gettxout", payment.previous[0], 0, False) is None
                    and output_at(n, payment.txid, amount, script)["confirmations"] == 1 for n in nodes),
                "payment did not confirm with the signed amount on both nodes")
        send_traffic(nodes, refill)
        background, sizes = pressure_snapshot(nodes, known)
        record("pressure-payment-confirmed", txid=payment.txid, height=height, block=tip, fee_grains=payment.fee,
               paid_grains=amount, mempool_bytes=sizes, observers=2)


def run(args):
    verify_namespace(args.parent_namespace)
    digest(args.verifier, VERIFIER_SHA, 16 * 1024**2)
    plan, quotes = verify_plan(args.plan, PLAN_SHA, NETWORK, args.verifier)
    seed, _ = read_blocks(args.archive, ARCHIVE_SHA)
    with tempfile.TemporaryDirectory(prefix="prl-pressure-") as temp:
        root = Path(temp)
        with subprocess.Popen([args.traffic], text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env={"LC_ALL": "C", "GOMAXPROCS": "2"}) as signer:
            try:
                material = json.loads(signer.stdout.readline(1024))
                require(set(material) == {"payout", "script"} and material["payout"].startswith("rprl1p")
                        and re.fullmatch(r"5120[a-f0-9]{64}", material["script"]), "invalid private workload payout")
                with private_node(args.pearld, root / "a", NETWORK, material["payout"], load_test=True) as a, \
                        private_node(args.pearld, root / "b", NETWORK, material["payout"], load_test=True) as b:
                    nodes = (a, b)
                    split, traffic = prepare_traffic(nodes, signer, material, seed)
                    exercise(nodes, plan, quotes, split, traffic)
                    require(all(n.rpc("getconnectioncount") == 0 for n in nodes), "unexpected peer during test")
            finally:
                if signer.poll() is None:
                    signer.kill()
    record("pressure-campaign-complete", network=NETWORK, archive_sha256=ARCHIVE_SHA, plan_sha256=PLAN_SHA,
           observers=2, pressure_blocks=PRESSURE_BLOCKS, workload_capacity_bytes=CAPACITY, new_simnet_blocks=109,
           reward_maturity_blocks=100, unrelated_payments=TRAFFIC_COUNT, contract_signatures=0,
           private_data_removed=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--authorization", required=True, choices=[AUTHORIZATION])
    parser.add_argument("--parent-namespace", required=True)
    for name in ("pearld", "verifier", "traffic", "plan", "archive"):
        parser.add_argument("--" + name, required=True, type=Path)
    run(parser.parse_args())
