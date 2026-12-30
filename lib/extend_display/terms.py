"""Decisions of the lending side: data in, decision out."""

import json
import re
import unicodedata
from dataclasses import asdict, replace
from pathlib import Path

from . import Rejected, desktop, protocol, reservation, settings, state

GONE_TIMEOUT = 5  # seconds; some monitors vanish for a moment when they sleep

_RESOLUTION = re.compile(r"(\d{1,5})x(\d{1,5})")


def clean_text(value, fallback="?"):
    """`value` as the protocol accepts human text."""
    kept = "".join(
        c for c in value if unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Zl", "Zp")
    )
    return kept.strip()[: protocol.MAX_TEXT] or fallback


def lendable(monitors):
    """Physical monitors that their description identifies, by monitor id."""
    described = [m.description for m in monitors]
    return {
        protocol.opaque_id(m.description): m
        for m in sorted(monitors, key=lambda m: m.position)
        if m.description
        and described.count(m.description) == 1
        and not m.name.startswith((state.OUTPUT_PREFIX, "HEADLESS-"))
    }


def lending_of(monitor, entry):
    """The rules' view of a monitor and what was stored about it, however damaged."""
    modes = tuple(dict.fromkeys(monitor.modes))[: protocol.MAX_MODES]
    current = settings.Monitor(
        monitor.resolution, monitor.rotation, monitor.scale, monitor.refresh, modes
    )
    entry = entry if isinstance(entry, dict) else {}
    try:
        defaults = settings.Overrides(**entry.get("defaults", {}))
        settings.resolve(current, defaults, settings.Overrides(), allow_changes=True)
    except (Rejected, TypeError, ValueError):
        defaults = settings.Overrides()
    return reservation.Lending(
        current,
        lent=entry.get("lent") is True,
        allow_changes=entry.get("allow_changes", True) is True,
        defaults=defaults,
    )


def can_lend(lending):
    """Whether a virtual display can be made like this monitor is used now."""
    try:
        view(lending)
    except Rejected:
        return False
    return True


def view(lending):
    """What both the offer and `status` say about a monitor."""
    effective = settings.resolve(
        lending.monitor, lending.defaults, settings.Overrides(), allow_changes=True
    )
    return {
        "settings": wire(effective),
        "allow_changes": lending.allow_changes,
        "modes": [list(mode) for mode in lending.monitor.modes],
    }


def parse_value(key, text):
    """A `lend MONITOR KEY VALUE` argument; None drops a stored default."""
    try:
        if key in ("lent", "allow_changes"):
            return {"yes": True, "no": False}[text]
        if key not in ("resolution", "rotation", "scale", "fps"):
            raise KeyError(key)
        if text == "default":
            return None
        if key == "resolution":
            return [int(side) for side in _RESOLUTION.fullmatch(text).groups()]
        number = float(text)
        return int(number) if number.is_integer() else number
    except (KeyError, ValueError, AttributeError):
        raise Rejected("invalid_value", field=key) from None


def transform_for(original, rotation):
    """Hyprland transform with this rotation, keeping the monitor flipped if it was."""
    return original // 4 * 4 + rotation // 90


def can_reapply(current, original, ours):
    """Whether to set our rotation again; any third one was chosen on purpose.

    Ours counts too: a reload drops our rule before the monitor turns back.
    """
    return current in (original, ours)


def original_transform(current, owed):
    """Where to turn back a monitor about to be rotated; `owed` is (original, ours)."""
    if owed and can_reapply(current, *owed):
        return owed[0]
    return current


def unturned(monitor, rotations):
    """The monitor as it will be once these rotations of ours are undone."""
    original, ours = rotations.get(monitor.description, (None, None))
    return replace(monitor, transform=original) if monitor.transform == ours else monitor


def monitor_gone(since, now):
    """Whether a monitor missing since `since` is not coming back."""
    return now - since > GONE_TIMEOUT


def pending_request(sessions, now):
    """(session key, request) waiting longest for an answer, or None."""
    waiting = [
        (request["expires"], key, request)
        for key, record in sessions.items()
        if (request := record.get("request"))
        and request["answer"] is None
        and request["expires"] > now
    ]
    return min(waiting, key=lambda item: item[:2])[1:] if waiting else None


def acceptances(stored):
    """{address: acceptance} of the computers a person said yes to, however damaged."""
    return {
        address: entry
        for address, entry in stored.items()
        if isinstance(entry, dict)
        and all(isinstance(entry.get(field), str) for field in ("id", "name"))
    }


def reservations(sessions):
    return tuple(
        reservation.Reservation(monitor, record["name"], key, expires)
        for key, record in sessions.items()
        for monitor, expires in record.get("reservations", ())
    )


def card_speed(*, run=desktop.run, sys_net=Path("/sys/class/net")):
    """Mb/s of the wired network card behind the default route, or None.

    Not the route to the other computer: over a VPN it ends in a virtual interface.
    """
    try:
        routes = json.loads(run(["ip", "-j", "route", "show", "default"]))
        for route in sorted(routes, key=lambda route: route.get("metric", 0)):
            device = sys_net / Path(route["dev"]).name
            if (device / "device").exists() and not (device / "wireless").exists():
                speed = int((device / "speed").read_text())
                return speed if speed > 0 else None
    except (desktop.Failed, OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


def wire(value):
    return asdict(value) | {"resolution": list(value.resolution)}
