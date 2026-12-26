"""The test program on Solana Devnet against the binary of this repository, read on two public servers. Read only.
GPUBNB_NETWORKS=public-test python3 solana_devnet.py"""
import hashlib
import json
import os
import sys
from pathlib import Path

os.environ["GPUBNB_NETWORKS"] = "public-test"
ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "app")]
from common import CONTRACTS  # noqa: E402
import sol_leg  # noqa: E402
import sources  # noqa: E402

code, want = sol_leg.PROGRAM_FILE.read_bytes(), CONTRACTS["solana"]
for node in sources.open_nodes()["solana"]:
    program, = node._read(bytes.fromhex(want["address"]))
    data, = node._read(program[0][4:36])
    body = data[0][45:]
    node._verify({"network": want["network"], "contract": want["address"]})  # what every wallet does before a deposit
    print(json.dumps({"server": node.spec["url"], "genesis": node.genesis(), "program": sol_leg.b58(bytes.fromhex(want["address"])),
                      "localSha256": hashlib.sha256(code).hexdigest(), "deployedSha256": hashlib.sha256(body[:len(code)]).hexdigest(),
                      "identical": body[:len(code)] == code and not any(body[len(code):]),
                      "upgradeAuthority": data[0][13:45].hex() if data[0][12] else None}))
