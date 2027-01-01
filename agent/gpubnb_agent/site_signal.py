"""What the site says on its permanent connection, so that this computer does not have to keep asking.

Without that connection, or with an older site, everything goes back to asking regularly.
"""
from __future__ import annotations

import threading


class SiteSignal:
    def __init__(self) -> None:
        self.linked = False  # the site has promised to call
        self.active = False  # a rental exists for this computer
        self.freed = threading.Event()  # a rental has just ended: report at once, the card can be rented again
        self.rentals, self.requests, self.compute = threading.Event(), threading.Event(), threading.Event()

    def called(self, active: bool) -> None:
        if self.active and not active:
            self.freed.set()
        self.linked, self.active = True, active
        for one in (self.rentals, self.requests, self.compute):
            one.set()

    def lost(self) -> None:
        self.linked = False
        for one in (self.rentals, self.requests, self.compute):
            one.set()


SITE = SiteSignal()
QUIET_SECONDS = 60.0
