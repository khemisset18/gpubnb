#!/usr/bin/env python3
"""Puts our two contracts on the REAL networks of Ethereum and Solana, once and for everybody. Costs real coins.

    real_contracts.py cost    <directory>           nothing is sent: addresses to fill, what is there, what is needed
    real_contracts.py deploy  <directory> <ethereum|solana> I-PAY-FOR-IT

The keys are made in <directory> and only pay for the installation: they have no power over the contracts afterwards.
Nobody has: the Ethereum contract has no owner, the Solana program is installed without authority (--final), and both are
compared byte for byte with the reviewed ones before app/real-contracts.json is written. What is left can be sent back
with `solana transfer` or any wallet. SOLANA must name the official `solana` command.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(HERE / "qualification" / "pairs"), str(HERE / "qualification" / "litecoin")]
import swap_engine  # noqa: E402,F401  (sets the import path of the laboratory modules)
import eth_leg  # noqa: E402
import sol_leg  # noqa: E402
from account_nodes import EthNode, SolNode  # noqa: E402
from lab_nodes import EphemeralKey, Fail, FileKey, require  # noqa: E402

SERVERS = {"ethereum": ["https://ethereum-rpc.publicnode.com", "https://mainnet.gateway.tenderly.co"],
           "solana": ["https://api.mainnet-beta.solana.com", "https://solana-rpc.publicnode.com"]}
NETWORKS = {"ethereum": "1", "solana": "5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d"}
RESULT = HERE / "app" / "real-contracts.json"
TIP, DEAREST = 10**8, 2 * 10**9  # wei: paid to the block producer; above this price, wait for a calmer hour


def nodes(chain: str) -> list:
    found = [{"ethereum": EthNode, "solana": SolNode}[chain]({"chain": chain, "kind": "public", "url": u}) for u in SERVERS[chain]]
    for n in found:
        name = str(int(n.rpc("eth_chainId"), 16)) if chain == "ethereum" else n.genesis()
        require(name == NETWORKS[chain], f"{chain}: not the real network, refused")
    return found


def ethereum_key(root: Path) -> FileKey:
    if not (root / "ethereum.pem").exists():
        EphemeralKey(root, "ethereum")
    return FileKey(root / "ethereum.pem")


def solana_key(path: Path) -> str:
    tool = str(Path(os.environ["SOLANA"]).with_name("solana-keygen"))
    if not path.exists():
        subprocess.run([tool, "new", "--no-bip39-passphrase", "--silent", "-o", str(path)], check=True, capture_output=True, timeout=60)
    return subprocess.run([tool, "pubkey", str(path)], check=True, capture_output=True, text=True, timeout=60).stdout.strip()


def ethereum_cost(node, own: str) -> tuple[int, int, int]:
    """(gas, price of one gas, dearest total in wei)"""
    gas = int(node.rpc("eth_estimateGas", {"from": own, "data": "0x" + eth_leg.artifact()["bytecode"].removeprefix("0x")}), 16) * 6 // 5
    price = 2 * int(node.block("latest")["baseFeePerGas"], 16) + TIP
    return gas, price, gas * price


def solana_cost(node) -> int:
    """The rent of the program and of its code, and the fees of the 100 or so small transactions that carry the code."""
    size = sol_leg.PROGRAM_FILE.stat().st_size
    rent = sum(node.rpc("getMinimumBalanceForRentExemption", n) for n in (size + 45, 36))
    return rent + (size // 900 + 10) * 10_000


def cost(root: Path) -> None:
    eth, sol = nodes("ethereum")[0], nodes("solana")[0]
    own = "0x" + eth_leg.address(ethereum_key(root).public)
    gas, price, total = ethereum_cost(eth, own)
    print(json.dumps({"chain": "ethereum", "address": own, "there": int(eth.rpc("eth_getBalance", own, "latest"), 16) / 1e18,
                      "needed": total / 1e18, "gas": gas, "gwei": price / 1e9}))
    own = solana_key(root / "solana.json")
    print(json.dumps({"chain": "solana", "address": own, "there": sol.rpc("getBalance", own, {"commitment": "finalized"})["value"] / 1e9,
                      "needed": solana_cost(sol) / 1e9}))


def write(chain: str, address: str) -> None:
    done = json.loads(RESULT.read_text()) if RESULT.exists() else {}
    done[chain] = {"network": NETWORKS[chain], "address": address}
    RESULT.write_text(json.dumps(done, indent=1) + "\n")
    print(json.dumps(done))


def verified(chain: str, both: list, address: str) -> None:
    for n in both:
        for left in range(20, -1, -1):  # the second server may be a little late
            try:
                n._verify({"network": NETWORKS[chain], "contract": address})  # pylint: disable=protected-access
                break
            except (Fail, ValueError):
                if not left:
                    raise
                time.sleep(6)


def ethereum(root: Path) -> None:
    both, key, sent = nodes("ethereum"), ethereum_key(root), root / "ethereum.sent"
    node, own = both[0], "0x" + eth_leg.address(key.public)
    if not sent.exists():
        gas, price, total = ethereum_cost(node, own)
        require(price <= DEAREST, "ethereum: the network is dear now, try later")
        require(int(node.rpc("eth_getBalance", own, "latest"), 16) >= total, "ethereum: not enough coins on the address of the installation")
        nonce = int(node.rpc("eth_getTransactionCount", own, "latest"), 16)
        tx = [int(NETWORKS["ethereum"]), nonce, TIP, price, gas, b"", 0, bytes.fromhex(eth_leg.artifact()["bytecode"].removeprefix("0x")), []]
        txid, raw = eth_leg.signed(tx, key.sign(eth_leg.digest(tx))[:-1], key.public)
        sent.write_text(json.dumps({"txid": txid, "raw": raw.hex()}))  # before it leaves: started again, it is the same payment
    done = json.loads(sent.read_text())
    try:
        node.rpc("eth_sendRawTransaction", "0x" + done["raw"])
    except Fail as error:
        print(f"already sent? {error}", file=sys.stderr)
    for _ in range(200):
        receipt = node.rpc("eth_getTransactionReceipt", done["txid"])
        if receipt:
            break
        time.sleep(3)
    require(receipt is not None, "ethereum: not in a block yet, start again later: nothing is paid twice")
    require(receipt["status"] == "0x1", "ethereum: the installation failed")
    address = receipt["contractAddress"][2:].lower()
    verified("ethereum", both, address)
    write("ethereum", address)


def solana(root: Path) -> None:
    both, own = nodes("solana"), solana_key(root / "solana.json")
    program = solana_key(root / "program.json")
    solana_key(root / "buffer.json")  # kept: an installation cut in the middle goes on from there
    if not both[0]._read(sol_leg.unb58(program))[0]:  # pylint: disable=protected-access
        there = both[0].rpc("getBalance", own, {"commitment": "finalized"})["value"]
        begun = both[0].rpc("getBalance", solana_key(root / "buffer.json"), {"commitment": "finalized"})["value"]
        require(there + begun >= solana_cost(both[0]), "solana: not enough coins on the address of the installation")
        done = subprocess.run([os.environ["SOLANA"], "program", "deploy", str(sol_leg.PROGRAM_FILE), "--program-id", str(root / "program.json"),
                               "--buffer", str(root / "buffer.json"), "--final", "--use-rpc", "--with-compute-unit-price", "1000",
                               "--keypair", str(root / "solana.json"), "--url", SERVERS["solana"][0], "--commitment", "finalized"],
                              capture_output=True, text=True, timeout=1500, check=False)
        require(done.returncode == 0, f"solana: {done.stderr[-500:]}")
    address = sol_leg.unb58(program).hex()
    verified("solana", both, address)
    write("solana", address)


def main():
    os.umask(0o077)
    command, root = sys.argv[1], Path(sys.argv[2])
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if command == "cost":
        return cost(root)
    require(command == "deploy" and sys.argv[4:] == ["I-PAY-FOR-IT"], "see the first lines of this file")
    return {"ethereum": ethereum, "solana": solana}[sys.argv[3]](root)


if __name__ == "__main__":
    main()
