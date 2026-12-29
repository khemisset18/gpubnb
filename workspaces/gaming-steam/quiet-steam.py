#!/usr/bin/env python3
"""Steam's shop keeps drawing its animations behind a game: more than half a core, taken from the game.

While a game covers the whole screen, Steam's windows are reduced, which stops them. They come back when it ends.
"""
import ctypes
import time

X = ctypes.CDLL("libX11.so.6")
ID, POINTER = ctypes.c_ulong, ctypes.c_void_p
NORMAL = 1
SECONDS = 2


class Desktop:
    def __init__(self) -> None:
        X.XOpenDisplay.restype = POINTER
        X.XDefaultRootWindow.restype = X.XInternAtom.restype = ID
        opened = X.XOpenDisplay(None)
        if not opened:
            raise SystemExit("no display")
        self.display = POINTER(opened)
        self.root = X.XDefaultRootWindow(self.display)
        # A window may close between two questions; by default Xlib would end this program.
        self.ignore = ctypes.CFUNCTYPE(ctypes.c_int, POINTER, POINTER)(lambda *_: 0)
        X.XSetErrorHandler(self.ignore)

    def read(self, window: int, name: str) -> list[int] | bytes:
        kind, form, count, left, data = ID(), ctypes.c_int(), ID(), ID(), ctypes.POINTER(ctypes.c_ubyte)()
        X.XGetWindowProperty(self.display, ID(window), ID(X.XInternAtom(self.display, name.encode(), 0)), ctypes.c_long(0),
                             ctypes.c_long(1024), 0, ID(0), *map(ctypes.byref, (kind, form, count, left, data)))
        if not data:
            return []
        value = (bytes(data[:count.value]) if form.value == 8
                 else list(ctypes.cast(data, ctypes.POINTER(ID))[:count.value]) if form.value == 32 else [])
        X.XFree(data)
        return value

    def size(self, window: int) -> tuple[int, int]:
        root, x, y, width, height, border, depth = ID(), *(ctypes.c_int() for _ in range(2)), *(ctypes.c_uint() for _ in range(4))
        X.XGetGeometry(self.display, ID(window), *map(ctypes.byref, (root, x, y, width, height, border, depth)))
        return width.value, height.value

    def steam(self, window: int) -> bool:
        return b"steamwebhelper" in bytes(self.read(window, "WM_CLASS"))

    def game_in_front(self) -> bool:
        front = next(iter(self.read(self.root, "_NET_ACTIVE_WINDOW")), 0)
        if not front or self.steam(front):
            return False
        wide, high = self.size(self.root)
        width, height = self.size(front)
        return wide > 0 and width >= wide and height >= high

    def shown_steam(self) -> list[int]:
        return [w for w in self.read(self.root, "_NET_CLIENT_LIST")
                if self.steam(w) and list(self.read(w, "WM_STATE"))[:1] == [NORMAL]]

    def reduce(self, window: int) -> None:
        X.XIconifyWindow(self.display, ID(window), 0)
        X.XSync(self.display, 0)

    def restore(self, window: int) -> None:
        X.XMapWindow(self.display, ID(window))
        X.XSync(self.display, 0)

    def exists(self, window: int) -> bool:
        return window in self.read(self.root, "_NET_CLIENT_LIST")


def step(desktop: Desktop, reduced: set[int], game: int) -> int:
    """One look at the desktop. Returns the game's window, which stays the reason until it is gone."""
    if desktop.game_in_front():
        game = next(iter(desktop.read(desktop.root, "_NET_ACTIVE_WINDOW")), 0)
        for window in desktop.shown_steam():
            desktop.reduce(window)
            reduced.add(window)
    elif reduced and not desktop.exists(game):
        for window in reduced:
            if desktop.exists(window):
                desktop.restore(window)
        reduced.clear()
        game = 0
    return game


def main() -> None:
    desktop, reduced, game = Desktop(), set(), 0
    while True:
        game = step(desktop, reduced, game)
        time.sleep(SECONDS)


if __name__ == "__main__":
    main()
