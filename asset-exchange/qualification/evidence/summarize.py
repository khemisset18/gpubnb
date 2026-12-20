#!/usr/bin/env python3
"""Rebuild the result tables of a campaign from its raw evidence files.

    summarize.py <campaign directory>            print the Markdown tables
    summarize.py <campaign directory> check      fail if a scenario failed, a job is missing or the engine changed

The tables are computed, never typed: an absent file shows as missing, not as a success.
"""
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

CHAINS = ["litecoin", "bitcoin", "dogecoin", "zcash", "bitcoin-cash", "pearl"]
SYMBOL = {"litecoin": "LTC", "bitcoin": "BTC", "dogecoin": "DOGE", "zcash": "ZEC", "bitcoin-cash": "BCH", "pearl": "PRL"}
SUITES = ["pairs", "crash", "faults", "upgrade", "blackout"]


def rows(path: Path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def main() -> int:
    root, problems = Path(sys.argv[1]), []
    commits, versions = set(), defaultdict(set)
    for node_set in sorted(p for p in root.iterdir() if p.is_dir() and list(p.glob("*.jsonl"))):
        table = defaultdict(Counter)
        other = []
        for path in sorted(node_set.glob("*.jsonl")):
            for r in rows(path):
                if r.get("scenario") == "provenance":
                    commits.add(r["commit"])
                    for chain, names in r["nodes"].items():
                        versions[(node_set.name, chain)].add(" + ".join(names))
                elif "pair" in r and "mutation" not in r:
                    suite = next(s for s in SUITES if path.name.startswith(s))
                    key = tuple(sorted(r["pair"].split(":"), key=CHAINS.index))
                    table[key][(suite, r["status"])] += 1
                    if r["status"] != "PASS":
                        problems.append(f"{path.name}: {r['scenario']}: {r.get('error')}")
                else:
                    if r.get("commit"):
                        commits.add(r["commit"])
                    other.append(r)
                    if r["status"] not in ("PASS", "CAUGHT"):
                        problems.append(f"{path.name}: {r}")
        print(f"\n### Nœuds « {node_set.name} »\n")
        print("| Paire | Règlement et remboursement | Coupures brutales | Pannes | Mise à niveau ZEC | Autre réseau muet |")
        print("|---|---|---|---|---|---|")
        for key in sorted(table, key=lambda k: [CHAINS.index(x) for x in k]):
            cells = []
            for suite in SUITES:
                ok, ko = table[key][(suite, "PASS")], table[key][(suite, "FAIL")]
                cells.append(f"{ok}/{ok + ko}" if ok + ko else "—")
            print(f"| {'/'.join(SYMBOL[c] for c in key)} | " + " | ".join(cells) + " |")
            if node_set.name == "main":
                want = {"pairs": 6, "crash": 22, "faults": 16}
                if any(suite == "blackout" for counts in table.values() for suite, _ in counts):
                    want["blackout"] = 2  # added on 2026-12-20: older campaigns do not have it
                for suite, n in want.items():
                    if table[key][(suite, "PASS")] != n:
                        problems.append(f"{key} {suite}: {table[key][(suite, 'PASS')]} of {n}")
        if node_set.name == "main" and len(table) != 15:
            problems.append(f"{len(table)} pairs of 15")
        if other:
            print("\n| Essai | Résultat |\n|---|---|")
            for r in other:
                if "mutation" in r:
                    print(f"| Protection retirée : {r['mutation']} ({r['pair']}) | {r['status']} |")
                elif "case" in r:
                    print(f"| {SYMBOL[r['chain']]} {r['case']} ({r['node']}) | {r['status']} |")
                else:
                    extra = f", {r['blocksWaited']} bloc(s) d'attente" if "blocksWaited" in r else ""
                    print(f"| {SYMBOL[r['chain']]} {r['scenario']} | {r['status']}{extra} |")
    print("\n### Versions\n\n| Jeu | Chaîne | Nœuds |\n|---|---|---|")
    for (name, chain), names in sorted(versions.items()):
        print(f"| {name} | {SYMBOL[chain]} | {' ; '.join(sorted(names))} |")
    print(f"\nCommit testé : {', '.join(f'`{c}`' for c in sorted(commits, key=str))}")
    # Scenarios may be repaired between two runs; what they test must not change.
    for name in ("swap_engine.py", "lab_nodes.py", "signer_service.py"):
        blobs = {subprocess.run(["git", "-C", str(Path(__file__).parent), "rev-parse", f"{c}:./../pairs/{name}"],
                                capture_output=True, text=True).stdout.strip() for c in commits}
        if len(blobs) != 1 or not all(blobs):
            problems.append(f"{name} differs between the tested commits, or a commit is unknown: {commits}")
    if len(sys.argv) > 2:
        for p in problems:
            print("PROBLEM", p, file=sys.stderr)
        return 1 if problems else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
