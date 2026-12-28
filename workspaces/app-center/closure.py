#!/usr/bin/env python3
"""Measures applications in the official Nix cache: every package each one needs, with its size.

usage: closure.py apps.json > closures.json   (apps.json comes from apps.nix)
Only the small signed descriptions are read; no application is downloaded.
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

CACHE = "https://cache.nixos.org"
# Encoders and decoders of formats that carry patent royalties.
ROYALTY = re.compile(r"-(x264|x265|openh264|fdk-aac|libde265|kvazaar|vvenc|xevd|xeve|faac|faad2)-")


def describe(path: str) -> dict | None:
    for attempt in range(4):
        try:
            with urllib.request.urlopen(f"{CACHE}/{path[:32]}.narinfo", timeout=20) as reply:
                fields = dict(line.split(": ", 1) for line in reply.read().decode().splitlines() if ": " in line)
            return {"download": int(fields["FileSize"]), "disk": int(fields["NarSize"]),
                    "needs": [name for name in fields.get("References", "").split() if name != path]}
        except urllib.error.HTTPError as error:
            if error.code in (403, 404):
                return None
        except OSError:
            pass
        time.sleep(1 + attempt)
    raise RuntimeError(f"cache_unreachable:{path}")


def main() -> None:
    apps = {name: app for name, app in json.load(open(sys.argv[1], encoding="utf-8")).items() if app}
    roots = {name: app["out"].removeprefix("/nix/store/") for name, app in apps.items()}
    known: dict[str, dict | None] = {}
    waiting = set(roots.values())
    with ThreadPoolExecutor(48) as pool:
        while waiting:
            batch = sorted(waiting)
            known.update(zip(batch, pool.map(describe, batch)))
            waiting = {need for path in batch if known[path] for need in known[path]["needs"]} - known.keys()
    result = {}
    for name, root in roots.items():
        if not known[root]:
            result[name] = {"available": False}
            continue
        closure, todo = set(), [root]
        while todo:
            path = todo.pop()
            if path not in closure:
                closure.add(path)
                todo += known[path]["needs"] if known[path] else []
        result[name] = {"available": all(known[path] for path in closure), "packages": sorted(closure),
                        "download": sum(known[path]["download"] for path in closure if known[path]),
                        "disk": sum(known[path]["disk"] for path in closure if known[path]),
                        "royalty": sorted({match.group(1) for path in closure if (match := ROYALTY.search(path))})}
    json.dump(result, sys.stdout, indent=1)


if __name__ == "__main__":
    main()
