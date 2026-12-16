"""Check the official wallet RPC with the exact unsigned Simnet refund."""
import argparse
import base64
import hashlib
import http.client
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import tempfile
import time

from fee_plan import verify_plan
from private_node import Node, RpcError, private_node, record, require
from qualify_fee_plan import check_previous, pool_ids, restore
from qualify_observers import VERIFIER_SHA, digest, read_blocks, verify_namespace
from qualify_pressure import ARCHIVE_SHA, AUTHORIZATION, PLAN_SHA


OYSTER_SHA = "d37d95efcc227bf0a4ed75b10920bf9c3e0c3ddf400c6ffbc0748059dbdc804f"


def unsigned_refund(signed, txid):
    # The committed fixture has one empty scriptSig and one 34-byte P2TR output.
    # The native txid authenticates the resulting witness-free serialization.
    raw = bytes.fromhex(signed)
    require(len(raw) > 96 and raw[4:7] == b"\x00\x01\x01" and raw[43] == 0
            and raw[48] == 1 and raw[57:60] == b"\x22\x51\x20", "unexpected signed refund shape")
    unsigned = raw[:4] + raw[6:92] + raw[-4:]
    actual = hashlib.sha256(hashlib.sha256(unsigned).digest()).digest()[::-1].hex()
    require(actual == txid, "unsigned refund differs from the native txid")
    return unsigned.hex()


def signing_probe(binary, root, node, request, txid):
    root.mkdir(mode=0o700)
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = reserved.getsockname()[1]
    node_user, node_password = base64.b64decode(node.auth).decode().split(":", 1)
    secret = secrets.token_hex(32)
    config = root / "oyster.conf"
    config.touch(mode=0o600, exist_ok=False)
    config.write_text(
        f"username=lab\npassword={secret}\npearldusername={node_user}\npearldpassword={node_password}\n"
    )
    command = [str(binary), "--simnet", "--createtemp", "--appdata=" + str(root),
               "--configfile=" + str(config), f"--rpcconnect=127.0.0.1:{node.port}",
               f"--rpclisten=127.0.0.1:{port}", "--noclienttls", "--noservertls"]
    with (root / "console.log").open("w") as log, subprocess.Popen(
        command, stdout=log, stderr=log, cwd=root,
        env={"HOME": str(root), "LC_ALL": "C", "GOMAXPROCS": "2"},
    ) as proc:
        client = Node(proc, port, secret)
        try:
            for _ in range(150):
                require(proc.poll() is None, "Oyster exited before serving the private wallet")
                try:
                    if client.rpc("getblockcount", timeout=2) == 104:
                        require(type(client.rpc("walletislocked")) is bool, "Oyster wallet did not load")
                        break
                except (OSError, http.client.HTTPException, RpcError):
                    pass
                time.sleep(0.2)
            else:
                raise RuntimeError("Oyster did not connect to the private fixture")
            try:
                client.rpc("signrawtransaction", *request)
            except RpcError as exc:
                error = exc.args[0]
                require(type(error["code"]) is int
                        and error["message"] == "signing arbitrary transactions is not currently implemented",
                        "Oyster returned a different refusal")
                record("oyster-exact-refund-refused", oyster_sha256=OYSTER_SHA, refund_txid=txid,
                       network="simnet", unsigned_input=True, error=error["message"], code=error["code"],
                       new_signature=False, hardware_exercised=False)
            else:
                raise RuntimeError("Oyster raw transaction result changed and needs qualification")
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def run(args):
    verify_namespace(args.parent_namespace)
    digest(args.oyster, OYSTER_SHA, 96 * 1024**2)
    digest(args.verifier, VERIFIER_SHA, 16 * 1024**2)
    plan, quotes = verify_plan(args.plan, PLAN_SHA, "simnet", args.verifier)
    common, _ = read_blocks(args.archive, ARCHIVE_SHA)
    txid = quotes[-1]["Txid"]
    refund = next(option["refund"] for option in plan["options"] if option["refundTxid"] == txid)
    raw = unsigned_refund(refund, txid)
    request = [raw, [{"txid": plan["fundingTxid"], "vout": 0, "scriptPubKey": plan["contractScript"]}], [], "ALL"]
    with tempfile.TemporaryDirectory(prefix="prl-oyster-") as temp:
        root = Path(temp)
        with private_node(args.pearld, root / "node", "simnet", plan["payout"]) as node:
            restore(node, common)
            check_previous(node, (plan["fundingTxid"], plan["contractGrains"], plan["contractScript"]), 104,
                           common[-1][0])
            signing_probe(args.oyster, root / "wallet", node, request, txid)
            require(not pool_ids(node) and node.rpc("getconnectioncount") == 0, "unexpected signature activity")
    record("oyster-probe-complete", network="simnet", wallet_data_removed=True, mempool_unchanged=True,
           hardware_status="BLOCKED")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--authorization", required=True, choices=[AUTHORIZATION])
    parser.add_argument("--parent-namespace", required=True)
    for name in ("pearld", "verifier", "oyster", "plan", "archive"):
        parser.add_argument("--" + name, required=True, type=Path)
    run(parser.parse_args())
