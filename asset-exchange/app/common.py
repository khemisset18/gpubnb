"""Shared by the hub (nodes) and the agent (wallet): paths, simulated time, limits. Coins without value, except in the
profile "main-private", which is closed unless its owner opens it (see REAL)."""
from __future__ import annotations

import json
import os
import socket
import sys
import time
from decimal import Decimal
from pathlib import Path

# Which networks. "lab": private ones on one computer. "public-test": Signet, Sepolia, Devnet. "main-private": the real
# networks, IN TEST: before any independent audit, a few euros that the user accepts to lose. That one needs a second
# setting, written when the user has accepted (run.sh), is never the default, and no offer or message can choose it. Every node checks the identity of its network.
PROFILE = os.environ.get("GPUBNB_NETWORKS", "lab")
if PROFILE not in ("lab", "public-test", "main-private"):
    raise SystemExit("GPUBNB_NETWORKS: lab, public-test or main-private")
REAL = PROFILE == "main-private"
if REAL and os.environ.get("GPUBNB_REAL_FUNDS") != "I-accept-to-lose-them":
    raise SystemExit("main-private: real coins, not audited. GPUBNB_REAL_FUNDS must say that you accept to lose them")
MODE = {"mode": "REAL" if REAL else "TEST", "realFunds": REAL}
if PROFILE != "lab":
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
EXTRA = {}  # real coins: put in the lock on top of the amount of the offer, see below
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

if PROFILE != "lab":
    import swap_engine

if PROFILE == "public-test":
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

if REAL:
    TICK, TERMS_NETWORK, CHAIN_ID, PAY_AGAIN = 20, "main-private", 1, 900
    PLANS = {"rapide": 150, "normal": 300}
    # Pure luck of the blocks then breaks the order of the two refunds less than once in a million swaps (worst direction,
    # Bitcoin against Bitcoin Cash, shortest plan; computed from two Poisson processes).
    NETWORK_IDS = {c: "mainnet" for c in ("bitcoin", "litecoin", "dogecoin", "bitcoin-cash", "zcash", "pearl")}
    SLOW_SHORT = {c: 2 for c in NETWORK_IDS}
    CONTRACTS, GAS, FAUCET = {}, {}, {}
    # Ethereum and Solana open once our contracts are on their real networks. This file is written by
    # tools/real_contracts.py; every wallet still compares the contract byte for byte before a deposit (account_nodes.py).
    _known = {"ethereum": "1", "solana": "5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d"}
    _installed = Path(__file__).resolve().parent / "real-contracts.json"
    for _chain, _at in (json.loads(_installed.read_text()) if _installed.exists() else {}).items():
        require(_at["network"] == _known[_chain], f"{_chain}: a contract of another network")
        CONTRACTS[_chain], NETWORK_IDS[_chain] = {"network": _at["network"], "address": _at["address"]}, "mainnet"
    GAS_PRICE = 3 * 10**9
    CHAINS["ethereum"].update(fees=[5 * 10**8, 3 * 10**9])  # 27 December 2026: 0.05 gwei
    CHAINS["solana"].update(margin=600, slack=30, bumpAfter=30)
    GAS = {c: v for c, v in {"ethereum": 15 * 10**14, "solana": 5_000_000}.items() if c in CONTRACTS}
    CHAINS["bitcoin"].update(fees=[400, 1_200, 3_000], margin=5)  # margin: the dearest fee is reached before the time-lock
    CHAINS["litecoin"].update(fees=[3_000, 20_000, 100_000])
    CHAINS["dogecoin"].update(fees=[1_000_000, 10_000_000, COIN, 5 * COIN])  # two quick blocks must not cost a whole DOGE
    # A few euros and never more, checked by every program that signs. At the prices of 27 December 2026, the most is 8 to 9
    # euros of each coin. The least is three times the dearest fee that may be needed to get the coins back when a network
    # is crowded: below, they could be lost. On Ethereum and Solana the fees are on the account and not taken from the amount.
    MINIMUM = {"bitcoin": 9_000, "litecoin": 300_000, "dogecoin": 15 * COIN, "bitcoin-cash": 30_000, "zcash": 120_000, "pearl": 600_000,
               "ethereum": 5 * 10**14, "solana": 10**7}
    MAXIMUM = {"bitcoin": 20_000, "litecoin": 20_000_000, "dogecoin": 200 * COIN, "bitcoin-cash": 5_000_000, "zcash": 1_200_000, "pearl": 6 * COIN,
               "ethereum": 6 * 10**15, "solana": 16 * 10**7}
    # The person receives what the offer says. So the one who gives also locks what the network will take from the other for
    # the claim and for one payment to their own wallet (test_real.py compares): the first level of fees, or the second one
    # where it costs a few cents at most. Ethereum and Solana take
    # these fees from the account of the swap, not from the amount.
    EXTRA = {"bitcoin": 1_180, "litecoin": 22_600, "dogecoin": 10_260_000, "bitcoin-cash": 10_520, "zcash": 100_000, "pearl": 20_520}
    MINIMUM, MAXIMUM = ({c: v for c, v in x.items() if c in NETWORK_IDS} for x in (MINIMUM, MAXIMUM))

if PROFILE != "lab":
    _laboratory_check = swap_engine.check_terms

    def _check_terms(t: dict) -> None:
        """The rules of the engine, for these networks and contracts only."""
        require(t["network"] == TERMS_NETWORK and {t["long"], t["short"]} <= set(NETWORK_IDS)
                and all(c == CONTRACTS.get(n) for n, c in (t.get("contracts") or {}).items()), f"terms of {PROFILE} only")
        # Only one public server shows the secret of a claim on Pearl: it must never have to be read there (pearl_node.py).
        require(not REAL or t["short"] != "pearl", "pearl: only as the coin of the maker")
        for leg in ("long", "short") if REAL else ():
            require(MINIMUM[t[leg]] <= t[leg + "Amount"] - EXTRA.get(t[leg], 0) <= MAXIMUM[t[leg]], f"{t[leg]}: amount outside the limits of real coins")
        _laboratory_check({**t, "network": "regtest"})
    swap_engine.check_terms = _check_terms  # before guardian.py, vault.py and wallet.py import it

MAX_LINE = 8 * 1024 * 1024
ERRORS = {"RpcError": RpcError, "Unreachable": Unreachable}


def network_id(chain: str) -> str:
    return NETWORK_IDS.get(chain, "regtest")


def write_json(path: Path, value) -> None:
    """Whole or not at all, whatever happens to the computer."""
    temporary = path.with_name(path.name + ".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(value, f)
        f.flush()
        os.fsync(f.fileno())
    temporary.replace(path)
    folder = os.open(path.parent, os.O_RDONLY)  # the new name too must survive a power cut
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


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


def orphan() -> bool:
    """The program that started this one is gone. server.mjs gives its number; nothing is checked without it."""
    parent = os.environ.get("GPUBNB_PARENT")
    return parent is not None and os.getppid() != int(parent)


def alone(path: Path):
    """One program at a time on these files: wait for the previous one to end. Keep the result until the end."""
    import fcntl
    held = open(path, "w")  # pylint: disable=consider-using-with
    while True:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return held
        except BlockingIOError:
            if orphan():
                raise SystemExit("started by a program that is gone") from None
            time.sleep(0.2)


def leave_with_parent() -> None:
    """Stop, in the ordinary way, when the program that started this one is gone, killed or not."""
    import signal
    import threading

    def look():
        while not orphan():
            time.sleep(1)
        os.kill(os.getpid(), signal.SIGTERM)
    threading.Thread(target=look, daemon=True).start()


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
