#!/usr/bin/env python3
"""Sound out and game mouse in, for the page of the Gaming space (local ports only)."""
import asyncio
import ctypes
import os

SOUND = ("parec --device=jeu.monitor --format=s16le --rate=48000 --channels=2 --latency-msec=30"
         " | opusenc --quiet --raw --raw-rate 48000 --raw-chan 2 --bitrate 96 --framesize 20 --max-delay 20 - -")
MAX_STEP = 400


async def sound(_: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    process = await asyncio.create_subprocess_shell(SOUND, stdout=asyncio.subprocess.PIPE, start_new_session=True)
    try:
        while data := await process.stdout.read(4096):
            writer.write(data)
            await writer.drain()
    except ConnectionError:
        pass
    finally:
        try:
            os.killpg(process.pid, 15)
        except ProcessLookupError:
            pass
        writer.close()


class Mouse:
    """Relative movement, which games need to turn the view; the desktop itself uses noVNC."""

    def __init__(self) -> None:
        self.x11, self.xtst = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libXtst.so.6")
        self.x11.XOpenDisplay.restype = ctypes.c_void_p
        self.display = ctypes.c_void_p(self.x11.XOpenDisplay(None))
        if not self.display:
            raise RuntimeError("no display")

    def apply(self, line: bytes) -> None:
        parts = line.split()
        if len(parts) != 3 or len(line) > 32:
            return
        first, second = int(parts[1]), int(parts[2])
        if parts[0] == b"m":
            step = [max(-MAX_STEP, min(MAX_STEP, value)) for value in (first, second)]
            self.xtst.XTestFakeRelativeMotionEvent(self.display, *step, 0)
        elif parts[0] == b"b" and 1 <= first <= 5:
            self.xtst.XTestFakeButtonEvent(self.display, first, 1 if second else 0, 0)
        self.x11.XFlush(self.display)


async def main() -> None:
    device = Mouse()

    async def mouse(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while line := await reader.readline():
                try:
                    device.apply(line)
                except ValueError:
                    continue
        except (ConnectionError, ValueError):
            pass
        finally:
            for button in range(1, 4):
                device.apply(b"b %d 0" % button)
            writer.close()

    servers = [await asyncio.start_server(sound, "127.0.0.1", 5902),
               await asyncio.start_server(mouse, "127.0.0.1", 5903, limit=1024)]
    await asyncio.gather(*(server.serve_forever() for server in servers))


asyncio.run(main())
