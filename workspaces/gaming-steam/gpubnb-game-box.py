#!/usr/bin/env python3
"""Steam starts every game in its own box, and the driver of the leased card is missing there.

Steam's own setting PRESSURE_VESSEL_BWRAP starts this program in place of bwrap. It adds the driver folder,
read-only, and hands everything else on unchanged. Without the folder, Vulkan games find no card at all.
"""
import glob
import os
import shutil
import sys

DRIVER = "/usr/lib/wsl"
LIBRARY_PATH = "--add-ld.so-path"


def box_system(fd: int) -> str:
    """The folder Steam shows as /usr inside the box, read from the options it wrote for bwrap."""
    with open(f"/proc/self/fd/{fd}", "rb") as options:  # opened anew: bwrap still reads from the start
        words = options.read().decode("utf-8", "surrogateescape").split("\0")
    for place in range(len(words) - 2):
        if words[place] in ("--ro-bind", "--bind") and words[place + 2] == "/usr":
            return words[place + 1]
    return ""


def with_driver(args: list[str]) -> list[str]:
    if not os.path.isdir(DRIVER) or "--args" not in args[:-1]:
        return args
    after = args.index("--args") + 2
    system = box_system(int(args[after - 1]))
    # Only ever Steam's temporary copy of its system for this one start, never the files it installed.
    if not os.path.basename(os.path.dirname(system)).startswith("tmp-"):
        return args
    os.makedirs(os.path.join(system, "lib/wsl"), exist_ok=True)
    command = args[after:]
    if LIBRARY_PATH in command:
        last = len(command) - command[::-1].index(LIBRARY_PATH) + 1
        command[last:last] = [LIBRARY_PATH, DRIVER + "/lib"]
    return [*args[:after], "--ro-bind", DRIVER, DRIVER, *command]


OWN = "steam-runtime-tools-0/srt-bwrap"


def real_bwrap(caller: str) -> str:
    """The one that comes with the calling Steam program: before the first update, only that one exists."""
    folder = os.path.dirname(caller)
    while len(folder) > 1:
        for near in (folder, os.path.join(folder, "libexec")):
            if os.access(os.path.join(near, OWN), os.X_OK):
                return os.path.join(near, OWN)
        folder = os.path.dirname(folder)
    found = [path for path in glob.glob(os.path.expanduser("~/.local/share/Steam/**/") + OWN, recursive=True) if os.access(path, os.X_OK)]
    if found:
        return max(found, key=os.path.getmtime)
    return shutil.which("bwrap") or sys.exit("gpubnb_game_box_missing")


if __name__ == "__main__":
    arguments = sys.argv[1:]
    try:
        arguments = with_driver(arguments)
    except (OSError, ValueError) as error:  # the game still starts, as Steam meant it
        print(f"gpubnb_game_box: {error}", file=sys.stderr)
    program = real_bwrap(os.path.realpath(f"/proc/{os.getppid()}/exe"))
    os.execv(program, [program, *arguments])
