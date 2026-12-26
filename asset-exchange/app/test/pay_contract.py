#!/usr/bin/env python3
"""Laboratory only: an Ethereum account that belongs to nobody in the swap pays its contract, as MetaMask would.
    pay_contract.py <hub directory> <contract> <data> <amount in wei>
The key is made here, for this one payment, and forgotten."""
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("LAB_SOLANA_SECONDS", "20")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import CHAIN_ID, ask  # noqa: E402
import eth_leg  # noqa: E402
from lab_nodes import EphemeralKey  # noqa: E402

hub, to, data, amount = Path(sys.argv[1]) / "hub.sock", sys.argv[2], sys.argv[3], int(sys.argv[4])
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
