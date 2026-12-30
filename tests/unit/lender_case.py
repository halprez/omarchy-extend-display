"""An imaginary lending computer, shared by the tests of its side."""

import tempfile
import unittest
from dataclasses import replace

from extend_display import hypr, protocol
from extend_display.lender import Lender
from extend_display.state import Store

WIDE = "Example Wide 1"
TALL = "Example Tall 2"
WIDE_ID, TALL_ID = protocol.opaque_id(WIDE), protocol.opaque_id(TALL)
SESSION = "a" * 32
KEY, OTHER = "1" * 16, "2" * 16


def monitor(description=WIDE, name="DP-1", x=0, transform=0, ident=1):
    return hypr.Monitor(
        id=ident,
        name=name,
        description=description,
        resolution=(1920, 1080),
        refresh=60.0,
        position=(x, 0),
        scale=1.0,
        transform=transform,
        modes=((1920, 1080, 60.0), (1920, 1080, 60.0), (1600, 900, 60.0)),
        workspace=ident,
        focused=False,
    )


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


class Desk:
    """Monitors and windows of an imaginary Hyprland."""

    def __init__(self):
        self.screens = [monitor(), monitor(TALL, "DP-2", 1920, 1, 2)]
        self.clients = []

    def monitors(self):
        return tuple(self.screens)

    def monitor_described(self, description):
        return next((m for m in self.screens if m.description == description), None)

    def place(self, name, *, transform, **rule):
        self.screens = [
            replace(m, transform=transform) if m.name == name else m for m in self.screens
        ]

    def windows(self):
        return tuple(self.clients)

    def move_window(self, address, *, monitor):
        ident = next(m.id for m in self.screens if m.name == monitor)
        self._change(address, monitor=ident)

    def fullscreen(self, address):
        self._change(address, fullscreen=True)

    def _change(self, address, **changes):
        self.clients = [
            replace(w, **changes) if w.address == address else w for w in self.clients
        ]


class Process:
    def __init__(self, argv, pid):
        self.argv, self.pid = argv, pid
        self.returncode = None

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = -15

    def wait(self, timeout=None):
        return self.returncode


class Done:
    def __init__(self, call):
        self.done, self.result = True, call()


class Case(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(directory.name)
        self.clock = Clock()
        self.desk = Desk()
        self.lender = Lender(
            self.store, connect=lambda: ({}, self.desk), clock=self.clock
        )

    def lend(self, *ids):
        for ident in ids:
            self.lender.lend(ident, "lent", "yes")
