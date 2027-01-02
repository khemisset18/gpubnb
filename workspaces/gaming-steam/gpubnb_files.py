#!/usr/bin/env python3
"""Sends the renter's own files to their computer, through the page of the space (local port only).

Two kinds of callers on one port, in lines of text. The page says "h" and waits. The window of the space says
"p <address>" when the renter asks for a file: the last page that said "h" receives it, and the window learns how it went.
The page receives packets, each after its length on four bytes: "f" name and size, "d" a piece, "e" the end, "x" a failure.
"""
import asyncio
import json
import os
from pathlib import Path
from urllib.parse import unquote

PORT = 5905
PIECE = 32_768
# What may be on its way at once. The picture shares the link: with more, it would wait behind the file.
WINDOW = 6 * PIECE
ANSWER_SECONDS = 30
HIDDEN = {"logiciels"}


def saved(home: Path, most: int = 300) -> list[tuple[Path, int, float]]:
    """The renter's files, newest first: what they see in their own folder, without programs and settings."""
    found = []
    for folder, folders, names in os.walk(home):
        folders[:] = [name for name in folders if not name.startswith(".") and not (Path(folder) == home and name in HIDDEN)]
        for name in names:
            path = Path(folder, name)
            if not name.startswith(".") and path.is_file() and not path.is_symlink():
                about = path.stat()
                found.append((path, about.st_size, about.st_mtime))
    return sorted(found, key=lambda one: one[2], reverse=True)[:most]


class Page:
    def __init__(self, writer: asyncio.StreamWriter) -> None:
        self.writer, self.taken, self.stopped, self.news = writer, 0, False, asyncio.Event()

    def give(self, kind: bytes, data: bytes = b"") -> None:
        self.writer.write((len(data) + 1).to_bytes(4, "big") + kind + data)

    async def wait_until(self, sent: int) -> None:
        """Until the page has taken enough of what was sent; a page that is gone or has had enough ends the file."""
        while not self.stopped and not self.writer.is_closing() and sent - self.taken > WINDOW:
            self.news.clear()
            await asyncio.wait_for(self.news.wait(), ANSWER_SECONDS)
        if self.stopped or self.writer.is_closing():
            raise ConnectionError


class Files:
    def __init__(self, home: Path) -> None:
        self.home = home.resolve()
        self.page: Page | None = None
        self.turn = asyncio.Lock()

    async def send(self, asked: str) -> str:
        path = Path(asked).resolve()
        if not path.is_relative_to(self.home) or not path.is_file():
            return "absent"
        if self.page is None:
            return "page"
        async with self.turn:
            page = self.page
            if page is None:
                return "page"
            page.taken, page.stopped, sent = 0, False, 0
            try:
                with path.open("rb") as source:
                    size = os.fstat(source.fileno()).st_size
                    page.give(b"f", json.dumps({"name": path.name.removeprefix(".gpubnb-"), "size": size}).encode())
                    while sent < size and (piece := source.read(min(PIECE, size - sent))):
                        page.give(b"d", piece)
                        sent += len(piece)
                        await page.wait_until(sent)
                if sent != size:
                    page.give(b"x")
                    return "changed"
                page.give(b"e")
                await page.writer.drain()
                return "ok"
            except (ConnectionError, TimeoutError, OSError):
                if not page.writer.is_closing():
                    page.give(b"x")
                return "refused" if page.stopped else "cut"

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        page = None
        try:
            while line := await reader.readline():
                kind, _, value = line.strip().partition(b" ")
                if kind == b"h":
                    page = self.page = Page(writer)
                elif kind == b"a" and page and value.isdigit():
                    page.taken = int(value)
                    page.news.set()
                elif kind == b"s" and page:
                    page.stopped = True
                    page.news.set()
                elif kind == b"p":
                    writer.write((await self.send(unquote(value.decode("ascii", "ignore")))).encode() + b"\n")
                    await writer.drain()
        except (ConnectionError, ValueError):
            pass
        finally:
            writer.close()
            if page:
                page.news.set()
                if self.page is page:
                    self.page = None


async def main() -> None:
    server = await asyncio.start_server(Files(Path(os.environ["HOME"])).serve, "127.0.0.1", PORT, limit=16384)
    await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
