"""Hyprland 0.57: monitors, windows and events of one instance.

Dispatchers are Lua. Only checked numbers and names enter a Lua string.
"""

import json
import math
import re
import socket
import time
from dataclasses import dataclass

from .desktop import Failed, run

_OUTPUT = re.compile(r"[A-Za-z][A-Za-z0-9-]{0,31}")
_ADDRESS = re.compile(r"0x[0-9a-f]{1,16}")
_MODE = re.compile(r"(\d+)x(\d+)@([\d.]+)Hz")

_READBACKS = 10
_READBACK_PAUSE = 0.2


@dataclass(frozen=True)
class Monitor:
    id: int
    name: str  # connector: changes when the cable moves
    description: str  # identifies the physical monitor
    resolution: tuple  # pixels of the mode, unrotated
    refresh: float
    position: tuple
    scale: float
    transform: int  # 0-3 rotations, 4-7 the same ones flipped
    modes: tuple  # ((width, height, refresh), ...)
    workspace: int
    focused: bool

    @property
    def rotation(self):
        return self.transform % 4 * 90


@dataclass(frozen=True)
class Window:
    address: str
    pid: int
    title: str
    monitor: int  # Monitor.id
    workspace: int | None  # None in a special one, such as minimized
    fullscreen: bool


class Mismatch(Failed):
    """Hyprland accepted a monitor rule and applied something else."""

    def __init__(self, fields, actual):
        super().__init__(f"monitor differs from the request: {', '.join(fields)}")
        self.fields = fields
        self.actual = actual


class Hyprland:
    def __init__(self, env, *, run=run, sleep=time.sleep):
        self._env = env
        self._run = run
        self._sleep = sleep

    def monitors(self):
        return tuple(map(_monitor, self._query("monitors")))

    def monitor_described(self, description):
        """The one monitor with this description; None if there is none or several."""
        found = [m for m in self.monitors() if m.description == description]
        return found[0] if len(found) == 1 else None

    def windows(self):
        return tuple(map(_window, self._query("clients")))

    def create_output(self, name):
        self._command("output", "create", "headless", _name(name))

    def remove_output(self, name):
        self._command("output", "remove", _name(name))

    def place(self, name, *, resolution, refresh, position, scale, transform=0, tolerate=()):
        """Apply a monitor rule and return the monitor as Hyprland reports it.

        Fields in `tolerate` may still differ afterwards: with the screen off
        Hyprland reports the old position until it wakes.
        """
        width, height = (_integer(value, 1, 16384) for value in resolution)
        x, y = (_integer(value, -100_000, 100_000) for value in position)
        refresh = _number(refresh, 1, 1000)
        scale = _number(scale, 0.25, 4)
        transform = _integer(transform, 0, 7)
        self._eval(
            f'hl.monitor({{ output = "{_name(name)}", '
            f'mode = "{width}x{height}@{refresh:.6g}", position = "{x}x{y}", '
            f"scale = {scale:.6g}, transform = {transform} }})"
        )
        wanted = {
            "resolution": lambda m: m.resolution == (width, height),
            "refresh": lambda m: abs(m.refresh - refresh) < 1,
            "position": lambda m: m.position == (x, y),
            "scale": lambda m: abs(m.scale - scale) < 0.01,
            "transform": lambda m: m.transform == transform,
        }
        for attempt in range(_READBACKS):
            if attempt:
                self._sleep(_READBACK_PAUSE)
            actual = next((m for m in self.monitors() if m.name == name), None)
            if actual is None:
                raise Failed("the monitor to place does not exist")
            differing = tuple(field for field, holds in wanted.items() if not holds(actual))
            if not differing:
                return actual
        if set(differing) <= set(tolerate):
            return actual
        raise Mismatch(differing, actual)

    def move_window(self, address, *, monitor=None, workspace=None):
        """Move a window, without following it, to exactly one of both targets."""
        if (monitor is None) == (workspace is None):
            raise ValueError("give a monitor or a workspace")
        target = (
            f'monitor = "{_name(monitor)}"'
            if workspace is None
            else f'workspace = "{_integer(workspace, 1, 2**31 - 1)}"'
        )
        self._dispatch("move", f"{target}, {_selector(address)}, follow = false")

    def fullscreen(self, address):
        self._dispatch("fullscreen", f'mode = "fullscreen", action = "set", {_selector(address)}')

    def close(self, address):
        self._dispatch("close", _selector(address))

    def events(self, connect=None):
        """(name, data) of every event until Hyprland closes the socket.

        Blocks between events, so it needs a thread of its own.
        """
        with (connect or self._connect_events)() as stream:
            for line in stream:
                name, _, data = line.rstrip("\n").partition(">>")
                yield name, data

    def _connect_events(self):
        path = "{XDG_RUNTIME_DIR}/hypr/{HYPRLAND_INSTANCE_SIGNATURE}/.socket2.sock"
        with socket.socket(socket.AF_UNIX) as events:
            events.settimeout(5)
            try:
                events.connect(path.format_map(self._env))
            except OSError as error:
                raise Failed(f"hyprland events: {error.strerror}") from None
            events.settimeout(None)
            return events.makefile(encoding="utf-8", errors="replace")

    def _query(self, what):
        try:
            return json.loads(self._hyprctl(what, "-j"))
        except ValueError:
            raise Failed(f"hyprctl {what} did not answer JSON") from None

    def _dispatch(self, action, arguments):
        self._eval(f"hl.dispatch(hl.dsp.window.{action}({{ {arguments} }}))")

    def _eval(self, lua):
        self._command("eval", lua)

    def _command(self, *arguments):
        if self._hyprctl(*arguments).strip() != "ok":
            raise Failed(f"hyprctl {arguments[0]} was refused")

    def _hyprctl(self, *arguments):
        return self._run(["hyprctl", *arguments], env=self._env)


def _monitor(data):
    modes = (_MODE.fullmatch(mode) for mode in data["availableModes"])
    return Monitor(
        id=data["id"],
        name=data["name"],
        description=data["description"],
        resolution=(data["width"], data["height"]),
        refresh=data["refreshRate"],
        position=(data["x"], data["y"]),
        scale=data["scale"],
        transform=data["transform"],
        modes=tuple(
            (int(mode[1]), int(mode[2]), float(mode[3])) for mode in modes if mode is not None
        ),
        workspace=data["activeWorkspace"]["id"],
        focused=data["focused"],
    )


def _window(data):
    return Window(
        address=data["address"],
        pid=data["pid"],
        title=data["title"],
        monitor=data["monitor"],
        workspace=data["workspace"].get("id"),
        fullscreen=bool(data["fullscreen"]),
    )


def _name(value):
    if not isinstance(value, str) or not _OUTPUT.fullmatch(value):
        raise ValueError("not an output name")
    return value


def _selector(address):
    if not isinstance(address, str) or not _ADDRESS.fullmatch(address):
        raise ValueError("not a window address")
    return f'window = "address:{address}"'


def _integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"not an integer between {low} and {high}")
    return value


def _number(value, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"not a number between {low} and {high}")
    return value
