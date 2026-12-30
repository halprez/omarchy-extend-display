"""An imaginary borrowing computer, shared by the tests of its side."""

from dataclasses import replace

from extend_display import hypr
from extend_display.desktop import Failed

from .lender_case import TALL_ID, WIDE_ID, monitor

OWN = "Example Laptop Panel"


def offered(ident=WIDE_ID, name="Wide", rotation=0, allow_changes=True, holder=None):
    entry = {
        "monitor": ident,
        "name": name,
        "settings": {"resolution": [1920, 1080], "rotation": rotation, "scale": 1, "fps": 60},
        "allow_changes": allow_changes,
        "modes": [[1920, 1080, 60.0], [1600, 900, 60.0], [1920, 1080, 74.97]],
    }
    return entry | ({"holder": holder} if holder else {})


def offer(*monitors, **extra):
    monitors = monitors or (offered(), offered(TALL_ID, "Tall"))
    return {"name": "desk", "monitors": list(monitors), **extra}


class Desktop:
    """Monitors and windows of the borrower's Hyprland."""

    def __init__(self):
        self.screens = [replace(monitor(OWN, "eDP-1"), focused=True)]
        self.clients = []
        self.log = []
        self.screen_off = False
        self.broken = set()  # methods that fail

    def _check(self, method):
        if method in self.broken:
            raise Failed(f"{method} failed")

    def monitors(self):
        self._check("monitors")
        return tuple(self.screens)

    def windows(self):
        return tuple(self.clients)

    def create_output(self, name):
        self._check("create_output")
        ident = max(m.id for m in self.screens) + 1
        self.screens.append(monitor(name, name, 5000, ident=ident))
        self.log.append(("create", name))

    def remove_output(self, name):
        self._check("remove_output")
        self.screens = [m for m in self.screens if m.name != name]
        self.log.append(("remove", name))

    def place(self, name, *, resolution, refresh, position, scale, transform=0, tolerate=()):
        self._check("place")
        self.log.append(("place", name, position))
        stale = self.screen_off and not name.startswith("EXTD-")
        if stale and "position" not in tolerate:
            raise hypr.Mismatch(("position",), None)
        current = next(m for m in self.screens if m.name == name)
        applied = replace(
            current,
            resolution=resolution,
            refresh=refresh,
            position=current.position if stale else position,
            scale=scale,
            transform=transform,
        )
        self.screens = [applied if m.name == name else m for m in self.screens]
        return applied

    def move_window(self, address, *, monitor):
        self._check("move_window")
        ident = next(m.id for m in self.screens if m.name == monitor)
        self.log.append(("move", address, monitor))
        self.clients = [
            replace(w, monitor=ident) if w.address == address else w for w in self.clients
        ]

    def open(self, address, output, workspace=1):
        ident = next(m.id for m in self.screens if m.name == output)
        self.clients.append(hypr.Window(address, 1, "editor", ident, workspace, False))

    def on(self, address):
        ident = next(w.monitor for w in self.clients if w.address == address)
        return next((m.name for m in self.screens if m.id == ident), None)

    def positions(self):
        return {m.name: m.position for m in self.screens}
