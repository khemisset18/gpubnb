#!/usr/bin/env python3
"""The picture of the Gaming space as VP8 video, a royalty-free format (local port only).

Out: four bytes of length, one byte (1 = complete picture), four bytes of picture number, VP8 data.
In:  "a NUMBER" the page has shown this picture, "b KBIT" the wanted flow, 0 to follow the link.
"""
import asyncio
import ctypes
import os
import time

import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstApp", "1.0")
from gi.repository import Gst, GstApp  # noqa: E402,F401  GstApp adds try_pull_sample

from gpubnb_flow import START, Flow, Still  # noqa: E402

FPS = int(os.environ.get("GPUBNB_FPS", "60"))
CALM_FPS, SMOOTH_KBIT = 30, 2500  # a narrow link shows fewer, cleaner pictures
MIN_KBIT, MAX_KBIT = 300, 15000
MAX_WAITING = 24  # pictures sent but not shown yet: beyond, older screens are skipped, never queued

YUV = ctypes.CDLL("libyuv.so.0")


class Viewer:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader, self.writer = reader, writer
        self.sent = self.shown = 0
        self.free = asyncio.Event()
        self.flow, self.automatic, self.kbit = Flow(), True, START
        self.sent_at: dict[int, float] = {}
        # Only the newest screen is kept, so a slow link loses pictures, not time.
        self.pipeline = Gst.parse_launch(
            f"ximagesrc use-damage=false show-pointer=true ! video/x-raw,format=BGRx,framerate={FPS}/1 "
            f"! videorate name=pace drop-only=true max-rate={CALM_FPS} ! appsink name=screen async=false sync=false max-buffers=1 drop=true "
            f"appsrc name=plain is-live=true format=time ! vp8enc name=coder deadline=1 cpu-used=16 threads=2 end-usage=cbr "
            f"target-bitrate={START * 1000} lag-in-frames=0 keyframe-max-dist=900 min-quantizer=4 max-quantizer=60 "
            "buffer-size=400 buffer-initial-size=200 buffer-optimal-size=300 static-threshold=100 "
            "! appsink name=out async=false sync=false max-buffers=1 drop=false")
        self.coder, self.out = self.pipeline.get_by_name("coder"), self.pipeline.get_by_name("out")
        self.pace, self.screen = self.pipeline.get_by_name("pace"), self.pipeline.get_by_name("screen")
        self.plain, self.last, self.still, self.size = self.pipeline.get_by_name("plain"), b"", Still(), None

    def set_flow(self, kbit: int) -> None:
        kbit = max(MIN_KBIT, min(MAX_KBIT, kbit))
        if kbit != self.kbit:
            self.kbit = kbit
            self.coder.set_property("target-bitrate", kbit * 1000)
            self.pace.set_property("max-rate", FPS if kbit >= SMOOTH_KBIT else min(FPS, CALM_FPS))

    async def listen(self) -> None:
        while line := await self.reader.readline():
            kind, _, value = line.strip().partition(b" ")
            if not value.isdigit() or len(value) > 10:
                continue
            if kind == b"a":
                self.shown = max(self.shown, min(int(value), self.sent))
                now, sent_at = time.monotonic(), self.sent_at.pop(int(value), None)
                if sent_at is not None:
                    kbit = self.flow.shown(now - sent_at, now)
                    if self.automatic:
                        self.set_flow(kbit)
                for old in [number for number in self.sent_at if number < self.shown]:
                    del self.sent_at[old]
                self.free.set()
            elif kind == b"b":
                self.automatic = int(value) == 0
                self.set_flow(int(value) or self.flow.kbit)

    def next_picture(self) -> Gst.Buffer | None:
        """Waits for a screen worth sending. libyuv changes its colours six times faster than GStreamer."""
        sample = self.screen.try_pull_sample(Gst.SECOND)
        if sample is None:
            return None
        source = sample.get_buffer()
        screen = source.extract_dup(0, source.get_size())
        if not self.still.send(screen != self.last, time.monotonic()):
            return None
        self.last = screen
        shape = sample.get_caps().get_structure(0)
        width, height = shape.get_value("width"), shape.get_value("height")
        if self.size != (width, height):
            self.size = width, height
            self.plain.set_property("caps", Gst.Caps.from_string(
                f"video/x-raw,format=I420,width={width},height={height},framerate={FPS}/1,colorimetry=bt601"))
        wide = (width + 3) & ~3  # GStreamer keeps lines on four bytes
        half, luma = ((width + 1) // 2 + 3) & ~3, wide * ((height + 1) & ~1)
        chroma = half * ((height + 1) // 2)
        plain = ctypes.create_string_buffer(luma + 2 * chroma)
        start = ctypes.addressof(plain)
        if YUV.ARGBToI420(screen, width * 4, ctypes.c_void_p(start), wide, ctypes.c_void_p(start + luma), half,
                             ctypes.c_void_p(start + luma + chroma), half, width, height):
            raise RuntimeError("picture_colours")
        picture = Gst.Buffer.new_wrapped(plain.raw)
        picture.pts, picture.duration = source.pts, Gst.SECOND // FPS
        self.plain.emit("push-buffer", picture)
        coded = self.out.try_pull_sample(Gst.SECOND)
        return coded and coded.get_buffer()

    async def send(self) -> None:
        self.pipeline.set_state(Gst.State.PLAYING)
        while True:
            while self.sent - self.shown >= MAX_WAITING:
                self.free.clear()
                await self.free.wait()
            data = await asyncio.to_thread(self.next_picture)
            if data is None:
                if self.screen.is_eos() or self.pipeline.get_state(0)[1] != Gst.State.PLAYING:
                    raise RuntimeError("picture_stopped")
                continue
            whole = not data.has_flags(Gst.BufferFlags.DELTA_UNIT)
            body = data.extract_dup(0, data.get_size())
            self.sent += 1
            self.sent_at[self.sent] = time.monotonic()
            self.writer.write((len(body) + 5).to_bytes(4, "big") + bytes([whole]) + self.sent.to_bytes(4, "big") + body)
            await self.writer.drain()


async def view(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    viewer = Viewer(reader, writer)
    tasks = [asyncio.create_task(viewer.listen()), asyncio.create_task(viewer.send())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        for end in await asyncio.gather(*tasks, return_exceptions=True):
            if isinstance(end, Exception) and not isinstance(end, ConnectionError):
                print(f"gpubnb-picture: {end!r}", flush=True)  # else the page reconnects without anyone knowing why
        viewer.pipeline.set_state(Gst.State.NULL)
        writer.close()


async def main() -> None:
    Gst.init(None)
    async with await asyncio.start_server(view, "127.0.0.1", 5904, limit=1024) as server:
        await server.serve_forever()


asyncio.run(main())
