#!/usr/bin/env python3
"""Do the fault scenarios really detect a missing protection?

    mutations.py <nodes.json> <evidence.jsonl> <long:short>

Each mutation removes one protection of swap_engine.py in a temporary copy, then runs the scenario meant to
need it on real Regtest nodes. The scenario must FAIL; if it still passes, this script fails.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MUTATIONS = {
    "funding is not sent again": (
        "                self._resend_funding()  # reorganised out or evicted: same bytes again",
        "                pass", "faults", "^funding lost with both mempools$"),
    "funding is signed again instead of replayed": (
        "            elif funded is None and self._may_expose(own, other):",
        "            elif self._may_expose(own, other):", "faults", "^funding lost with both mempools$"),
    "secret revealed without time margin": (
        'other.safe_lock() and other.tip + CLAIM_MARGIN < self.terms[self.other + "Lock"]',
        "other.safe_lock()", "faults", "^alice too late to reveal$"),
    "observers may disagree": (
        "        if point is None or not self.agreed:", "        if point is None:",
        "faults", "^observer down when alice should reveal$"),
    "recovery mode may fund": (
        "        if not self.may_fund:\n", "        if False:\n", "faults", "^bob loses his journal before locking$"),
    "no refund after the time-lock": (
        '                self._spend(self.own, own_point, "refund")', "                pass", "pairs", "^alice_vanishes$"),
    "an outage of one chain blocks the other": (
        "        require(any(side.views for side in self.side.values())", "        require(all(side.views for side in self.side.values())",
        "blackout", "^alice refunds while the other chain is dark$"),
    "claim does not survive a reorganisation": (
        "        if seen and not stuck:\n            return\n", "        if last:\n            return\n",
        "faults", "^reorg of alice's claim$"),
}
# With the first branch disabled the second one must be reachable, as in an engine that forgot its journal.
EXTRA = {"funding is signed again instead of replayed": (
    '            if funded and own.tip + CLAIM_MARGIN < self.terms[self.own + "Lock"]:', "            if False:")}


def main() -> int:
    nodes, evidence, pair = sys.argv[1:4]
    survivors = 0
    with open(evidence, "a") as log:
        for name, (old, new, suite, only) in MUTATIONS.items():
            with tempfile.TemporaryDirectory(prefix="mutation-") as tmp:
                root = Path(tmp) / "qualification"
                for part in ("pairs", "litecoin"):
                    shutil.copytree(HERE.parent / part, root / part, ignore=shutil.ignore_patterns("__pycache__"))
                engine = root / "pairs" / "swap_engine.py"
                text = engine.read_text()
                for a, b in [(old, new)] + ([EXTRA[name]] if name in EXTRA else []):
                    if text.count(a) != 1:
                        raise SystemExit(f"mutation '{name}' no longer applies")
                    text = text.replace(a, b)
                engine.write_text(text)
                out = Path(tmp) / "out.jsonl"
                subprocess.run([sys.executable, "-B", str(root / "pairs" / "qualify_swaps.py"), nodes, str(out), suite,
                                pair], env=os.environ | {"SWAP_ONLY": only}, capture_output=True, timeout=600)
                rows = [r for r in map(json.loads, out.read_text().splitlines()) if r["status"] in ("PASS", "FAIL")]
            caught = len(rows) == 1 and rows[0]["status"] == "FAIL"
            survivors += not caught
            row = {"mutation": name, "scenario": only.strip("^$"), "pair": pair,
                   "status": "CAUGHT" if caught else "SURVIVED",
                   "how": rows[0].get("error", "")[:300] if rows else "scenario did not run"}
            log.write(json.dumps(row) + "\n")
            log.flush()
            print(json.dumps(row), flush=True)
    return 1 if survivors else 0


if __name__ == "__main__":
    sys.exit(main())
