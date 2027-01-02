#!/usr/bin/env python3
"""The picture of the Gaming space as VP9 or VP8 video, two royalty-free formats (local port only).

Out: four bytes of length, one byte (1 = complete picture, +2 = VP9), four bytes of picture number, video data.
In:  "a NUMBER" the page has shown this picture, "b KBIT" the most to send, 0 for the usual limit,
     "c 9" the page reads VP9: a sharper picture than VP8 with a third less data, for a little more processor.
"""
import asyncio
import contextlib
import ctypes
import os
import time

import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstApp", "1.0")
from gi.repository import Gst, GstApp  # noqa: E402,F401  GstApp adds try_pull_sample

from gpubnb_flow import START, Effort, Flow, Still  # noqa: E402

# Looking 90 times a second loses fewer pictures between two looks than 60. The coder shares its flow for 60.
FPS, CODED_FPS = int(os.environ.get("GPUBNB_FPS", "90")), 60
CALM_FPS, SMOOTH_KBIT = 30, 2000  # a narrow link shows fewer, cleaner pictures
MIN_KBIT, MAX_KBIT = 300, 15000
MAX_WAITING = 24  # pictures sent but not shown yet: beyond, older screens are skipped, never queued

YUV, C, GST = ctypes.CDLL("libyuv.so.0"), ctypes.CDLL("libc.so.6"), ctypes.CDLL("libgstreamer-1.0.so.0")


class Map(ctypes.Structure):
    """GstMapInfo. Pictures are read where they are: copying them in Python cost 10 of 60 pictures a second."""
    _fields_ = [("memory", ctypes.c_void_p), ("flags", ctypes.c_int), ("data", ctypes.c_void_p), ("size", ctypes.c_size_t),
                ("maxsize", ctypes.c_size_t), ("user_data", ctypes.c_void_p * 4), ("reserved", ctypes.c_void_p * 4)]


@contextlib.contextmanager
def opened(buffer: Gst.Buffer, flags: Gst.MapFlags):
    where, info = ctypes.c_void_p(hash(buffer)), Map()  # the hash of a GStreamer object is its address
    if not GST.gst_buffer_map(where, ctypes.byref(info), int(flags)):
        raise RuntimeError("picture_memory")
    try:
        yield info
    finally:
        GST.gst_buffer_unmap(where, ctypes.byref(info))


COMMON = "end-usage=cbr lag-in-frames=0 keyframe-max-dist=900 deadline=1 static-threshold=100 buffer-size=400 buffer-initial-size=200 buffer-optimal-size=300"
CODERS = {8: "vp8enc cpu-used=16 threads=2 min-quantizer=4 max-quantizer=60",
          9: "vp9enc cpu-used=9 threads=4 tile-columns=2 min-quantizer=2 max-quantizer=56"}


class Coder:
    """Its first picture is always complete, so one can take over from another at any time."""

    def __init__(self, kind: int, kbit: int) -> None:
        self.kind, self.size = kind, None
        self.pipeline = Gst.parse_launch(f"appsrc name=plain is-live=true format=time ! {CODERS[kind]} name=coder {COMMON} "
                                         f"target-bitrate={kbit * 1000} ! appsink name=out async=false sync=false max-buffers=1 drop=false")
        self.plain, self.coder, self.out = (self.pipeline.get_by_name(name) for name in ("plain", "coder", "out"))
        self.pipeline.set_state(Gst.State.PLAYING)

    def set_flow(self, kbit: int) -> None:
        self.coder.set_property("target-bitrate", kbit * 1000)

    def code(self, picture: Gst.Buffer, size: tuple[int, int]) -> Gst.Buffer | None:
        if self.size != size:
            self.size = size
            self.plain.set_property("caps", Gst.Caps.from_string(
                f"video/x-raw,format=I420,width={size[0]},height={size[1]},framerate={CODED_FPS}/1,colorimetry=bt601"))
        self.plain.emit("push-buffer", picture)
        coded = self.out.try_pull_sample(Gst.SECOND)
        return coded and coded.get_buffer()

    def end(self) -> None:
        self.pipeline.set_state(Gst.State.NULL)


class Viewer:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader, self.writer = reader, writer
        self.sent = self.shown = 0
        self.free = asyncio.Event()
        self.most = MAX_KBIT  # the page asks for less when the picture passes through the site
        self.flow, self.kbit = Flow(), START
        self.sent_at: dict[int, float] = {}
        # Only the newest screen is kept, so a slow link loses pictures, not time.
        self.pipeline = Gst.parse_launch(
            f"ximagesrc use-damage=false show-pointer=true ! video/x-raw,format=BGRx,framerate={FPS}/1 "
            f"! videorate name=pace drop-only=true max-rate={CALM_FPS} ! appsink name=screen async=false sync=false max-buffers=1 drop=true")
        self.pace, self.screen = self.pipeline.get_by_name("pace"), self.pipeline.get_by_name("screen")
        self.last, self.still, self.size = None, Still(), None
        self.coder, self.reads_vp9, self.effort = None, False, Effort()

    def set_flow(self, kbit: int) -> None:
        kbit = max(MIN_KBIT, min(self.most, kbit))
        if kbit != self.kbit:
            self.kbit = kbit
            if self.coder:
                self.coder.set_flow(kbit)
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
                    self.set_flow(self.flow.shown(now - sent_at, now))
                for old in [number for number in self.sent_at if number < self.shown]:
                    del self.sent_at[old]
                self.free.set()
            elif kind == b"b":
                self.set_flow(self.flow.choose(min(MAX_KBIT, int(value))))
            elif kind == b"l":
                self.most = max(MIN_KBIT, min(MAX_KBIT, int(value)))
                self.set_flow(self.kbit)
            elif kind == b"c":
                self.reads_vp9 = value == b"9"

    def next_picture(self) -> tuple[Gst.Buffer, int] | None:
        """Waits for a screen worth sending. libyuv changes its colours six times faster than GStreamer."""
        sample = self.screen.try_pull_sample(Gst.SECOND)
        if sample is None:
            return None
        source = sample.get_buffer()
        shape = sample.get_caps().get_structure(0)
        width, height = shape.get_value("width"), shape.get_value("height")
        with opened(source, Gst.MapFlags.READ) as screen:
            changed = self.last is None or self.size != (width, height)
            if not changed:
                with opened(self.last, Gst.MapFlags.READ) as last:
                    changed = C.memcmp(ctypes.c_void_p(screen.data), ctypes.c_void_p(last.data), ctypes.c_size_t(screen.size)) != 0
            if not self.still.send(changed, time.monotonic()):
                return None
            self.last, self.size = source, (width, height)
            wide = (width + 3) & ~3  # GStreamer keeps lines on four bytes
            half, luma = ((width + 1) // 2 + 3) & ~3, wide * ((height + 1) & ~1)
            chroma = half * ((height + 1) // 2)
            picture = Gst.Buffer.new_allocate(None, luma + 2 * chroma, None)
            with opened(picture, Gst.MapFlags.WRITE) as plain:
                if YUV.ARGBToI420(ctypes.c_void_p(screen.data), width * 4, ctypes.c_void_p(plain.data), wide,
                                  ctypes.c_void_p(plain.data + luma), half, ctypes.c_void_p(plain.data + luma + chroma), half, width, height):
                    raise RuntimeError("picture_colours")
        picture.pts, picture.duration = source.pts, Gst.SECOND // CODED_FPS
        kind = 9 if self.reads_vp9 and not self.effort.too_much else 8
        if self.coder is None or self.coder.kind != kind:
            if self.coder:
                self.coder.end()
            self.coder = Coder(kind, self.kbit)
        started = time.monotonic()
        coded = self.coder.code(picture, self.size)
        if kind == 9:
            self.effort.took(time.monotonic() - started, started)
        return coded and (coded, kind)

    async def send(self) -> None:
        self.pipeline.set_state(Gst.State.PLAYING)
        spoke = time.monotonic()
        while True:
            while self.sent - self.shown >= MAX_WAITING:
                self.free.clear()
                await self.free.wait()
            while self.sent_at and self.flow.crowded(time.monotonic() - next(iter(self.sent_at.values()))):
                self.free.clear()
                try:
                    await asyncio.wait_for(self.free.wait(), 1)
                except TimeoutError:
                    break  # the page may never have shown it: go on as before
            ready = await asyncio.to_thread(self.next_picture)
            if ready is None:
                if self.screen.is_eos() or self.pipeline.get_state(0)[1] != Gst.State.PLAYING:
                    raise RuntimeError("picture_stopped")
                if time.monotonic() - spoke > 1:  # an empty packet: the screen is still, the picture is not frozen
                    spoke = time.monotonic()
                    self.writer.write(bytes(4))
                continue
            data, kind = ready
            whole = (not data.has_flags(Gst.BufferFlags.DELTA_UNIT)) + 2 * (kind == 9)
            body = data.extract_dup(0, data.get_size())
            self.sent += 1
            self.sent_at[self.sent] = spoke = time.monotonic()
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
        if viewer.coder:
            viewer.coder.end()
        writer.close()


async def main() -> None:
    Gst.init(None)
    async with await asyncio.start_server(view, "127.0.0.1", 5904, limit=1024) as server:
        await server.serve_forever()


asyncio.run(main())
