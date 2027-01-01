#!/usr/bin/env python3
"""Steam starts every game in its own box, and the driver of the leased card is missing there.

Steam's own setting PRESSURE_VESSEL_BWRAP starts this program in place of bwrap. It adds the driver folder,
read-only, and hands everything else on unchanged. Without the folder, Vulkan games find no card at all.
It also reports when Steam starts a Windows game without Proton, which only closes at once,
and asks Unity games for fewer helper threads.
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


def windows_game_without_proton(args: list[str]) -> str:
    """The name of the game's folder. Some games are announced for Linux in the shop but only bring a Windows program."""
    if any(os.path.basename(word) == "proton" for word in args):
        return ""
    game = next((word for word in args if word.lower().endswith(".exe") and "/steamapps/common/" in word), "")
    return game.split("/steamapps/common/", 1)[-1].split("/")[0]


def tell_launcher(game: str, app: str, note: str = "/tmp/gpubnb-windows-game") -> None:
    """The space's own window shows it: Steam closes every window that is opened from here together with the game."""
    if app.isdigit():
        with open(note + ".new", "w", encoding="utf-8") as target:
            target.write(f"{app}\n{game}\n")
        os.replace(note + ".new", note)


# Unity starts one helper per processor thread. In Muck seven of them woke 20,000 times a second for tiny
# jobs: with one, the same 60 pictures a second cost 220 % of a processor core instead of 287 %.
WORKERS, WORKERS_OF = 2, {"1625450": 1}  # Muck was measured; other games keep some room
WORKER_OPTION = "-job-worker-count"


def with_fewer_workers(args: list[str], app: str) -> list[str]:
    # Programs of Steam itself come first on the line: the game is the one next to the engine.
    unity = any("/steamapps/common/" in word and os.path.isfile(word) and
                any(os.path.isfile(os.path.join(os.path.dirname(word), name)) for name in ("UnityPlayer.so", "UnityPlayer.dll"))
                for word in args)
    if not unity or WORKER_OPTION in args:  # the player's own choice stays
        return args
    return [*args, WORKER_OPTION, str(WORKERS_OF.get(app, WORKERS))]


OWN = "steam-runtime-tools-0/srt-bwrap"


# Exact places only. A search through all folders also follows the drives of Windows games (z: is the whole
# disk), which took minutes, and can return the program of another kind of processor.
PLACES = ("steamapps/common/*/pressure-vessel/libexec", "steamrt*/pv-runtime/*/pressure-vessel/libexec",
          "*/steam-runtime/usr/libexec")


def usable(folder: str) -> str:
    program = os.path.join(folder, OWN)
    return program if os.access(program, os.X_OK) else ""


def real_bwrap(caller: str, system: str = "") -> str:
    """The one of the Steam runtime that starts this game (system is RUNTIME/var/tmp-X/usr), else of the calling program."""
    if system and (own := usable(os.path.normpath(os.path.join(system, "../../../pressure-vessel/libexec")))):
        return own
    folder = os.path.dirname(caller)
    while len(folder) > 1:
        for near in (folder, os.path.join(folder, "libexec")):
            if own := usable(near):
                return own
        folder = os.path.dirname(folder)
    found = [own for place in PLACES for near in glob.glob(os.path.expanduser("~/.local/share/Steam/") + place) if (own := usable(near))]
    if found:
        return max(found, key=os.path.getmtime)
    return shutil.which("bwrap") or sys.exit("gpubnb_game_box_missing")


if __name__ == "__main__":
    arguments, system = sys.argv[1:], ""
    try:
        if "--args" in arguments[:-1]:
            system = box_system(int(arguments[arguments.index("--args") + 1]))
        if windows_game := windows_game_without_proton(arguments):
            tell_launcher(windows_game, os.environ.get("SteamAppId", ""))
        arguments = with_fewer_workers(with_driver(arguments), os.environ.get("SteamAppId", ""))
    except (OSError, ValueError) as error:  # the game still starts, as Steam meant it
        print(f"gpubnb_game_box: {error}", file=sys.stderr)
    program = real_bwrap(os.path.realpath(f"/proc/{os.getppid()}/exe"), system)
    os.execv(program, [program, *arguments])
