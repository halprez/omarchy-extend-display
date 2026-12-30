"""The two Hyprlands, with what the unit fakes leave out: reloads and a dark screen."""

from dataclasses import replace

from extend_display import hypr

from ..unit.borrower_case import Desktop
from ..unit.lender_case import TALL, WIDE, Desk, monitor


class Died(BaseException):
    """The process stops here, as under SIGKILL: no `except Exception` sees it."""


class BorrowerDesktop(Desktop):
    def __init__(self):
        super().__init__()
        self.stranded = []  # windows still on an output when it was removed
        self.interrupt = {}  # method -> call made once, just before it runs
        self.pending = {}  # own output -> position asked for while the screen was off

    def _check(self, method):
        if hook := self.interrupt.pop(method, None):
            hook()
        super()._check(method)

    def place(self, name, *, position, **rule):
        if self.screen_off and not name.startswith("EXTD-"):
            self.pending[name] = position
        return super().place(name, position=position, **rule)

    def wake(self):
        """The screen lights up and Hyprland applies what it was asked meanwhile."""
        self.screen_off = False
        self.screens = [
            replace(m, position=self.pending.pop(m.name, m.position)) for m in self.screens
        ]

    def remove_output(self, name):
        self.stranded += [w.address for w in self.clients if self.on(w.address) == name]
        super().remove_output(name)

    def reload(self):
        """What `hyprctl reload` forgets: every position and size set by rules."""
        self.screens = [
            replace(m, position=(5000, 0), resolution=(1920, 1080), scale=1.0, transform=0)
            if m.name.startswith("EXTD-")
            else replace(m, position=(0, 0))
            for m in self.screens
        ]

    def virtual(self):
        """{output: (resolution, position)} of the virtual displays."""
        return {
            m.name: (m.resolution, m.position)
            for m in self.screens
            if m.name.startswith("EXTD-")
        }


class LenderDesktop(Desk):
    """A wide monitor and, to its right, one mounted upright."""

    def __init__(self, *, wide=WIDE, tall_transform=1):
        super().__init__()
        self.screens = [monitor(wide), monitor(TALL, "DP-2", 1920, tall_transform, 2)]
        self.screen_off = False
        self.alive = lambda pid: True

    def place(self, name, **rule):
        super().place(name, **rule)
        if self.screen_off:
            raise hypr.Mismatch(("position",), None)

    def windows(self):
        return tuple(w for w in self.clients if self.alive(w.pid))

    def reload(self, transforms):
        """Each monitor is back at the transform of the configuration."""
        self.screens = [replace(m, transform=t) for m, t in zip(self.screens, transforms)]

    def transforms(self):
        return [m.transform for m in self.screens]
