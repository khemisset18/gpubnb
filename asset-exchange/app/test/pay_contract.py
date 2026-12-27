#!/usr/bin/env python3
"""Laboratory only: an Ethereum account that belongs to nobody in the swap pays its contract, as MetaMask would.
    pay_contract.py <hub directory> <contract> <data> <amount in wei>
    pay_contract.py <hub directory> solana <address of the page> <swap>
The key is made here, for this one payment, and forgotten."""
import base64
import json
import os
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

os.environ.setdefault("LAB_SOLANA_SECONDS", "20")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import CHAIN_ID, ask  # noqa: E402
import eth_leg  # noqa: E402
import sol_leg  # noqa: E402
from signer_service import SolanaKey  # noqa: E402
from lab_nodes import EphemeralKey  # noqa: E402

hub = Path(sys.argv[1]) / "hub.sock"
if sys.argv[2] == "solana":
    page, swap = sys.argv[3:]
    key = SolanaKey(Path(tempfile.mkdtemp()) / "payer.pem", create=True)
    sol = lambda method, *params: ask(hub, {"op": "rpc", "chain": "solana", "node": 0, "method": method, "params": params})  # noqa: E731
    ask(hub, {"op": "faucet", "chain": "solana", "to": key.public.hex()})
    while not sol("getBalance", sol_leg.b58(key.public), {"commitment": "finalized"})["value"]:
        time.sleep(1)
    asked = urllib.request.Request(page + "/api/pay-solana", json.dumps({"id": swap, "payer": sol_leg.b58(key.public)}).encode(),
                                   {"Origin": page, "X-GPUbnb-Exchange": "1", "Content-Type": "application/json"})
    with urllib.request.urlopen(asked, timeout=60) as reply:
        half = base64.b64decode(json.load(reply)["transaction"])
    whole = half[:1] + key.sign(half[129:]) + half[65:]
    print(sol("sendTransaction", base64.b64encode(whole).decode(), {"encoding": "base64", "preflightCommitment": "confirmed"}))
    raise SystemExit
to, data, amount = sys.argv[2], sys.argv[3], int(sys.argv[4])
key = EphemeralKey(Path(tempfile.mkdtemp()), "payer")
own = eth_leg.address(key.public)
rpc = lambda method, *params: ask(hub, {"op": "rpc", "chain": "ethereum", "node": 0, "method": method, "params": params})  # noqa: E731
ask(hub, {"op": "faucet", "chain": "ethereum", "to": own})
while int(rpc("eth_getBalance", "0x" + own, "latest"), 16) < amount + 10**17:
    time.sleep(1)
tx = [CHAIN_ID, 0, 10**9, 300 * 10**9, 300_000, bytes.fromhex(to[2:]), amount, bytes.fromhex(data[2:]), []]
txid, raw = eth_leg.signed(tx, key.sign(eth_leg.digest(tx))[:-1], key.public)
rpc("eth_sendRawTransaction", "0x" + raw.hex())
print(txid)
