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
spec = importlib.util.spec_from_file_location("proton", Path(__file__).with_name("gpubnb-proton.py"))
proton = importlib.util.module_from_spec(spec)
spec.loader.exec_module(proton)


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

    def test_uses_the_runtime_of_the_game_and_never_walks_into_windows_drives(self) -> None:
        steam = Path(self.folder.name, ".local/share/Steam")
        for runtime in ("steamapps/common/SteamLinuxRuntime_4/pressure-vessel", "steamapps/common/SteamLinuxRuntime_4/pressure-vessel-arm64",
                        "steamapps/common/SteamLinuxRuntime_sniper/pressure-vessel"):
            own = steam / runtime / "libexec" / box.OWN
            own.parent.mkdir(parents=True)
            own.touch(mode=0o755)
        drives = steam / "steamapps/compatdata/1/pfx/dosdevices"
        drives.mkdir(parents=True)
        (drives / "z:").symlink_to("/")
        (drives / "s:").symlink_to(steam)
        good = steam / "steamapps/common/SteamLinuxRuntime_4/pressure-vessel/libexec" / box.OWN
        self.assertEqual(box.real_bwrap("/sbin/init", str(steam / "steamapps/common/SteamLinuxRuntime_4/var/tmp-A/usr")), str(good))
        with mock.patch.dict(os.environ, {"HOME": self.folder.name}):
            started = time.monotonic()
            self.assertNotIn("arm64", box.real_bwrap("/sbin/init"))
            self.assertLess(time.monotonic() - started, 1)

    def test_a_windows_game_without_proton_is_reported(self) -> None:
        game = "/home/player/.local/share/Steam/steamapps/common/FPS Chess/FPSChess.exe"
        self.assertEqual(box.windows_game_without_proton(["--args", "9", "scout-on-soldier-entry-point-v2", "--", game]), "FPS Chess")
        self.assertEqual(box.windows_game_without_proton(["/x/steamapps/common/Proton - Experimental/proton", "waitforexitandrun", game]), "")
        self.assertEqual(box.windows_game_without_proton(["--", "/x/steamapps/common/Endless Sky/endless-sky"]), "")
        note = Path(self.folder.name, "note")
        box.tell_launcher("FPS Chess", "2021910", str(note))
        self.assertEqual(note.read_text(), "2021910\nFPS Chess\n")
        note.unlink()
        box.tell_launcher("FPS Chess", "../x", str(note))
        self.assertFalse(note.exists())

    def test_only_unity_games_get_fewer_workers_and_the_player_decides(self) -> None:
        folder = Path(self.folder.name, "steamapps/common/Some Game")
        folder.mkdir(parents=True)
        game = folder / "game.x86_64"
        game.touch()
        entry = folder.parent / "SteamLinuxRuntime" / "scout-on-soldier-entry-point-v2"  # Steam's own, before the game
        entry.parent.mkdir()
        entry.touch()
        command = ["--args", "9", str(entry), "--", str(game), "-windowed"]
        self.assertEqual(box.with_fewer_workers(command, "7"), command)  # another engine
        (folder / "UnityPlayer.so").touch()
        self.assertEqual(box.with_fewer_workers(command, "7"), [*command, "-job-worker-count", "2"])
        self.assertEqual(box.with_fewer_workers(command, "1625450")[-1], "1")
        chosen = [*command, "-job-worker-count", "6"]
        self.assertEqual(box.with_fewer_workers(chosen, "7"), chosen)
        self.assertEqual(box.with_fewer_workers(["--version"], ""), ["--version"])

    def test_proton_is_chosen_once_and_nothing_else_changes(self) -> None:
        plain = '"InstallConfigStore"\n{\n"Software"\n{\n"Valve"\n{\n"Steam"\n{\n"a"\t\t"1"\n}\n}\n}\n}\n'
        once = proton.with_proton(plain, "2021910")
        self.assertEqual(once.count("{"), once.count("}"))
        self.assertEqual(once.count('"2021910"'), 1)
        self.assertIn('"a"\t\t"1"', once)
        self.assertEqual(proton.with_proton(once, "2021910"), once)
        both = proton.with_proton(once, "440")
        self.assertEqual((both.count('"2021910"'), both.count('"440"'), both.count("CompatToolMapping")), (1, 1, 1))
        with self.assertRaises(ValueError):
            proton.with_proton("", "440")


if __name__ == "__main__":
    unittest.main()
