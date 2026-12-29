"""python3 -m unittest: the box of Steam games receives the driver folder and nothing else changes."""
import importlib.util
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location("game_box", Path(__file__).with_name("gpubnb-game-box.py"))
box = importlib.util.module_from_spec(spec)
spec.loader.exec_module(box)


@unittest.skipUnless(os.path.isdir("/proc/self/fd"), "Linux only")
class GameBox(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def run_with(self, system: str, *command: str, driver: str = "/tmp") -> tuple[list[str], int]:
        options = tempfile.TemporaryFile()
        self.addCleanup(options.close)
        options.write(f"--ro-bind\0/etc\0/etc\0--ro-bind\0{system}\0/usr\0".encode())
        options.seek(0)
        with mock.patch.object(box, "DRIVER", driver):
            result = box.with_driver(["--args", str(options.fileno()), *command])
        self.assertEqual(options.tell(), 0)  # bwrap must still read every option
        return result, options.fileno()

    def test_adds_the_driver_to_the_temporary_copy(self) -> None:
        system = Path(self.folder.name, "tmp-AB12", "usr")
        system.mkdir(parents=True)
        result, number = self.run_with(str(system), "adverb", "--add-ld.so-path", "/a", "--add-ld.so-path", "/b", "--", "game")
        self.assertEqual(result, ["--args", str(number), "--ro-bind", "/tmp", "/tmp", "adverb", "--add-ld.so-path", "/a",
                                  "--add-ld.so-path", "/b", "--add-ld.so-path", "/tmp/lib", "--", "game"])
        self.assertTrue((system / "lib/wsl").is_dir())

    def test_never_writes_in_the_files_steam_installed(self) -> None:
        system = Path(self.folder.name, "platform", "usr")
        system.mkdir(parents=True)
        result, number = self.run_with(str(system), "game")
        self.assertEqual(result, ["--args", str(number), "game"])
        self.assertEqual(list(system.iterdir()), [])

    def test_other_calls_pass_unchanged(self) -> None:
        self.assertEqual(box.with_driver(["--version"]), ["--version"])
        self.assertEqual(self.run_with("/x/tmp-1/usr", "game", driver="/missing")[0][2:], ["game"])

    def test_uses_the_bwrap_of_the_calling_program(self) -> None:
        for libexec, program in (("usr/libexec", "usr/bin/i386/check"), ("wrap/libexec", "wrap/bin/wrap")):
            own = Path(self.folder.name, libexec, box.OWN)
            own.parent.mkdir(parents=True)
            own.touch(mode=0o755)
            self.assertEqual(box.real_bwrap(str(Path(self.folder.name, program))), str(own))

    def test_a_windows_game_without_proton_is_explained_once(self) -> None:
        game = "/home/player/.local/share/Steam/steamapps/common/FPS Chess/FPSChess.exe"
        self.assertEqual(box.windows_game_without_proton(["--args", "9", "scout-on-soldier-entry-point-v2", "--", game]), "FPS Chess")
        self.assertEqual(box.windows_game_without_proton(["/x/steamapps/common/Proton - Experimental/proton", "waitforexitandrun", game]), "")
        self.assertEqual(box.windows_game_without_proton(["--", "/x/steamapps/common/Endless Sky/endless-sky"]), "")
        seen, show = Path(self.folder.name, "seen"), Path(self.folder.name, "show")
        show.write_text(f'#!/bin/sh\necho "$@" >> {seen}\nsleep 2\n')
        show.chmod(0o755)
        for _ in range(3):
            box.explain("FPS Chess", str(Path(self.folder.name, "lock")), str(show))
        time.sleep(1)
        self.assertEqual(seen.read_text().count("FPS Chess est un jeu Windows"), 1)


if __name__ == "__main__":
    unittest.main()
