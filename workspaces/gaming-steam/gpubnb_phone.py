#!/usr/bin/env python3
"""The renter's phone, lent to the programs of the Mobile space through the page (local ports only).

The page holds the cable; this program gives the Android tools of the space a local address that leads to it. The page
says "h" and a new line, then sends the phone's bytes as they are. It receives packets, each after its length on four bytes:
"n" a new conversation, "d" bytes for the phone, "w" the Android tools are not installed yet.
"""
import asyncio
import contextlib
import os
from pathlib import Path

PORT, PHONE_PORT = 5906, 5907
PIECE = 16_384
AGAIN_SECONDS = 4


def packet(kind: bytes, data: bytes = b"") -> bytes:
    return (len(data) + 1).to_bytes(4, "big") + kind + data


def tools(home: Path) -> Path | None:
    """Android Studio puts them there the first time that it opens."""
    path = home / "Android/Sdk/platform-tools/adb"
    return path if path.is_file() else None


class Cable:
    def __init__(self, home: Path, phone_port: int = PHONE_PORT) -> None:
        self.home, self.phone_port = home, phone_port
        self.page: asyncio.StreamWriter | None = None
        self.program: asyncio.StreamWriter | None = None

    async def ask(self, word: str) -> None:
        """Tells the Android tools that a phone is at the local address, or that it left."""
        adb = tools(self.home)
        if adb is None:
            if self.page and word == "connect":
                self.page.write(packet(b"w"))
            return
        with contextlib.suppress(OSError, TimeoutError):
            run = await asyncio.create_subprocess_exec(str(adb), word, f"127.0.0.1:{self.phone_port}", stdin=asyncio.subprocess.DEVNULL,
                                                       stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            try:
                await asyncio.wait_for(run.wait(), 20)
            finally:
                if run.returncode is None:
                    run.kill()

    async def keep_asking(self, page: asyncio.StreamWriter) -> None:
        while self.page is page:
            if self.program is None:
                await self.ask("connect")
            await asyncio.sleep(AGAIN_SECONDS)

    async def from_page(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            if await reader.readline() != b"h\n":
                return
            if self.page:
                self.page.close()
            self.leave()
            self.page = writer
            asking = asyncio.create_task(self.keep_asking(writer))
            try:
                while data := await reader.read(PIECE):
                    if self.page is not writer:
                        break
                    if self.program:
                        self.program.write(data)
                        await self.program.drain()
            finally:
                asking.cancel()
        except (ConnectionError, ValueError):
            pass
        finally:
            writer.close()
            if self.page is writer:
                self.page = None
                self.leave()
                await self.ask("disconnect")

    def leave(self) -> None:
        if self.program:
            self.program.close()
            self.program = None

    async def from_program(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        page = self.page
        if page is None or self.program is not None:
            writer.close()
            return
        self.program = writer
        try:
            page.write(packet(b"n"))
            while (data := await reader.read(PIECE)) and self.page is page:
                page.write(packet(b"d", data))
                await page.drain()
        except ConnectionError:
            pass
        finally:
            writer.close()
            if self.program is writer:
                self.program = None


async def main() -> None:
    cable = Cable(Path(os.environ["HOME"]))
    page = await asyncio.start_server(cable.from_page, "127.0.0.1", PORT, limit=PIECE)
    await asyncio.start_server(cable.from_program, "127.0.0.1", PHONE_PORT)
    await page.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
