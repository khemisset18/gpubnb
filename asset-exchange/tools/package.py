#!/usr/bin/env python3
"""The folder a user downloads: buttons, program, Node. Same input, same file: the SHA-256 can be published.

    python3 tools/package.py <Node folder, official Linux archive> <output.zip>"""
import hashlib
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
APP = ROOT / "asset-exchange" / "app"
BUTTONS = ("DEMARRER.cmd", "ARRETER.cmd", "DIAGNOSTIC.cmd", "PC1.cmd", "PC2.cmd", "ordinateur.ps1", "LISEZ-MOI.txt", "GUIDE-DEUX-PC.txt")


def main():
    node, out = Path(sys.argv[1]), Path(sys.argv[2])
    names = subprocess.run(["bash", str(APP / "run.sh"), "files"], check=True, capture_output=True, text=True).stdout.split("\n")
    names = sorted(n for n in names if n and "/test/" not in n and not n.endswith(".cmd"))
    files = [(b, APP / "windows" / b) for b in BUTTONS] + [("programme/" + n, ROOT / n) for n in names]
    contract = "asset-exchange/qualification/account-chains/ethereum/boltz-core/LICENSE"
    files += [("programme/" + contract, ROOT / contract), ("programme/node", node / "bin" / "node"), ("programme/node-LICENSE", node / "LICENSE")]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, path in files:
            info = zipfile.ZipInfo("GPUbnb-Echange/" + name, (2026, 1, 1, 0, 0, 0))
            info.compress_type, info.create_system = zipfile.ZIP_DEFLATED, 3
            info.external_attr = (0o100755 if name.endswith((".sh", "/node")) else 0o100644) << 16
            z.writestr(info, path.read_bytes())
    print(f"{hashlib.sha256(out.read_bytes()).hexdigest()}  {out.name}  {len(files)} files, {out.stat().st_size // 1_000_000} MB")


if __name__ == "__main__":
    main()
