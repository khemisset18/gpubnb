#!/usr/bin/env python3
"""Steam starts every game in its own box, and the driver of the leased card is missing there.

Steam's own setting PRESSURE_VESSEL_BWRAP starts this program in place of bwrap. It adds the driver folder,
read-only, and hands everything else on unchanged. Without the folder, Vulkan games find no card at all.
It also tells the renter what to do when Steam starts a Windows game without Proton, which only closes at once.
"""
import fcntl
import glob
import os
import shutil
import subprocess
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


def explain(game: str, lock: str = "/tmp/gpubnb-proton-message", show: str = "/usr/bin/zenity") -> None:
    """One window at a time: Steam tries again by itself."""
    held = open(lock, "w")
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    text = (f"{game} est un jeu Windows : il lui faut Proton, l'outil de Steam.\n\n"
            "1. Dans Steam, clic droit sur le jeu, puis Propriétés.\n2. Ouvrez Compatibilité.\n"
            "3. Cochez la case qui force un outil de compatibilité.\n4. Choisissez Proton Experimental.\n"
            "5. Attendez la fin du téléchargement, puis cliquez sur Jouer.")
    # Without Steam's own libraries, which this window must not load. It keeps the lock while it is open.
    clean = {name: value for name, value in os.environ.items() if name not in ("LD_PRELOAD", "LD_LIBRARY_PATH")}
    subprocess.Popen([show, "--info", "--no-markup", "--width=460", "--title=Jeu Windows", f"--text={text}"], env=clean,
                     pass_fds=[held.fileno()], start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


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
        if windows_game := windows_game_without_proton(arguments):
            explain(windows_game)
        arguments = with_driver(arguments)
    except (OSError, ValueError) as error:  # the game still starts, as Steam meant it
        print(f"gpubnb_game_box: {error}", file=sys.stderr)
    program = real_bwrap(os.path.realpath(f"/proc/{os.getppid()}/exe"))
    os.execv(program, [program, *arguments])
