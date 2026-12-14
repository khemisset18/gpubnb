"""Exercise a signed CPFP child of a P2WSH refund on the isolated G6 node."""
from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import sys


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def rpc(method, *args, wallet=False):
    cli = Path(os.environ["BITCOIN_BIN_DIR"]) / "bitcoin-cli"
    command = [str(cli), "-regtest", "-datadir=" + os.environ["BITCOIN_REGTEST_DATADIR"]]
    if wallet:
        command.append("-rpcwallet=ae-ci")
    encoded = [arg if isinstance(arg, str) else json.dumps(arg) for arg in args]
    raw = subprocess.check_output([*command, method, *encoded], text=True, timeout=30).strip()
    if raw.startswith(("[", "{")):
        return json.loads(raw, parse_float=Decimal)
    return raw


def prepare(parent):
    decoded = rpc("decoderawtransaction", parent)
    output, = decoded["vout"]
    require(output["value"] == Decimal("0.00999000") and output["n"] == 0, "wrong refund amount")
    destination = rpc("getnewaddress", "refund-cpfp", "bech32", wallet=True)
    prev = {"txid": decoded["txid"], "vout": 0}
    raw = rpc("createrawtransaction", [prev], {destination: "0.00996000"})
    coin = {**prev, "scriptPubKey": output["scriptPubKey"]["hex"], "amount": "0.00999000"}
    signed = rpc("signrawtransactionwithwallet", raw, [coin], "ALL", wallet=True)
    require(signed["complete"] is True, "offline CPFP signing failed")
    child = rpc("decoderawtransaction", signed["hex"])
    payout, = child["vout"]
    require(payout["value"] == Decimal("0.00996000") and payout["scriptPubKey"]["address"] == destination,
            "unexpected CPFP payout")
    print(signed["hex"])


def recover(parent, child):
    require(rpc("listwallets") == [], "wallet still loaded")
    refund = rpc("decoderawtransaction", parent)
    spend = rpc("decoderawtransaction", child)
    source, = spend["vin"]
    require(source["txid"] == refund["txid"] and source["vout"] == 0, "wrong refund outpoint")
    orphan, = rpc("testmempoolaccept", [child])
    require(orphan.get("allowed") is False and orphan.get("reject-reason") == "missing-inputs",
            "expected missing parent")
    pair = rpc("testmempoolaccept", [parent, child])
    require(len(pair) == 2 and all(row.get("allowed") is True for row in pair), "package refused")
    require([row["fees"]["base"] for row in pair] == [Decimal("0.00001000"), Decimal("0.00003000")],
            "unexpected parent or child fee")
    require(pair[1]["vsize"] < 3 * pair[0]["vsize"], "CPFP does not improve the parent fee rate")
    txid = rpc("sendrawtransaction", parent)
    require(txid == refund["txid"], "refund changed")
    # Change one satoshi after signing without perturbing the witness encoding.
    amount = (996000).to_bytes(8, "little")
    original = bytes.fromhex(child)
    require(original.count(amount) == 1, "ambiguous amount")
    altered = original.replace(amount, (995999).to_bytes(8, "little")).hex()
    rejected, = rpc("testmempoolaccept", [altered])
    require(rejected.get("allowed") is False and "script" in rejected.get("reject-reason", "").lower(),
            "modified child must fail script validation")
    child_id = rpc("sendrawtransaction", child)
    require(child_id == spend["txid"] and rpc("getmempoolentry", child_id)["depends"] == [txid],
            "wrong mempool dependency")
    print(txid, child_id)


if __name__ == "__main__":
    require(rpc("getblockchaininfo")["chain"] == "regtest" and rpc("getconnectioncount") == "0",
            "isolated Regtest required")
    if sys.argv[1] == "prepare":
        prepare(*sys.argv[2:])
    elif sys.argv[1] == "recover":
        recover(*sys.argv[2:])
    else:
        raise SystemExit("unknown action")
