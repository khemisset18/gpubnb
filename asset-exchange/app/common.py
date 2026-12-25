"""Shared by the hub (nodes) and the agent (wallet): paths, simulated time, limits. TEST MODE, coins without value."""
from __future__ import annotations

import json
import os
import socket
import sys
from decimal import Decimal
from pathlib import Path

# Which networks. "lab": private ones on one computer. "public-test": Signet, Sepolia, Devnet. There is no third value:
# a main network cannot be chosen here, and every node checks the identity of its network by itself.
PROFILE = os.environ.get("GPUBNB_NETWORKS", "lab")
if PROFILE not in ("lab", "public-test"):
    raise SystemExit("GPUBNB_NETWORKS: lab or public-test")
if PROFILE == "public-test":
    os.environ["LAB_SOLANA_SECONDS"] = "1"
# One real second stands for SPEED seconds of every blockchain. Must be set before lab_nodes is imported, and be the
# same on every computer: the agent asks the hub.
SPEED = int(os.environ.setdefault("LAB_SOLANA_SECONDS", "20"))
PAIRS = Path(__file__).resolve().parent.parent / "qualification" / "pairs"
sys.path[:0] = [str(PAIRS), str(PAIRS.parent / "litecoin")]

from lab_nodes import CHAINS, Fail, RpcError, Unreachable, require  # noqa: E402

CHAINS["solana"]["margin"] = max(3, 600 // SPEED)  # ten simulated minutes, as on Ethereum
TICK = 1.5  # seconds between two looks at the chains
CONTRACTS = {}  # public networks: known here, not told by anybody
CHAIN_ID, GAS_PRICE = 1337, 300 * 10**9  # Ethereum: network, and dearest price of a simple payment
PAY_AGAIN = 60  # seconds before a payment between two own accounts is considered lost
COIN = 10**8
NETWORK_IDS = {"pearl": "simnet", "ethereum": "private", "solana": "localnet"}  # others: regtest
DECIMALS = {"ethereum": 18, "solana": 9}  # others: 8
# Smallest deposit: at least ten times the dearest fee the engine may pay to save it.
MINIMUM = {"bitcoin": 2_000_000, "litecoin": 2_000_000, "dogecoin": 50 * COIN, "zcash": 500_000, "bitcoin-cash": 200_000,
           "pearl": 2_000_000, "ethereum": 10**16, "solana": 10**7}
MAXIMUM = {"bitcoin": 5 * COIN, "litecoin": 100 * COIN, "dogecoin": 50_000 * COIN, "zcash": COIN, "bitcoin-cash": 5 * COIN,
           "pearl": 50 * COIN, "ethereum": 50 * 10**18, "solana": 500 * 10**9}
FAUCET = {"bitcoin": COIN // 2, "litecoin": 10 * COIN, "dogecoin": 5_000 * COIN, "zcash": COIN // 10,
          "bitcoin-cash": COIN, "pearl": 5 * COIN, "ethereum": 5 * 10**18, "solana": 50 * 10**9}
GAS = {"ethereum": 10**17, "solana": 10**7}  # put on the account of a swap for its fees; the rest comes back
READ_ONLY = {"gettxout", "getrawtransaction", "getblockchaininfo", "getbestblockhash",
             "eth_getBlockByNumber", "eth_blockNumber", "eth_getTransactionByHash", "eth_chainId", "eth_getCode",
             "eth_getLogs", "eth_call", "eth_getTransactionCount", "eth_getBalance", "eth_getTransactionReceipt",
             "getMultipleAccounts", "getGenesisHash", "getLatestBlockhash", "isBlockhashValid", "getBalance",
             "getSignatureStatuses", "eth_sendRawTransaction", "sendTransaction"}
TERMS_NETWORK = "regtest"
# Real minutes before Bob may take his coins back, for each plan.
PLANS = {"rapide": 12, "normal": 45}
# The order of the two refunds must hold even if the short chain is this many times slower than its nominal pace.
SLOW_SHORT = {}  # default: 4/3

if PROFILE == "public-test":
    import swap_engine

    TICK, TERMS_NETWORK, CHAIN_ID, GAS_PRICE, PAY_AGAIN = 20, "public-test", 11155111, 30 * 10**9, 900
    PLANS = {"rapide": 150, "normal": 300}
    SLOW_SHORT = {"bitcoin": 3}  # measured on Signet on 21 and 25 December
    NETWORK_IDS = {"bitcoin": "signet", "ethereum": "sepolia", "solana": "devnet"}
    # Deployed by us, checked byte for byte by every wallet before a deposit (account_nodes.py).
    CONTRACTS = {"ethereum": {"network": "11155111", "address": "4cc716f4880394aba634d81f093114ef1b605da3"},
                 "solana": {"network": "EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG",
                            "address": "9a9860869549a1c802d9a2c408e072043e4db8d18bb4f73b44cdf688df242a1e"}}
    CHAINS["solana"].update(margin=600, slack=30, bumpAfter=30)
    CHAINS["ethereum"].update(fees=[2 * 10**9, 20 * 10**9])
    CHAINS["bitcoin"].update(fees=[300, 5_000])
    MINIMUM = {"bitcoin": 50_000, "ethereum": 10**15, "solana": 10**7}
    MAXIMUM = {"bitcoin": 10**6, "ethereum": 10**17, "solana": 10**9}
    GAS = {"ethereum": 10**16, "solana": 5_000_000}
    FAUCET = {}
    _laboratory_check = swap_engine.check_terms

    def _check_terms(t: dict) -> None:
        """The rules of the engine, for these networks and contracts only."""
        require(t["network"] == TERMS_NETWORK and {t["long"], t["short"]} <= set(NETWORK_IDS)
                and all(c == CONTRACTS.get(n) for n, c in (t.get("contracts") or {}).items()), "public test terms only")
        _laboratory_check({**t, "network": "regtest"})
    swap_engine.check_terms = _check_terms  # before guardian.py, vault.py and wallet.py import it

MAX_LINE = 8 * 1024 * 1024
ERRORS = {"RpcError": RpcError, "Unreachable": Unreachable}


def network_id(chain: str) -> str:
    return NETWORK_IDS.get(chain, "regtest")


def address(chain: str, raw: str) -> str:
    """What a person types in another wallet to pay here. Public test networks only: elsewhere the script is shown."""
    if PROFILE != "public-test":
        return raw
    if chain == "ethereum":
        return "0x" + raw
    if chain == "solana":
        import sol_leg  # pylint: disable=import-outside-toplevel
        return sol_leg.b58(bytes.fromhex(raw))
    return segwit_address(bytes.fromhex(raw), "tb")


def segwit_address(spk: bytes, prefix: str) -> str:
    """Bech32 address of a witness v0 key hash (BIP 173)."""
    require(len(spk) == 22 and spk[:2] == b"\0\x14", "not a key hash output")
    bits = "".join(f"{b:08b}" for b in spk[2:])
    data, check = [0] + [int(bits[i:i + 5], 2) for i in range(0, 160, 5)], 1
    for v in [ord(c) >> 5 for c in prefix] + [0] + [ord(c) & 31 for c in prefix] + data + [0] * 6:
        top = check >> 25
        check = (check & 0x1FFFFFF) << 5 ^ v
        for i, g in enumerate((0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)):
            check ^= g if top >> i & 1 else 0
    check ^= 1
    data += [check >> 5 * (5 - i) & 31 for i in range(6)]
    return prefix + "1" + "".join("qpzry9x8gf2tvdw0s3jn54khce6mua7l"[d] for d in data)


def write_json(path: Path, value) -> None:
    """Whole or not at all, whatever happens to the computer."""
    temporary = path.with_name(path.name + ".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(value, f)
        f.flush()
        os.fsync(f.fileno())
    temporary.replace(path)


def ask(path, request: dict, timeout=60):
    """One request on a local socket: one JSON line each way."""
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(timeout)
            s.connect(str(path))
            s.sendall(json.dumps(request).encode() + b"\n")
            reply = json.loads(s.makefile("rb").readline(MAX_LINE), parse_float=Decimal)
    except (OSError, ValueError) as error:
        raise Unreachable(f"{Path(path).name}: {error}") from error
    if "error" in reply:
        raise ERRORS.get(reply.get("type"), Fail)(reply["error"])
    return reply["result"]


def serve(path: Path, answer, stop=None) -> None:
    """Answer requests of the same Unix user, one thread each. answer(request) -> JSON value."""
    import struct
    import threading

    path.unlink(missing_ok=True)
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(path))
    path.chmod(0o600)
    server.listen(64)

    def one(conn):
        with conn:
            conn.settimeout(60)
            try:
                if struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1] not in (os.getuid(), 0):
                    return
                request = json.loads(conn.makefile("rb").readline(MAX_LINE))
                try:
                    reply = {"result": answer(request)}
                except Fail as error:
                    reply = {"error": str(error)[:600], "type": type(error).__name__}
                except (KeyError, TypeError, ValueError, OSError) as error:
                    reply = {"error": f"invalid request: {type(error).__name__}: {error}"[:600], "type": "Fail"}
                # Node amounts are Decimal with 8 places: a double holds them exactly (below 2**53 units).
                conn.sendall(json.dumps(reply, default=float).encode() + b"\n")
            except (OSError, ValueError):
                return
    while stop is None or not stop.is_set():
        conn, _ = server.accept()
        threading.Thread(target=one, args=(conn,), daemon=True).start()
