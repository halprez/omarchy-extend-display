"""Which resolution, rotation, scale and frame rate a lent monitor is used with."""

from dataclasses import dataclass, fields

from . import Rejected

ROTATIONS = (0, 90, 180, 270)
SCALES = (1, 1.25, 1.5, 2)
BASE_FPS = (30, 60)
MIN_RESOLUTION = (640, 480)
MAX_RESOLUTION = (3840, 2160)


@dataclass(frozen=True)
class Settings:
    resolution: tuple  # (width, height), always unrotated
    rotation: int  # degrees
    scale: float
    fps: int


@dataclass(frozen=True)
class Overrides:
    """Values somebody chose; None means "no opinion"."""

    resolution: tuple | None = None
    rotation: int | None = None
    scale: float | None = None
    fps: int | None = None

    def __post_init__(self):
        if self.resolution is not None:  # JSON delivers a list
            object.__setattr__(self, "resolution", tuple(self.resolution))


@dataclass(frozen=True)
class Monitor:
    """A physical monitor as it is right now."""

    resolution: tuple
    rotation: int
    scale: float
    refresh: float
    modes: tuple  # ((width, height, refresh), ...)


def resolve(monitor, defaults, choices, *, allow_changes):
    """Effective settings: client choice > server default > current mode.

    When changes are not allowed, a choice that differs from the server's value
    is rejected rather than ignored.
    """
    server = _overlay(_current(monitor), defaults)
    result = _overlay(server, choices)
    if not allow_changes:
        for field in fields(Settings):
            if getattr(result, field.name) != getattr(server, field.name):
                raise Rejected("locked", field=field.name)
    validate(result, monitor)
    return result


def validate(settings, monitor):
    checks = {
        "resolution": _is_valid_resolution(settings.resolution, monitor),
        "rotation": settings.rotation in ROTATIONS,
        "scale": settings.scale in SCALES,
        "fps": settings.fps in allowed_fps(monitor),
    }
    for field, is_valid in checks.items():
        if not is_valid:
            raise Rejected("invalid_value", field=field)


def allowed_fps(monitor):
    rates = [monitor.refresh, *(refresh for _, _, refresh in monitor.modes)]
    faster = {round(rate) for rate in rates if round(rate) > max(BASE_FPS)}
    return tuple(sorted(faster.union(BASE_FPS)))


def _is_valid_resolution(resolution, monitor):
    if any(resolution == (width, height) for width, height, _ in monitor.modes):
        return True
    return all(
        low <= value <= high
        for low, value, high in zip(MIN_RESOLUTION, resolution, MAX_RESOLUTION)
    )


def _current(monitor):
    """The current mode, moved to the nearest value a virtual display can take."""
    refresh = round(monitor.refresh)
    return Settings(
        resolution=monitor.resolution,
        rotation=monitor.rotation,
        scale=min(SCALES, key=lambda scale: abs(scale - monitor.scale)),
        fps=refresh if refresh in allowed_fps(monitor) else max(BASE_FPS),
    )


def _overlay(base, overrides):
    values = {}
    for field in fields(Settings):
        chosen = getattr(overrides, field.name)
        values[field.name] = getattr(base, field.name) if chosen is None else chosen
    return Settings(**values)
