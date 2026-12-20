#!/usr/bin/env python3
"""Rehearsal of public_swap.py on private Regtest nodes: settlement, refund, and `run` killed half-way.

    unshare -Urnm bash -c 'ip link set lo up; python3 -B rehearse_public_swap.py nodes.json litecoin'

Blocks arrive about every second, whatever the parties do, as on a public network.
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import public_swap
from lab_nodes import Daemon, EphemeralKey, Node, require, require_isolation

public_swap.TEST_NETWORKS = {chain: {"regtest"} for chain in public_swap.TEST_NETWORKS} | {"zcash": {"test"}}  # Zebra says "test"

# Zebra gives its Regtest blocks dates of the past: their age says nothing here, unlike on Testnet.
real_fresh = public_swap.fresh
public_swap.fresh = lambda node: node.chain == "zcash" or real_fresh(node)


def miner(specs, stop, failures) -> None:
    nodes = [Node(s) for s in specs]
    try:
        while not stop.wait(1):
            for n in nodes:
                n.mine(1)
    except Exception as error:  # reported by main()
        failures.append(repr(error))


def swap(tmp: Path, config: Path, mode: str, kill: bool) -> dict:
    root = tmp / f"{mode}-{kill}"
    root.mkdir(mode=0o700)
    public_swap.start(root, public_swap.attach(str(config)), mode)
    command = [sys.executable, "-B", __file__, "--run", str(root), str(config)]
    if kill:
        first = subprocess.Popen(command, start_new_session=True, stdout=subprocess.DEVNULL)
        deadline = time.monotonic() + 60
        journal = root / "alice" / "journal.jsonl"
        while not (journal.exists() and '"FUND"' in journal.read_text()):
            require(time.monotonic() < deadline and first.poll() is None, "Alice never locked")
            time.sleep(0.05)
        os.killpg(first.pid, signal.SIGKILL)  # the runner and both signers, like a power cut
        first.wait()
    out = subprocess.run(command, capture_output=True, text=True, timeout=600)
    require(out.returncode == 0, out.stderr[-1500:])
    return json.loads(out.stdout.splitlines()[-1])


def main() -> None:
    require_isolation()
    os.umask(0o077)
    binaries = json.loads(Path(sys.argv[1]).read_text())
    with tempfile.TemporaryDirectory(prefix="exchange-lab-") as name:
        tmp, daemons, stop, failures = Path(name), [], threading.Event(), []
        try:
            for chain in (public_swap.LONG, sys.argv[2]):
                kind, binary = binaries[chain][0][:2]
                key = EphemeralKey(tmp, "zcash") if chain == "zcash" else None
                daemons.append(Daemon(kind, binary, tmp / chain, miner_key=key).start())
                daemons[-1].mine(440 if chain == "litecoin" else 110)  # past MWEB activation
            specs = [d.spec for d in daemons]
            config = tmp / "nodes.json"
            config.write_text(json.dumps(specs))
            threading.Thread(target=miner, args=(specs, stop, failures), daemon=True).start()
            for mode, kill in (("settle", False), ("settle", True), ("refund", False), ("refund", True)):
                row = swap(tmp, config, mode, kill)
                want = {"alice": "settled", "bob": "settled"} if mode == "settle" else {"alice": "refunded"}
                locks = (1, 1) if mode == "settle" else (1, 0)
                got = tuple(len(row[leg]["locks"]) for leg in ("long", "short"))
                require(row["result"] == want and got == locks and not failures, f"{row} {failures}")
                print(json.dumps({"rehearsal": mode, "short": sys.argv[2], "killed": kill, "status": "PASS", "result": row["result"]}), flush=True)
        finally:
            stop.set()
            for d in daemons:
                d.stop()


if __name__ == "__main__":
    if sys.argv[1] == "--run":
        public_swap.run(Path(sys.argv[2]), public_swap.attach(sys.argv[3]), pause=0.2)
    else:
        main()
