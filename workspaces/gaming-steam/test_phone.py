"""The phone's messages between the page and the Android tools of the space."""
import asyncio
import tempfile
import unittest
from pathlib import Path

import gpubnb_phone as phone


class PhoneTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cable = phone.Cable(Path(folder.name))
        self.page_server = await asyncio.start_server(self.cable.from_page, "127.0.0.1", 0)
        self.tool_server = await asyncio.start_server(self.cable.from_program, "127.0.0.1", 0)
        self.addCleanup(self.page_server.close)
        self.addCleanup(self.tool_server.close)

    async def open(self, server: asyncio.Server):
        return await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])

    async def packet(self, reader: asyncio.StreamReader) -> tuple[bytes, bytes]:
        size = int.from_bytes(await asyncio.wait_for(reader.readexactly(4), 5), "big")
        data = await reader.readexactly(size)
        return data[:1], data[1:]

    async def test_bytes_pass_both_ways_and_each_conversation_is_announced(self) -> None:
        page, to_space = await self.open(self.page_server)
        to_space.write(b"h\n")
        assert (await self.packet(page))[0] == b"w"  # Android Studio has not put its tools there yet
        for turn in (b"un", b"deux"):
            tool, to_phone = await self.open(self.tool_server)
            to_phone.write(turn)
            assert await self.packet(page) == (b"n", b"")
            assert await self.packet(page) == (b"d", turn)
            to_space.write(turn * 2)
            assert await asyncio.wait_for(tool.readexactly(len(turn) * 2), 5) == turn * 2
            to_phone.close()
            await asyncio.sleep(0.1)

    async def test_without_a_page_nobody_reaches_a_phone_and_a_closed_page_ends_everything(self) -> None:
        tool, _ = await self.open(self.tool_server)
        assert await asyncio.wait_for(tool.read(), 5) == b""
        page, to_space = await self.open(self.page_server)
        to_space.write(b"h\n")
        await self.packet(page)
        tool, _ = await self.open(self.tool_server)
        await self.packet(page)
        to_space.close()
        assert await asyncio.wait_for(tool.read(), 5) == b""
        assert self.cable.page is None and self.cable.program is None

    async def test_a_stranger_to_the_page_is_refused(self) -> None:
        page, to_space = await self.open(self.page_server)
        to_space.write(b"GET / HTTP/1.1\n")
        assert await asyncio.wait_for(page.read(), 5) == b""
        assert self.cable.page is None


if __name__ == "__main__":
    unittest.main()
