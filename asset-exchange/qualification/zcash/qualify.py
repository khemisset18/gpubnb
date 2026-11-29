"""Qualify the transparent-only Regtest fixture on two independent Zebra nodes."""
import argparse
import base64
from contextlib import contextmanager
from decimal import Decimal
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import tempfile
import time


AUTHORIZATION = "AUTHORIZE_ZEC_PRIVATE_REGTEST"
DAEMON_SHA = "6341e1f2f3acb53896d0163584092cd9c52ac906e5833cd202eac56bc1434e2c"
GENESIS = "029f11d80ef9765602235e1bc9727e3eb6ba20839319f761fee920d63401e327"
BRANCH = "77190ad9"
MATURE_HEIGHT = 101
LOCKTIME = 104
CONTRACT_VALUE = 1_000_000
REFUND_VALUE = 990_000
RPC_METHODS = {"getblockchaininfo", "getnetworkinfo", "getblockhash", "getblock", "gettxout",
               "getrawmempool", "sendrawtransaction", "generate", "submitblock"}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def record(case, **fields):
    print(json.dumps({"case": case, **fields}, sort_keys=True), flush=True)


def verify_isolation(parent):
    current = os.readlink("/proc/self/ns/net")
    require(re.fullmatch(r"net:\[\d+\]", parent) and parent != current, "distinct network namespace required")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"], timeout=5))
    require(len(links) == 1 and links[0]["ifname"] == "lo" and {"LOOPBACK", "UP"} <= set(links[0]["flags"]),
            "only active loopback is allowed")
    for family in ("-4", "-6"):
        require(json.loads(subprocess.check_output(["ip", "-j", family, "route", "show"], timeout=5)) == [],
                "no external route is allowed")
    record("private-regtest-namespace", interfaces=["lo"], routes=0)


class RpcError(Exception):
    pass


class Node:
    def __init__(self, process, port, directory):
        self.process = process
        self.port = port
        self.cookie = directory / ".cookie"

    def rpc(self, method, *params, timeout=35):
        require(self.process.poll() is None and method in RPC_METHODS, "unexpected Zebra RPC")
        credential = base64.b64encode(self.cookie.read_bytes().strip()).decode("ascii")
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            connection.request("POST", "/", json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}),
                               {"Authorization": "Basic " + credential, "Content-Type": "application/json"})
            response = connection.getresponse()
            require(response.status == 200, f"Zebra RPC HTTP status {response.status}")
            result = json.loads(response.read(), parse_float=Decimal)
        finally:
            connection.close()
        if result.get("error") is not None:
            raise RpcError(result["error"])
        return result["result"]


def port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@contextmanager
def node(binary, directory, miner, *, transition=False, mempool_cost=None):
    directory.mkdir(mode=0o700)
    rpc_port, p2p_port = port(), port()
    require(rpc_port != p2p_port, "distinct lab ports required")
    config = directory / "zebrad.toml"
    activation = '"NU6.3" = 2\nNU7 = 105' if transition else "NU7 = 2"
    policy = f"\n[mempool]\ntx_cost_limit = {mempool_cost}\n" if mempool_cost is not None else ""
    config.write_text(f"""
[network]
network = "Regtest"
listen_addr = "127.0.0.1:{p2p_port}"
initial_mainnet_peers = []
initial_testnet_peers = []

[network.testnet_parameters.activation_heights]
NU5 = 1
{activation}

[state]
ephemeral = true
cache_dir = {json.dumps(str(directory))}

[rpc]
listen_addr = "127.0.0.1:{rpc_port}"
cookie_dir = {json.dumps(str(directory))}
enable_cookie_auth = true

[mining]
miner_address = "{miner}"
{policy}""")
    environment = {"HOME": str(directory), "TMPDIR": str(directory), "PATH": "/usr/bin:/bin", "RAYON_NUM_THREADS": "2"}
    with (directory / "console.log").open("w+") as log, subprocess.Popen(
        [str(binary), "-c", str(config), "start"], stdout=log, stderr=log, cwd=directory, env=environment,
    ) as process:
        client = Node(process, rpc_port, directory)
        try:
            for _ in range(200):
                if process.poll() is not None:
                    log.seek(0)
                    raise RuntimeError("Zebra did not start:\n" + log.read()[-2000:])
                try:
                    genesis = client.rpc("getblockhash", 0, timeout=2)
                    break
                except (OSError, http.client.HTTPException, RpcError):
                    time.sleep(0.1)
            else:
                log.seek(0)
                raise RuntimeError("Zebra did not load Regtest genesis:\n" + log.read()[-2000:])
            require(genesis == GENESIS and client.rpc("getnetworkinfo")["connections"] == 0, "node is outside Regtest")
            record("node-started", observer=directory.name, genesis=genesis, peers=0)
            yield client
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
                try:
                    process.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            record("node-stopped", observer=directory.name, code=process.returncode)


def tip(observer, height, expected=None, *, branch=BRANCH, next_branch=None):
    info = observer.rpc("getblockchaininfo")
    require(info["chain"] == "test" and info["consensus"] == {"chaintip": branch, "nextblock": next_branch or branch}
            and info["blocks"] == info["headers"] == height, "unexpected NU7 Regtest chain state")
    block_hash = observer.rpc("getblockhash", height)
    require(info["bestblockhash"] == block_hash and (expected is None or block_hash == expected), "nodes disagree")
    return block_hash


def chain_output(observer, txid, script, value, block, confirmations=1):
    found = observer.rpc("gettxout", txid, 0, False)
    require(found is not None and found["confirmations"] >= confirmations and found["coinbase"] is False
            and found["bestblock"] == block and found["scriptPubKey"]["hex"] == script
            and found["value"] * 100_000_000 == value, "wrong confirmed output")


def signed_package(helper, signer, txid, reward):
    value = reward["value"] * 100_000_000
    require(value == int(value), "coinbase value must be an integral number of zatoshis")
    output, _ = signer.communicate(f"regtest {txid} 0 {int(value)}\n", timeout=12)
    require(signer.returncode == 0 and len(output) < 12_000, "private signatory failed")
    rows = {name: row for name, *row in (line.split() for line in output.splitlines())}
    require(set(rows) == {"terms", "funding", "claim", "refund"} and len(rows["terms"]) == 3, "unexpected public package")
    for name in ("funding", "claim", "refund"):
        txid, raw = rows[name]
        require(re.fullmatch(r"[a-f0-9]{64}", txid) and raw.startswith("050000800a27a726d90a1977")
                and len(bytes.fromhex(raw)) < 2_000, "unexpected signed NU7 transaction")
    escrow, _, recipient = rows["terms"]
    request = f"regtest {rows['funding'][0]} {escrow} {recipient} {rows['refund'][1]}\n"
    verified = subprocess.run([helper, "verify"], input=request, text=True, check=True, capture_output=True, timeout=12)
    require(verified.stdout.strip() == f"verified {rows['refund'][0]}", "independent refund verification failed")
    record("public-refund-verified-after-signatory-exit", txid=rows["refund"][0], leaf_lock=LOCKTIME,
           lifetime_height=0, fee_zat=CONTRACT_VALUE-REFUND_VALUE, mutated_amount_refused=True)
    return rows


def mine(observer, expected_tx=None):
    block_hash, = observer.rpc("generate", 1)
    if expected_tx:
        require(expected_tx in observer.rpc("getblock", block_hash, 1)["tx"], "payment missing from generated block")
    return block_hash


def submit(observer, payment):
    txid, raw = payment
    if txid not in observer.rpc("getrawmempool"):
        require(observer.rpc("sendrawtransaction", raw) == txid, "submission returned a different txid")
    require(txid in observer.rpc("getrawmempool"), "transaction missing from mempool")


def import_block(source, target, block_hash):
    raw = source.rpc("getblock", block_hash, 0)
    require(target.rpc("submitblock", raw) is None, "Zebra rejected the private block")
    return raw


def exercise(a, b, rows, common, refund_blocks):
    funding, claim, refund = (rows[name] for name in ("funding", "claim", "refund"))
    escrow, claim_dest, refund_dest = rows["terms"]
    for observer in (a, b):
        tip(observer, 102, common)
        chain_output(observer, funding[0], escrow, CONTRACT_VALUE, common)
    record("funding-confirmed", txid=funding[0], height=102, block=common, amount_zat=CONTRACT_VALUE, observers=2)

    try:
        b.rpc("sendrawtransaction", refund[1])
    except RpcError as error:
        message = error.args[0]["message"]
        require("lock" in message.lower() and str(LOCKTIME) in message, f"unexpected native refund refusal: {message}")
    else:
        raise RuntimeError("Zebra accepted the refund before its lock")
    require(refund[0] not in b.rpc("getrawmempool"), "refund leaked into mempool before the lock")
    record("immature-refund-refused", height=102, lock=LOCKTIME, reason=message)

    submit(a, claim)
    claim_block = mine(a, claim[0])
    tip(a, 103, claim_block)
    chain_output(a, claim[0], claim_dest, REFUND_VALUE, claim_block)
    require(a.rpc("gettxout", funding[0], 0, False) is None, "claim did not spend the funding output")
    record("claim-confirmed", txid=claim[0], block=claim_block, height=103, amount_zat=REFUND_VALUE)

    refund_blocks.extend(mine(b) for _ in range(2))
    matured = tip(b, LOCKTIME, refund_blocks[-1])
    chain_output(b, funding[0], escrow, CONTRACT_VALUE, matured)
    submit(b, refund)
    refund_blocks.append(mine(b, refund[0]))
    refund_block = tip(b, 105, refund_blocks[-1])
    record("refund-confirmed", txid=refund[0], block=refund_block, height=105, amount_zat=REFUND_VALUE)

    for block in refund_blocks:
        import_block(b, a, block)
    for observer in (a, b):
        tip(observer, 105, refund_block)
        chain_output(observer, refund[0], refund_dest, REFUND_VALUE, refund_block)
        require(observer.rpc("gettxout", claim[0], 0, False) is None
                and observer.rpc("gettxout", funding[0], 0, False) is None
                and observer.rpc("getnetworkinfo")["connections"] == 0, "claim remained spendable after reorganisation")
    record("canonical-refund-after-reorg", prior_block=claim_block, final_block=refund_block, height=105,
           claim_outpoint_removed=True, observers=2)


def run(args):
    verify_isolation(args.parent_namespace)
    with args.zebrad.open("rb") as binary:
        require(hashlib.file_digest(binary, "sha256").hexdigest() == DAEMON_SHA, "Zebra daemon hash mismatch")
    with tempfile.TemporaryDirectory(prefix="zec-regtest-") as scratch, subprocess.Popen(
        [args.fixture, "fixture"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        env={"LC_ALL": "C", "RAYON_NUM_THREADS": "2"},
    ) as signer:
        try:
            label, miner, script = signer.stdout.readline(256).split()
            require(label == "miner" and re.fullmatch(r"tm[a-zA-Z0-9]{32,36}", miner)
                    and re.fullmatch(r"76a914[a-f0-9]{40}88ac", script), "not a Regtest miner address")
            root = Path(scratch)
            with node(args.zebrad, root / "claim", miner) as a:
                blocks = a.rpc("generate", MATURE_HEIGHT, timeout=95)
                require(len(blocks) == MATURE_HEIGHT and tip(a, MATURE_HEIGHT) == blocks[-1], "missing maturity blocks")
                reward_txid = a.rpc("getblock", blocks[0], 1)["tx"][0]
                reward = a.rpc("gettxout", reward_txid, 0, False)
                require(reward["coinbase"] and reward["confirmations"] == MATURE_HEIGHT
                        and reward["scriptPubKey"]["hex"] == script, "wrong laboratory reward")
                rows = signed_package(args.fixture, signer, reward_txid, reward)
                submit(a, rows["funding"])
                blocks.append(mine(a, rows["funding"][0]))
                with node(args.zebrad, root / "refund", miner) as b:
                    replay = [(block, import_block(a, b, block)) for block in blocks]
                    refund_blocks = []
                    exercise(a, b, rows, blocks[-1], refund_blocks)
                    replay.extend((block, b.rpc("getblock", block, 0)) for block in refund_blocks)
            with (args.evidence / "public-blocks.jsonl").open("x") as archive:
                for height, (block, raw) in enumerate(replay, 1):
                    archive.write(json.dumps({"height": height, "hash": block, "raw": raw}) + "\n")
            with (args.evidence / "public-fixture.json").open("x") as artifact:
                json.dump(rows, artifact, indent=2, sort_keys=True)
                artifact.write("\n")
        finally:
            if signer.poll() is None:
                signer.kill()
    record("transparent-qualification-complete", network="regtest", branch=BRANCH, transaction_version=5,
           generated_blocks=106, published_canonical_blocks=105, signing_processes=1, private_data_removed=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--authorization", required=True, choices=[AUTHORIZATION])
    parser.add_argument("--parent-namespace", required=True)
    for name in ("zebrad", "fixture", "evidence"):
        parser.add_argument("--" + name, required=True, type=Path)
    run(parser.parse_args())
