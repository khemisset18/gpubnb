#!/usr/bin/env python3
"""Sound out, game mouse and settings in, for the page of the Gaming space (local ports only)."""
import asyncio
import ctypes
import os

RATE, CHANNELS, FRAME = 48000, 2, 960  # 20 ms
FRAME_BYTES = FRAME * CHANNELS * 2
RECORD = ("parec", "--device=jeu.monitor", "--format=s16le", f"--rate={RATE}", f"--channels={CHANNELS}", "--latency-msec=20")
LOW_DELAY, SET_BITRATE, BITRATE = 2051, 4002, 96000
SILENCE, SILENT_FRAMES = bytes(FRAME_BYTES), 25  # after half a second without any sound, send nothing
MAX_WAITING = 16384  # on a slow link, skip sound rather than fall behind the picture
MAX_STEP = 400
SCREENS = {b"720": "1280x720", b"1080": "1920x1080"}
BUTTONS = (1, 2, 3, 4, 5, 8, 9)  # 4 and 5 are the wheel, 8 and 9 the side buttons
NAME = {"bureau": "Espace Bureau", "creation": "Espace Création", "video": "Espace Vidéo", "audio": "Espace Audio"}.get(os.environ.get("GPUBNB_SPACE", ""), "Espace Gaming")


class Sound:
    """One recorder, always open: a new one stays silent for up to two seconds.

    Listeners receive Opus packets, each after its length on two bytes.
    """

    def __init__(self) -> None:
        self.listeners: set[asyncio.StreamWriter] = set()
        self.opus, error = ctypes.CDLL("libopus.so.0"), ctypes.c_int()
        self.opus.opus_encoder_create.restype = ctypes.c_void_p
        self.encoder = ctypes.c_void_p(self.opus.opus_encoder_create(RATE, CHANNELS, LOW_DELAY, ctypes.byref(error)))
        if error.value:
            raise RuntimeError(f"opus {error.value}")
        self.opus.opus_encoder_ctl(self.encoder, SET_BITRATE, ctypes.c_int(BITRATE))
        self.packet = ctypes.create_string_buffer(1500)

    async def listen(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.listeners.add(writer)
        try:
            while await reader.read(64):
                pass
        except ConnectionError:
            pass
        finally:
            self.listeners.discard(writer)
            writer.close()

    async def record(self) -> None:
        recorder = await asyncio.create_subprocess_exec(*RECORD, stdout=asyncio.subprocess.PIPE)
        silent = 0
        while True:
            samples = await recorder.stdout.readexactly(FRAME_BYTES)
            silent = silent + 1 if samples == SILENCE else 0
            if not self.listeners or silent > SILENT_FRAMES:
                continue
            size = self.opus.opus_encode(self.encoder, samples, FRAME, self.packet, len(self.packet))
            if size <= 0:
                continue
            message = size.to_bytes(2, "big") + self.packet.raw[:size]
            for listener in self.listeners:
                if not listener.is_closing() and listener.transport.get_write_buffer_size() < MAX_WAITING:
                    listener.write(message)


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
        elif parts[0] == b"b" and first in BUTTONS:
            self.xtst.XTestFakeButtonEvent(self.display, first, 1 if second else 0, 0)
        self.x11.XFlush(self.display)


async def main() -> None:
    device, speaker = Mouse(), Sound()

    async def mouse(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while line := await reader.readline():
                kind, _, value = line.strip().partition(b" ")
                if kind == b"p" and value.isdigit():
                    writer.write(b"p " + value[:12] + b"\n")  # the page measures the round trip
                    continue
                if kind == b"n":
                    writer.write(f"n {NAME}\n".encode())
                    continue
                if kind == b"r" and value in SCREENS:
                    await (await asyncio.create_subprocess_exec("xrandr", "--size", SCREENS[value])).wait()
                    continue
                try:
                    device.apply(line)
                except ValueError:
                    continue
        except (ConnectionError, ValueError):
            pass
        finally:
            for button in (1, 2, 3, 8, 9):
                device.apply(b"b %d 0" % button)
            writer.close()

    servers = [await asyncio.start_server(speaker.listen, "127.0.0.1", 5902),
               await asyncio.start_server(mouse, "127.0.0.1", 5903, limit=1024)]
    await asyncio.gather(speaker.record(), *(server.serve_forever() for server in servers))


asyncio.run(main())
