"""Shared by the hub (nodes) and the agent (wallet): paths, simulated time, limits. TEST MODE, coins without value."""
from __future__ import annotations

import json
import os
import socket
import sys
from decimal import Decimal
from pathlib import Path

# One real second stands for SPEED seconds of every blockchain. Must be set before lab_nodes is imported, and be the
# same on every computer: the agent asks the hub.
SPEED = int(os.environ.setdefault("LAB_SOLANA_SECONDS", "20"))
PAIRS = Path(__file__).resolve().parent.parent / "qualification" / "pairs"
sys.path[:0] = [str(PAIRS), str(PAIRS.parent / "litecoin")]

from lab_nodes import CHAINS, Fail, RpcError, Unreachable, require  # noqa: E402

CHAINS["solana"]["margin"] = max(3, 600 // SPEED)  # ten simulated minutes, as on Ethereum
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
