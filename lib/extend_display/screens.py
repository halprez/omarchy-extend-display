"""The borrowing computer's desktop: virtual displays, layout, rescue and restore.

What was changed is written to disk before changing it, so it can be undone
by any later process.
"""

import logging
import time
from dataclasses import dataclass

from . import desktop, geometry, hypr, state

DESKTOP = "desktop"
_RESCUES = 10
_PAUSE = 0.2

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Display:
    output: str  # starts with state.OUTPUT_PREFIX
    size: tuple  # pixels, already rotated
    scale: float
    fps: int
    side: str


def is_virtual(monitor):
    return monitor.name.startswith(state.OUTPUT_PREFIX)


def rect_of(monitor, position=None):
    """A monitor in logical pixels, at `position` or where it is."""
    x, y = position or monitor.position
    size = geometry.logical_size(monitor.resolution, monitor.rotation, monitor.scale)
    return geometry.Rect(monitor.name, x, y, *size)


def plan(own, displays, sizes=None):
    """Positions by output name. `own` are Rects; `sizes` override the expected ones."""
    sizes = sizes or {}
    virtual = [
        geometry.Placement(
            d.output, sizes.get(d.output) or geometry.logical_size(d.size, 0, d.scale), d.side
        )
        for d in displays
    ]
    return {key: (r.x, r.y) for key, r in geometry.layout(own, virtual).items()}


def can_restore(current, before, ours):
    """Whether an own monitor is still ours to put back.

    Reading `before` again also counts: with the screen off Hyprland keeps
    reporting it although our rule is pending.
    """
    return before != ours and current in (before, ours)


def stray_windows(windows, virtual_ids):
    """Windows to bring back. Those in special workspaces stay there: they are
    reached from any monitor, and moving one would show what its owner hid."""
    return [w for w in windows if w.monitor in virtual_ids and w.workspace is not None]


def _graphical():
    return hypr.Hyprland(desktop.session_environment())


class Screens:
    def __init__(self, store, *, connect=_graphical, sleep=time.sleep):
        self._store = store
        self._connect = connect
        self._sleep = sleep
        self._hyprland = None

    @property
    def hyprland(self):
        if self._hyprland is None:
            self._hyprland = self._connect()
        return self._hyprland

    def own(self):
        return tuple(m for m in self.hyprland.monitors() if not is_virtual(m))

    def create(self, key, displays):
        if self._store.load(DESKTOP):
            raise desktop.Failed("an earlier layout has not been restored")
        own = self.own()
        main = next((m for m in own if m.focused), own[0])
        record = {
            "key": key,
            "main": main.name,
            "before": {m.name: list(m.position) for m in own},
            "ours": {},
            "displays": [vars(d) for d in displays],
        }
        self._store.save(DESKTOP, record)
        for display in displays:
            self.hyprland.create_output(display.output)
        self.apply(key)

    def apply(self, key):
        """Lay everything out from 0x0; also after Hyprland forgot it on a reload."""
        record = self._store.load(DESKTOP)
        if record.get("key") != key:
            return
        displays = [Display(**{**d, "size": tuple(d["size"])}) for d in record["displays"]]
        sizes = self._arrange(record, displays, {})
        expected = {d.output: geometry.logical_size(d.size, 0, d.scale) for d in displays}
        if sizes != expected:  # Hyprland rounds some scales
            self._arrange(record, displays, sizes)

    def _arrange(self, record, displays, sizes):
        own = self.own()
        before = {name: tuple(position) for name, position in record["before"].items()}
        positions = plan([rect_of(m, before.get(m.name)) for m in own], displays, sizes)
        record["ours"] = {m.name: list(positions[m.name]) for m in own if m.name in before}
        self._store.save(DESKTOP, record)
        for monitor in own:
            wanted = positions[monitor.name]
            if not wanted == before.get(monitor.name) == monitor.position:
                self._move(monitor, wanted)
        actual = {}
        for display in displays:
            monitor = self.hyprland.place(
                display.output,
                resolution=display.size,
                refresh=display.fps,
                position=positions[display.output],
                scale=display.scale,
                tolerate=("position", "scale"),
            )
            actual[display.output] = geometry.logical_size(monitor.resolution, 0, monitor.scale)
        return actual

    def cleanup(self, key, stop_streams=lambda: None):
        """Rescue windows, stop the streams, remove outputs, restore positions.

        Safe to repeat. Every step runs even if an earlier one fails; what could
        not be undone stays recorded.
        """
        with self._store.update(DESKTOP) as record:
            if record.get("key") != key:
                _attempt(stop_streams)
                return
            _attempt(lambda: self._rescue(record["main"]))
            _attempt(stop_streams)
            removed = _attempt(self._remove_outputs)
            restored = _attempt(lambda: self._restore(record))
            if removed and restored:
                record.clear()

    def reconcile(self):
        """Undo what a connection that died, or a reboot, left behind."""
        key = self._store.load(DESKTOP).get("key")
        if key and not self._store.held(key):
            self.cleanup(key)

    def _rescue(self, main):
        """Until none is left, so windows that appear meanwhile come back too."""
        for _ in range(_RESCUES):
            monitors = self.hyprland.monitors()
            virtual = {m.id for m in monitors if is_virtual(m)}
            stray = stray_windows(self.hyprland.windows(), virtual)
            if not stray:
                return
            own = [m.name for m in monitors if not is_virtual(m)]
            target = main if main in own else own[0]
            for window in stray:
                # It may have closed meanwhile; the next look tells.
                _attempt(lambda: self.hyprland.move_window(window.address, monitor=target))
            self._sleep(_PAUSE)
        raise desktop.Failed("windows are still on a virtual display")

    def _remove_outputs(self):
        names = [m.name for m in self.hyprland.monitors() if is_virtual(m)]
        if not all([_attempt(lambda: self.hyprland.remove_output(name)) for name in names]):
            raise desktop.Failed("an output was not removed")

    def _restore(self, record):
        current = {m.name: m for m in self.own()}
        for name, ours in record["ours"].items():
            monitor = current.get(name)
            before = tuple(record["before"][name])
            if monitor and can_restore(monitor.position, before, tuple(ours)):
                self._move(monitor, before)

    def _move(self, monitor, position):
        self.hyprland.place(
            monitor.name,
            resolution=monitor.resolution,
            refresh=monitor.refresh,
            position=position,
            scale=monitor.scale,
            transform=monitor.transform,
            tolerate=("position",),
        )


def _attempt(step):
    """Run a step of the cleanup; False, and logged, if it failed."""
    try:
        step()
    except Exception:
        log.exception("a cleanup step failed")
        return False
    return True
