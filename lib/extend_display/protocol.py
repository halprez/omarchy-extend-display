"""Messages of the control channel: one JSON object per line. See docs/protocol.md.

Everything received is data from another computer, so schemas are closed.
"""

import hashlib
import json
import re
import unicodedata

from . import Rejected
from .settings import ROTATIONS, SCALES

VERSION = 1
MAX_LINE = 64 * 1024  # bytes, newline included
MAX_TEXT = 128
MAX_MONITORS = 16
MAX_MODES = 256

ERROR_CODES = (
    "bad_message",
    "bad_version",
    "internal",
    "no_graphical_session",
    "not_lent",
    "in_use",
    "locked",
    "invalid_value",
    "no_free_ports",
    "pair_rejected",
    "pair_timeout",
    "reply_timeout",
    "show_timeout",
    "link_lost",
    "video_lost",
    "reclaimed",
    "monitor_gone",
    "no_moonlight",
    "unreachable",
    "no_server",
    "no_monitors",
    "request_expired",
)


def opaque_id(*parts):
    """Stable identifier, safe in paths and unit names, for data we did not write."""
    encoded = json.dumps(parts).encode()
    return hashlib.sha256(encoded).hexdigest()[:16]


def parse(line):
    """The validated message in `line` (bytes), or Rejected."""
    if len(line) > MAX_LINE:
        raise Rejected("bad_message")
    try:
        message = json.loads(
            line.decode("utf-8"),
            object_pairs_hook=_unique_keys,
            parse_constant=_refuse,
        )
    except (ValueError, RecursionError):
        raise Rejected("bad_message") from None
    return _checked(message)


def encode(message):
    line = json.dumps(_checked(message), separators=(",", ":")).encode() + b"\n"
    if len(line) > MAX_LINE:
        raise Rejected("bad_message")
    return line


def _checked(message):
    if not isinstance(message, dict):
        raise Rejected("bad_message")
    version = message.get("v")
    if type(version) is int and version != VERSION:
        raise Rejected("bad_version")
    kind = message.get("type")
    schema = _MESSAGES.get(kind) if isinstance(kind, str) else None
    if schema is None or not schema(message):
        raise Rejected("bad_message")
    return message


def _unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def _refuse(constant):
    raise ValueError(constant)


# Schema building blocks: each returns a predicate over a decoded JSON value.


def _integer(low, high):
    return lambda value: type(value) is int and low <= value <= high


def _one_of(*options):
    return lambda value: type(value) in (int, float, str) and value in options


def _boolean(value):
    return type(value) is bool


def _text(value):
    """Printable text for humans: never a path, a command or markup to interpret."""
    return (
        isinstance(value, str)
        and 0 < len(value) <= MAX_TEXT
        and not any(unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") for c in value)
    )


def _matching(pattern):
    compiled = re.compile(pattern)
    return lambda value: isinstance(value, str) and compiled.fullmatch(value) is not None


def _array(item, most, least=0):
    return lambda value: (
        isinstance(value, list) and least <= len(value) <= most and all(map(item, value))
    )


def _tuple(*items):
    return lambda value: (
        isinstance(value, list)
        and len(value) == len(items)
        and all(check(element) for check, element in zip(items, value))
    )


def _record(required, optional=None):
    optional = optional or {}
    allowed = {**required, **optional}
    return lambda value: (
        isinstance(value, dict)
        and required.keys() <= value.keys() <= allowed.keys()
        and all(allowed[key](element) for key, element in value.items())
    )


_session = _matching(r"[0-9a-f]{32}")
_monitor = _matching(r"[0-9a-f]{16}")
_pin = _matching(r"[0-9]{4}")
_pixels = _integer(1, 16384)
_port = _integer(1029, 65514)
_code = _one_of(*ERROR_CODES)

_resolution = _tuple(_pixels, _pixels)
_mode = _tuple(_pixels, _pixels, lambda v: type(v) in (int, float) and 0 < v <= 1000)
_values = {
    "resolution": _resolution,
    "rotation": _one_of(*ROTATIONS),
    "scale": _one_of(*SCALES),
    "fps": _integer(1, 1000),
}
_settings = _record(_values)
_choices = _record({}, _values)
_requests = _array(_record({"monitor": _monitor, "choices": _choices}), MAX_MONITORS, least=1)
_offered = _record(
    {
        "monitor": _monitor,
        "name": _text,
        "settings": _settings,
        "allow_changes": _boolean,
        "modes": _array(_mode, MAX_MODES),
    },
    {"holder": _text},
)


def _message(required=None, optional=None):
    envelope = {"v": _integer(VERSION, VERSION), "type": _text, "session": _session}
    return _record({**envelope, **(required or {})}, optional)


_MESSAGES = {
    "hello": _message({"name": _text}, {"forgotten": _boolean}),
    "offer": _message(
        {"name": _text, "monitors": _array(_offered, MAX_MONITORS)},
        {"link_speed": _integer(1, 1_000_000)},
    ),
    "preferences": _message({"monitors": _requests}),
    "accepted": _message(
        {"monitors": _array(_record({"monitor": _monitor, "settings": _settings}), MAX_MONITORS)}
    ),
    "pair": _message({"monitor": _monitor, "port": _port, "pin": _pin}),
    "paired": _message({"monitor": _monitor}),
    "reserve": _message({"monitors": _requests}),
    "reserved": _message(
        {"monitors": _array(_record({"monitor": _monitor, "settings": _settings}), MAX_MONITORS)}
    ),
    "show": _message(
        {"monitors": _array(_record({"monitor": _monitor, "port": _port}), MAX_MONITORS, least=1)}
    ),
    "shown": _message({"monitor": _monitor}),
    "heartbeat": _message({"video": _array(_monitor, MAX_MONITORS)}),
    "reclaim": _message({"monitor": _monitor}),
    "close": _message(optional={"code": _code}),
    "error": _message({"code": _code}, {"monitor": _monitor, "holder": _text}),
}
