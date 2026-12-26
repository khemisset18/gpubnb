#!/usr/bin/env python3
"""The guardian on the public test networks. Coins without any value.

    watch.py <directory>          answers on <directory>/hub.sock, for gateway.mjs

It keeps the packages of the users (guardian.py: signed payments to their owner, never a key) and reads the chains by
itself, through the same kind of public servers. It has a small Ethereum and Solana account for the network fees."""
from __future__ import annotations

import json
import os
import re
import signal
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import PROFILE, TICK, Fail, alone, require, serve  # noqa: E402

import sources  # noqa: E402
from guardian import FINAL, Courier, Guardian  # noqa: E402

NAME = re.compile(r"[0-9a-f]{32}-(alice|bob)")


class Watch:
    def __init__(self, root: Path, nodes: dict | None = None):
        self.root, self.nodes, self.stop = root, nodes or sources.open_nodes(), threading.Event()
        self.courier, self.lock = Courier(root / "courier"), threading.Lock()
        self.guards: dict[str, Guardian] = {}
        (root / "guards").mkdir(mode=0o700, exist_ok=True)
        for folder in (root / "guards").iterdir():
            if NAME.fullmatch(folder.name) and (folder / "package.json").exists() and not (folder / "over").exists():
                self._open(folder)

    def _open(self, folder: Path):
        terms = json.loads((folder / "package.json").read_text())["terms"]
        nodes = {leg: self.nodes[terms[leg]] for leg in ("long", "short")}
        self.guards[folder.name] = Guardian(folder, self.courier, nodes=nodes)

    def answer(self, r: dict):
        if r["op"] == "info":
            return {"speed": 1, "profile": PROFILE, "mode": "TEST", "realFunds": False, "watching": len(self.guards),
                    "chains": {}, "courier": self.courier.addresses}
        require(NAME.fullmatch(r.get("id") or "") is not None, "bad name")
        folder = self.root / "guards" / r["id"]
        if r["op"] == "guard":
            package = r["package"]
            require(r["id"].endswith("-" + package["party"]), "bad name")
            require(all(package["terms"][leg] in self.nodes for leg in ("long", "short")), "unknown chain")
            with self.lock:
                Guardian.install(folder, package)
                self._open(folder)
            return {"points": package["points"]}
        if r["op"] == "guard-state":
            log = folder / "actions.log"
            return {"known": folder.exists(), "over": (folder / "over").exists(),
                    "actions": [json.loads(x) for x in log.read_text().splitlines()[-5:]] if log.exists() else []}
        raise Fail("the guardian only keeps packages")

    def round(self):
        for key, guardian in list(self.guards.items()):
            try:
                state = guardian.tick()
            except Exception as error:  # pylint: disable=broad-except
                print(time.strftime("%H:%M:%S"), key, f"{type(error).__name__}: {error}"[:300], flush=True)
                continue
            if state["notes"]:
                print(time.strftime("%H:%M:%S"), key, state["notes"], flush=True)
                with open(guardian.dir / "actions.log", "a") as f:
                    f.write(json.dumps({"at": int(time.time()), "notes": state["notes"]}) + "\n")
            with self.lock:
                if state["state"] in FINAL and self.guards.get(key) is guardian:
                    (guardian.dir / "over").write_text(state["state"])
                    del self.guards[key]


def main():
    os.umask(0o077)
    root = Path(sys.argv[1])
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    held = alone(root / "watch.lock")  # noqa: F841  one guardian
    watch = Watch(root)
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: watch.stop.set())
    threading.Thread(target=serve, args=(root / "hub.sock", watch.answer), daemon=True).start()
    print("ready", flush=True)
    while not watch.stop.wait(TICK):
        watch.round()


if __name__ == "__main__":
    main()
