"""Qualify the Pearl payment guard using archived private Regtest blocks."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from zipfile import ZipFile

from fee_plan import choose_quote, verify_plan
from private_node import private_node, record, require
from qualify import relay_minimum, submit_fixture_block
from qualify_fee_plan import Payment, check_payment, restore, submit_payment


AUTHORIZATION = "AUTHORIZE_PRL_PRIVATE_OBSERVER_CHECK"
PLAN_SHA = "d8f97ea198a09ae3d2cea1aa8cef29c386ca22ae49bf51bd2aac6136e7a76b48"
ARCHIVE_SHA = "3a69e24016acb1bde75157dd484d9f0ca89284b029363029c5d1f795babe91b8"
VERIFIER_SHA = "26ce02ccbb1d2065b7ceb54c29d726fe17f26a6186c64c5ec97651615e027ed3"
RATES = [1_000, 20_000]
RPC_BUDGET = 520
ALLOWED_RPC = {"getblockcount", "getbestblockhash", "getblock", "getblockchaininfo", "getrawmempool",
               "getnetworkinfo", "gettxout", "testmempoolaccept", "submitblock"}


def verify_namespace(parent):
    namespace = os.readlink("/proc/self/ns/net")
    require(re.fullmatch(r"net:\[\d+\]", parent) and namespace != parent, "distinct Linux namespace required")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"], timeout=5))
    require(len(links) == 1 and links[0]["ifname"] == "lo" and {"LOOPBACK", "UP"} <= set(links[0]["flags"]),
            "isolated namespace must have only active loopback")
    for family in ("-4", "-6"):
        routes = json.loads(subprocess.check_output(["ip", "-j", family, "route", "show"], timeout=5))
        require(not routes, "unexpected route in private Regtest namespace")
    record("private-namespace-verified", namespace=namespace, parent=parent, interfaces=["lo"], routes=0)


def digest(path, expected, max_bytes):
    require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= max_bytes, "unsafe evidence input")
    with path.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == expected, "evidence SHA-256 mismatch")


def read_blocks(path, expected_sha=ARCHIVE_SHA):
    digest(path, expected_sha, 8 * 1024 * 1024)
    with ZipFile(path) as archive:
        common = {}
        successor = None
        for entry in archive.infolist():
            match = re.fullmatch(r"(common|rate-20000)/(\d{3})-([a-f0-9]{64})\.blk", entry.filename)
            if not match:
                continue
            branch, height, block_hash = match[1], int(match[2]), match[3]
            require(0 < entry.file_size <= 1_000_000, "unexpected archive block size")
            if branch == "common":
                require(1 <= height <= 104 and height not in common, "unexpected archived checkpoint")
                common[height] = block_hash, archive.read(entry).hex()
            elif height == 105:
                require(successor is None, "duplicate archived successor")
                successor = block_hash, archive.read(entry).hex()
        require(set(common) == set(range(1, 105)) and successor is not None, "incomplete archived checkpoints")
    return [common[h] for h in range(1, 105)], successor


class Observer:
    def __init__(self, node, counters, archived):
        self.node = node
        self.counters = counters
        self.archived = set(raw for _, raw in archived)
        self.after_admission = None
        self.admissions = []

    def rpc(self, method, *args, **kwargs):
        require(method in ALLOWED_RPC, "unexpected RPC outside the observer qualification scope")
        require(sum(self.counters.values()) < RPC_BUDGET, "observer qualification RPC budget exhausted")
        if method == "submitblock":
            require(len(args) == 1 and args[0] in self.archived, "only unsubmitted archived blocks may be replayed")
            self.archived.remove(args[0])
        self.counters[method] += 1
        result = self.node.rpc(method, *args, **kwargs)
        if method == "testmempoolaccept":
            self.admissions.append(result[0])
            if self.after_admission:
                callback, self.after_admission = self.after_admission, None
                callback()
        return result


def run(args):
    verify_namespace(args.parent_namespace)
    digest(args.verifier, VERIFIER_SHA, 16 * 1024 * 1024)
    plan, quotes = verify_plan(args.plan, PLAN_SHA, "regtest", args.verifier)
    common, successor = read_blocks(args.archive)
    tip = common[-1][0]
    quote = choose_quote(quotes, max(RATES))
    require(quote is not None and quote["FeeGrains"] == 3_000, "wrong committed fee choice")
    high_index = quotes.index(quote)
    high = plan["options"][high_index]
    funding = (plan["fundingTxid"], plan["contractGrains"], plan["contractScript"])
    cheap = Payment(plan["options"][0]["refund"], quotes[0]["Txid"], funding, quotes[0]["Vsize"], quotes[0]["FeeGrains"])
    refund = Payment(high["refund"], quote["Txid"], funding, quote["Vsize"], quote["FeeGrains"])
    child = Payment(high["child"], quote["ChildTxid"], (quote["Txid"], 997_000, plan["destination"]),
                    quote["ChildVsize"], quote["ChildFeeGrains"])

    counters = Counter()
    with tempfile.TemporaryDirectory(prefix="prl-observers-") as temp:
        root = Path(temp)
        with private_node(args.pearld, root / "a", "regtest", plan["payout"]) as a_node, \
                private_node(args.pearld, root / "b", "regtest", plan["payout"], relay_grains_per_kvb=RATES[1]) as b_node:
            a, b = (Observer(n, counters, [*common, successor]) for n in (a_node, b_node))
            for observer in (a, b):
                restore(observer, common)

            check_payment([a, b], "regtest", 104, tip, RATES, refund)
            record("agreed-checkpoint-refund-check", tip=tip, refund=refund.txid, floors=RATES, admitted_by_both=True)

            try:
                submit_payment([a, b], "regtest", 104, tip, RATES, cheap)
            except RuntimeError as exc:
                refused = b.admissions[-1]
                minimum = relay_minimum(RATES[1], cheap.vsize)
                expected_reason = f"has {cheap.fee} fees which is under the required amount of {minimum}"
                require(str(exc) == "signed payment failed private observer admission or transaction identity"
                        and a.admissions[-1].get("allowed") is True and refused.get("allowed", False) is False
                        and refused.get("txid") == cheap.txid and expected_reason in refused.get("reject-reason", ""),
                        "wrong native policy refusal")
            else:
                raise RuntimeError("policy disagreement unexpectedly reached submission")
            require(not a.rpc("getrawmempool") and not b.rpc("getrawmempool"), "private mempool changed after policy refusal")
            record("second-observer-refused-before-submission", refund=cheap.txid, first_admitted=True,
                   second_admitted=False, second_allowed_field_present="allowed" in refused,
                   second_reject_reason=refused["reject-reason"], both_mempools_empty=True)

            b.after_admission = lambda: submit_fixture_block(b, *successor)
            try:
                submit_payment([a, b], "regtest", 104, tip, RATES, refund)
            except RuntimeError as exc:
                require(str(exc) == "private observer tip differs from the expected chain checkpoint"
                        and all(n.admissions[-1].get("allowed") is True for n in (a, b)), "wrong native tip refusal")
            else:
                raise RuntimeError("changed checkpoint unexpectedly reached submission")
            require(a.rpc("getbestblockhash") == tip and b.rpc("getbestblockhash") == successor[0]
                    and not a.rpc("getrawmempool") and not b.rpc("getrawmempool"), "wrong post-admission drift")
            record("observer-advanced-after-admission", old_tip=tip, new_tip=successor[0],
                   both_admitted_before_change=True, both_mempools_empty=True)

            submit_fixture_block(a, *successor)
            check_payment([a, b], "regtest", 105, successor[0], RATES, child)
            require(not a.rpc("getrawmempool") and not b.rpc("getrawmempool"), "child preflight changed a mempool")
            record("child-check-after-reconvergence", tip=successor[0], child=child.txid, admitted_by_both=True)
    require(not root.exists() and counters["submitblock"] == 210, "unexpected retained state or replay count")
    record("observer-qualification-complete", cases_passed=4, network="regtest", native_nodes=2,
           plan_sha256=PLAN_SHA, archive_sha256=ARCHIVE_SHA, verifier_sha256=VERIFIER_SHA,
           replayed_blocks=210, generated_blocks=0, broadcasts=0, signatures=0, private_data_removed=True,
           audited_rpc_counts=dict(counters), audited_rpc_total=sum(counters.values()),
           p4="PARTIAL", p8="BLOCKED", p9="BLOCKED")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorization", choices=(AUTHORIZATION,), required=True)
    parser.add_argument("--parent-namespace", required=True)
    for arg in ("pearld", "verifier", "plan", "archive"):
        parser.add_argument("--" + arg, type=Path, required=True)
    run(parser.parse_args())
