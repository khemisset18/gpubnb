#!/usr/bin/env python3
"""gpubnb-proton APP: starts a Windows game again, this time with Proton, as Steam's own Compatibility page would.

Steam reads this choice only when it starts, and writes the file when it closes: it is closed first.
"""
import os
import re
import subprocess
import sys
import time

CONFIG = os.path.expanduser("~/.local/share/Steam/config/config.vdf")
TOOL = "proton_experimental"


def with_proton(text: str, app: str) -> str:
    entry = f'\n"{app}"\n{{\n"name"\t\t"{TOOL}"\n"config"\t\t""\n"priority"\t\t"250"\n}}'
    chosen = re.search(r'"CompatToolMapping"\s*\{', text)
    if chosen:
        rest = re.sub(r'\s*"' + app + r'"\s*\{[^{}]*\}', "", text[chosen.end():], count=1)
        return text[:chosen.end()] + entry + rest
    steam = re.search(r'"Valve"\s*\{\s*"Steam"\s*\{', text, re.IGNORECASE)
    if not steam:
        raise ValueError("steam_config_unknown")
    return text[:steam.end()] + '\n"CompatToolMapping"\n{' + entry + "\n}" + text[steam.end():]


def running() -> bool:
    return subprocess.run(["pgrep", "-x", "steam"], stdout=subprocess.DEVNULL, check=False).returncode == 0


def main(app: str) -> None:
    subprocess.run([os.path.expanduser("~/steam-valve/usr/bin/steam"), "-shutdown"], timeout=30, check=False)
    deadline = time.monotonic() + 40
    while running():
        if time.monotonic() > deadline:
            sys.exit("steam_still_running")
        time.sleep(1)
    with open(CONFIG, encoding="utf-8") as source:
        text = with_proton(source.read(), app)
    with open(CONFIG + ".gpubnb", "w", encoding="utf-8") as target:
        target.write(text)
    os.replace(CONFIG + ".gpubnb", CONFIG)
    os.execvp("gpubnb-install-steam", ["gpubnb-install-steam", "-silent", "-applaunch", app]  # else its window hides the game)


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        sys.exit("usage: gpubnb-proton APP")
    main(sys.argv[1])
