"""The renter's files: what is listed, what may leave, and what the page receives."""
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote

import gpubnb_files as files


class FilesTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve() / "maison"
        (self.home / "Enregistrer").mkdir(parents=True)
        self.files = files.Files(self.home)
        self.server = await asyncio.start_server(self.files.serve, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        self.addCleanup(self.server.close)

    async def ask(self, path: Path) -> str:
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(f"p {quote(str(path))}\n".encode())
        answer = (await asyncio.wait_for(reader.readline(), 10)).decode().strip()
        writer.close()
        return answer

    async def page(self, answers: bool = True, stop_after: int | None = None):
        """What the page of the space does; ends with the name, the bytes and the last kind of packet."""
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(b"h\n")
        about, got = {}, b""
        try:
            while True:
                size = int.from_bytes(await reader.readexactly(4), "big")
                packet = await reader.readexactly(size)
                kind, data = packet[:1], packet[1:]
                if kind == b"f":
                    about = json.loads(data)
                elif kind == b"d":
                    got += data
                    if stop_after is not None and len(got) >= stop_after:
                        writer.write(b"s\n")
                    elif answers:
                        writer.write(b"a %d\n" % len(got))
                else:
                    return about, got, kind
        finally:
            writer.close()

    async def test_a_file_arrives_whole(self) -> None:
        for name, data in (("Été à la mer.odt", os.urandom(files.PIECE * 20 + 7)), ("vide.txt", b"")):
            path = self.home / "Enregistrer" / name
            path.write_bytes(data)
            page = asyncio.create_task(self.page())
            await asyncio.sleep(0.05)
            self.assertEqual(await self.ask(path), "ok")
            self.assertEqual(await page, ({"name": name, "size": len(data)}, data, b"e"))

    async def test_only_the_renter_s_own_files_leave(self) -> None:
        page = asyncio.create_task(self.page())
        await asyncio.sleep(0.05)
        outside = self.home.parent / "secret"
        outside.write_bytes(b"x")
        for path in (outside, self.home / ".." / "secret", self.home / "absent", self.home / "Enregistrer"):
            self.assertEqual(await self.ask(path), "absent")
        page.cancel()

    async def test_without_a_page_or_when_it_stops_nothing_hangs(self) -> None:
        path = self.home / "gros.bin"
        path.write_bytes(bytes(files.PIECE * 40))
        self.assertEqual(await self.ask(path), "page")
        page = asyncio.create_task(self.page(stop_after=files.PIECE * 2))
        await asyncio.sleep(0.05)
        self.assertEqual(await self.ask(path), "refused")
        self.assertEqual((await page)[2], b"x")

    async def test_a_slow_page_is_waited_for(self) -> None:
        path = self.home / "gros.bin"
        path.write_bytes(bytes(files.PIECE * 40))
        page = asyncio.create_task(self.page(answers=False))
        await asyncio.sleep(0.05)
        asked = asyncio.create_task(self.ask(path))
        await asyncio.sleep(0.3)
        self.assertFalse(asked.done())  # no more than the window is on its way
        page.cancel()
        self.assertEqual(await asyncio.wait_for(asked, 5), "cut")  # the page has gone

    def test_programs_and_settings_are_not_listed(self) -> None:
        for name in ("Enregistrer/b.txt", "a.kra", ".config/x", "logiciels/firefox/y", "Enregistrer/.cache", "Images/c.png"):
            (self.home / name).parent.mkdir(parents=True, exist_ok=True)
            (self.home / name).write_bytes(b"1")
        os.utime(self.home / "a.kra", (1, 1))
        listed = [one[0].relative_to(self.home).as_posix() for one in files.saved(self.home)]
        self.assertEqual(set(listed), {"Enregistrer/b.txt", "a.kra", "Images/c.png"})
        self.assertEqual(listed[-1], "a.kra")


if __name__ == "__main__":
    unittest.main()
