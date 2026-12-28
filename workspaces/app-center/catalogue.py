#!/usr/bin/env python3
"""Builds catalogue.json: catalogue.py apps.json closures.json REVISION > catalogue.json

An application is installable only if every check passes; otherwise the reason is written down.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

KINDS_READY = {"window", "terminal"}


def status(kind: str, facts: dict | None, closure: dict) -> tuple[str, str | None]:
    if not facts:
        return "review", "not_packaged"
    if any(not licence["free"] for licence in facts["licences"]) or not facts["licences"]:
        return "blocked", "licence_not_free"
    if facts["broken"] or facts["insecure"]:
        return "blocked", "known_problem"
    if kind == "host":
        return "host", "prepared_by_gpubnb"
    if not closure.get("available"):
        return "review", "no_official_build"
    if closure["royalty"]:
        return "review", "royalty_formats"
    if kind not in KINDS_READY:
        return "review", "needs_integration"
    return "installable", None


def main() -> None:
    facts, closures = (json.load(open(path, encoding="utf-8")) for path in sys.argv[1:3])
    apps = []
    for line in Path(__file__).with_name("applications.tsv").read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        key, name, workspaces, command, kind, description = line.split("\t")
        known, closure = facts.get(key), closures.get(key, {})
        state, reason = status(kind, known, closure)
        apps.append({
            "id": key.rsplit(".", 1)[-1].lower() if key != "wineWowPackages.stable" else "wine", "name": name,
            "description": description, "workspaces": workspaces.split(","), "kind": kind, "status": state, "reason": reason,
            "command": None if command == "-" else command, "version": known and known["version"],
            "homepage": known and known["homepage"], "licences": known and [x["spdx"] or x["name"] for x in known["licences"]],
            "downloadBytes": closure.get("download"), "diskBytes": closure.get("disk"),
            "royaltyFormats": closure.get("royalty") or [], "path": known and known["out"] if state == "installable" else None,
            "packages": closure["packages"] if state == "installable" else [],
        })
    json.dump({"schema": 1, "source": "https://cache.nixos.org", "nixpkgs": sys.argv[3], "apps": apps},
              sys.stdout, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
