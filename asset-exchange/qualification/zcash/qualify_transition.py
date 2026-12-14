"""Exercise a presigned refund across NU6.3 to NU7 on fresh private Zebra nodes."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import signal
import subprocess
import tempfile

from qualify import (
    BRANCH, CONTRACT_VALUE, DAEMON_SHA, MATURE_HEIGHT, RpcError, chain_output, mine,
    node, record, require, submit, tip, verify_isolation,
)


AUTHORIZATION = "AUTHORIZE_ZEC_PRIVATE_UPGRADE"
PREVIOUS = "37a5165b"
LAST_PRE_UPGRADE = 104
FEE = 2_000
MEMPOOL_COST = 10_000
HEADERS = {
    "funding": "050000800a27a7265b16a537",
    "old_refund": "050000800a27a7265b16a537",
    "refund": "050000800a27a726d90a1977",
    "underpaid": "050000800a27a726d90a1977",
    "traffic": "050000800a27a726d90a1977",
}


def validate_transactions(rows, fixture):
    require(set(rows) == {"terms", *HEADERS} and len(rows["terms"]) == 3, "invalid public transaction set")
    for name, header in HEADERS.items():
        txid, raw = rows[name]
        require(re.fullmatch(r"[a-f0-9]{64}", txid) and raw.startswith(header)
                and 0 < len(bytes.fromhex(raw)) < 2_000, "invalid committed transparent transaction")
    escrow, _, destination = rows["terms"]
    for name, action in (("old_refund", "verify-before"), ("refund", "verify-upgrade"),
                         ("underpaid", "verify-underpaid")):
        txid, raw = rows[name]
        payload = f"regtest {rows['funding'][0]} {escrow} {destination} {raw}\n"
        verified = subprocess.run([fixture, action], input=payload, text=True, check=True, capture_output=True, timeout=12)
        require(verified.stdout.strip() == "verified " + txid, "public verifier did not reproduce the committed txid")


def prepare(args, private, archive, intent):
    with subprocess.Popen([args.fixture, "transition"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                          env={"LC_ALL": "C", "RAYON_NUM_THREADS": "2"}) as signer:
        try:
            label, miner, script = signer.stdout.readline(256).split()
            require(label == "miner" and re.fullmatch(r"tm[a-zA-Z0-9]{32,36}", miner)
                    and re.fullmatch(r"76a914[a-f0-9]{40}88ac", script), "unexpected transparent laboratory reward script")
            with node(args.zebrad, private / "source", miner, transition=True) as origin:
                blocks = origin.rpc("generate", MATURE_HEIGHT, timeout=95)
                require(len(blocks) == MATURE_HEIGHT and tip(origin, MATURE_HEIGHT, branch=PREVIOUS) == blocks[-1],
                        "laboratory maturity height not observed")
                reward_txid = origin.rpc("getblock", blocks[0], 1)["tx"][0]
                reward = origin.rpc("gettxout", reward_txid, 0, False)
                value = reward["value"] * 100_000_000
                require(reward["coinbase"] is True and reward["confirmations"] == MATURE_HEIGHT
                        and reward["scriptPubKey"]["hex"] == script and value == int(value), "unexpected matured output")
                output, _ = signer.communicate(f"regtest {reward_txid} 0 {int(value)}\n", timeout=12)
                require(signer.returncode == 0 and len(output) < 16_000, "fixture signer did not exit")
                rows = {name: row for name, *row in (line.split() for line in output.splitlines())}
                validate_transactions(rows, args.fixture)
                intent.write_text(json.dumps({"miner": miner, "transactions": rows}, sort_keys=True, indent=2) + "\n")
                record("all-authorizations-verified-before-funding", refunds=3, fee_zat=FEE,
                       transaction_version=5, signing_process_exited=True, expiry_height=0)
                submit(origin, rows["funding"])
                blocks.append(mine(origin, rows["funding"][0]))
                blocks.extend(origin.rpc("generate", 2))
                require(len(blocks) == LAST_PRE_UPGRADE, "wrong preparation height")
                latest = tip(origin, LAST_PRE_UPGRADE, blocks[-1], branch=PREVIOUS, next_branch=BRANCH)
                chain_output(origin, rows["funding"][0], rows["terms"][0], CONTRACT_VALUE, latest)
                with archive.open("x") as stream:
                    for height, block in enumerate(blocks, 1):
                        stream.write(json.dumps({"height": height, "hash": block, "raw": origin.rpc("getblock", block, 0)}) + "\n")
        finally:
            if signer.poll() is None:
                signer.kill()
    require(signer.returncode == 0, "signer did not terminate cleanly")


def recover(observer, archive, rows, expected_digest):
    checkpoint = None
    with archive.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == expected_digest,
                "public history commitment changed")
        stream.seek(0)
        for height in range(1, LAST_PRE_UPGRADE + 1):
            line = stream.readline(400_001)
            require(0 < len(line) <= 400_000, "truncated or oversized block record")
            row = json.loads(line)
            require(type(row["height"]) is int and row["height"] == height, "bad archive input")
            require(observer.rpc("submitblock", row["raw"]) is None, "archived block refused")
            require(observer.rpc("getblockhash", height) == row["hash"], "unexpected block after recovery")
            checkpoint = row["hash"]
        require(not stream.read(1), "unexpected block after checkpoint")
    current = tip(observer, LAST_PRE_UPGRADE, checkpoint, branch=PREVIOUS, next_branch=BRANCH)
    chain_output(observer, rows["funding"][0], rows["terms"][0], CONTRACT_VALUE, current)
    require(observer.rpc("getnetworkinfo")["connections"] == 0 and not observer.rpc("getrawmempool"),
            "fresh observer has unexpected state")
    return current


def refused(observer, payment, phrase):
    txid, raw = payment
    try:
        observer.rpc("sendrawtransaction", raw)
    except RpcError as error:
        message = error.args[0]["message"]
        require(phrase in message.lower(), f"unexpected native refusal: {message}")
    else:
        raise RuntimeError("an inadmissible private refund was accepted")
    require(txid not in observer.rpc("getrawmempool"), "rejected refund entered the mempool")
    return message


def pressure(observer, rows):
    old_reason = refused(observer, rows["old_refund"], "incorrect consensus branch")
    fee_reason = refused(observer, rows["underpaid"], "unpaid actions")
    record("wrong-branch-refused", chain_tip_branch=PREVIOUS, next_block_branch=BRANCH, reason=old_reason)
    record("underpaid-refused", fee_zat=FEE - 1, conventional_fee_zat=FEE, reason=fee_reason)
    submit(observer, rows["traffic"])
    try:
        require(observer.rpc("sendrawtransaction", rows["refund"][1]) == rows["refund"][0], "different refund ID")
    except RpcError as error:
        require("evicted" in error.args[0]["message"].lower(), "unexpected pressure refusal")
    pool = set(observer.rpc("getrawmempool"))
    choices = {rows["refund"][0], rows["traffic"][0]}
    require(len(pool) == 1 and pool <= choices, "the capped pool retained an unexpected set")
    record("zip401-native-eviction", cost_limit=MEMPOOL_COST, admitted_candidates=2, retained=1,
           refund_retained=rows["refund"][0] in pool, pending_transactions=sorted(pool))


def run(args):
    verify_isolation(args.parent_namespace)
    with args.zebrad.open("rb") as binary:
        require(hashlib.file_digest(binary, "sha256").hexdigest() == DAEMON_SHA, "Zebra daemon hash mismatch")
    archive = args.evidence / "public-pre-upgrade-blocks.jsonl"
    intent = args.evidence / "public-authorizations.json"
    with tempfile.TemporaryDirectory(prefix="zec-upgrade-") as scratch:
        private = Path(scratch)
        prepare(args, private, archive, intent)
        with archive.open("rb") as stream:
            history_digest = hashlib.file_digest(stream, "sha256").hexdigest()
        intent_digest = hashlib.sha256(intent.read_bytes()).hexdigest()
        public = json.loads(intent.read_bytes())
        miner = public["miner"]
        rows = public["transactions"]
        validate_transactions(rows, args.fixture)
        with node(args.zebrad, private / "pressure", miner, transition=True, mempool_cost=MEMPOOL_COST) as congested:
            recover(congested, archive, rows, history_digest)
            pressure(congested, rows)
            congested.process.kill()
            require(congested.process.wait(timeout=12) == -signal.SIGKILL, "expected abrupt Zebra exit")
            record("pressure-node-crashed", signal="SIGKILL", history_sha256=history_digest,
                   authorizations_sha256=intent_digest)
        # Re-read the committed bytes after the crash with the test signer gone.
        restored = intent.read_bytes()
        require(hashlib.sha256(restored).hexdigest() == intent_digest, "changed recovery terms")
        rows = json.loads(restored)["transactions"]
        validate_transactions(rows, args.fixture)
        with node(args.zebrad, private / "recover", miner, transition=True) as recovery:
            damaged = private / "truncated.jsonl"
            damaged.write_bytes(archive.read_bytes()[:-1])
            try:
                recover(recovery, damaged, rows, history_digest)
            except RuntimeError as error:
                require(str(error) == "public history commitment changed"
                        and recovery.rpc("getblockchaininfo")["blocks"] == 0,
                        "damaged history changed the node")
            else:
                raise RuntimeError("truncated recovery archive accepted")
            record("damaged-history-refused-before-replay", blocks=0)
            prior = recover(recovery, archive, rows, history_digest)
            record("fresh-node-restored-public-funding", height=LAST_PRE_UPGRADE, tip=prior,
                   prior_processes_stopped=True, fresh_signatures=0)
            submit(recovery, rows["refund"])
            new_tip = mine(recovery, rows["refund"][0])
            tip(recovery, 105, new_tip)
            chain_output(recovery, rows["refund"][0], rows["terms"][2], CONTRACT_VALUE - FEE, new_tip)
            require(recovery.rpc("gettxout", rows["funding"][0], 0, False) is None,
                    "confirmed refund did not spend the original contract")
            with (args.evidence / "public-post-upgrade-block.json").open("x") as published:
                json.dump({"height": 105, "hash": new_tip, "raw": recovery.rpc("getblock", new_tip, 0)}, published)
            record("presigned-upgrade-refund-confirmed", height=105, txid=rows["refund"][0], block=new_tip,
                   amount_zat=CONTRACT_VALUE-FEE, fee_zat=FEE, fresh_signatures=0)
    record("upgrade-campaign-complete", laboratory="regtest", processes=3, pre_upgrade_blocks=LAST_PRE_UPGRADE,
           restored_observers=2, new_branch=BRANCH, signing_processes=1, private_data_removed=not private.exists())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorization", required=True, choices=[AUTHORIZATION])
    parser.add_argument("--parent-namespace", required=True)
    for name in ("zebrad", "fixture", "evidence"):
        parser.add_argument("--" + name, required=True, type=Path)
    run(parser.parse_args())
