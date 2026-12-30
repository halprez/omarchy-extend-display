"""Size and position of displays, in Hyprland's logical pixels."""

from dataclasses import dataclass, replace

SIDES = ("left", "right", "above", "below")


@dataclass(frozen=True)
class Rect:
    id: str
    x: int
    y: int
    width: int
    height: int


@dataclass(frozen=True)
class Placement:
    """A virtual display still to be positioned; `size` is logical."""

    id: str
    size: tuple
    side: str


def virtual_size(resolution, rotation):
    width, height = resolution
    return (height, width) if rotation in (90, 270) else (width, height)


def logical_size(resolution, rotation, scale):
    width, height = virtual_size(resolution, rotation)
    return (round(width / scale), round(height / scale))


def layout(own, virtual):
    """Position of every display, keyed by id, with the whole layout starting at 0x0.

    `virtual` is ordered from the client's own monitors outwards. Each one goes
    past the outermost display on its side and touches it.
    """
    placed = list(own)
    for placement in virtual:
        placed.append(_beside(placed, placement))
    left = min(rect.x for rect in placed)
    top = min(rect.y for rect in placed)
    return {rect.id: replace(rect, x=rect.x - left, y=rect.y - top) for rect in placed}


def _beside(placed, placement):
    width, height = placement.size
    outermost = {
        "left": lambda r: (r.x, r.y),
        "right": lambda r: (-(r.x + r.width), r.y),
        "above": lambda r: (r.y, r.x),
        "below": lambda r: (-(r.y + r.height), r.x),
    }
    near = min(placed, key=outermost[placement.side])
    x, y = {
        "left": (near.x - width, near.y),
        "right": (near.x + near.width, near.y),
        "above": (near.x, near.y - height),
        "below": (near.x, near.y + near.height),
    }[placement.side]
    return Rect(placement.id, x, y, width, height)
